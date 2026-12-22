const test=require('node:test'),assert=require('node:assert/strict');
for(const [opensAfter,closesAfter] of [[1,1],[2,1],[Infinity,1],[1,2],[1,Infinity],[1,'animation'],[1,'rerender'],[1,'other'],[1,'escape'],[1,'hidden'],[1,'lost']])test('explicit unavailable summary inspects saved inserts with bounded read-only opens '+opensAfter+' and closes '+closesAfter,async()=>{
 const vm=require('node:vm'),fs=require('node:fs');let listener,opened=false,scrolled=false,down=false,clock=0,permits=0,clicks=0;
 const events=[],visible=text=>({innerText:text,textContent:text,isConnected:true,getClientRects:()=>[{}],getAttribute:()=>null});
 const heading=visible('Inserts'),card={innerText:'Inserts\nView & edit\nSome inserts are unavailable for this order. You will not be charged for unavailable inserts.',querySelectorAll:()=>[heading]};
 const header={innerText:'Inserts\nView & edit',querySelectorAll:()=>[heading],parentElement:card};heading.parentElement=header;
 class InputEvent{constructor(type,options){this.type=type;Object.assign(this,options);}}
 const edit={...visible('View & edit'),getClientRects:()=>scrolled?[{}]:[],scrollIntoView(){scrolled=true;},focus(){},
  dispatchEvent(event){events.push(event.type);if(event.type==='pointerdown')down=true;},click(){assert(scrolled&&down);opened=++clicks>=opensAfter;}};
 let closes=0,pressed=false;
 const cancel={...visible('Cancel'),dispatchEvent(e){
   if(e.type==='pointerdown')pressed=true;
   if(e.key==='Escape'&&closesAfter==='escape')opened=false;
 },click(){
   assert(pressed);pressed=false;closes++;
   if(typeof closesAfter==='number')opened=closes<closesAfter;
   else if(closesAfter==='rerender'&&closes===2)opened=false;
   else if(closesAfter==='hidden')opened=document.hidden;
 }};
 const modal={...visible(''),querySelectorAll(selector){if(selector==='h1,h2')return [visible('Inserts on this order')];if(selector==='button')return [cancel];if(selector.startsWith('[data-test'))return [visible('Packing slip (colour)'),visible('Round packaging sticker')];throw Error(selector);}};
 modal.getAttribute=key=>key==='data-state'?(closes&&closesAfter==='animation'?'closed':'open'):null;
 modal.getAnimations=()=>[{playState:'running',effect:{target:modal,getComputedTiming:()=>({endTime:200})},finish(){opened=false;}}];
 const main={...visible('REF-TEST '+card.innerText),querySelectorAll:()=>[heading]};
 const quotes={...visible(''),value:'standard',options:[{value:'standard',textContent:'Standard: $9.93',disabled:false}]};
 const document={querySelector:()=>main,querySelectorAll(selector){
  if(selector==='main h1')return [visible('99')];if(selector==='table tbody tr')return [{}];
  if(selector==='button[data-test="add-inserts-button"]')return [edit];
  if(selector==='[role="dialog"]')return !opened?[]:closes&&closesAfter==='other'?[modal,visible('Different dialog')]:closes&&closesAfter==='rerender'?[{...modal}]:[modal];if(selector==='main select')return [quotes];throw Error(selector);
 }};
 document.hidden=['hidden','lost'].includes(closesAfter);
 let wakes=0;
 const context={document,URL,location:{href:'https://dashboard.prodigi.com/orders/99/detail'},prodigiPinnedRow:r=>r[0],
  PointerEvent:InputEvent,MouseEvent:InputEvent,KeyboardEvent:InputEvent,Date:{now:()=>clock},setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},
  chrome:{runtime:{id:'paired',onMessage:{addListener:fn=>listener=fn},sendMessage:async m=>{
   if(m.type==='prodigi:inspect-wake'){wakes++;document.hidden=closesAfter==='lost';return {ready:!document.hidden};}
   permits++;return {permitted:true};}}}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-dashboard-qa.js'),'utf8'),context);
 const result=await new Promise(resolve=>listener({type:'prodigi:qa',plan:{order_url:context.location.href,order_id:'99',reference:'REF-TEST',sku:'fixture',colour:'Natural',shipping_intent:'standard',api_quality_verified:true}},{id:'paired'},resolve));
 assert.equal(wakes,['hidden','lost'].includes(closesAfter)?1:0);
 if(closesAfter==='lost'){assert.match(result.error,/Could not wake/);assert.equal(permits+clicks,0);return;}
 if(closesAfter==='other'){assert.match(result.error,/inspection changed/);assert.equal(permits,0);assert.equal(closes,1);return;}
 if(closesAfter===Infinity){assert.match(result.error,/Saved inserts dialog did not close/);assert.equal(permits,0);assert.equal(closes,2);return;}
 assert.equal(opened,false);assert.equal(clicks,Math.min(opensAfter,2));assert.equal(events[0],'pointerdown');
 if(opensAfter<Infinity){assert.equal(result.error,undefined);assert.equal(result.evidence.inserts.saved.length,2);assert.equal(result.evidence.inserts.available,false);assert.equal(permits,1);assert.equal(clock,(opensAfter-1)*8000+(closes-1)*5000);}
 else{assert.match(result.error,/Saved inserts dialog did not open after two attempts/);assert.equal(permits,0);assert.equal(clock,16000);}
});
test('API item quality retains exact row identity without reading a missing dashboard badge',async()=>{
 const vm=require('node:vm'),fs=require('node:fs');let listener,clock=0;
 const visible=text=>({textContent:text,isConnected:true,getClientRects:()=>[{}]});
 const row={querySelector:()=>assert.fail('API originals do not depend on the editor badge')},main=visible('REF-TEST');
 const document={querySelector:()=>main,querySelectorAll(selector){
  if(selector==='main h1')return[visible('99')];if(selector==='[role="dialog"]')return[];
  if(selector==='table tbody tr')return[row];assert.fail('No shared order controls for item-only QA');
 }};
 const context={document,URL,Date:{now:()=>clock},setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},location:{href:'https://dashboard.prodigi.com/orders/99/detail'},
  prodigiPinnedRow:(rows,plan)=>{assert.equal(plan.item_id,'88');return rows[0]},
  chrome:{runtime:{id:'paired',onMessage:{addListener:fn=>listener=fn},sendMessage:()=>assert.fail('No supplier writes')}}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-dashboard-qa.js'),'utf8'),context);
 const result=await new Promise(resolve=>listener({type:'prodigi:qa',plan:{item_only:true,exact_item:true,api_quality_verified:true,
  item_id:'88',sku:'GLOBAL-CFP-A2',colour:'Black',order_url:context.location.href,order_id:'99',reference:'REF-TEST'}},{id:'paired'},resolve));
 assert.equal(result.error,undefined);assert.equal(result.evidence.quality,'Verified original');assert.equal(clock,0);
});
const {prodigiShippingQuotes,prodigiCheapestShipping}=require('../windows-upload-companion/prodigi-dashboard-qa.js');
const select=rows=>({options:rows.map(([value,label,disabled=false])=>({value,textContent:label,disabled}))});
const {prodigiInsertSummary}=require('../windows-upload-companion/prodigi-dashboard-qa.js');
function summaryPage(body){
 const h={innerText:'Inserts',getClientRects:()=>[{}]};
 const card={innerText:'Inserts\nView & edit\n'+body,querySelectorAll:()=>[h]};
 const header={innerText:'Inserts\nView & edit',querySelectorAll:()=>[h],parentElement:card};
 h.parentElement=header;return{querySelectorAll:()=>[h]};
}
test('saved inserts summary records names without opening or modifying a dialog',()=>{
 const result=prodigiInsertSummary(summaryPage('2 inserts, $1.00\nRound packaging sticker, Packing slip (colour)\nInsert availability is dependent on fulfilment location'));
 assert.deepEqual(result.saved.map(r=>r.name),['Round packaging sticker','Packing slip (colour)']);
 assert.equal(result.saved[0].asset,null);
});
for(const body of ['0 inserts','2 inserts, $1.00','2 inserts\nPacking slip (colour)','1 insert\nInsert availability is dependent on fulfilment location'])
 test('empty or ambiguous saved inserts summary requires fallback: '+body,()=>assert.equal(prodigiInsertSummary(summaryPage(body)),null));
