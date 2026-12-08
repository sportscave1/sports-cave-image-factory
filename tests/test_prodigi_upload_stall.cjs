'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-page.js'),'utf8');
function setup({busyUntil=0,ignoreClicks=0,hasImage=true}={}){
 let clock=0,clicks=0,loaded=false,pins=0;
 const plan={filename:'SC-1-aaaaaaaaaaaaaaaa-bbbbbbbb.jpg',dimensions:[4200,5940]};
 const caption={textContent:plan.filename.replace('.jpg','')};
 const image={disabled:false,textContent:caption.textContent+' 4200x5940px jpg',querySelector:()=>caption,
  querySelectorAll:s=>s==='span'?[{textContent:image.textContent.match(/\d+[x\u00d7]\d+px/)?.[0]||''},{textContent:'jpg'}]:[],
  click(){clicks++;if(clock>=busyUntil&&clicks>ignoreClicks)loaded=true;}};
 const busy={disabled:true,textContent:'Uploading...'};
 const picker={querySelectorAll:s=>s==='button'?(clock<busyUntil?[busy]:[]):hasImage?[image]:[]};
 const ctx=vm.createContext({module:{exports:{}},URL,Date:{now:()=>clock}});vm.runInContext(source,ctx);
 const wait=async(check,timeout=600000)=>{for(clock=0;clock<=timeout;clock+=1000){const value=check();if(value)return value;}
  throw Error('The expected Prodigi control did not finish loading.');};
 const run=()=>ctx.module.exports.prodigiUploadedEditor(plan,()=>({textContent:'Uploaded image: 4200x5940px'}),
  ()=>loaded?null:picker,wait,()=>{pins++;},e=>e?.textContent||'',()=>true);
 return{ctx,run,plan,image,get clock(){return clock},get clicks(){return clicks},get pins(){return pins}};
}

test('a completed tile waits for the supplier upload control to settle before selection',async()=>{
 const h=setup({busyUntil:8000});assert(await h.run());assert.equal(h.clicks,1);assert.equal(h.clock,9000);
});
test('an ignored first library selection is retried on the same image without upload or Save',async()=>{
 const h=setup({ignoreClicks:1});assert(await h.run());assert.equal(h.clicks,2);assert(h.clock>=5000&&h.clock<20000);
});
test('a stuck busy flag after the completed tile has a precise bounded recovery cause',async()=>{
 const h=setup({busyUntil:Infinity});await assert.rejects(h.run(),/library stayed busy after the uploaded image became available/);
 assert.equal(h.clicks,0);assert(h.clock<=60000);
});
test('persistent ignored selection is bounded and distinguishable from upload failure',async()=>{
 const h=setup({ignoreClicks:Infinity});await assert.rejects(h.run(),/image selection did not finish after the verified library image became ready/);
 assert.equal(h.clicks,3);assert(h.clock<=45000);
});
test('an upload with no completed tile reports the upload timeout',async()=>{
 const h=setup({hasImage:false,busyUntil:Infinity});await assert.rejects(h.run(),/image upload did not finish within the allowed time/);assert.equal(h.clicks,0);
});
test('an absent tile without a busy upload reports missing library evidence',async()=>{
 const h=setup({hasImage:false});await assert.rejects(h.run(),/uploaded image did not become available in the Prodigi picker/);assert.equal(h.clicks,0);
});
test('mismatched image dimensions remain fatal before any selection',async()=>{
 const h=setup();h.image.textContent='4200x5941px';await assert.rejects(h.run(),/dimensions differ/);assert.equal(h.clicks,0);
});

test('a library caption waits for its dimension metadata before selection',async()=>{
 const h=setup();h.image.textContent='Preparing preview';
 const picker={querySelectorAll:s=>s==='button'?[]:[h.image]};let tick=0;
 await h.ctx.module.exports.prodigiUploadedEditor(h.plan,()=>({textContent:'Uploaded image: 4200x5940px'}),
  ()=>tick>=3?null:picker,async check=>{for(tick=0;tick<5;tick++){
   if(tick===2)h.image.textContent='4200\u00d75940px';const result=check();
   if(tick<2)assert.equal(h.clicks,0);if(result)return result;
  }throw Error('Not loaded');},()=>{},e=>e?.textContent||'',()=>true);
 assert.equal(h.clicks,1);
});

test('a selection that closes into an empty editor reopens only the same library',async()=>{
 const h=setup();let clock=0,library=true,attached=false,selections=0,reopens=0;
 const image={...h.image,click(){selections++;library=false;if(selections===2)attached=true;}};
 const add={disabled:false,getAttribute:()=>null,textContent:'Add image',click(){reopens++;library=true;}};
 const editor={get textContent(){return attached?'Uploaded image: 4200x5940px':'';},querySelectorAll:s=>s==='button'?[add]:[]};
 const picker={querySelectorAll:s=>s==='button'?[]:[image]};
 h.ctx.Date.now=()=>clock;
 const result=await h.ctx.module.exports.prodigiUploadedEditor(h.plan,()=>editor,()=>library?picker:null,
  async check=>{for(clock=0;clock<60000;clock+=1000){const result=check();if(result)return result;}throw Error('Not loaded');},
  ()=>{},e=>e?.textContent||'',()=>true);
 assert.equal(result,editor);assert.equal(reopens,1);assert.equal(selections,2);
});
test('changed order identity is checked before each selection retry',async()=>{
 const h=setup({ignoreClicks:Infinity});let calls=0;
 await assert.rejects(h.ctx.module.exports.prodigiUploadedEditor(h.plan,()=>null,()=>({querySelectorAll:s=>s==='button'?[]:[h.image]}),
  async check=>{for(let n=0;n<10;n++)check();},()=>{if(++calls>2)throw Error('Order changed');},e=>e?.textContent||'',()=>true),/Order changed/);
 assert.equal(h.clicks,1);
});

for(const outcome of ['attached','closes-again','ownership-changed'])test('picker lost before first tile: '+outcome,async()=>{
 const h=setup();let clock=0,library=false,attached=false,reopens=0,selections=0;
 const image={...h.image,click(){selections++;library=false;if(outcome==='attached')attached=true;}};
 const add={disabled:false,getAttribute:()=>null,textContent:'Add image',click(){reopens++;library=outcome!=='closes-again';}};
 const editor={get textContent(){return attached?'Uploaded image: 4200x5940px':'';},querySelectorAll:s=>s==='button'?[add]:[]};
 const picker={querySelectorAll:s=>s==='button'?[]:[image]};
 h.ctx.Date.now=()=>clock;
 const result=h.ctx.module.exports.prodigiUploadedEditor(h.plan,()=>editor,()=>library?picker:null,
  async check=>{for(clock=0;clock<100000;clock+=1000){const value=check();if(value)return value;}throw Error('Not loaded');},
  ()=>{if(outcome==='ownership-changed'&&clock>=20000)throw Error('Order changed');},e=>e?.textContent||'',()=>true);
 if(outcome==='attached'){assert.equal(await result,editor);assert.equal(reopens,1);assert.equal(selections,1);}
 else {await assert.rejects(result,outcome==='ownership-changed'?/Order changed/:/image selection did not finish/);assert(reopens<=3);assert.equal(selections,0);}
});
