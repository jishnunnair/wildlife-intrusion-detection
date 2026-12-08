const assert = require('node:assert/strict');

// Validate the server's source before the browser can repair malformed markup.
const validator = process.env.TEST_HTML_VALIDATION
  ? new (require('html-validate').HtmlValidate)({ extends: ['html-validate:standard'] })
  : null;

async function audit(page) {
  if (validator) {
    const response = await page.request.get(page.url());
    const report = await validator.validateString(await response.text());
    const messages = report.results.flatMap(result => result.messages.map(m => m.ruleId + ': ' + m.message));
    assert.deepEqual([...new Set(messages)], [], 'HTML source at ' + new URL(page.url()).pathname);
  }
  const issues = await page.evaluate(() => {
    const issues = [];
    const ids = [...document.querySelectorAll('[id]')].map(el => el.id);
    if (new Set(ids).size !== ids.length) issues.push('Duplicate id');
    if (document.compatMode !== 'CSS1Compat' || !document.documentElement.lang) issues.push('Document mode or language');
    if (document.querySelectorAll('main').length !== 1 || document.querySelectorAll('h1').length !== 1) issues.push('Page landmarks');
    if (document.documentElement.scrollWidth > window.innerWidth) issues.push('Horizontal overflow');
    for (const el of document.querySelectorAll('[aria-controls],[aria-describedby],[aria-labelledby],label[for]')) {
      for (const attr of ['aria-controls', 'aria-describedby', 'aria-labelledby', 'for']) {
        for (const id of (el.getAttribute(attr) || '').split(/\s+/).filter(Boolean)) {
          if (!document.getElementById(id)) issues.push('Missing reference: ' + id);
        }
      }
    }
    for (const el of document.querySelectorAll('input:not([type=hidden]),select,textarea')) {
      if (!el.labels?.length && !el.getAttribute('aria-label')) issues.push('Unlabelled input: ' + el.name);
    }
    for (const el of document.querySelectorAll('img')) {
      if (!el.hasAttribute('alt')) issues.push('Missing image alternative');
    }
    return issues;
  });
  assert.deepEqual(issues, [], page.url());
}

async function stationChecks(page, password) {
  await page.goto('/login');
  await audit(page);
  await page.getByLabel('Account name').fill('reviewer');
  await page.getByLabel('Password', { exact: true }).fill('invalid');
  async function submitStatus(button, status) {
    const response = page.waitForResponse(r => r.request().method() === 'POST');
    await button.click();
    const result = await response;
    assert.equal(result.request().headers().accept, 'application/json',
      'Form unexpectedly navigated to ' + result.url());
    assert.equal(result.status(), status);
  }
  await submitStatus(page.getByRole('button', { name: 'Sign in' }), 401);
  await page.getByRole('alert').waitFor();
  assert.equal(await page.getByLabel('Account name').inputValue(), 'reviewer');
  await page.getByLabel('Password', { exact: true }).fill(password);
  await submitStatus(page.getByRole('button', { name: 'Sign in' }), 200);
  await page.waitForURL('**/dashboard');

  for (const width of [1280, 360]) {
    await page.setViewportSize({ width, height: 800 });
    for (const route of ['/dashboard', '/', '/live', '/settings/telegram', '/admin/districts', '/admin/cameras',
                         '/admin/users', '/admin/detections', '/admin/alerts', '/admin/broadcasts', '/admin/settings']) {
      assert.equal((await page.goto(route)).status(), 200);
      await audit(page);
    }
    await page.goto('/admin/regions?delete_id=1');
    await audit(page);
    assert.equal((await page.goto('/missing-browser-fixture')).status(), 404);
    await audit(page);
    await page.goto('/admin/broadcasts');
    await page.getByLabel('Message', { exact: true }).fill('Synthetic station exercise');
    await page.getByLabel('All consenting registered users').check();
    await submitStatus(page.getByRole('button', { name: 'Preview broadcast' }), 200);
    await page.getByRole('heading', { name: 'Review broadcast' }).waitFor();
    await audit(page);
    await page.goto('/admin/cameras');
    const camera = page.locator('details').filter({ has: page.getByText('Add camera', { exact: true }) });
    await camera.locator('summary').click();
    await camera.getByLabel('Name', { exact: true }).fill('Camera ' + width);
    await camera.getByLabel('Location', { exact: true }).fill('Test field');
    await submitStatus(camera.getByRole('button', { name: 'Save camera' }), 200);
    await page.getByText('Camera configuration saved.', { exact: true }).waitFor();
    await page.waitForLoadState('domcontentloaded');
    await camera.locator('summary').click();
    await camera.getByLabel('Name', { exact: true }).fill('Camera ' + width);
    await camera.getByLabel('Location', { exact: true }).fill('North field');
    await submitStatus(camera.getByRole('button', { name: 'Save camera' }), 409);
    await camera.getByRole('alert').waitFor();
    assert.equal(await camera.getByLabel('Location', { exact: true }).inputValue(), 'North field');
    await audit(page);
    await page.goto('/admin/regions');
    const add = page.locator('form').filter({ has: page.getByRole('heading', { name: 'Add region' }) });
    await add.getByLabel('State or union territory').selectOption({ label: 'Kerala' });
    await add.getByRole('combobox', { name: /^District/ }).selectOption({ label: 'Pathanamthitta' });
    const name = add.getByLabel('Region name');
    const button = add.getByRole('button', { name: 'Add region' });
    await name.fill('Malayalappuzha');
    await submitStatus(button, 409);
    await add.getByRole('alert').waitFor();
    assert.equal(await name.inputValue(), 'Malayalappuzha');
    assert.equal(await add.getByRole('combobox', { name: /^District/ }).inputValue(), '1');
    assert.equal(new URL(page.url()).pathname, '/admin/regions');
    await audit(page);
    await add.getByRole('button', { name: 'Dismiss notification' }).click();
    assert(await button.evaluate(el => document.activeElement === el));

    await name.fill('  ');
    await submitStatus(button, 422);
    await add.getByRole('alert').waitFor();
    await name.fill('Browser meadow');
    await submitStatus(button, 200);
    await page.getByText('Region added.', { exact: true }).waitFor();
    const remove = page.getByRole('link', { name: 'Delete Browser meadow' });
    await page.waitForLoadState('domcontentloaded');
    await remove.click();
    assert(await page.locator('#confirm-action').evaluate(el => el.open),
      'Delete did not open its dialog at ' + page.url() + ' ' + (await page.locator('.notice').allTextContents()).join(' '));
    const dialog = page.getByRole('dialog', { name: 'Confirm action' });
    await dialog.waitFor();
    assert(await dialog.getByRole('button', { name: 'Cancel' }).evaluate(el => el === document.activeElement));
    await page.keyboard.press('Escape');
    assert(await remove.evaluate(el => el === document.activeElement));
    await remove.click();
    await submitStatus(dialog.getByRole('button', { name: 'Delete Browser meadow' }), 200);
    await page.getByText('Region deleted.', { exact: true }).waitFor();
    assert.equal(await remove.count(), 0);

    await page.goto('/admin/districts');
    await page.getByRole('link', { name: 'Delete Pathanamthitta' }).click();
    await submitStatus(dialog.getByRole('button', { name: 'Delete Pathanamthitta' }), 409);
    await page.getByRole('alert').waitFor();
    assert.match(await page.getByRole('alert').innerText(), /district is in use/);
    assert.equal(new URL(page.url()).search, '');
  }
  console.log('Station: login, validation, preserved inputs, dismiss/focus, modal cancel/confirm, conflicts and page audits at 1280/360 px.');
}
module.exports = { audit, stationChecks };
