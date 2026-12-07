const {chromium,webkit}=require('playwright');
const fs=require('fs'),assert=require('node:assert/strict');
const base='shopify/on-demand-wall-preview/';
const loader=fs.readFileSync(base+'assets/sports-cave-wall-preview-loader.js','utf8');
const engine=fs.readFileSync(base+'assets/sports-cave-wall-preview.js','utf8');
const helper=fs.readFileSync('tests/fixtures/wall_banner/sports-cave-wall-artwork.js','utf8');
const css=fs.readFileSync(process.env.SC_WALL_TEST_CSS||'tests/fixtures/wall_banner/sports-cave-wall-preview.css','utf8');
// Use the existing modal markup and engine, with synthetic public product data.
const snippet=fs.readFileSync(base+'snippets/sc-wall-visualizer-v1.liquid','utf8');
const sizes=['S - 21 x 30 cm','M - 30 x 42 cm','L - 42 x 59 cm','XL - 62 x 87 cm'];
const overlay=snippet.slice(snippet.indexOf('<div class="sc-wall-v1__overlay"'),snippet.lastIndexOf('{% else %}'))
 .replace(/<button[^>]*data-sc-wall-size-option.*?<\/button>/,button=>sizes.map((size,index)=>button.replaceAll('{{ value | escape }}',size).replace('{{ forloop.index0 }}',index)).join(''))
 .replace(/{% form 'customer'[^%]*%}/,'<form action="/contact" method="post" target="fixture-signup-result" data-sc-wall-marketing-form hidden><input type="hidden" name="form_type" value="customer">')
 .replace(/{% endform %}/,'</form>')
 .replace('name="{{ sc_wall_signup_target }}"','name="fixture-signup-result"')
 .replace('{{ sc_wall_signup_tags | escape }}','prospect,newsletter,collector-list,wall-preview,SC_COUNTRY_GB,SC_SPORT_BASEBALL')
 .replace(/{{[\s\S]*?}}/g,'').replace(/{%[\s\S]*?%}/g,'');
const shell='<div data-sc-wall-root data-product-id="123" data-sc-wall-js="/engine.js" data-sc-wall-css="/preview.css" data-sc-wall-artwork="/helper.js"></div>';
const trigger='<button data-sc-wall-preview-trigger>See it on your wall</button>';
const data={options:['Frame','Size'],variants:sizes.map((size,index)=>({id:456+index,options:['Black',size],available:true}))};
const wallImage=(width,height)=>`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 1000 1000" preserveAspectRatio="none">
 <defs><linearGradient id="wall" x2="1" y2=".65" gradientUnits="objectBoundingBox"><stop stop-color="#807367"/><stop offset="1" stop-color="#3d4248"/></linearGradient></defs>
 <path fill="url(#wall)" d="M0 0h1000v840H0z"/><path fill="#3a302b" d="M0 840h1000v160H0z"/>
 <path fill="#b5aba0" d="M0 826h1000v14H0z"/><rect x="45" y="90" width="90" height="300" fill="#fafafa"/>
 <path d="M45 220h90M90 90v300" stroke="#80766d" stroke-width="8"/>
 </svg>`;
const artImage=`<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1000">
 <path fill="#171716" d="M0 0h1000v1000H0z"/><rect x="52" y="173" width="886" height="648" fill="#c7aa72"/>
 <rect x="67" y="188" width="856" height="618" fill="#1f3743"/><circle cx="497" cy="488" r="180" fill="#93423c"/>
 <path fill="#d5b979" d="m497 352 38 97 104 6-81 66 27 101-88-57-88 57 27-101-81-66 104-6z"/>
 <text x="495" y="744" text-anchor="middle" font-family="Arial" font-size="54" fill="#efe6d6">SPORTS CAVE</text>
 </svg>`;
const hydrated='<div class="sc-wall-v1" data-sc-wall-root data-product-id="123" data-product-handle="test" data-product-title="Test artwork" data-wall-inbox-url="/api/wall-previews" data-black-url="/art.svg" data-unit="cm"><script type="application/json" data-sc-wall-product-data>'+JSON.stringify(data)+'</script>'+overlay;
async function assertFits(page, selectors){
 const result=await page.evaluate(selectors=>{
  const dialog=document.querySelector('[data-sc-wall-dialog]');
  const panel=dialog.getBoundingClientRect();
  return {
   onScreen:panel.top>=0&&panel.left>=0&&panel.bottom<=innerHeight+1&&panel.right<=innerWidth+1,
   overflow:dialog.scrollHeight-dialog.clientHeight,
   clipped:selectors.filter(selector=>[...dialog.querySelectorAll(selector)].some(el=>{
    const r=el.getBoundingClientRect();
    return !r.width||!r.height||r.top<panel.top||r.bottom>panel.bottom+1||r.left<panel.left||r.right>panel.right+1;
   }))
  };
 },selectors);
 assert(result.onScreen,'dialog fits inside the viewport');
 assert.deepEqual(result.clipped,[]);
 assert(result.overflow<=1,'dialog fits without scrolling: '+JSON.stringify(result));
}

