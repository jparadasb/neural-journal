// Browser-only UI contract test. Intercept every request before network access.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const pageSource = fs.readFileSync("firmware/esp32-s3/main/panel.html","utf8");
async function test() {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({viewport:{width:360,height:760}});
    let network, refreshes=0;
    const commands = [];
    const state = {devices:["Muse-test"],configured:true,selected:false,wifi:false,tls:false,
      connected:false,ready:false,streaming:false,packets:0,queued:0,capacity:128,
      committed:0,drops:0,segment:0,pending:0,http:0};
    await page.route("**/*",async route=>{
      const request=route.request();
      const path=new URL(request.url()).pathname;
      if (path==="/") return route.fulfill({contentType:"text/html; charset=utf-8",body:pageSource});
      if (path==="/networks") {
        if(request.method()==="POST"){refreshes++;return route.fulfill({json:{busy:true}})}
        return route.fulfill({json:{items:[{ssid:"Test network",rssi:-54},{ssid:"<b>unsafe</b>",rssi:-80}]}});
      }
      if (path==="/status") return route.fulfill({json:state});
      if (request.method()!=="POST"||request.headers()["x-journal"]!=="1") return route.abort();
      if (path==="/wifi") {
        network=request.postDataJSON();
        state.wifi=state.tls=true;
      }
      if (path==="/control") {
        const key=request.postData();
        commands.push(key);
        if (key==="1") state.ready=state.connected=state.selected=true;
        if (key==="d") state.streaming=true;
        if (key==="h") state.streaming=false;
      }
      await route.fulfill({body:"OK"});
    });
    page.setDefaultTimeout(6500);
    await page.goto("http://192.168.4.1/");
    await page.locator("#networks").selectOption("manual");
    await page.locator("#ssid").fill("Hidden");
    await page.locator("#networks").selectOption("net:Test network");
    assert(await page.locator("#ssid").isDisabled());
    await page.locator("#refresh").click();
    await page.waitForFunction(()=>!document.querySelector("#refresh").disabled);
    assert.equal(refreshes,1);
    assert.equal(await page.locator("#networks").inputValue(),"net:Test network");
    assert.equal(await page.locator("#networks b").count(),0);
    await page.locator("#password").fill("temporary");
    await page.locator("#join").click();
    await page.getByText("Verificado",{exact:true}).waitFor();
    assert.equal(network.ssid,"Test network");
    assert.equal(await page.locator("#password").inputValue(),"");
    assert(await page.locator("#start").isDisabled());
    await page.getByText("Muse-test").click();
    await page.locator("#start").click();
    await page.getByText("Grabación activa").waitFor();
    await page.locator("#stop").click();
    await page.getByText("Muse conectado").waitFor();
    assert.deepEqual(commands,["1","d","h"]);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    console.log("Panel mobile workflow passed (mock HTTP)");
  } finally {
    await browser.close();
  }
}
test().catch(error=>{console.error(error.message);process.exitCode=1});
