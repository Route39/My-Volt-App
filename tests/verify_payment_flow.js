const puppeteer = require('puppeteer');
const path = require('path');

(async () => {
  const browser = await puppeteer.launch({ headless: 'new', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.setViewport({ width: 430, height: 932, isMobile: true, hasTouch: true });

  await page.goto('http://localhost:3001/driver/login', { waitUntil: 'networkidle2' });
  const phoneInputs = await page.$$('input');
  await phoneInputs[0].type('9876543210');
  
  const buttons = await page.$$('button');
  for (const b of buttons) {
    const text = await page.evaluate(el => el.innerText, b);
    if (/get otp|send otp|continue|login/i.test(text)) { await b.click(); break; }
  }

  await page.waitForSelector('input[name="otp"], input[placeholder*="OTP"], input', { timeout: 8000 });
  await new Promise(r => setTimeout(r, 1000));
  const inputsAfter = await page.$$('input');
  if (inputsAfter.length >= 2) await inputsAfter[1].type('123456');
  else await inputsAfter[0].type('123456');

  const verifyBtns = await page.$$('button');
  for (const b of verifyBtns) {
    const text = await page.evaluate(el => el.innerText, b);
    if (/verify|login|enter/i.test(text)) { await b.click(); break; }
  }

  await page.waitForSelector('[data-testid="rental-card"]', { timeout: 15000 });
  await new Promise(r => setTimeout(r, 1000));

  // Dismiss popup if present
  const popup = await page.$('[data-testid="free-rent-popup"]');
  if (popup) {
    const actionBtn = await page.$('[data-testid="free-rent-popup-action"]');
    if (actionBtn) await actionBtn.click();
    await new Promise(r => setTimeout(r, 800));
  }

  // Look for any pay button or navigate to payments
  // In driver home, let's trigger PayModal or open pay modal
  const payBtn = await page.$('[data-testid="home-pay-rent-btn"], button.bg-red-500, button.bg-red-600');
  if (payBtn) {
    await payBtn.click();
    await new Promise(r => setTimeout(r, 1000));
  } else {
    // Navigate to payments
    await page.goto('http://localhost:3001/driver/payments', { waitUntil: 'networkidle2' });
  }

  const artifactDir = '/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87';
  await page.screenshot({ path: path.join(artifactDir, 'driver_verified_payments_page.png') });
  console.log('Saved driver_verified_payments_page.png');

  await browser.close();
  console.log('Verification done');
})().catch(e => {
  console.error(e);
  process.exit(1);
});