async function assertPhotoPreview(page){
 const stage=page.locator('[data-sc-wall-stage]');
 const art=page.locator('[data-sc-wall-art]');
 await art.waitFor({state:'visible'});
 assert.equal(await page.locator('[data-sc-wall-heading]').textContent(),'Your Wall Preview');
 assert.equal(await page.locator('[data-sc-wall-scale-title]').textContent(),'(not to scale)');
 assert.equal(await page.getByRole('button',{name:/add to cart/i}).count(),1);
 await assertFits(page,['[data-sc-wall-room]','[data-sc-wall-save]','[data-sc-wall-share-preview]','[data-sc-wall-close]','[data-sc-wall-size-option]','[data-sc-wall-set-scale]','[data-sc-wall-sticky-secure]','[data-sc-wall-continue]']);
 const layout=await page.evaluate(()=>{
  const dialog=document.querySelector('[data-sc-wall-dialog]').getBoundingClientRect();
  const footer=document.querySelector('[data-sc-wall-footer]').getBoundingClientRect();
  const stage=document.querySelector('[data-sc-wall-stage]').getBoundingClientRect();
  const title=document.querySelector('[data-sc-wall-heading]');
  const note=document.querySelector('[data-sc-wall-scale-title]');
  const scale=document.querySelector('[data-sc-wall-set-scale]');
  return {dialog:dialog.toJSON(),footer:footer.toJSON(),stage:stage.toJSON(),width:innerWidth,height:innerHeight,
   titleFont:parseFloat(getComputedStyle(title).fontSize),noteFont:getComputedStyle(note).fontSize,
   scaleFont:getComputedStyle(scale).fontSize,scaleDecoration:getComputedStyle(scale).textDecorationLine,
   titleBottom:title.getBoundingClientRect().bottom,noteBox:note.getBoundingClientRect().toJSON(),scaleBox:scale.getBoundingClientRect().toJSON()};
 });
 assert(layout.titleFont>parseFloat(layout.noteFont),'title is larger than the scale note');
 assert.equal(layout.scaleFont,layout.noteFont,'scale link and note use the same size');
 assert.equal(layout.scaleDecoration,'underline');
 assert(layout.noteBox.top>=layout.titleBottom-1&&layout.noteBox.top-layout.titleBottom<6,'scale note hugs the heading');
 assert(layout.scaleBox.left>=layout.noteBox.right&&Math.abs(layout.noteBox.top-layout.scaleBox.top)<7,'scale link sits beside the note');
 assert(layout.stage.top>=layout.scaleBox.bottom-1,'scale controls stay clear of the photo');
 assert(layout.footer.height<=108,'size row and cart controls fit the compact footer');
 assert(layout.stage.bottom<=layout.footer.top+1,'footer does not cover the photo');
 const inset=layout.width<=600?10:16;
 assert(Math.abs(layout.dialog.x-(layout.width-layout.dialog.width)/2)<1,'popup is horizontally centered');
 assert(layout.dialog.x>=inset-1&&layout.dialog.y>=inset-1,'popup stays inset from the viewport');
 assert(Math.abs(layout.dialog.height-(layout.height-2*inset))<2,'photo popup uses the available inset height');
 assert(layout.dialog.bottom-layout.footer.bottom<=17,'footer stays near the bottom of the popup');
 const geometry=await stage.evaluate(el=>{
  const stage=el.getBoundingClientRect(), space=el.parentElement.getBoundingClientRect();
  const img=el.querySelector('img');
  return {covers:Math.max(stage.width/space.width,stage.height/space.height),aspect:stage.width/stage.height,sourceAspect:img.naturalWidth/img.naturalHeight};
 });
 assert(geometry.covers>.99,'photo uses all available width or height');
 assert(Math.abs(geometry.aspect-geometry.sourceAspect)<.01,'photo keeps its aspect ratio');
 await page.getByRole('button',{name:sizes[0],exact:true}).click();
 const before=(await art.boundingBox()).width;
 await page.getByRole('button',{name:sizes.at(-1),exact:true}).click();
 const xlWidth=(await art.boundingBox()).width;
 assert(xlWidth>before,'choosing a bigger size enlarges the artwork');
 assert(Math.abs(before/xlWidth-30/87)<.015,'sizes stay proportional to XL');
 if(geometry.sourceAspect<1)assert(Math.abs(xlWidth/(await stage.boundingBox()).width-.95)<.01,'portrait XL fills 95% of the photo width');
 const artwork=await art.boundingBox();
 const x=artwork.x+artwork.width/2,y=artwork.y+artwork.height/2;
 await page.mouse.move(x,y);
 await page.mouse.down();
 await page.mouse.move(x+12,y+8);
 await page.mouse.up();
 assert((await art.boundingBox()).x>artwork.x,'artwork stays draggable');
 await page.getByRole('button',{name:'Share preview',exact:true}).click();
 assert.match(await page.evaluate(()=>window.sharedPreview.text),/See Test artwork on my wall/);
 await page.locator('[data-sc-wall-save]').click();
 await page.locator('[data-sc-wall-download-email]').waitFor({state:'visible'});
 assert.equal(await page.locator('[data-sc-wall-download-confirm]').textContent(),'Download');
 const popup=await page.locator('.sc-wall-v1__download-card').evaluate(card=>{
  const heading=card.querySelector('h3');
  const text=document.createRange();
  text.selectNodeContents(heading);
  const label=card.querySelector('.sc-wall-v1__download-consent');
  return {background:getComputedStyle(card).backgroundColor,lines:text.getClientRects().length,
   titleFits:text.getBoundingClientRect().right+8<=card.querySelector('[data-sc-wall-download-close]').getBoundingClientRect().left,
   nameFirst:card.querySelector('[data-sc-wall-download-name]').getBoundingClientRect().bottom<card.querySelector('[data-sc-wall-download-email]').getBoundingClientRect().top,
   labelSize:getComputedStyle(label).fontSize};
 });
 assert.deepEqual(popup,{background:'rgb(243, 232, 216)',lines:1,titleFits:true,nameFirst:true,labelSize:'11px'});
 await assertFits(page,['.sc-wall-v1__download-card','[data-sc-wall-download-close]','[data-sc-wall-download-name]','[data-sc-wall-download-email]','[data-sc-wall-download-consent]','[data-sc-wall-download-confirm]']);
 const backdrop=await page.locator('[data-sc-wall-download-gate]').boundingBox();
 const outsideX=backdrop.x+7,outsideY=backdrop.y+backdrop.height/2;
 if(page.viewportSize().width<=600)await page.touchscreen.tap(outsideX,outsideY);
 else await page.mouse.click(outsideX,outsideY);
 assert(await page.locator('[data-sc-wall-download-gate]').isHidden());
 assert(await page.locator('[data-sc-wall-dialog]').isVisible());
 assert(await page.locator('[data-sc-wall-art]').isVisible());
 assert(await page.locator('[data-sc-wall-save]').evaluate(button=>document.activeElement===button));
}

