const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
 const dir=process.env.ORDERS_ARTIFACTS;fs.mkdirSync(dir,{recursive:true});const results=[];
 for(const [width,height] of [[1920,1080],[1440,900],[1280,720],[390,844]]){
  const context=await browser.newContext({viewport:{width,height}});
  await context.route('**/*',r=>new URL(r.request().url()).hostname==='127.0.0.1'?r.continue():r.abort());
  const page=await context.newPage();const started=Date.now();
  await page.route('**/api/orders/**',r=>r.abort());
  await page.goto('http://127.0.0.1:8894/');
  const frame=page.locator('iframe[title*="orders_prodigi_grid"]');
  const grid=frame.contentFrame(),rows=grid.locator('tbody tr');
  await rows.nth(49).waitFor({state:'attached',timeout:12000});
  const table=await frame.boundingBox(),heading=await page.getByRole('heading',{name:'Orders',exact:true}).boundingBox();
  const result={width,height,tableY:table.y,headingY:heading.y,tableHeight:table.height,readyMs:Date.now()-started};
  await page.screenshot({path:path.join(dir,`${process.env.ORDERS_PHASE}-${width}.png`),fullPage:true});
  if(process.env.ORDERS_PHASE==='after'){
   assert.equal(await page.getByText(/Orders sync automatically|fulfilment row\(s\) shown/).count(),0);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   const scroll=await grid.locator('.scroll').boundingBox();
   assert.ok(scroll.height>0 && scroll.height<=table.height+1,'Grid must resize inside its frame');
   assert.equal(await rows.count(),50);
   const inputBox=await page.getByRole('textbox',{name:'Search orders',exact:true}).boundingBox();
   assert.ok(inputBox.y>=heading.y+heading.height,'Heading must not overlap search');
   if(width===1440){
    await rows.first().locator('input').check();
    await grid.locator('.drawer').waitFor({timeout:5000});
    assert.equal(await grid.locator('tbody input:checked').count(),1);
    await grid.locator('.drawer .close').click();
    const cert=grid.locator('tbody a[href*="/api/orders/certificate"]').first();
    assert.match(await cert.getAttribute('href',{timeout:5000}),/allocation_id=3[0-9]+$/);
   }
   const input=page.getByRole('textbox',{name:'Search orders',exact:true});
   await input.fill('#SC3049');await input.press('Enter');
   await page.locator('#orders-fixture-state[data-query="#SC3049"][data-count="1"]').waitFor({state:'attached'});
   await rows.nth(1).waitFor({state:'detached',timeout:5000});
   assert.equal(await rows.count(),1);
   await input.fill('');await page.getByTestId('stForm').getByRole('button',{name:'Search',exact:true}).click();
   await page.locator('#orders-fixture-state[data-query=""][data-count="62"]').waitFor({state:'attached'});
   await rows.nth(49).waitFor({state:'attached',timeout:5000});
   assert.equal(await page.getByTestId('stException').count(),0);
  }
  results.push(result);await context.close();
 }
 fs.writeFileSync(path.join(dir,process.env.ORDERS_PHASE+'.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
