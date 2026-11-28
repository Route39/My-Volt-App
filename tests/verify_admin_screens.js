const puppeteer = require('puppeteer');
const path = require('path');

(async () => {
  const browser = await puppeteer.launch({ headless: 'new', args: ['--no-sandbox'] });
  const adminPage = await browser.newPage();
  await adminPage.setViewport({ width: 1280, height: 900 });
  await adminPage.goto('http://localhost:3001/login', { waitUntil: 'networkidle2' });

  // Login staff
  const staffInputs = await adminPage.$$('input');
  if (staffInputs.length >= 2) {
    await staffInputs[0].type('9845000001');
    await staffInputs[1].type('route39@123');
    const loginBtn = await adminPage.$('button[type="submit"]');
    if (loginBtn) await loginBtn.click();
    await new Promise(r => setTimeout(r, 2500));
  }

  const artifactDir = '/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87';

  // Go to Settings
  await adminPage.goto('http://localhost:3001/settings', { waitUntil: 'networkidle2' });
  await new Promise(r => setTimeout(r, 2000));
  await adminPage.screenshot({ path: path.join(artifactDir, 'admin_settings_from_to_range.png') });
  console.log('Saved admin_settings_from_to_range.png');

  // Go to Calendar for a driver
  await adminPage.goto('http://localhost:3001/calendar?driver=R39-DRV-1002&month=2026-11', { waitUntil: 'networkidle2' });
  await new Promise(r => setTimeout(r, 2500));
  await adminPage.screenshot({ path: path.join(artifactDir, 'admin_calendar_free_rent_highlighted.png') });
  console.log('Saved admin_calendar_free_rent_highlighted.png');

  await browser.close();
  console.log('Admin verification successful!');
})().catch(e => {
  console.error(e);
  process.exit(1);
});