async function assertSizingControls(page,context,checkPinch){
 const art=page.locator('[data-sc-wall-art]');
 const handle=page.locator('[data-sc-wall-resize]');
 const badge=page.locator('[data-sc-wall-estimate]');
 const stage=page.locator('[data-sc-wall-stage]');
 const scale=page.locator('[data-sc-wall-set-scale]');
 const xl=page.getByRole('button',{name:sizes.at(-1),exact:true});
 await xl.click();
 assert(await page.locator('.sc-wall-v1__header').getByRole('button',{name:'Set true scale',exact:true}).isVisible());
 const artwork=await art.boundingBox();
 const corner=await handle.boundingBox();
 const x=artwork.x+artwork.width/2,y=artwork.y+artwork.height/2;
 const dx=corner.x+corner.width/2-x,dy=corner.y+corner.height/2-y;
 await page.mouse.move(x+dx,y+dy);
 await page.mouse.down();
 assert.equal(await badge.textContent(),'XL (Estimated)');
 for(const [ratio,label] of [[1.18,'XL'],[1.4,'XL'],[59/87,'L'],[42/87,'M'],[30/87,'S'],[.22,'Smaller than S']]){
  await page.mouse.move(x+dx*ratio,y+dy*ratio);
  assert.equal(await badge.textContent(),label+' (Estimated)');
 }
 await page.mouse.up();
 assert(await badge.isHidden());
 assert((await art.boundingBox()).width<artwork.width/3);

 await xl.click();
 const pinch=async()=>{
  const client=await context.newCDPSession(page);
  const touch=async(type,distance)=>client.send('Input.dispatchTouchEvent',{
   type,touchPoints:type==='touchEnd'?[]:[{x:x-distance,y,id:1},{x:x+distance,y,id:2}]
  });
  try{
   await touch('touchStart',40);
   await touch('touchMove',27);
   return await badge.isVisible()?await badge.textContent():null;
  }finally{await touch('touchEnd');await client.detach();}
 };
 if(checkPinch){
  assert.equal(await pinch(),'L (Estimated)');
  assert(await badge.isHidden());
  assert((await art.boundingBox()).width<artwork.width*.8);
 }

 const demo=page.locator('[data-sc-wall-tap-demo]');
 const scaleHelp=page.locator('[data-sc-wall-scale-help]');
 const distance=page.locator('[data-sc-wall-reference-measurement]');
 assert(await demo.isHidden());
 assert(await scaleHelp.isHidden());
 await scale.click();
 assert(await page.locator('[data-sc-wall-sticky-secure]').isHidden());
 assert(await demo.isVisible());
 assert.match(await demo.locator('.sc-wall-v1__tap-demo-finger').evaluate(el=>getComputedStyle(el).animationName),/^scWallStageFingerTap/);
 assert(await page.getByText('Measure something you know',{exact:true}).isVisible());
 assert.match(await page.locator('[data-sc-wall-scale-copy]').textContent(),/TV, lounge, desk, door or picture frame/);
 const box=await stage.boundingBox();
 await stage.click({position:{x:box.width*.25,y:box.height*.5}});
 assert(await demo.isHidden());
 assert(await page.getByText('Tap the other side.',{exact:true}).isVisible());
 await stage.click({position:{x:box.width*.75,y:box.height*.5}});
 assert(await page.getByText('What is that distance?',{exact:true}).isVisible());
 assert(await page.getByText('Enter the real width in cm.',{exact:true}).isVisible());
 assert(await page.locator('[data-sc-wall-measure-line]').isVisible());
 await assertFits(page,['[data-sc-wall-reference-measurement]','[data-sc-wall-unit-select]','[data-sc-wall-submit-measurement]','[data-sc-wall-skip-scale]','[data-sc-wall-scale-cancel]']);
 await distance.fill('0');
 await page.getByRole('button',{name:'Apply scale',exact:true}).click();
 assert.equal(await page.locator('[data-sc-wall-flow-error]').textContent(),'Enter the distance between your two points.');
 await distance.fill('100');
 await page.getByRole('button',{name:'Apply scale',exact:true}).click();
 assert.equal(await page.locator('[data-sc-wall-scale-title]').textContent(),'(to scale)');
 assert(await handle.isHidden());
 assert(await badge.isHidden());
 assert(Math.abs((await art.boundingBox()).width/(await stage.boundingBox()).width-.435)<.015,'width uses the measured reference');
 await page.getByRole('button',{name:sizes[0],exact:true}).click();
 assert(Math.abs((await art.boundingBox()).width/(await stage.boundingBox()).width-.15)<.015,'presets use true scale');
 assert(await handle.isHidden());
 if(checkPinch){
  const width=(await art.boundingBox()).width;
  assert.equal(await pinch(),null);
  assert.equal((await art.boundingBox()).width,width);
 }
 assert.equal(await scale.textContent(),'Reset true scale');
 await scale.click();
 await page.getByRole('button',{name:'Cancel',exact:true}).click();
 assert.equal(await page.locator('[data-sc-wall-scale-title]').textContent(),'(to scale)');
 await scale.click();
 await page.getByRole('button',{name:'Skip true scale',exact:true}).click();
 assert.equal(await page.locator('[data-sc-wall-scale-title]').textContent(),'(not to scale)');
 assert(await handle.isVisible());
 await scale.click();
 await page.keyboard.press('Escape');
 assert(await page.locator('[data-sc-wall-overlay]').isVisible());
 assert(await page.locator('[data-sc-wall-scale-help]').isHidden());
}

