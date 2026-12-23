// Walks through every view of the running portal. It only reads data.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    page.setDefaultTimeout(10000);
    await page.goto("http://127.0.0.1:8080/");
    await page.fill("#token", process.env.ADMIN_TOKEN);
    await page.click("#login button");
    await page.locator("#tabs").waitFor();
    const title = text => page.waitForFunction(t => document.querySelector("#title").textContent === t, text);
    const fits = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
    for (const [tab, name] of [["summary", "Resumen"], ["live", "En vivo"], ["history", "Sesiones"], ["activity", "Actividad"], ["health", "Salud"]]) {
      await page.click("#tab-" + tab);
      await title(name);
      assert.equal(await page.locator("#tabs [aria-current=page]").count(), 1);
      await fits();
    }
    const measure = page.locator("#health-groups .metric");
    if (await measure.first().waitFor({ timeout: 5000 }).then(() => true, () => false)) {
      const name = await measure.first().locator("h3").textContent();
      await measure.first().click();
      await title(name);
      for (const range of ["7", "30", "182", "365", "0"]) {
        await page.click(`[data-range="${range}"]`);
        await page.waitForFunction(r => document.querySelector(`[data-range="${r}"]`).getAttribute("aria-pressed") === "true", range);
        await fits();
      }
      const pin = page.locator("#detail-pin"), before = await pin.textContent();
      await pin.click();
      assert.notEqual(await pin.textContent(), before);
      await page.reload();
      await title(name);
      await page.click("#back");
      await title("Salud");
    } else console.log("no health data, measures skipped");
    await page.click("#tab-history");
    const session = page.locator("#sessions a");
    if (await session.first().waitFor({ timeout: 5000 }).then(() => true, () => false)) {
      await session.first().click();
      await page.locator("#stats dd").first().waitFor();
      await fits();
      await page.goBack();
      await title("Sesiones");
    } else console.log("no sessions, signals skipped");
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e.message); process.exitCode = 1; });
