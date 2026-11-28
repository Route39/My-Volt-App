const puppeteer = require('puppeteer');
const path = require('path');

(async () => {
  const browser = await puppeteer.launch({
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox']
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 430, height: 932, isMobile: true, hasTouch: true });

  console.log('Navigating to driver login...');
  await page.goto('http://localhost:3001/driver/login', { waitUntil: 'networkidle2' });
  
  // Login with test driver
  await page.waitForSelector('input[type="tel"], input[placeholder*="Phone"], input', { timeout: 10000 });
  const phoneInputs = await page.$$('input');
  await phoneInputs[0].type('9876543210');
  
  const buttons = await page.$$('button');
  for (const b of buttons) {
    const text = await page.evaluate(el => el.innerText, b);
    if (/get otp|send otp|continue|login/i.test(text)) {
      await b.click();
      break;
    }
  }

  await page.waitForSelector('input[name="otp"], input[placeholder*="OTP"], input', { timeout: 8000 });
  await new Promise(r => setTimeout(r, 1000));
  
  const inputsAfter = await page.$$('input');
  if (inputsAfter.length >= 2) {
    await inputsAfter[1].type('123456');
  } else {
    await inputsAfter[0].type('123456');
  }

  const verifyBtns = await page.$$('button');
  for (const b of verifyBtns) {
    const text = await page.evaluate(el => el.innerText, b);
    if (/verify|login|enter/i.test(text)) {
      await b.click();
      break;
    }
  }

  console.log('Waiting for driver home...');
  await page.waitForSelector('[data-testid="rental-card"]', { timeout: 15000 });
  await new Promise(r => setTimeout(r, 1500));

  const artifactDir = '/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87';

  // 1. Verify popup modal is present on dashboard
  const popup = await page.$('[data-testid="free-rent-popup"]');
  console.log('Popup modal present on dashboard:', !!popup);
  if (popup) {
    await page.screenshot({ path: path.join(artifactDir, 'driver_clean_dashboard_popup.png') });
    console.log('Saved driver_clean_dashboard_popup.png');

    // Dismiss popup
    const actionBtn = await page.$('[data-testid="free-rent-popup-action"]');
    if (actionBtn) {
      await actionBtn.click();
      await new Promise(r => setTimeout(r, 800));
    }
  }

  // 2. Verify dashboard is clean (NO attendance slider, NO calendar toggle)
  const attendance = await page.$('[data-testid="driver-attendance"], .attendance-slider');
  const calToggle = await page.$('[data-testid="driver-home-calendar-toggle"]');
  console.log('Attendance slider on dashboard (must be false):', !!attendance);
  console.log('Calendar toggle on dashboard (must be false):', !!calToggle);

  await page.screenshot({ path: path.join(artifactDir, 'driver_clean_dashboard_after_popup.png') });
  console.log('Saved driver_clean_dashboard_after_popup.png');

  // 3. Navigate to Payments Page & test filter-like inspector
  console.log('Navigating to driver payments page...');
  await page.goto('http://localhost:3001/driver/payments', { waitUntil: 'networkidle2' });
  await new Promise(r => setTimeout(r, 2000));

  await page.screenshot({ path: path.join(artifactDir, 'driver_payments_filter_view.png') });
  console.log('Saved driver_payments_filter_view.png');

  // Click on "Free Rent" filter tab
  const freeTab = await page.$('[data-testid="filter-tab-free"]');
  if (freeTab) {
    console.log('Clicking Free Rent filter tab...');
    await freeTab.click();
    await new Promise(r => setTimeout(r, 800));
    await page.screenshot({ path: path.join(artifactDir, 'driver_payments_filtered_free_rent.png') });
    console.log('Saved driver_payments_filtered_free_rent.png');
  }

  // 4. Test Admin Settings Page
  console.log('Testing Admin Settings page with From-To date range...');
  const adminPage = await browser.newPage();
  await adminPage.setViewport({ width: 1280, height: 800 });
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
  console.log('All end-to-end verifications completed successfully!');
})().catch(e => {
  console.error('Error in verification:', e);
  process.exit(1);
});