async function assertMockupRendering(page,signups,captures){
 await page.locator('[data-sc-wall-art-fx]').waitFor({state:'visible'});
 const geometry=await page.evaluate(()=>{
  const room=document.querySelector('[data-sc-wall-room-light]');
  const photo=document.querySelector('[data-sc-wall-room]');
  const layer=document.querySelector('[data-sc-wall-art-fx]');
  const art=document.querySelector('[data-sc-wall-art]').getBoundingClientRect();
  const stage=layer.getBoundingClientRect();
  const right=(art.right-stage.left)/stage.width,bottom=(art.bottom-stage.top)/stage.height;
  const middle=right-art.width/stage.width/2;
  const source=document.createElement('canvas');
  source.width=room.width;source.height=room.height;
  source.getContext('2d').drawImage(photo,0,0,source.width,source.height);
  const sample=(canvas,x,y)=>[...canvas.getContext('2d').getImageData(Math.floor(x*canvas.width),Math.floor(y*canvas.height),1,1).data];
  return {raw:sample(source,.08,.55),enhanced:sample(room,.08,.55),highlight:sample(room,.065,.12),
   depth:sample(layer,middle,bottom+.003),shadow:sample(layer,middle,bottom+.022)};
 });
 assert(geometry.enhanced[0]>geometry.raw[0]&&geometry.enhanced[0]-geometry.raw[0]<25,'room midtones get a gentle lift');
 assert(geometry.highlight[0]>=249,'bright window keeps its highlight');
 assert(geometry.depth[3]>200,'frame has an opaque edge below its face');
 assert(geometry.shadow[3]>4&&geometry.shadow[3]<180,'frame casts a soft shadow onto the room');
 if(process.env.SC_WALL_MOCKUP_SCREENSHOT)await page.locator('[data-sc-wall-stage]').screenshot({path:process.env.SC_WALL_MOCKUP_SCREENSHOT});

 await page.locator('[data-sc-wall-save]').click();
 await page.locator('[data-sc-wall-download-name]').fill('Fixture Shopper');
 await page.locator('[data-sc-wall-download-email]').fill('fixture@example.test');
 const consent=page.locator('[data-sc-wall-download-consent]');
 assert.equal(await consent.isChecked(),true);
 const card=page.locator('.sc-wall-v1__download-card');
 const stageBounds=await page.locator('[data-sc-wall-dialog]').boundingBox();
 assert((await card.boundingBox()).height<stageBounds.height/2,'download form is a compact card');
 assert.match(await card.textContent(),/Receive my wall preview by email \+ get new drops and private alerts\./);
 assert.doesNotMatch(await card.textContent(),/Allow Sports Cave|Enter your details/);
 const confirm=page.locator('[data-sc-wall-download-confirm]');
 const error=page.locator('[data-sc-wall-download-error]');
 await consent.uncheck();
 assert.equal(await confirm.getAttribute('aria-disabled'),'true');
 assert.equal(await confirm.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(197, 193, 188)');
 await confirm.click({force:true});
 assert.equal(await error.textContent(),'Tick the box to download your wall preview.');
 assert(await card.isVisible());
 assert.equal(signups.length,0);
 assert.equal(captures.length,0);
 await consent.check();
 assert.equal(await confirm.getAttribute('aria-disabled'),'false');
 assert.equal(await error.textContent(),'');
 const pendingDownload=page.waitForEvent('download');
 const signupResponse=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname==='/contact');
 const archiveResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/wall-previews'&&r.ok());
 await confirm.click();
 await Promise.all([signupResponse,archiveResponse]);
 const downloaded=await pendingDownload;
 await page.locator('[data-sc-wall-download-gate]').waitFor({state:'hidden'});
 assert.equal(await page.locator('[data-sc-wall-save]').getAttribute('aria-label'),'Download preview');
 assert.equal(await page.locator('[data-sc-wall-share-note]').textContent(),'','native download leaves no storefront status');
 const jpeg=fs.readFileSync(await downloaded.path()).toString('base64');
 const samples=await page.evaluate(async jpeg=>{
  const room=document.querySelector('[data-sc-wall-room-light]');
  const art=document.querySelector('[data-sc-wall-art-fx]');
  const composite=document.createElement('canvas');composite.width=room.width;composite.height=room.height;
  composite.getContext('2d').drawImage(room,0,0);composite.getContext('2d').drawImage(art,0,0);
  const image=new Image();image.src='data:image/jpeg;base64,'+jpeg;await image.decode();
  const saved=document.createElement('canvas');saved.width=image.width;saved.height=image.height;
  saved.getContext('2d').drawImage(image,0,0);
  const sample=(canvas,x,y)=>[...canvas.getContext('2d').getImageData(Math.floor(x*canvas.width),Math.floor(y*canvas.height),1,1).data].slice(0,3);
  return [[.08,.55],[.40,.38],[.48,.52],[.75,.46]].map(([x,y])=>[sample(composite,x,y),sample(saved,x,y)]);
 },jpeg);
 for(const [preview,saved] of samples){
  assert(Math.max(...preview.map((channel,i)=>Math.abs(channel-saved[i])))<=13,'saved lighting matches the preview');
 }
 assert.equal(captures.length,1);
 assert.equal(captures[0].query.get('capture_mode'),'save_event');
 assert(captures[0].query.has('downloaded_at'),'archive is marked as a deliberate download');
 const watermark=await page.evaluate(async([shopper,staff])=>{
  async function brightness(bytes){
   const img=new Image();img.src='data:image/jpeg;base64,'+bytes;await img.decode();
   const c=document.createElement('canvas');c.width=img.width;c.height=img.height;
   const ctx=c.getContext('2d');ctx.drawImage(img,0,0);
   const {data}=ctx.getImageData(Math.round(c.width*.38),Math.round(c.height*.91),Math.round(c.width*.24),Math.round(c.height*.07));
   let bright=0;for(let i=0;i<data.length;i+=4)if(data[i]>185&&data[i+1]>185&&data[i+2]>185)bright++;
   return bright;
  }
  return [await brightness(shopper),await brightness(staff)];
 },[jpeg,captures[0].image]);
 assert(watermark[0]>watermark[1]+100,'shopper JPEG has the watermark and staff JPEG does not');
 await page.locator('[data-sc-wall-save]').click();
 assert.equal(await consent.isChecked(),true,'each new download starts checked');
 await page.keyboard.press('Escape');
 assert.equal(await page.evaluate(()=>window.signupProtectionCalls),1);
 assert.deepEqual(signups,[{
  'form_type':'customer','contact[tags]':'prospect,newsletter,collector-list,wall-preview,SC_COUNTRY_GB,SC_SPORT_BASEBALL',
  'contact[accepts_marketing]':'true','contact[email]':'fixture@example.test','contact[first_name]':'Fixture','contact[last_name]':'Shopper'
 }]);

}