test('insert names may change without a template match',()=>{
 assert.equal(prodigiInsertSummary(summaryPage('1 insert, $0.50\nSeasonal flyer')).saved[0].name,'Seasonal flyer');
 const main=summaryPage('1 insert\nFlyer'),h=main.querySelectorAll()[0];main.querySelectorAll=()=>[h,h];assert.equal(prodigiInsertSummary(main),null);
});
test('full QA uses the saved inserts summary with zero dialog clicks or readiness delay',async()=>{
 const vm=require('node:vm'),fs=require('node:fs');let listener,clock=0,permits=0;
 const main=summaryPage('2 inserts, $1.00\nRound packaging sticker, Packing slip (colour)');main.innerText='REF-TEST';
 const row={querySelector:()=>({textContent:'Excellent'})};
 const quotes={value:'standard',options:[{value:'standard',textContent:'Standard: $37.05',disabled:false}]};
 const document={querySelector:()=>main,querySelectorAll:s=>{
  if(s==='main h1')return[{textContent:'99'}];if(s==='[role="dialog"]'||s==='#taxCollectedCheckbox')return[];
  if(s==='table tbody tr')return[row];if(s==='main select')return[quotes];throw Error('Unexpected control read '+s);
 }};
 const context={document,URL,Date:{now:()=>clock},location:{href:'https://dashboard.prodigi.com/orders/99/detail'},prodigiPinnedRow:r=>r[0],setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},chrome:{runtime:{id:'paired',onMessage:{addListener:f=>listener=f},sendMessage:async()=>{permits++;return{permitted:true};}}}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-dashboard-qa.js'),'utf8'),context);
 const result=await new Promise(resolve=>listener({type:'prodigi:qa',plan:{order_url:context.location.href,order_id:'99',reference:'REF-TEST',sku:'GLOBAL-CFP-A1',colour:'Black',shipping_intent:'standard'}},{id:'paired'},resolve));
 assert.equal(result.error,undefined);assert.equal(result.evidence.inserts.saved.length,2);assert.equal(clock,0);assert.equal(permits,1);
});
test('quoted shipping prices use cents, including ties and Express intent',()=>{
 const quotes=prodigiShippingQuotes(select([['budget','Budget: $10.07'],['standard','Standard: $10.07'],['express','Express: $23.04']]));
 assert.deepEqual(quotes.map(q=>q.cents),[1007,1007,2304]);
 assert.equal(prodigiCheapestShipping(quotes,'standard','standard'),'standard');
 quotes[0].cents=900;assert.equal(prodigiCheapestShipping(quotes,'standard','standard'),'budget');
 assert.equal(prodigiCheapestShipping(quotes,'express','budget'),'express');
});
test('unpriced, ambiguous and missing Express quotes stop instead of guessing',()=>{
 assert.throws(()=>prodigiShippingQuotes(select([['standard','Standard: calculated later']])));
 assert.throws(()=>prodigiCheapestShipping([{service:'budget',cents:100,currency:'$'}],'express','budget'));
 assert.throws(()=>prodigiCheapestShipping([{service:'budget',cents:100,currency:'$'},{service:'budget',cents:200,currency:'$'}],'standard','budget'));
});

