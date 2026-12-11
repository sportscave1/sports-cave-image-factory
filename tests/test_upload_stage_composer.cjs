const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {test}=require('node:test'),crypto=require('node:crypto');
const source=fs.readFileSync(path.join(__dirname,'../windows-upload-companion/composer.js'),'utf8');
const chat='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b-sc-mockups-uploads/c/01234567-0123-0123-0123-0123456789ab';
const first='SC_UPLOAD_STAGE: '+'a'.repeat(64),next='SC_UPLOAD_STAGE: '+'b'.repeat(64);
const done='SC_ROOM_SAVED: '+'a'.repeat(64);
const bytes=Buffer.from('synthetic reference'),reference={name:'original.webp',type:'image/webp',
  size:bytes.length,data:bytes.toString('base64'),sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
function fixture({asAttachment=false,draft='',intervene=false,generating=false,assistantMarker=done,appContext=false,returnedImage=true}={}){
  const turns=[],files=[],sent=[],attached=[];
  let listener,now=0,permits=0;
  const location={href:chat};
  const turn=(role,text)=>({getAttribute:()=>role,nextElementSibling:{innerText:text,
    querySelector:selector=>selector.includes('img')&&(role!=='assistant'||returnedImage)?{}:null,
    querySelectorAll:()=>Array(8).fill({})}});
  // The original image and old generated-image strip can appear anywhere; only
  // the latest owned turn and its saved-file marker control advancement.
  turns.push(turn('user',first+'\nPasted previous room instructions\n'+done),turn('assistant',assistantMarker));
  if(appContext)files.push({getAttribute:()=> 'Remove app context attachment'});
  const button={isConnected:true,disabled:false,getAttribute:()=>null,click(){
    sent.push(editor.innerText);
    turns.push(turn('user',editor.innerText),turn('assistant','Generating this room'));
    editor.innerText='';files.length=0;
  }};
  const form={querySelectorAll:selector=>selector.includes('send-button')?[button]:
    selector==='input[type="file"]'?[]:files};
  const editor={innerText:draft,matches:()=>false,closest:()=>form,focus(){document.activeElement=this;},
    dispatchEvent(event){
      if(event.clipboardData.image){
        for(const item of event.clipboardData.files){attached.push(item.name);files.push({getAttribute:()=> 'Remove '+item.name.replace('.webp','(2).webp'),parentElement:{textContent:''}});}
      }else if(asAttachment){
        files.push({getAttribute:()=> 'Remove pasted text attachment'});
      }else this.innerText=event.clipboardData.value;
    }};
  const document={activeElement:null,querySelector(selector){
    if(selector.includes('stop-button'))return generating?{}:null;
    if(selector==='[role="textbox"][contenteditable="true"]')return editor;
    return null;
  },querySelectorAll(selector){
    return selector.startsWith('h4')?turns:[];
  },execCommand(_cmd,_ui,text){editor.innerText=text;return true;}};
  class Transfer{files=[];items={add:file=>{this.image=true;this.files.push(file);}};setData(_mime,value){this.value=value;}}
  const chrome={runtime:{id:'fixture',onMessage:{addListener:fn=>listener=fn},sendMessage:async()=>{
    permits++;
    if(intervene)turns.push(turn('user','Manual user work'));
    return {ok:true};
  }}};
  vm.runInNewContext(source,{chrome,location,document,window:{},atob,crypto:crypto.webcrypto,Uint8Array,
    DataTransfer:Transfer,File:class{constructor(_bytes,name){this.name=name;}},ClipboardEvent:class{constructor(_name,options){Object.assign(this,options);}},
    Date:{now:()=>now},setTimeout(callback,ms){now+=ms;queueMicrotask(callback);}});
  const invoke=message=>new Promise(resolve=>listener(message,{id:'fixture'},resolve));
  const stage={id:'b'.repeat(64),index:1,marker:next,anchor:first,previousMarker:first,previousComplete:done};
  const send=()=>invoke({type:'project:send',id:stage.id,stage,continuation:true,chatUrl:chat,
    prompt:next+'\nCreate one office image only.',reference});
  return {send,invoke,sent,files,turns,editor,attached,permits:()=>permits,location};
}
test('continuation pastes and sends one room in the same chat using its original attachment',async()=>{
  for(const asAttachment of [false,true]){
    const f=fixture({asAttachment});
    const result=await f.send();
    assert.equal(result.sent,true);
    assert.equal(f.sent.length,1);
    assert.equal(f.permits(),1);
    assert.equal(f.location.href,chat);
    assert.ok(f.sent[0].startsWith(next),'A pasted prompt document has its own visible stage marker');
  }
});
test('saved marker inside the user brief is never a completed assistant save',async()=>{
  const f=fixture({assistantMarker:'The image is still being converted'});
  const state=await f.invoke({type:'project:room-state',marker:first,anchor:first,complete:done});
  assert.equal(state.complete,false);
  assert.equal(state.owned,true);
  assert.equal(state.userBody,undefined,'DOM bodies never enter extension storage');
  assert.equal((await f.send()).sent,false);
});
test('live generation, user drafts, changed chats and intervening user work never receive a follow-up',async()=>{
  for(const options of [{generating:true},{draft:'My unsent text'},{intervene:true}]){
    const f=fixture(options);
    assert.equal((await f.send()).sent,false);
    assert.equal(f.sent.length,0);
    if(options.draft)assert.equal(f.editor.innerText,options.draft);
  }
  const f=fixture();
  f.turns.push({getAttribute:()=> 'user',nextElementSibling:{innerText:'Manual user work'}});
  assert.equal((await f.send()).sent,false);
});
test('finished save must be the final owned assistant response after the exact stage marker',async()=>{
  const f=fixture();
  assert.equal((await f.invoke({type:'project:room-state',marker:first,anchor:first,complete:done})).complete,true);
  f.turns.push({getAttribute:()=> 'assistant',nextElementSibling:{innerText:'Save remains pending'}});
  assert.equal((await f.invoke({type:'project:room-state',marker:first,anchor:first,complete:done})).complete,false);
});

const batch=()=>['black-frame','man-cave','office','living-room','size-guide','oak-frame','white-frame','unframed']
  .map(role=>({...reference,name:role+'.webp'}));
const recoveryMessage=files=>({type:'project:send',id:'b'.repeat(64),continuation:true,chatUrl:chat,
  stage:{index:3,id:'b'.repeat(64),marker:next,anchor:first,previousMarker:first,previousComplete:'SC_UPLOAD_BLOCKED: SHOPIFY'},
  prompt:next+'\nResume only Shopify. Generate nothing.',shopifyFiles:files});

test('Shopify recovery attaches eight original files and sends once with Context and pasted prompt',async()=>{
  for(const asAttachment of [false,true]){
    const f=fixture({asAttachment,appContext:true,assistantMarker:'SC_UPLOAD_BLOCKED: SHOPIFY'});
    const message=recoveryMessage(batch());
    assert.equal((await f.invoke({type:'project:shopify-ready',stage:message.stage})).ready,true);
    assert.equal((await f.invoke(message)).sent,true);
    assert.equal(f.sent.length,1);
    assert.equal(f.permits(),1);
    assert.equal((await f.invoke(message)).sent,false,'Cannot replay after the new user turn');
    assert.equal(f.sent.length,1);
  }
});

test('Shopify recovery rejects corrupt files, incomplete batch, foreign work and unsent drafts',async()=>{
  for(const mode of ['hash','missing','draft','foreign','existing-attachment']){
    const f=fixture({draft:mode==='draft'?'Keep my unsent draft':'',assistantMarker:'SC_UPLOAD_BLOCKED: SHOPIFY'});
    const files=batch();
    if(mode==='hash')files[7].sha256='0'.repeat(64);
    if(mode==='missing')files.pop();
    if(mode==='foreign')f.turns.push({getAttribute:()=> 'user',nextElementSibling:{innerText:'Manual work'}});
    if(mode==='existing-attachment')f.files.push({getAttribute:()=> 'Remove my-file.webp'});
    assert.equal((await f.invoke(recoveryMessage(files))).sent,false);
    assert.equal(f.sent.length,0);assert.equal(f.permits(),0);
    if(mode==='draft')assert.equal(f.editor.innerText,'Keep my unsent draft');
    if(mode==='hash'||mode==='missing')assert.equal(f.files.length,0,'Verify all bytes before touching the composer');
  }
});

test('a previous pre-Send failure can resume from the actual failed turn without accepting foreign work',async()=>{
  const f=fixture({assistantMarker:'SC_UPLOAD_BLOCKED: SHOPIFY'});
  const stage={anchor:first,previousMarker:'SC_UPLOAD_STAGE: '+'c'.repeat(64),
    previousMarkers:['SC_UPLOAD_STAGE: '+'c'.repeat(64),first]};
  const status=await f.invoke({type:'project:shopify-ready',stage});
  assert.equal(status.ready,true);assert.equal(status.marker,first);
  f.turns.push({getAttribute:()=> 'user',nextElementSibling:{innerText:'Manual intervening work'}});
  assert.equal((await f.invoke({type:'project:shopify-ready',stage})).ready,false);
});

test('generated completion requires an actual assistant image, not a marker or the original user attachment',async()=>{
  const generated='SC_ROOM_GENERATED: '+'a'.repeat(64);
  for(const returnedImage of [false,true]){
    const f=fixture({returnedImage,assistantMarker:generated});
    const state=await f.invoke({type:'project:room-state',marker:first,anchor:first,complete:generated});
    assert.equal(state.owned,true);assert.equal(state.complete,returnedImage);assert.equal(state.image,returnedImage);
  }
});

test('fourth prompt submits full text without any image attachment, including long pasted text and app Context',async()=>{
  const generated='SC_ROOM_GENERATED: '+'a'.repeat(64);
  for(const asAttachment of [false,true]){
    const f=fixture({asAttachment,appContext:true,assistantMarker:generated});
    const message={...recoveryMessage(undefined),prompt:next+'\nSTEP 2 — convert originals\nSTEP 3 — save Dropbox\nSTEP 4 — existing Shopify prompt',
      stage:{...recoveryMessage(undefined).stage,previousComplete:generated}};
    assert.equal((await f.invoke(message)).sent,true);
    assert.equal(f.sent.length,1);assert.equal(f.permits(),1);
    assert.equal(f.attached.length,0,'Fourth message must attach zero images');
    assert.equal((await f.invoke(message)).sent,false);
    assert.equal(f.sent.length,1);
  }
});
