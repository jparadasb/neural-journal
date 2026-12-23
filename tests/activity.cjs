// Records a simulated walk, loses the network, reloads and uploads the rest.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ locale: "es", viewport: { width: 390, height: 800 }, geolocation: { latitude: 10.5, longitude: -20.6, accuracy: 5 }, permissions: ["geolocation"] });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("dialog", d => d.accept());
    page.setDefaultTimeout(15000);
    const token = { Authorization: "Bearer " + process.env.ADMIN_TOKEN };
    const listing = async () => (await context.request.get("http://127.0.0.1:8080/v1/activities", { headers: token })).json();
    const before = new Set((await listing()).map(a => a.id));
    await page.goto("http://127.0.0.1:8080/");
    await page.fill("#token", process.env.ADMIN_TOKEN);
    await page.click("#login button");
    await page.click("#tab-activity");
    await page.evaluate(async () => { await navigator.serviceWorker.ready; });
    await page.waitForTimeout(500);
    await page.click("#activity-start");
    const walk = async (from, to) => { for (let i = from; i < to; i++) { await context.setGeolocation({ latitude: 10.5 + i * 0.0001, longitude: -20.6, accuracy: 5 }); await page.waitForTimeout(350); } };
    await walk(1, 6);
    await page.waitForTimeout(10500); // one automatic save and upload
    await context.setOffline(true);
    await walk(6, 10);
    await page.waitForTimeout(10500); // saved only on the phone
    await page.reload(); // the shell must load from the service worker
    await page.getByText("Actividad retomada", { exact: false }).waitFor();
    await context.setOffline(false);
    await page.click("#activity-stop");
    await page.waitForFunction(() => !document.querySelector("#sync").textContent && document.querySelectorAll("#activities li").length);
    const mine = (await listing()).filter(a => !before.has(a.id));
    assert.equal(mine.length, 1);
    const url = "http://127.0.0.1:8080/v1/activities/" + mine[0].id;
    const saved = await (await context.request.get(url, { headers: token })).json();
    const lats = saved.points.map(p => Math.round((p.lat - 10.5) * 1e4));
    for (let i = 1; i < 10; i++) assert(lats.includes(i), "missing point " + i);
    assert(saved.ended);
    await page.locator("#activities li").first().getByRole("button", { name: "Ver" }).click();
    await page.waitForFunction(() => /km/.test(document.querySelector("#activity-stats").textContent));
    console.log((await page.locator("#activity-stats").innerText()).replace(/\n/g, " "), "points", lats.length);
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
    await page.locator("#activities li").first().getByRole("button", { name: "Borrar" }).click();
    await page.waitForTimeout(700);
    assert.equal((await context.request.get(url, { headers: token })).status(), 404);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e.message); process.exitCode = 1; });
