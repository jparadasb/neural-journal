// Walks through every view of the running portal in each language. It only reads data.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const NAMES = {
  es: ["Resumen", "En vivo", "Sesiones", "Actividad", "Salud"],
  en: ["Summary", "Live", "Sessions", "Activity", "Health"],
};
async function walk(browser, language, other) {
  const names = NAMES[language];
  const page = await browser.newPage({ locale: language, viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.setDefaultTimeout(10000);
  await page.goto("http://127.0.0.1:8080/");
  await page.fill("#token", process.env.ADMIN_TOKEN);
  await page.click("#login button");
  await page.locator("#tabs").waitFor();
  const title = text => page.waitForFunction(t => document.querySelector("#title").textContent === t, text);
  const fits = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  assert.equal(await page.evaluate(() => document.documentElement.lang), language);
  for (const [i, tab] of ["summary", "live", "history", "activity", "health"].entries()) {
    const name = names[i];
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
    await title(names[4]);
  } else console.log("no health data, measures skipped");
  await page.click("#tab-history");
  const session = page.locator("#sessions a");
  if (await session.first().waitFor({ timeout: 5000 }).then(() => true, () => false)) {
    await session.first().click();
    await page.locator("#stats dd").first().waitFor();
    await fits();
    await page.goBack();
    await title(names[2]);
  } else console.log("no sessions, signals skipped");
  // The choice wins over the browser language and survives a reload.
  await page.click("#tab-summary");
  await page.selectOption("#language", other);
  await title(NAMES[other][0]);
  await page.reload();
  await title(NAMES[other][0]);
  assert.deepEqual(errors, []);
  await page.close();
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([walk(browser, "es", "en"), walk(browser, "en", "es")]);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e.message); process.exitCode = 1; });
