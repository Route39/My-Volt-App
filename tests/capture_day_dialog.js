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

  // Go to Calendar for driver
  await adminPage.goto('http://localhost:3001/calendar?driver=R39-DRV-1002&month=2026-11', { waitUntil: 'networkidle2' });
  await new Promise(r => setTimeout(r, 2500));

  // Find a cell with payment and click it
  const cells = await adminPage.$$('[data-testid^="day-cell-"]');
  console.log(`Found ${cells.length} cells in calendar`);
  for (let i = 0; i < cells.length; i++) {
    const text = await adminPage.evaluate(el => el.textContent, cells[i]);
    if (text && (text.includes("₹") || parseInt(text.trim()) >= 15)) {
      await cells[i].click();
      await new Promise(r => setTimeout(r, 1000));
      const dayDialog = await adminPage.$('[data-testid="day-dialog"]');
      if (dayDialog) {
        const dest = path.join(artifactDir, 'admin_daydialog_with_delete.png');
        await adminPage.screenshot({ path: dest });
        console.log('✓ Saved admin_daydialog_with_delete.png');
        break;
      }
    }
  }

  await browser.close();
  console.log('Admin DayDialog test finished!');
})().catch(e => {
  console.error(e);
  process.exit(1);
});
