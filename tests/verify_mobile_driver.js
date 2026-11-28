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
  
  // Find submit button
  const buttons = await page.$$('button');
  for (const b of buttons) {
    const text = await page.evaluate(el => el.innerText, b);
    if (/get otp|send otp|continue|login/i.test(text)) {
      await b.click();
      break;
    }
  }

  // Wait for OTP input
  await page.waitForSelector('input[name="otp"], input[placeholder*="OTP"], input', { timeout: 8000 });
  await new Promise(r => setTimeout(r, 1000));
  
  // Type OTP 123456
  const inputsAfter = await page.$$('input');
  if (inputsAfter.length >= 2) {
    await inputsAfter[1].type('123456');
  } else {
    await inputsAfter[0].type('123456');
  }

  // Click verify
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
  await new Promise(r => setTimeout(r, 2000));

  // 1. Check Attendance Slider: Should NOT exist
  const attendanceSlider = await page.$('[data-testid="driver-attendance"], .attendance-slider');
  console.log('Attendance swipe slider present?:', !!attendanceSlider);

  // 2. Check Center Popup: Should exist
  const popup = await page.$('[data-testid="free-rent-popup"]');
  console.log('Free rent popup modal present?:', !!popup);

  const artifactDir = '/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87';
  if (popup) {
    await page.screenshot({ path: path.join(artifactDir, 'driver_center_free_rent_popup.png') });
    console.log('Saved driver_center_free_rent_popup.png');

    // Click popup action button to dismiss
    const actionBtn = await page.$('[data-testid="free-rent-popup-action"]');
    if (actionBtn) {
      await actionBtn.click();
      await new Promise(r => setTimeout(r, 800));
    }
  }

  // 3. Check Driver Home after dismissing popup
  await page.screenshot({ path: path.join(artifactDir, 'driver_home_no_slider_with_banner.png') });
  console.log('Saved driver_home_no_slider_with_banner.png');

  // 4. Toggle Calendar on Driver Home
  const calToggle = await page.$('[data-testid="toggle-calendar-btn"]');
  if (calToggle) {
    console.log('Clicking toggle calendar on home...');
    await calToggle.click();
    await new Promise(r => setTimeout(r, 1500));
    await page.screenshot({ path: path.join(artifactDir, 'driver_home_calendar_expanded.png') });
    console.log('Saved driver_home_calendar_expanded.png');
  }

  // 5. Navigate to Driver Payments tab
  console.log('Navigating to driver payments tab...');
  await page.goto('http://localhost:3001/driver/payments', { waitUntil: 'networkidle2' });
  await new Promise(r => setTimeout(r, 2000));
  await page.screenshot({ path: path.join(artifactDir, 'driver_payments_with_calendar.png') });
  console.log('Saved driver_payments_with_calendar.png');

  await browser.close();
  console.log('Puppeteer verification completed successfully!');
})().catch(e => {
  console.error('Puppeteer error:', e);
  process.exit(1);
});