for(const quality of ['Excellent','Poor'])for(const badgeDelay of [0,25000])test('item QA reads exact item and waits for its badge '+badgeDelay+'ms: '+quality,async()=>{
 const vm=require('node:vm'),fs=require('node:fs');let listener,clock=0;
 const visible=text=>({textContent:text,isConnected:true,getClientRects:()=>[{}]});
 const row={querySelector:()=>clock>=badgeDelay?visible(quality):null},main=visible('REF-TEST');
 main.querySelectorAll=()=>assert.fail('No order-level inserts or shipping reads during item QA');
 const document={querySelector:()=>main,querySelectorAll(selector){
   if(selector==='button[data-test="add-inserts-button"]')return [];if(selector==='main h1')return [visible('99')];
   if(selector==='[role="dialog"]')return [];
   if(selector==='table tbody tr')return [row];
   assert.fail('Unexpected shared control read '+selector);
 }};
 const context={document,URL,Date:{now:()=>clock},setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},location:{href:'https://dashboard.prodigi.com/orders/99/detail'},
   prodigiPinnedRow:(rows,plan)=>{assert.equal(plan.item_id,'88');return rows[0]},
   chrome:{runtime:{id:'paired',onMessage:{addListener:fn=>listener=fn},sendMessage:()=>assert.fail('No shipping or tax writes during item QA')}}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-dashboard-qa.js'),'utf8'),context);
 const result=await new Promise(resolve=>listener({type:'prodigi:qa',plan:{item_only:true,exact_item:true,
   item_id:'88',sku:'GLOBAL-CFP-A2',colour:'Black',order_url:context.location.href,order_id:'99',reference:'REF-TEST'}},{id:'paired'},resolve));
 assert.equal(result.error,undefined);
 assert.deepEqual(JSON.parse(JSON.stringify(result.evidence)),{item_id:'88',sku:'GLOBAL-CFP-A2',colour:'Black',quality});
 assert.equal(clock,badgeDelay); // Immediate evidence adds no fixed delay.
});

