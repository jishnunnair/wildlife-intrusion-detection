/* Optional browser check. Uses the real launcher and an isolated local simulator. */
const assert = require('node:assert/strict');
const { randomBytes } = require('node:crypto');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { once } = require('node:events');
const { chromium } = require('playwright');

async function check() {
  const root = path.resolve(__dirname, '..');
  const python = process.env.TEST_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe');
  const parent = await fs.realpath(os.tmpdir());
  const work = await fs.mkdtemp(path.join(parent, 'wildlife-browser-'));
  const password = randomBytes(24).toString('hex');
  const setup = [
    'import sys',
    'from pathlib import Path',
    'from src.backend.store import database, initialize, create_account',
    'home = Path(sys.argv[1]) / "demo-local"',
    'initialize(home)',
    'with database(home) as db:',
    '    password = sys.stdin.read()',
    '    create_account(db, "qa-admin", password, "admin")',
    '    create_account(db, "qa-operator", password, "operator")'
  ].join('\n');
  let service, browser;
  try {
    const setupResult = spawnSync(python, ['-c', setup, work], { cwd: root, input: password, windowsHide: true });
    assert.equal(setupResult.status, 0, setupResult.stderr?.toString());
    const port = process.env.TEST_PORT || '5179';
    const base = 'http://127.0.0.1:' + port;
    service = spawn(python, ['-m', 'src.backend', '--demo', '--state-dir', work, '--port', port], {
      cwd: root, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']
    });
    let log = '';
    service.stderr.on('data', data => { log = (log + data.toString()).slice(-8000); });
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (service.exitCode !== null) throw new Error(log);
      try {
        if (log.includes(base) && (await fetch(base + '/login')).ok) { ready = true; break; }
      } catch { /* Wait for the loopback listener. */ }
      await new Promise(resolve => setTimeout(resolve, 150));
    }
    assert(ready, 'Local server did not start: ' + log);
    browser = await chromium.launch({ channel: process.env.TEST_BROWSER || 'chrome', headless: true });
    const page = await browser.newPage({ baseURL: base, viewport: { width: 1280, height: 860 } });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto('/');
    await page.getByLabel('Account name').fill('qa-operator');
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.getByRole('heading', { name: 'Uploaded videos' }).waitFor();
    for (const scenario of ['Positive', 'Negative']) {
      const download = page.waitForEvent('download');
      await page.getByRole('link', { name: scenario + ' MP4' }).click();
      const sample = await download;
      const file = path.join(work, sample.suggestedFilename());
      await sample.saveAs(file);
      await page.getByLabel('Video file').setInputFiles(file);
      await page.getByRole('button', { name: 'Analyze & notify' }).click();
      await page.getByText('Completed', { exact: true }).waitFor();
      if (scenario === 'Positive') {
        await page.getByRole('link', { name: /Open incident/ }).click();
        await page.getByText('Simulated acceptance', { exact: true }).waitFor();
        const incident = new URL(page.url()).pathname.split('/').pop();
        assert.equal(await page.getByText(incident, { exact: true }).count(), 2);
        await page.getByText('00:01.400', { exact: true }).waitFor();
        await page.waitForFunction(() => document.querySelector('.media').naturalWidth === 640);
        await page.waitForFunction(() => {
          const video = document.querySelector('video');
          return video.readyState >= 2 && video.videoWidth === 640 && Math.abs(video.currentTime - 1.4) < 0.1;
        });
        await page.locator('video').evaluate(async video => { video.muted = true; await video.play(); });
        await page.waitForFunction(() => document.querySelector('video').currentTime > 1.6);
        await page.setViewportSize({ width: 360, height: 800 });
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
        console.log('Positive: matched case ID, JPEG, playable masked video at 1.400 s, local acceptance; 1280/360 px.');
      } else {
        await page.getByText(/Completed with zero qualifying incidents/).waitFor();
        console.log('Negative: completed, zero incidents and notifications.');
      }
      await page.getByRole('link', { name: 'Uploaded videos', exact: true }).click();
    }
    await page.getByLabel('Video file').setInputFiles({
      name: 'invalid.mp4', mimeType: 'video/mp4', buffer: Buffer.from('Plain text renamed as video')
    });
    await page.getByRole('button', { name: 'Analyze & notify' }).click();
    assert.match(await page.getByRole('alert').innerText(), /Choose an MP4 file encoded with H.264/);
    await page.getByRole('button', { name: 'Sign out' }).click();
    await page.getByRole('heading', { name: 'Operator sign-in' }).waitFor();
    assert.deepEqual(errors, []);
    console.log('Invalid: actionable error; sign-out verified. No browser script errors.');
  } finally {
    if (browser) await browser.close();
    if (service && service.exitCode === null && service.signalCode === null) {
      const done = once(service, 'exit');
      service.kill();
      await done;
    }
    const target = await fs.realpath(work);
    assert.equal(path.dirname(target), parent);
    assert(path.basename(target).startsWith('wildlife-browser-'));
    await fs.rm(target, { recursive: true, force: true, maxRetries: 4, retryDelay: 250 });
  }
}
check().catch(error => { console.error(error); process.exitCode = 1; });
