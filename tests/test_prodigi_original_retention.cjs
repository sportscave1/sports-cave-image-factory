'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {prodigiRetainOriginal,prodigiOriginalIdentity,prodigiUploadedEditor}=require('../windows-upload-companion/prodigi-page.js');
const id='12345678-1234-4234-8234-123456789abc';

function retention(initial='false'){
 let state=initial,clicks=0,pins=0,ticks=0;
 const control={disabled:false,getAttribute:n=>n==='aria-checked'?state:null,click(){clicks++;state='pending';}};
 const picker={querySelectorAll:s=>s==='*'?[]:[control]};
 const wait=async check=>{for(ticks=0;ticks<5;ticks++){if(ticks===2&&state==='pending')state='true';const r=check();if(r)return r;}throw Error('State did not settle');};
 return {control,picker,wait,pin:()=>pins++,get clicks(){return clicks},get pins(){return pins}};
}
test('temporary default is enabled once and React must confirm retention before upload',async()=>{
 const h=retention();assert.equal(await prodigiRetainOriginal(()=>h.picker,h.wait,h.pin),true);
 assert.equal(h.clicks,1);assert.equal(h.pins,3);
});
test('an already checked retention switch is never toggled off',async()=>{
 const h=retention('true');await prodigiRetainOriginal(()=>h.picker,h.wait,h.pin);assert.equal(h.clicks,0);
});
test('unknown or missing retention controls cannot permit a temporary upload',async()=>{
 const h=retention('mixed');await assert.rejects(prodigiRetainOriginal(()=>h.picker,h.wait,h.pin),/state is unknown/);
 assert.equal(h.clicks,0);
 await assert.rejects(prodigiRetainOriginal(()=>({querySelectorAll:()=>[]}),h.wait,h.pin),/control is unavailable/);
});
test('a changed order is rejected before touching retention',async()=>{
 const h=retention();await assert.rejects(prodigiRetainOriginal(()=>h.picker,h.wait,()=>{throw Error('Order changed');}),/Order changed/);assert.equal(h.clicks,0);
});
function tile(asset=id,host='live-services.pwinty.com'){
 return {getAttribute:()=>`image-library-tile-${asset}`,querySelectorAll:()=>[{getAttribute:()=>`https://${host}/image-library/image/${asset}/thumbnail/small?access_token=synthetic`}]};
}
test('capture only one persistent original identity from the selected tile and thumbnail',()=>{
 assert.equal(prodigiOriginalIdentity(tile()),id);
 assert.throws(()=>prodigiOriginalIdentity(tile('6b1a1ad3f1a475f5e9fbe0b1')),/no retained library identity/);
 assert.throws(()=>prodigiOriginalIdentity(tile(id,'attacker.invalid')),/identity differs/);
 const altered=tile();altered.querySelectorAll=()=>[{getAttribute:()=>`https://live-services.pwinty.com/image-library/image/another/thumbnail/small`}];
 assert.throws(()=>prodigiOriginalIdentity(altered),/identity differs/);
});
test('selection captures the retained identity before clicking the exact image',async()=>{
 let selected=false;const calls=[];
 const image={...tile(),disabled:false,querySelector:s=>s==='figcaption'?{textContent:'pinned'}:null,
  querySelectorAll:s=>s==='span'?[{textContent:'4200x5940px'}]:tile().querySelectorAll(),click(){calls.push('select');selected=true;}};
 const library={querySelectorAll:s=>s==='button'?[]:[image]};
 const editor={textContent:'Uploaded image: 4200x5940px'};
 const loaded=await prodigiUploadedEditor({filename:'pinned.jpg',dimensions:[4200,5940]},()=>editor,
  ()=>selected?null:library,async check=>{for(let n=0;n<3;n++){const result=check();if(result)return result;}throw Error('Not loaded');},
  ()=>{},e=>e?.textContent||'',()=>true,asset=>calls.push(asset));
 assert.equal(loaded,editor);assert.deepEqual(calls,[id,'select']);
});
