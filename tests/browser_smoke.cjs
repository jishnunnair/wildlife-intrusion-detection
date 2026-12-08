/* Optional browser check. Uses the real launcher and an isolated local simulator. */
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { once } = require('node:events');
const { chromium } = require('playwright');
const { randomBytes } = require('node:crypto');
const { audit, stationChecks } = require('./browser_feedback.cjs');

async function check(station) {
  const root = path.resolve(__dirname, '..');
  const python = process.env.TEST_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe');
  const parent = await fs.realpath(os.tmpdir());
  const work = await fs.mkdtemp(path.join(parent, 'wildlife-browser-'));
  let service, browser;
  try {
    const port = process.env.TEST_PORT || '5179';
    const base = 'http://127.0.0.1:' + port;
    const password = randomBytes(24).toString('hex');
    const args = station
      ? ['-m', 'tests.browser_station', work, port]
      : ['-m', 'src.backend', '--demo', '--state-dir', work, '--port', port];
    service = spawn(python, args, { env: { ...process.env, WG_BROWSER_TEST_PASSWORD: password },
      cwd: root, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']
    });
    let log = '';
    service.stderr.on('data', data => { log = (log + data.toString()).slice(-8000); });
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (service.exitCode !== null) throw new Error(log);
      try {
        if (log.includes(base) && (await fetch(base + '/')).ok) { ready = true; break; }
      } catch { /* Wait for the loopback listener. */ }
      await new Promise(resolve => setTimeout(resolve, 150));
    }
    assert(ready, 'Local server did not start: ' + log);
    browser = await chromium.launch({ channel: process.env.TEST_BROWSER || 'chrome', headless: true });
    const page = await browser.newPage({ baseURL: base, viewport: { width: 1280, height: 860 } });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const expectedHttpErrors = new Set();
    page.on('response', response => {
      const missingPage = new URL(response.url()).pathname === '/missing-browser-fixture' && response.status() === 404;
      if (missingPage || (response.request().method() === 'POST' && [401, 409, 415, 422].includes(response.status()))) {
        expectedHttpErrors.add(response.url() + ' ' + response.status());
      }
    });
    page.on('console', msg => {
      if (msg.type() !== 'error') return;
      const status = msg.text().match(/^Failed to load resource: the server responded with a status of (\d+)/);
      if (!status || !expectedHttpErrors.has(msg.location().url + ' ' + status[1])) errors.push(msg.text());
    });
    page.on('request', req => {
      if (new URL(req.url()).protocol.startsWith('http') && new URL(req.url()).origin !== base) errors.push('External request');
    });
    if (station) {
      await stationChecks(page, password);
      assert.deepEqual(errors, []);
      return;
    }
    await page.goto('/');
    await audit(page);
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
      await audit(page);
      if (scenario === 'Positive') {
        await page.getByRole('link', { name: /Open incident/ }).click();
        await page.getByText('Simulated acceptance', { exact: true }).waitFor();
        await audit(page);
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
      if (scenario === 'Positive') await page.getByRole('link', { name: '← Back to processing status' }).click();
      await page.getByRole('link', { name: '← Back to video analysis' }).click();
    }
    await page.getByLabel('Video file').setInputFiles({
      name: 'invalid.mp4', mimeType: 'video/mp4', buffer: Buffer.from('Plain text renamed as video')
    });
    await page.getByRole('button', { name: 'Analyze & notify' }).click();
    assert.match(await page.getByRole('alert').innerText(), /Choose an MP4 file encoded with H.264/);
    assert.equal(await page.getByLabel('Video file').evaluate(input => input.files[0].name), 'invalid.mp4');
    assert.equal(new URL(page.url()).pathname, '/');
    assert.equal(await page.getByRole('button', { name: 'Sign out' }).count(), 0);
    assert.deepEqual(errors, []);
    console.log('Invalid: actionable error; password-free access verified. No browser script errors.');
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
async function run() {
  if (!process.argv.includes('--station-only')) await check(false);
  await check(true);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
