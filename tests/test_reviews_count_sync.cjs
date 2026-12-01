const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.REVIEW_PLAYWRIGHT_MODULE);
const source=()=>fs.readFileSync(process.env.REVIEW_COUNT_WIDGET_SOURCE||'shopify/reviews/live-review-widget.js','utf8');
const release='shopify/reviews/releases/20261129-auto-sync';
function fixture(){
 const original=fs.readFileSync('tests/test_existing_reviews_widget.cjs','utf8');
 const html=original.split("await page.evaluate(()=>{document.body.insertAdjacentHTML('beforeend',`")[1].split('`)});')[0];
 const summary=fs.readFileSync(release+'/snippets/sc-review-os-header.liquid','utf8').match(/<p class="sc-reviews__summary"[\s\S]*?<\/p>/)[0];
 return '<button class="scx-review-inline"><span class="scx-stars">★★★★★</span><span class="scx-review-text"><strong>4.8</strong><span>•</span><span>212 reviews</span></span></button><div style="height:6000px"></div>'+html.replace(/<p[^>]*data-review-summary[\s\S]*?<\/p>/,summary);
}
test('initial totals remain readable and title styling is unchanged',()=>{
 const before=require('node:child_process').execFileSync('git',['show','0355b418:shopify/reviews/production-cleanup/snippets/sc-product-titlebar.liquid'],{encoding:'utf8'}).replaceAll('\r\n','\n').replace('scx_review_count = 209','scx_review_count = 212');
 assert.equal(fs.readFileSync(release+'/snippets/sc-product-titlebar.liquid','utf8').replaceAll('\r\n','\n'),before);
});
for(const offline of [false,true])test(`summary refreshes before scrolling; ${offline?'failure preserves snapshot and retries':'new review appears automatically'}`,async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.clock.install();
  let calls=0,feeds=0,count=213,fail=offline;
  await page.route('**/*',async route=>{
   const u=new URL(route.request().url());
   if(u.pathname==='/reviews/public'&&u.searchParams.get('summary')==='1'){
    calls++;
    if(fail)return route.fulfill({status:503,headers:{'Access-Control-Allow-Origin':'*'}});
    return route.fulfill({json:{summary:{count,average:4.82},reviews:[]},headers:{'Access-Control-Allow-Origin':'*'}});
   }
   if(u.pathname==='/reviews/widget'){
    feeds++;return route.fulfill({json:{summary:{count,average:4.82},reviews:[],featured:[],histogram:[],next_offset:null},headers:{'Access-Control-Allow-Origin':'*'}});
   }
   return route.abort();
  });
  await page.setContent(fixture());
  await page.addScriptTag({content:source()});
  await page.waitForFunction(()=>document.querySelector('.scx-review-text').textContent.includes('213 reviews')||document.querySelector('.scx-review-text').textContent.includes('212 reviews'));
  await page.clock.runFor(100);
  await page.waitForTimeout(50);
  assert.equal(calls,1);assert.equal(feeds,0,'gallery remains lazy');
  assert.match(await page.locator('.scx-review-text').innerText(),offline?/212 reviews/:/213 reviews/);
  fail=false;count=214;
  await page.clock.runFor(61000);
  await page.waitForFunction(()=>document.querySelector('.scx-review-text').textContent.includes('214 reviews'));
  assert.equal(calls,2);assert.equal(feeds,0);
  assert.match(await page.locator('[data-review-summary]').innerText(),/214 reviews/);
  assert.equal(await page.locator('.scx-stars').getAttribute('style'),null);
  // Hidden tabs pause updates; returning immediately catches up.
  await page.evaluate(()=>{Object.defineProperty(document,'hidden',{value:true,configurable:true});document.dispatchEvent(new Event('visibilitychange'));});
  count=215;await page.clock.runFor(120000);assert.equal(calls,2);
  await page.evaluate(()=>{Object.defineProperty(document,'hidden',{value:false,configurable:true});document.dispatchEvent(new Event('visibilitychange'));});
  await page.waitForFunction(()=>document.querySelector('.scx-review-text').textContent.includes('215 reviews'));
  assert.equal(calls,3);
  // A second widget shares the page updater, and removing all stops it.
  await page.evaluate(()=>{const first=document.querySelector('sc-customer-reviews');first.after(first.cloneNode(true));});
  await page.clock.runFor(100);assert.equal(calls,3);
  await page.evaluate(()=>document.querySelectorAll('sc-customer-reviews').forEach(x=>x.remove()));
  await page.clock.runFor(120000);assert.equal(calls,3);
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
});