for(const rowDelay of [0,25000])for(const batch of [false,true])for(const shippingDelay of [0,15000])test('QA waits for late row '+rowDelay+' batch '+batch+' and shipping '+shippingDelay+'ms, reads inserts once',async()=>{
 const vm=require('node:vm'),fs=require('node:fs');let listener,opened=false,lookups=0,edits=0,cancels=0,clock=0;
 const visible=text=>({textContent:text,isConnected:true,getClientRects:()=>[{}],getAttribute:()=>null});
 const edit={...visible('View & edit'),click(){opened=true;edits++}},cancel={...visible('Cancel'),click(){opened=false;cancels++}};
 const quotes={...visible(''),value:'standard',options:[{textContent:'Standard: $10.07',value:'standard',disabled:false},{textContent:'Express: $23.04',value:'express',disabled:false}]};
 const modal={...visible(''),querySelectorAll(selector){if(selector==='h1,h2')return [visible('Inserts on this order')];if(selector==='button')return [cancel];if(selector.startsWith('[data-test'))return [visible('Current slip'),visible('Current sticker')];throw Error('Unexpected modal read '+selector)}};
 const main={...visible('REF-TEST'),querySelectorAll(selector){if(selector==='button')return ++lookups===1?[]:[edit];throw Error('Unexpected main read '+selector)}};
 const row={querySelector:()=>visible('Excellent')},second={querySelector:()=>visible('Poor')},seen=[];
 const document={querySelector:()=>main,querySelectorAll(selector){if(selector==='button[data-test="add-inserts-button"]')return [];if(selector==='main h1')return [visible('99')];if(selector==='table tbody tr')return clock>=rowDelay?[row]:[];if(selector==='[role="dialog"]')return opened?[modal]:[];if(selector==='main select')return clock>=rowDelay+shippingDelay?[quotes]:[];throw Error('Unexpected document read '+selector)}};
 const context={document,URL,location:{href:'https://dashboard.prodigi.com/orders/99/detail'},prodigiExactRow:()=>true,prodigiPinnedRow:(rows,plan)=>{if(!rows.length)return null;seen.push(plan.item_id);return plan.item_id==='89'?second:rows[0]},Date:{now:()=>clock},setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},chrome:{runtime:{id:'paired',onMessage:{addListener:fn=>listener=fn},sendMessage:async()=>({permitted:true})}}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-dashboard-qa.js'),'utf8'),context);
 const items=[{item_id:'88',sku:'GLOBAL-CFP-A2',colour:'Black'},{item_id:'89',sku:'GLOBAL-CFP-A4',colour:'Natural'}];
 const result=await new Promise(resolve=>listener({type:'prodigi:qa',plan:{order_url:context.location.href,order_id:'99',reference:'REF-TEST',sku:'fixture',colour:'black',shipping_intent:'standard',...(batch?{items,exact_item:true,item_id:'88'}:{})}},{id:'paired'},resolve));
 assert.equal(result.error,undefined);assert.deepEqual(Array.from(result.evidence.inserts.saved,r=>r.name),['Current slip','Current sticker']);
 assert.equal(edits,1);assert.equal(cancels,1);assert.equal(opened,false);assert(lookups>=2);
 if(batch){assert.deepEqual(seen,['88','89']);assert.deepEqual(Array.from(result.evidence.items,r=>r.quality),['Excellent','Poor']);assert.equal(result.evidence.items[1].sku,'GLOBAL-CFP-A4');}
});


