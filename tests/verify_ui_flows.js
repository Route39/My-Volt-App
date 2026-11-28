const puppeteer = require("puppeteer");
const http = require("http");

function post(path, data) {
  return new Promise((resolve, reject) => {
    const payload = JSON.stringify(data);
    const req = http.request(
      {
        hostname: "localhost",
        port: 8001,
        path: "/api" + path,
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(payload)
        }
      },
      (res) => {
        let body = "";
        res.on("data", (chunk) => (body += chunk));
        res.on("end", () => {
          try {
            resolve({ status: res.statusCode, body: JSON.parse(body) });
          } catch (e) {
            resolve({ status: res.statusCode, body });
          }
        });
      }
    );
    req.on("error", reject);
    req.write(payload);
    req.end();
  });
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

(async () => {
  // 1. Get driver OTP & verify
  console.log("Requesting driver OTP...");
  await post("/driver/auth/request-otp", { mobile: "1234567890" });
  const loginRes = await post("/driver/auth/login", { phone: "1234567890", otp: "123456" });
  console.log("Driver login status:", loginRes.status);
  const driverToken = loginRes.body?.token;

  // 2. Get admin login
  const adminRes = await post("/auth/login", { phone: "9845000001", password: "" });
  let adminToken = adminRes.body?.token;
  if (!adminToken) {
    // try with test token from python
  }

  const browser = await puppeteer.launch({
    headless: "new",
    args: ["--no-sandbox", "--disable-setuid-sandbox"]
  });

  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });

    if (driverToken) {
      await page.setCookie({
        name: "driver_access_token",
        value: driverToken,
        domain: "localhost",
        path: "/",
        httpOnly: false
      });
    }

    // Go to driver dashboard
    await page.goto("http://localhost:3001/driver", { waitUntil: "networkidle2" });
    await sleep(2000);

    // Dismiss popups if any
    const freeClose = await page.$('[data-testid="free-rent-popup-close"]');
    if (freeClose) {
      await freeClose.click();
      await sleep(500);
    }
    const allowBtn = await page.$('[data-testid="allow-pay-btn"]');
    if (allowBtn) {
      await allowBtn.click();
      await sleep(500);
    }

    // 1. Check if PayModal is visible or trigger it
    const payModal = await page.$('[data-testid="pay-modal"]');
    if (payModal) {
      const payModalArtifact = "/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87/driver_paymodal_receipt_flow.png";
      await page.screenshot({ path: payModalArtifact });
      console.log("✓ Saved PayModal screenshot:", payModalArtifact);

      const payClose = await page.$('[data-testid="pay-close"]');
      if (payClose) {
        await payClose.click();
        await sleep(500);
      }
    }

    // Screenshot Driver Home
    const homeArtifact = "/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87/driver_home_latest_flow.png";
    await page.screenshot({ path: homeArtifact });
    console.log("✓ Saved Driver Home screenshot:", homeArtifact);

    // 2. Go to Driver Payments Tab
    await page.goto("http://localhost:3001/driver/payments", { waitUntil: "networkidle2" });
    await sleep(2000);
    const paymentsCalArtifact = "/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87/driver_payments_with_inspector.png";
    await page.screenshot({ path: paymentsCalArtifact });
    console.log("✓ Saved Driver Payments with Inspector screenshot:", paymentsCalArtifact);

    // 3. Admin Calendar DayDialog
    const adminPage = await browser.newPage();
    await adminPage.setViewport({ width: 1280, height: 900 });
    await adminPage.goto("http://localhost:3001/login", { waitUntil: "networkidle2" });
    await sleep(1000);

    const mobileInput = await adminPage.$('[data-testid="login-mobile"]');
    if (mobileInput) {
      await mobileInput.type("9845000001");
      const submitBtn = await adminPage.$('button[type="submit"]');
      if (submitBtn) await submitBtn.click();
      await sleep(1000);
    }

    await adminPage.goto("http://localhost:3001/calendar", { waitUntil: "networkidle2" });
    await sleep(2500);

    // Click on any day cell with payments
    const cells = await adminPage.$$('[data-testid^="day-cell-"]');
    console.log(`Found ${cells.length} day cells in admin calendar`);
    if (cells.length > 0) {
      // Find a cell with a dot
      let clicked = false;
      for (const cell of cells) {
        const text = await adminPage.evaluate(el => el.textContent, cell);
        if (text && parseInt(text.trim()) > 10) {
          await cell.click();
          await sleep(1000);
          const dayDialog = await adminPage.$('[data-testid="day-dialog"]');
          if (dayDialog) {
            clicked = true;
            const dayDialogArtifact = "/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87/admin_daydialog_with_delete.png";
            await adminPage.screenshot({ path: dayDialogArtifact });
            console.log("✓ Saved Admin DayDialog screenshot with Delete button:", dayDialogArtifact);
            break;
          }
        }
      }
      if (!clicked && cells[15]) {
        await cells[15].click();
        await sleep(1000);
        const dayDialog = await adminPage.$('[data-testid="day-dialog"]');
        if (dayDialog) {
          const dayDialogArtifact = "/Users/admin/.gemini/antigravity/brain/bd1e4e1d-912d-4dbe-b648-14d6e130fe87/admin_daydialog_with_delete.png";
          await adminPage.screenshot({ path: dayDialogArtifact });
          console.log("✓ Saved Admin DayDialog screenshot with Delete button:", dayDialogArtifact);
        }
      }
    }

  } catch (err) {
    console.error("Puppeteer error:", err);
  } finally {
    await browser.close();
  }
})();
