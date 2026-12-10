'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm'),fs=require('node:fs'),crypto=require('node:crypto');
const {File}=require('node:buffer');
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
function tile(asset=id,host='live-services.pwinty.com',label=asset){
 return {getAttribute:()=>`image-library-tile-${label}`,querySelectorAll:()=>[{getAttribute:()=>`https://${host}/image-library/image/${asset}/thumbnail/small?access_token=synthetic`}]};
}
test('capture only one persistent original identity from the selected tile and thumbnail',()=>{
 assert.equal(prodigiOriginalIdentity(tile()),id);
 assert.throws(()=>prodigiOriginalIdentity(tile('6b1a1ad3f1a475f5e9fbe0b1')),/no retained library identity/);
 assert.throws(()=>prodigiOriginalIdentity(tile(id,'attacker.invalid')),/identity differs/);
 const altered=tile();altered.querySelectorAll=()=>[{getAttribute:()=>`https://live-services.pwinty.com/image-library/image/another/thumbnail/small`}];
 assert.throws(()=>prodigiOriginalIdentity(altered),/identity differs/);
});

test('current position-numbered picker derives one UUID from both rendered thumbnails',()=>{
 const current=tile(id,'live-services.pwinty.com','0');
 const thumbnail=current.querySelectorAll()[0];current.querySelectorAll=()=>[thumbnail,thumbnail];
 assert.equal(prodigiOriginalIdentity(current),id);
 assert.equal(prodigiOriginalIdentity(tile(id,'live-services.pwinty.com','49')),id);
});

test('position labels do not allow temporary, missing, mixed or foreign thumbnail identities',()=>{
 const temporary=tile('6b1a1ad3f1a475f5e9fbe0b1','live-services.pwinty.com','0');
 assert.throws(()=>prodigiOriginalIdentity(temporary),/identity differs/);
 assert.throws(()=>prodigiOriginalIdentity(tile(id,'attacker.invalid','0')),/identity differs/);
 const missing=tile(id,'live-services.pwinty.com','0');missing.querySelectorAll=()=>[];
 assert.throws(()=>prodigiOriginalIdentity(missing),/identity differs/);
 const mixed=tile(id,'live-services.pwinty.com','0');
 mixed.querySelectorAll=()=>[...tile().querySelectorAll(),...tile('aaaaaaaa-1234-4234-8234-123456789abc').querySelectorAll()];
 assert.throws(()=>prodigiOriginalIdentity(mixed),/identity differs/);
 assert.throws(()=>prodigiOriginalIdentity(tile(id,'live-services.pwinty.com','unknown')),/no retained library identity/);
});
test('selection captures the retained identity before clicking the exact image',async()=>{
 let selected=false;const calls=[];
 const image={...tile(id,'live-services.pwinty.com','0'),disabled:false,querySelector:s=>s==='figcaption'?{textContent:'pinned'}:null,
  querySelectorAll:s=>s==='span'?[{textContent:'4200x5940px'}]:tile().querySelectorAll(),click(){calls.push('select');selected=true;}};
 const library={querySelectorAll:s=>s==='button'?[]:[image]};
 const editor={textContent:'Uploaded image: 4200x5940px'};
 const loaded=await prodigiUploadedEditor({filename:'pinned.jpg',dimensions:[4200,5940]},()=>editor,
  ()=>selected?null:library,async check=>{for(let n=0;n<3;n++){const result=check();if(result)return result;}throw Error('Not loaded');},
  ()=>{},e=>e?.textContent||'',()=>true,asset=>calls.push(asset));
 assert.equal(loaded,editor);assert.deepEqual(calls,[id,'select']);
});

for(const permitted of [true,false])test('automatic attachment reaches independent server verification before Save: '+permitted,async()=>{
 let listener,editorOpen=false,pickerOpen=false,loaded=false,saves=0,permits=0,clock=0,transfers=0;
 const bytes=Buffer.from('synthetic archived numbered JPG'),sha256=crypto.createHash('sha256').update(bytes).digest('hex');
 const node=textContent=>({textContent,isConnected:true,getClientRects:()=>[{}],getAttribute:()=>null});
 const button=(name,click)=>({...node(name),disabled:false,click});
 const upload=button('Upload',()=>editorOpen=true),add=button('Add image',()=>pickerOpen=true),fit=button('fit',()=>{}),
  save=button('Save',()=>{saves++;editorOpen=false;});
 const control={...node(''),disabled:false,getAttribute:n=>n==='aria-checked'?'true':null};
 const input={files:null,dispatchEvent(){transfers++;loaded=true;pickerOpen=false;}};
 const editor={...node('GLOBAL-CFP-A2'),get textContent(){return 'GLOBAL-CFP-A2 '+(loaded?'Uploaded image: 4200x5940px':'');},
  querySelectorAll:s=>s==='h1,h2'?[node('Image Editor')]:s==='button'?[add,fit,save]:[]};
 const picker={...node('Select image'),querySelectorAll:s=>s==='h1,h2'?[node('Select image')]:s==='[data-test="save-to-library-checkbox"][role="checkbox"]'?[control]:[]};
 const row={...node(''),querySelector:s=>s==='[data-test="line-item-preview-88"]'?{}:null,
  querySelectorAll:s=>s==='*'?[node('GLOBAL-CFP-A2')]:s==='button'?[upload]:[]};
 const document={querySelector:()=>node('fixture'),querySelectorAll:s=>s==='[role="dialog"]'?[...(editorOpen?[editor]:[]),...(pickerOpen?[picker]:[])]:
  s==='input[data-test="image-library-upload-from-file-input"][type="file"]'?[input]:s==='h1'?[node('99')]:s==='table tbody tr'?[row]:[]};
 class Transfer {constructor(){this.files=[];this.items={add:file=>this.files.push(file)};}}
 const ctx=vm.createContext({document,URL,File,DataTransfer:Transfer,Event:class{},Uint8Array,crypto:crypto.webcrypto,atob,
  Date:{now:()=>clock},setTimeout:(fn,ms)=>{clock+=ms;queueMicrotask(fn);},
  location:{href:'https://dashboard.prodigi.com/orders/99/detail',pathname:'/orders/99/detail'},
  chrome:{runtime:{id:'paired',onMessage:{addListener:f=>listener=f},sendMessage:async m=>{
   if(m.type==='prodigi:chunk')return {base64:bytes.toString('base64')};
   assert.equal(m.type,'prodigi:permit');assert.equal(m.sha256,sha256);assert.equal(m.asset_id,undefined);permits++;return{permitted};
  }}}});
 vm.runInContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-page.js'),'utf8'),ctx);
 const result=await new Promise(resolve=>listener({type:'prodigi:upload',plan:{filename:'SC-1-aaaaaaaaaaaaaaaa-bbbbbbbb.jpg',
  dimensions:[4200,5940],bytes:bytes.length,sha256,retain_original:true,environment:'live',order_url:ctx.location.href,
  order_id:'99',reference:'fixture',item_id:'88',exact_item:true,sku:'GLOBAL-CFP-A2',colour:''}},{id:'paired'},resolve));
 assert.equal(result.saved,permitted,JSON.stringify(result));assert.equal(transfers,1,JSON.stringify(result));assert.equal(permits,1,JSON.stringify(result));assert.equal(saves,permitted?1:0);
 assert.equal(crypto.createHash('sha256').update(Buffer.from(await input.files[0].arrayBuffer())).digest('hex'),sha256);
});