test('US quotes include Overnight and Standard Plus without changing a cheapest Standard tie',()=>{
 const quotes=prodigiShippingQuotes(select([['budget','Budget: $27.30'],['standard','Standard: $27.30'],['express','Express: $38.10'],['overnight','Overnight: $54.30'],['standardplus','Standard Plus: $30.00']]));
 assert.deepEqual(quotes.map(q=>q.service),['budget','standard','express','overnight','standardplus']);
 assert.equal(prodigiCheapestShipping(quotes,'standard','standard'),'standard');
 assert.equal(prodigiCheapestShipping(quotes,'express','standard'),'express');
 quotes[4].cents=2000;assert.equal(prodigiCheapestShipping(quotes,'standard','standard'),'standardplus');
});

test('owner-authorised tax control is ticked once and an existing tick is never toggled off',async()=>{
 const vm=require('node:vm'),fs=require('node:fs');
 for(const initial of [false,true]){
  let listener,opened=false,checked=initial,clicks=0,permitted=false,clock=0;
  const visible=text=>({textContent:text,isConnected:true,getClientRects:()=>[{}],getAttribute:()=>null});
  const edit={...visible('View & edit'),click(){opened=true}},cancel={...visible('Cancel'),click(){opened=false}};
  const quotes={...visible(''),value:'standard',options:[{textContent:'Standard: $10.07',value:'standard',disabled:false}]};
  const control={...visible(''),tagName:'BUTTON',disabled:false,parentElement:visible('I declare that this order has already had sales tax collected.'),getAttribute:key=>key==='role'?'checkbox':key==='aria-checked'?String(checked):null,click(){assert(permitted);checked=!checked;clicks++}};
  const modal={...visible(''),querySelectorAll(selector){if(selector==='h1,h2')return [visible('Inserts on this order')];if(selector==='button')return [cancel];if(selector.startsWith('[data-test'))return [visible('Slip'),visible('Sticker')];throw Error('Unexpected read '+selector)}};
  const main={...visible('REF-TEST'),querySelectorAll:()=>[edit]},row={querySelector:()=>visible('Excellent')};
  const document={querySelector:()=>main,querySelectorAll(selector){if(selector==='button[data-test="add-inserts-button"]')return [];if(selector==='main h1')return [visible('99')];if(selector==='table tbody tr')return [row];if(selector==='[role="dialog"]')return opened?[modal]:[];if(selector==='main select')return [quotes];if(selector==='#taxCollectedCheckbox')return [control];throw Error('Unexpected read '+selector)}};
  const context={document,URL,Date:{now:()=>clock},location:{href:'https://dashboard.prodigi.com/orders/99/detail'},prodigiExactRow:()=>true,prodigiPinnedRow:rows=>rows[0],setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},chrome:{runtime:{id:'paired',onMessage:{addListener:fn=>listener=fn},sendMessage:async()=>{permitted=true;return {permitted:true,tax_declaration:true}}}}};
  vm.runInNewContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-dashboard-qa.js'),'utf8'),context);
  const result=await new Promise(resolve=>listener({type:'prodigi:qa',plan:{order_url:context.location.href,order_id:'99',reference:'REF-TEST',sku:'fixture',colour:'black',shipping_intent:'standard',tax_declaration:true,tax_required:true}},{id:'paired'},resolve));
  assert.equal(result.error,undefined);assert.equal(result.evidence.tax_collected,true);assert.equal(checked,true);assert.equal(clicks,initial?0:1);
 }
});