const cartDrawer=`<cart-drawer aria-hidden="true"><div class="cart-drawer__content">Fixture cart item</div><div class="cart-drawer__footer"><button type="button" onclick="this.closest('cart-drawer').close()">Close cart</button></div></cart-drawer>`;
async function assertWallCart(page,cartAdds){
 await page.getByRole('button',{name:sizes[1],exact:true}).click();
 const add=page.locator('[data-sc-wall-sticky-secure]');
 assert.equal((await add.textContent()).trim(),'Add to cart');
 assert.equal(await page.getByRole('button',{name:'Order This Edition',exact:true}).count(),0);
 assert(await add.isEnabled());
 await page.mouse.move(0,0);
 const style=await add.evaluate(async el=>{
  await Promise.allSettled(el.getAnimations().map(animation=>animation.finished));
  const computed=getComputedStyle(el);
  return {background:computed.backgroundColor,color:computed.color,weight:computed.fontWeight,case:computed.textTransform};
 });
 assert.deepEqual(style,{background:'rgb(11, 11, 13)',color:'rgb(255, 255, 255)',weight:'500',case:'none'});
 await add.click();
 await page.getByRole('alert').filter({hasText:'Fixture out of stock'}).waitFor();
 assert(await add.isEnabled());
 await add.click();
 const drawer=page.locator('cart-drawer[open]');
 await drawer.getByText('Fixture cart item').waitFor();
 assert.deepEqual(cartAdds.map(item=>item.id),['457','457'],'cart request uses the selected M variant');
 assert(cartAdds.every(item=>item.quantity==='1'&&item.hasPreviewId),'cart receives one edition and the wall preview reference');
 assert.equal(await page.locator('[data-cart-count-bubble]').textContent(),'1');
 await drawer.getByRole('button',{name:'Close cart'}).click();
 assert(await page.locator('[data-sc-wall-overlay]').isVisible());
 assert.equal(await page.evaluate(()=>document.body.classList.contains('sc-wall-cart-layer')),false);
}

