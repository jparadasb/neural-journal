// Drives the real portal. Records about eight seconds if the Muse is ready.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader"] });
  try {
    const page = await browser.newPage({ locale: "es", viewport: { width: 1200, height: 1000 } });
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    page.setDefaultTimeout(15000);
    await page.goto("http://127.0.0.1:8080/");
    await page.fill("#token", process.env.ADMIN_TOKEN);
    await page.click("#login button");
    await page.click("#tab-live");
    await page.getByText("Muse listo, sin grabar").waitFor();
    const begun = Date.now();
    await page.click("#record");
    await page.getByText("Recibiendo datos.").waitFor();
    console.log("first data after", Date.now() - begun, "ms");
    await page.waitForTimeout(7000);
    console.log((await page.locator("#stats").innerText()).replace(/\n/g, " "), "|", (await page.locator("#bands").innerText()).replace(/\n/g, " "));
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT });
    await page.click("#halt");
    await page.getByText("Sesión terminada.").waitFor();
    await page.getByText("Muse listo, sin grabar").waitFor();
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e.message); process.exitCode = 1; });