async function run(browser,label,viewport){
 const context=await browser.newContext({viewport,hasTouch:true});
 const page=await context.newPage(),errors=[],requests=[];
 let delayed=false,fail=false;
 const cartAdds=[],signups=[],captures=[];let archiveRequests=0;
 let releaseSection;
 const sectionHold=new Promise(resolve=>{releaseSection=resolve;});
 let holdInitialSection=true;
 await context.route('**/*',async r=>{
  const u=new URL(r.request().url());requests.push(u.pathname+u.search);
  if(u.pathname==='/contact'&&r.request().method()==='POST'){
   signups.push(Object.fromEntries(new URLSearchParams(r.request().postData())));
   return r.fulfill({status:200,contentType:'text/html',body:'<p>Fixture signup received</p>'});
  }
  if(u.pathname==='/api/wall-previews'&&r.request().method()==='POST'){
   archiveRequests++;
   captures.push({query:u.searchParams,image:r.request().postDataBuffer().toString('base64')});
   return r.fulfill({status:200,json:{ok:true,preview_id:u.searchParams.get('client_preview_id'),archive_status:'queued'}});
  }
  if(u.pathname==='/api/wall-previews/analytics/events')return r.fulfill({status:200,json:{ok:true}});
  if(u.pathname==='/cart/add.js'){
   const body=r.request().postData();
   const field=name=>body.match(new RegExp('name="'+name+'"\r\n\r\n([^\r\n]+)'))?.[1];
   cartAdds.push({id:field('id'),quantity:field('quantity'),hasPreviewId:body.includes('properties[_wall_preview_client_id]')});
   if(cartAdds.length===1)return r.fulfill({status:422,json:{description:'Fixture out of stock'}});
   return r.fulfill({status:200,json:{sections:{'cart-drawer':cartDrawer}}});
  }
  if(u.pathname==='/cart.js')return r.fulfill({status:200,json:{item_count:1}});
  if(u.searchParams.has('section_id')){
   if(holdInitialSection)await sectionHold;
   return r.fulfill({status:fail?503:200,contentType:'text/html',body:hydrated});
  }
  const files={'/engine.js':engine,'/helper.js':helper,'/preview.css':css};
  if(files[u.pathname])return r.fulfill({contentType:u.pathname.endsWith('css')?'text/css':'text/javascript',body:files[u.pathname]});
  if(u.pathname==='/art.svg')return r.fulfill({contentType:'image/svg+xml',body:artImage});
  if(u.pathname.startsWith('/products/'))return r.fulfill({contentType:'text/html',body:'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;font:16px Arial}button{font:inherit}main{min-height:2400px}cart-drawer{position:fixed;right:0;top:0;width:200px;height:100vh;background:white;color:black}cart-drawer[aria-hidden=true]{display:none}</style><span data-cart-count-bubble hidden></span>'+cartDrawer+'<main class="section-main-product"><h1>Test product</h1><form action="/cart/add"><input name="id" value="456"></form><variant-picker class="sc-vp" style="display:block;margin-top:1050px"><fieldset class="option-selector" data-option="Frame Style"><legend>Choose frame</legend><label><input id="black-frame" type="radio" name="frame" value="Black" checked>Black</label></fieldset></variant-picker><div id="mount" style="margin-top:450px">'+(delayed?'':trigger+shell)+'</div></main><script>'+loader+'</script>'});
  return r.fulfill({status:204,body:''});
 });
 page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{
  customElements.define('cart-drawer',class extends HTMLElement{
   open(){this.setAttribute('open','');this.setAttribute('aria-hidden','false');}
   close(){
    this.removeAttribute('open');this.setAttribute('aria-hidden','true');
    this.dispatchEvent(new CustomEvent('on:cart-drawer:after-close',{bubbles:true}));
   }
  });
  document.addEventListener('dispatch:cart-drawer:open',()=>document.querySelector('cart-drawer').open());
  window.signupProtectionCalls=0;
  window.Shopify={captcha:{protect(form,ready){window.signupProtectionCalls++;queueMicrotask(ready);}}};
  window.cameraRequests=0;
  window.sharedPreview=null;
  Object.defineProperty(navigator,'share',{configurable:true,value:async data=>{window.sharedPreview=data;}});
  if(navigator.mediaDevices)navigator.mediaDevices.getUserMedia=async()=>{
   window.cameraRequests++;
   if(!window.allowMockCamera)throw new DOMException('Mock camera unavailable','NotAllowedError');
   const canvas=document.createElement('canvas');
   canvas.width=640;canvas.height=480;
   const context=canvas.getContext('2d');
   context.fillStyle='navy';context.fillRect(0,0,640,480);
   const stream=canvas.captureStream();
   window.mockCameraTrack=stream.getVideoTracks()[0];
   return stream;
  };
 });
 const url='https://preview.test/products/test?variant=456&sc_wall_preview=1&utm_source=email&utm_campaign=recovery#product';
 await page.goto(url);
 await page.getByRole('heading',{name:'Take a photo of your wall'}).waitFor({state:'visible'});
 const chooserDialog=page.locator('[data-sc-wall-chooser]');
 assert(await chooserDialog.isVisible());
 assert.equal(await page.locator('[data-sc-wall-overlay]').count(),0,'photo chooser shows before the section response');
 assert.equal(await page.getByText(/^Preparing your wall preview/).count(),0);
 assert.equal(await page.evaluate(()=>cameraRequests),0);
 assert.equal(await page.evaluate(()=>scrollY),0);
 assert.equal(await page.locator('input[name=id]').inputValue(),'456');
 const after=new URL(page.url());assert.equal(after.searchParams.get('variant'),'456');assert.equal(after.searchParams.get('utm_source'),'email');assert.equal(after.searchParams.get('utm_campaign'),'recovery');assert.equal(after.hash,'#product');
 const initial=await chooserDialog.boundingBox();
 const mobile=await page.evaluate(()=>matchMedia('(max-width: 749px), (max-width: 989px) and (hover: none) and (pointer: coarse)').matches);
 assert(initial.height<150&&initial.x>=9&&initial.y>=9,'the opening chooser stays a compact, inset popup');
 for(const name of ['Take photo','Upload','Close preview']){
  const box=await chooserDialog.getByRole('button',{name,exact:true}).boundingBox();
  assert(box&&box.x>=0&&box.y>=0&&box.x+box.width<=viewport.width+1&&box.y+box.height<=viewport.height+1,name+' fits viewport');
 }
 await page.addScriptTag({content:loader});
 assert.equal(requests.filter(u=>u.includes('section_id=')).length,1);
 const file={name:'wall.svg',mimeType:'image/svg+xml',buffer:Buffer.from(viewport.width>viewport.height?wallImage(960,540):wallImage(540,960))};
 if(mobile){
  const picker=page.waitForEvent('filechooser');
  await chooserDialog.getByRole('button',{name:'Upload',exact:true}).click();
  await (await picker).setFiles(file);
  assert.equal(await page.locator('[data-sc-wall-overlay]').count(),0,'native upload opens before the section response');
  holdInitialSection=false;releaseSection();
 }else{
  await chooserDialog.getByRole('button',{name:'Take photo',exact:true}).click();
  assert.equal(await page.evaluate(()=>cameraRequests),0);
  holdInitialSection=false;releaseSection();
  await page.waitForFunction(()=>cameraRequests===1);
  await page.locator('[data-sc-wall-device-note]').waitFor({state:'visible'});
  assert(await page.locator('[data-sc-wall-sticky-secure]').isHidden());
  const picker=page.waitForEvent('filechooser');
  await page.locator('[data-sc-wall-upload]').click();
  await (await picker).setFiles(file);
 }
 const noAutosaves=()=>assert.equal(archiveRequests,captures.length,'photo placement and resizing never upload');
 noAutosaves();
 if(label==='chrome'&&viewport.width===1440)await assertMockupRendering(page,signups,captures);
 await assertPhotoPreview(page);
 await assertSizingControls(page,context,label!=='WebKit'&&viewport.width===390);
 noAutosaves();
 assert(requests.some(url=>url==='/api/wall-previews/analytics/events'),'interaction analytics still fire');
 await page.getByRole('button',{name:'Continue shopping',exact:true}).click();
 assert.equal(await page.locator('[data-sc-wall-overlay]').isVisible(),false);
 assert.equal(await page.locator('[data-sc-wall-preview-trigger]').evaluate(el=>document.activeElement===el),true);

 await page.evaluate(()=>document.dispatchEvent(new CustomEvent('shopify:section:load')));
 assert.equal(await page.locator('[data-sc-wall-overlay]').isVisible(),false);
 await page.locator('[data-sc-wall-preview-trigger]').click();
 await page.getByRole('heading',{name:'Take a photo of your wall'}).waitFor({state:'visible'});
 assert.equal(requests.filter(u=>u.includes('section_id=')).length,1);
 await page.evaluate(()=>{window.allowMockCamera=true;});
 await page.locator('[data-sc-wall-camera]').click();
 await page.waitForFunction(()=>document.querySelector('[data-sc-wall-camera-video]').videoWidth>0);
 await assertFits(page,['[data-sc-wall-camera-video]','[data-sc-wall-camera-capture]','[data-sc-wall-camera-library]','[data-sc-wall-close]']);
 await page.locator('[data-sc-wall-camera-capture]').click();
 await assertPhotoPreview(page);
 assert.equal(await page.evaluate(()=>window.mockCameraTrack.readyState),'ended');
 assert.equal(requests.some(url=>url.startsWith('/cart')),false);
 if(viewport.width===390)await assertWallCart(page,cartAdds);
 await page.keyboard.press('Escape');
 assert.equal(await page.locator('[data-sc-wall-overlay]').isVisible(),false);
 // No-flag visits stay lazy and retain manual opening.
 requests.length=0;await page.goto('https://preview.test/products/test?variant=456');
 assert.equal(await page.locator('[data-sc-wall-overlay]').count(),0);assert.equal(requests.length,1);
 await page.locator('[data-sc-wall-preview-trigger]').click();
 await page.getByRole('heading',{name:'Take a photo of your wall'}).waitFor({state:'visible'});
 await page.mouse.click(2,2);
 await page.getByRole('heading',{name:'Take a photo of your wall'}).waitFor({state:'hidden'});
 // Trigger and root may arrive independently after DOMContentLoaded.
 delayed=true;await page.goto(url);
 await page.evaluate(t=>document.querySelector('#mount').innerHTML=t,trigger);
 assert.equal(await page.locator('[data-sc-wall-chooser]').count(),0);
 await page.evaluate(s=>document.querySelector('#mount').insertAdjacentHTML('beforeend',s),shell);
 await page.getByRole('heading',{name:'Take a photo of your wall'}).waitFor({state:'visible'});
 // Failed preparation uses the existing retry interface, without a second job.
 delayed=false;fail=true;await page.goto(url);
 await page.getByRole('button',{name:'Try again',exact:true}).waitFor({state:'visible'});
 fail=false;await page.getByRole('button',{name:'Try again',exact:true}).click();
 await page.getByRole('heading',{name:'Take a photo of your wall'}).waitFor({state:'visible'});
 // Late unsupported markup after the bounded watch must not unexpectedly open.
 delayed=true;await page.clock.install();await page.goto(url);await page.clock.fastForward(21000);
 await page.evaluate(t=>document.querySelector('#mount').innerHTML=t,trigger+shell);
 assert.equal(await page.locator('[data-sc-wall-chooser]').count(),0);
 assert.deepEqual(errors,[]);
 console.log('PASS',label,viewport.width+'x'+viewport.height,'actual popup, variant/UTM, lazy/manual, camera opt-in, upload chooser, close, late markup, retry, timeout, deduplication, immediate capture/upload preview, share/download, sizing gestures, optional calibration, immediate chooser, inset popup, compact footer and mocked cart');
 await context.close();
}
(async()=>{
 const channels=(process.env.SC_WALL_TEST_CHANNELS||'chrome,msedge').split(',');
 assert(channels.length&&channels.every(channel=>['chrome','msedge','chromium'].includes(channel)));
 for(const channel of channels){
  const browser=await chromium.launch({...(channel==='chromium'?{}:{channel}),headless:true});
  try{for(const viewport of [{width:1440,height:900},{width:390,height:844},{width:320,height:568},{width:568,height:320},{width:844,height:390},{width:320,height:256}])await run(browser,channel,viewport);}finally{await browser.close();}
 }
 if(fs.existsSync(webkit.executablePath())){const b=await webkit.launch({headless:true});try{await run(b,'WebKit',{width:390,height:844});}finally{await b.close();}}
 else console.log('NOT RUN: WebKit/Safari engine unavailable; physical iPhone/Android not tested.');
})().catch(e=>{console.error(e);process.exitCode=1;});
