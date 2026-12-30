const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {test}=require('node:test'),crypto=require('node:crypto');
const source=fs.readFileSync(path.join(__dirname,'../windows-upload-companion/composer.js'),'utf8');
const chat='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b-sc-mockups-uploads/c/01234567-0123-0123-0123-0123456789ab';
const first='SC_UPLOAD_STAGE: '+'a'.repeat(64),next='SC_UPLOAD_STAGE: '+'b'.repeat(64);
const done='SC_ROOM_SAVED: '+'a'.repeat(64);
const bytes=Buffer.from('synthetic reference'),reference={name:'original.webp',type:'image/webp',
  size:bytes.length,data:bytes.toString('base64'),sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
const uploadChat=chat,uploadNext=next;
function fixture({dialogs=[],ads=false,assignment='',missingPower=false,pickerLabel='',sticky=false,closeOnFocus=false,openAfterPermit=false,hiddenStage=false,focused=false,cards=[],asAttachment=false,draft='',intervene=false,generating=false,assistantMarker,appContext=false,returnedImage=true,
  hidden=false,zeroWidth=false,timestampRename=false,stageIndex=1,conversionDelay=0,replaceEditor=false,resetAfterPermit=false,conversionText=''}={}){
  const chat=ads?'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/c/01234567-0123-0123-0123-0123456789ab':uploadChat;
  const first=(ads?'SC_AD_STAGE: ':'SC_UPLOAD_STAGE: ')+'a'.repeat(64);
  const done=(ads?'SC_AD_GENERATED: ':'SC_ROOM_SAVED: ')+'a'.repeat(64);
  const next=!ads?uploadNext:stageIndex===3?'Sports Cave automatic ad job 01234567-0123-0123-0123-0123456789ab':'SC_AD_STAGE: '+'b'.repeat(64);
  assistantMarker??=done;
  const turns=[],files=[],sent=[],attached=[],pasted=[];
  let listener,now=0,permits=0,conversionAt=Infinity,expanded=false;
  const project=ads?chat.split('/c/')[0]+'/project':'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/project';
  const location={href:stageIndex===0?project:chat};
  const turn=(role,text)=>({getAttribute:()=>role,nextElementSibling:{innerText:text,
    contains:image=>image.inPrompt,
    compareDocumentPosition:image=>image.position>(role==='user'?1:3)?4:2,
    querySelector:selector=>selector.includes('img')&&(role!=='assistant'||returnedImage)?{naturalWidth:returnedImage==='loading'?0:1254}:null,
    querySelectorAll:()=>Array(8).fill({})}});
  // The original image and old generated-image strip can appear anywhere; only
  // the latest owned turn and its saved-file marker control advancement.
  if(stageIndex!==0)turns.push(turn('user',first+'\nPasted previous room instructions\n'+done),turn('assistant',assistantMarker));
  if(appContext)files.push({getAttribute:()=> 'Remove app context attachment'});
  const button={isConnected:true,get disabled(){return conversionAt!==Infinity;},getAttribute:()=>null,click(){
    sent.push(editor.innerText);
    turns.push(turn('user',editor.innerText),turn('assistant','Generating this room'));
    editor.innerText='';files.length=0;location.href=chat;
  }};
  let opened=0;
  function toggle(){if(expanded && sticky)return;expanded=!expanded;if(expanded)opened++;}
  const picker={innerText:pickerLabel,getAttribute:name=>name==='aria-controls'?'picker':String(expanded),
    focus(){if(closeOnFocus)expanded=false;},
    dispatchEvent(event){if(event.key==='Enter')toggle();},click:toggle};
  const power={getAttribute:()=> 'Power',focus(){},dispatchEvent(event){
    if(event.key==='Escape'&&!sticky&&!closeOnFocus)expanded=false;}};
  const menu={matches:()=>true,querySelectorAll:selector=>selector==='[role="menuitem"]'?(missingPower?[]:[power]):[{textContent:'5 of 6.'}]};
  const form={querySelector:()=>picker,querySelectorAll:selector=>selector.includes('send-button')?[button]:
    selector==='input[type="file"]'?[]:selector==='button'?files.map(file=>({getAttribute:()=>file.preview})):files};
  let editor={innerText:draft,matches:()=>stageIndex===0,closest:()=>form,focus(){document.activeElement=this;},
    dispatchEvent(event){
      if(event.clipboardData.image){
        for(const item of event.clipboardData.files){attached.push(item.name);files.push({getAttribute:()=> 'Remove '+item.name.replace('.webp',timestampRename && pasted.length ? '(20261212-011553).webp' : '(2).webp'),parentElement:{textContent:''}});}
      }else if(asAttachment){
        pasted.push(event.clipboardData.value);
        if(conversionDelay){this.innerText=event.clipboardData.value;conversionAt=now+conversionDelay;}
        else files.push({getAttribute:()=> 'Remove pasted text attachment'});
      }else this.innerText=event.clipboardData.value;
    }};
  let jumps=0;
  const document={hidden,documentElement:{clientWidth:zeroWidth?0:900},activeElement:null,hasFocus:()=>focused,querySelector(selector){
    if(selector.startsWith('[role="dialog"]'))return dialogs[0];
    if(hiddenStage && selector==='button[aria-label="Scroll to bottom"]')return {
      getClientRects:()=>[{}],click(){jumps++;turns.push(turn('user',next),turn('assistant',(ads?'SC_AD_GENERATED: ':'SC_ROOM_GENERATED: ')+'b'.repeat(64)));}};
    if(selector.includes('aria-expanded="true"') && expanded)return picker;
    if(selector.includes('stop-button'))return generating?{}:null;
    if(selector.includes('data-message-author-role'))return turns.length?{}:null;
    if(selector.startsWith('[role="textbox"]'))return editor;
    return null;
  },querySelectorAll(selector){
    if(selector.includes('aria-modal'))return dialogs;
    if(selector==='img[alt^="Generated image" i]')return cards;
    if(selector.includes('Select ChatGPT model'))return [picker];
    return selector.startsWith('h4')?turns:[];
  },createRange:()=>({selectNodeContents(){}}),getElementById:()=>expanded?menu:null,execCommand(_cmd,_ui,text){editor.innerText=text;return true;}};
  class Transfer{files=[];items={add:file=>{this.image=true;this.files.push(file);}};setData(_mime,value){this.value=value;}}
  const chrome={runtime:{id:'fixture',onMessage:{addListener:fn=>listener=fn},sendMessage:async()=>{
    permits++;
    if(openAfterPermit)expanded=true;
    if(intervene)turns.push(turn('user','Manual user work'));
    if(resetAfterPermit)editor.innerText='';
    return {ok:true};
  }}};
  vm.runInNewContext(source,{getComputedStyle:()=>({visibility:'visible'}),Node:{DOCUMENT_POSITION_FOLLOWING:4,DOCUMENT_POSITION_PRECEDING:2},chrome,location,document,window:{getSelection:()=>({removeAllRanges(){},addRange(){}})},atob,crypto:crypto.webcrypto,Uint8Array,
    DataTransfer:Transfer,File:class{constructor(_bytes,name){this.name=name;}},ClipboardEvent:class{constructor(_name,options){Object.assign(this,options);}},
    KeyboardEvent:class{constructor(_name,options){Object.assign(this,options);}},
    Date:{now:()=>now},setTimeout(callback,ms){now+=ms;
      if(now>=conversionAt){
        if(replaceEditor)editor={...editor};
        editor.innerText=conversionText;files.push({getAttribute:()=> 'Remove pasted text attachment'});conversionAt=Infinity;
      }
      queueMicrotask(callback);}});
  const invoke=message=>new Promise(resolve=>listener(message,{id:'fixture'},resolve));
  const marker=stageIndex===0?first:next;
  const stage={id:marker.slice(17),index:stageIndex,marker,anchor:first,previousMarker:first,previousComplete:done};
  const send=()=>invoke({type:'project:send',id:stage.id,stage,continuation:stageIndex!==0,chatUrl:chat,
    prompt:marker+'\n'+(assignment || (stageIndex<3?'Create one room image only.':'Continue the existing Shopify workflow only.')),reference:stageIndex<3?reference:undefined});
  return {send,invoke,sent,files,turns,get editor(){return editor;},attached,pasted,permits:()=>permits,opens:()=>opened,jumps:()=>jumps,location};
}

test('all four stages send exactly once when ChatGPT converts the paste after the initial check and replaces the editor',async()=>{
  for(const stageIndex of [0,1,2,3])for(const replaceEditor of [false,true])for(const resetAfterPermit of [false,true]){
    const f=fixture({stageIndex,asAttachment:true,conversionDelay:1800,replaceEditor,resetAfterPermit});
    const result=await f.send();
    assert.equal(result.sent,true,JSON.stringify({stageIndex,replaceEditor,reason:result.reason}));
    assert.equal(f.sent.length,1);assert.equal(f.permits(),1);
    assert.equal(f.sent[0],stageIndex===0?first:next);
    assert.equal(f.attached.length,stageIndex<3?1:0);
    assert.equal(f.pasted.length,1,'Never repaste the full prompt to repair its marker');
  }
});

test('a user edit during delayed conversion is retained without Send or a permit',async()=>{
  const f=fixture({asAttachment:true,conversionDelay:1800,replaceEditor:true,conversionText:'My new unsent instructions'});
  assert.equal((await f.send()).sent,false);
  assert.equal(f.editor.innerText,'My new unsent instructions');
  assert.equal(f.sent.length,0);assert.equal(f.permits(),0);assert.equal(f.pasted.length,1);
});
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

test('only settled explicit missing room failures enter Product Uploads review',async()=>{
  const generated='SC_ROOM_GENERATED: '+'a'.repeat(64);
  for(const [assistantMarker,returnedImage,generating,expected] of [
    ['Image provider refused.',false,false,'refusal'],
    ['Image generation failed.',false,false,'fault'],
    ['Image generation failed. The safety system blocked the input under public-figure. No image was returned.\nRequest ID: test',false,false,'refusal'],
    ['The input was blocked by the safety system.',false,false,'refusal'],
    ['The safety system blocked the input.',true,false,undefined],
    ['The safety system blocked the input.',false,true,undefined],
    ['The safety system checked the input.',false,false,undefined],
    ['Image provider refused.',true,false,undefined],
    ['Image generation failed.',false,true,undefined],
    ['SC_UPLOAD_BLOCKED: APPROVAL',false,false,undefined],
    ['Waiting for image',false,false,undefined]
  ]){
    const f=fixture({returnedImage,generating,assistantMarker});
    const state=await f.invoke({type:'project:room-state',marker:first,anchor:first,complete:generated});
    assert.equal(state.roomFailure,expected);
    assert.equal(state.complete,false);
  }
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

test('separate generated card must load between the current prompt and its final receipt',async()=>{
  const generated='SC_ROOM_GENERATED: '+'a'.repeat(64);
  for(const [card,expected] of [
    [{position:2,naturalWidth:1254},true],
    [{position:0,naturalWidth:1254},false],
    [{position:4,naturalWidth:1254},false],
    [{position:2,naturalWidth:0},false],
    [{position:2,naturalWidth:1254,inPrompt:true},false],
  ]){
    const f=fixture({cards:[card],returnedImage:false,assistantMarker:generated});
    const state=await f.invoke({type:'project:room-state',marker:first,anchor:first,complete:generated});
    assert.equal(state.complete,expected);
  }
});

test('ignore a non-editable next-room suggestion while preserving actual draft text',async()=>{
  for(const ads of [false,true]) for(const draft of ['', 'my draft']){
    const f=fixture({draft,ads});
    const widget={matches:selector=>selector.includes('ProseMirror-widget'),childNodes:[{nodeType:3,textContent:'Generate the next room'}]};
    f.editor.querySelector=()=>widget;
    f.editor.innerText='Generate the next room'+draft;
    f.editor.childNodes=[widget,{nodeType:3,textContent:draft}];
    assert.equal((await f.send()).sent,!draft);
    assert.equal(f.sent.length,draft?0:1);
  }
});

test('virtualized first turn requires a bound chat and the exact latest stage before text-only Send',async()=>{
  const f=fixture({stageIndex:3,asAttachment:true});
  f.turns[0].nextElementSibling.innerText=next;
  const probe={type:'project:room-state',marker:next,anchor:first,complete:done};
  assert.equal((await f.invoke(probe)).owned,false);
  assert.equal((await f.invoke({...probe,chatUrl:chat+'1'})).owned,false);
  assert.equal((await f.invoke({...probe,chatUrl:chat})).complete,true);
  const marker='SC_UPLOAD_STAGE: '+'c'.repeat(64);
  const stage={id:marker.slice(17),index:3,marker,anchor:first,previousMarker:next,previousComplete:done};
  const result=await f.invoke({type:'project:send',id:stage.id,stage,continuation:true,chatUrl:chat,
    prompt:marker+'\nContinue the existing Shopify workflow only.'});
  assert.equal(result.sent,true);
  assert.deepEqual(f.sent,[marker]);
  assert.equal(f.attached.length,0);
  assert.equal((await f.invoke({...probe,chatUrl:chat})).owned,false);
  assert.equal((await f.invoke({...probe,chatUrl:chat,marker})).sent,true);
});

test('Ads uses the same delayed-paste composer and requires both a fresh image and matching receipt',async()=>{
  for (const stageIndex of [0,1,2,3]){
    const f=fixture({ads:true,stageIndex,appContext:stageIndex===3,asAttachment:true,conversionDelay:1800,replaceEditor:true});
    assert.equal((await f.send()).sent,true);
    assert.equal(f.sent.length,1);
    assert.equal(f.attached.length,stageIndex===3?0:1);
    assert.match(f.sent[0],stageIndex===3?/^Sports Cave automatic ad job /:/^SC_AD_STAGE: /);
  }
  for(const fault of [{returnedImage:false},{generating:true},{assistantMarker:done},{draft:'user draft'},{intervene:true}]){
    const f=fixture({ads:true,...fault});
    assert.equal((await f.send()).sent,false);
    assert.equal(f.sent.length,0);
  }
});

test('timestamp rename after image verification allows all four turns to send exactly once',async()=>{
  for(const stageIndex of [0,1,2,3]){
    const f=fixture({stageIndex,timestampRename:true,asAttachment:true,conversionDelay:1800,
      replaceEditor:true,resetAfterPermit:true});
    const result=await f.send();
    assert.equal(result.sent,true,result.reason);
    assert.deepEqual(f.sent,[stageIndex===0?first:next]);
    assert.equal(f.attached.length,stageIndex===3?0:1);
    assert.equal(f.permits(),1);
    assert.equal(f.pasted.length,1);
  }
});

test('Uploads reveals a hidden room in the bound chat without a Send or synthetic completion',async()=>{
  const request={type:'project:room-state',chatUrl:chat,marker:next,anchor:first,
    complete:'SC_ROOM_GENERATED: '+'b'.repeat(64)};
  const f=fixture({hiddenStage:true});
  assert.equal((await f.invoke(request)).owned,false);
  assert.equal(f.jumps(),1);
  const verified=await f.invoke(request);
  assert.ok(verified.complete && verified.image);
  assert.equal(f.jumps(),1);
  assert.equal(f.permits(),0);
  assert.equal(f.sent.length,0);
  const missing=fixture({hiddenStage:true,returnedImage:false});
  await missing.invoke(request);
  assert.equal((await missing.invoke(request)).complete,false);
  for(const fault of [{draft:'keep'},{focused:true},{generating:true},{appContext:true}]){
    const blocked=fixture({hiddenStage:true,...fault});
    await blocked.invoke(request);
    assert.equal(blocked.jumps(),0);
  }
  const other=fixture({hiddenStage:true});
  for(const change of [{chatUrl:chat+'x'},{chatUrl:undefined},{complete:'bad'},{checkEditor:true},
      {complete:'SC_ROOM_GENERATED: '+'a'.repeat(64)},{anchor:'invalid'}]){
    await other.invoke({...request,...change});
    assert.equal(other.jumps(),0);
  }
});

test('a hidden upload receipt without loaded pixels may wake but never completes or sends',async()=>{
  const complete='SC_ROOM_GENERATED: '+'a'.repeat(64);
  const msg={type:'project:room-state',chatUrl:chat,marker:first,anchor:first,complete,probeRender:{}};
  for (const options of [{hidden:true},{zeroWidth:true}]) {
    const cards=[{naturalWidth:0,position:2}];
    const f=fixture({...options,assistantMarker:complete,returnedImage:'loading',cards});
    const waiting=await f.invoke(msg);
    assert.equal(waiting.wakeChat,true);
    assert.equal(waiting.complete,false);
    assert.equal(waiting.image,false);
    cards[0].naturalWidth=1254;
    const loaded=await f.invoke(msg);
    assert.ok(loaded.image && loaded.complete && !loaded.wakeChat);
    assert.equal(f.permits(),0);
  }
  for (const change of [{hidden:false},{focused:true},{draft:'mine'},{generating:true},{appContext:true},{dialogs:[{}]},
      {assistantMarker:'Other response'},{assistantMarker:'Image generation failed.'}]) {
    const f=fixture({hidden:true,assistantMarker:complete,returnedImage:false,...change});
    assert.ok(!(await f.invoke(msg)).wakeChat);
    assert.equal(f.permits(),0);
  }
  const later={...msg,marker:next,complete:'SC_ROOM_GENERATED: '+'b'.repeat(64),probeRender:{previous:first}};
  const f=fixture({zeroWidth:true,assistantMarker:complete});
  assert.equal((await f.invoke(later)).wakeChat,true);
  f.turns.push({getAttribute:()=> 'user',nextElementSibling:{innerText:'manual turn'}});
  assert.ok(!(await f.invoke(later)).wakeChat);
});

test('Ads reveals an unmounted latest turn, then requires independent receipt verification',async()=>{
  const marker='SC_AD_STAGE: '+'b'.repeat(64),anchor='SC_AD_STAGE: '+'a'.repeat(64);
  const message={type:'project:room-state',marker,anchor,complete:'SC_AD_GENERATED: '+'b'.repeat(64)};
  const f=fixture({ads:true,hiddenStage:true});
  const request={...message,chatUrl:f.location.href};
  assert.equal((await f.invoke(request)).owned,false);
  assert.equal(f.jumps(),1);
  assert.equal((await f.invoke(request)).complete,true);
  assert.equal(f.jumps(),1);
  assert.equal(f.permits(),0);assert.equal(f.sent.length,0);
  for(const fault of [{ads:false},{draft:'keep'},{focused:true},{generating:true}]){
    const blocked=fixture({ads:true,hiddenStage:true,...fault});
    await blocked.invoke({...message,chatUrl:blocked.location.href});
    assert.equal(blocked.jumps(),0);
  }
  const other=fixture({ads:true,hiddenStage:true});
  for(const change of [{chatUrl:chat},{chatUrl:undefined},{complete:'bad'},{checkEditor:true}]){
    await other.invoke({...request,...change});assert.equal(other.jumps(),0);
  }
});

test('Ads leaves the verified Astra Medium project picker closed',async()=>{
  const f=fixture({ads:true,stageIndex:0,pickerLabel:'6.3 Astra Medium',sticky:true});
  assert.equal((await f.send()).sent,true);
  assert.equal(f.opens(),0);
  assert.equal(f.permits(),1);
  assert.equal(f.sent.length,1);
  const other=fixture({stageIndex:0,pickerLabel:'6.3 Astra Medium'});
  assert.equal((await other.send()).sent,true);
  assert.equal(other.opens(),1);
});

test('Ads checks other models numerically and never reopens a picker closed by focus',async()=>{
  const f=fixture({ads:true,stageIndex:0,pickerLabel:'Other Medium',closeOnFocus:true});
  assert.equal((await f.send()).sent,true);
  assert.equal(f.opens(),1);
  assert.equal(f.sent.length,1);
});

test('Ads blocks an undismissed menu before attaching or requesting a permit',async()=>{
  const f=fixture({ads:true,stageIndex:0,sticky:true});
  const result=await f.send();
  assert.equal(result.sent,false);
  assert.match(result.reason,/model menu stayed open/);
  assert.deepEqual(f.attached,[]);
  assert.equal(f.permits(),0);
  assert.equal(f.sent.length,0);
});

test('Ads rechecks for an open menu after a send permit',async()=>{
  const f=fixture({ads:true,stageIndex:0,openAfterPermit:true});
  assert.equal((await f.send()).sent,false);
  assert.equal(f.permits(),1);
  assert.equal(f.sent.length,0);
});

test('staged Ads can use the current setting when the model menu lacks Power',async()=>{
  const f=fixture({ads:true,stageIndex:0,missingPower:true,asAttachment:true});
  assert.equal((await f.send()).sent,true);
  assert.equal(f.permits(),1);
  assert.equal(f.sent.length,1);
  const upload=fixture({stageIndex:0,missingPower:true,asAttachment:true});
  assert.equal((await upload.send()).sent,false);
  assert.equal(upload.permits(),0);
});

test('only the current exact unavailable marker is an alternative outcome for Ads',async()=>{
  const id='a'.repeat(64);
  for (const [assistantMarker,returnedImage,generating,ok] of [
    ['Provider message\nSC_AD_UNAVAILABLE: '+id,false,false,true],
    ['SC_AD_UNAVAILABLE: '+'b'.repeat(64),false,false,false],
    ['SC_AD_UNAVAILABLE: '+id,true,false,true],
    ['SC_AD_UNAVAILABLE: '+id,false,true,false],
    ['SC_AD_GENERATED: '+id+'\nSC_AD_UNAVAILABLE: '+id,false,false,false],
    ['SC_AD_UNAVAILABLE: '+id+'\nMore text',false,false,false],
  ]){
    const f=fixture({ads:true,assistantMarker,returnedImage,generating});
    const marker='SC_AD_STAGE: '+id;
    const result=await f.invoke({type:'project:room-state',marker,anchor:marker,complete:'SC_AD_GENERATED: '+id});
    assert.equal(Boolean(result.unavailable),ok);
    assert.equal(result.complete,false);
  }
});

test('Ads attached brief keeps the assignment visible with the exact receipt',async()=>{
  const assignment='Companion message 1/4. Print copy. Hallway. Footer: Only 100.';
  const f=fixture({ads:true,stageIndex:0,asAttachment:true,assignment,replaceEditor:true,conversionDelay:1800});
  assert.equal((await f.send()).sent,true);
  assert.deepEqual(f.sent,['SC_AD_STAGE: '+'a'.repeat(64)+'\nRead the attached brief. '+assignment]);
  assert.equal(f.permits(),1);
});

test('Ads requires a clear editor but ignores hidden dialog shells',async()=>{
  const id='a'.repeat(64),marker='SC_AD_STAGE: '+id;
  for(const [visible,draft,expected] of [[false,'',true],[false,'text',false],[true,'',false]]){
    const f=fixture({ads:true,draft,dialogs:[{getClientRects:()=>visible?[{}]:[]}],assistantMarker:'SC_AD_GENERATED: '+id});
    const result=await f.invoke({type:'project:room-state',marker,anchor:marker,complete:'SC_AD_GENERATED: '+id,checkEditor:true});
    assert.equal(result.editorClear,expected);
  }
});

test('Ads detects a refusal only on the finished, owned image turn',async()=>{
  const id='a'.repeat(64), marker='SC_AD_STAGE: '+id, done='SC_AD_GENERATED: '+id;
  const unavailable='\nSC_AD_UNAVAILABLE: '+id;
  for(const [assistantMarker,returnedImage,generating,expected] of [
    ['SC_AD_BLOCKED: moderation_blocked',false,false,true],
    ['Rejected'+unavailable,false,false,true],
    ['I rejected this cover because the footer is wrong.'+unavailable,true,false,true],
    ['The image tool rejected this request.'+unavailable,false,false,true],
    ['This request violates our content policies.',false,false,true],
    ['The image was rejected during review.'+unavailable,true,false,true],
    ['The corrected cover still changes the original signatures and collector medallion. Image 1 cannot be approved for export.'+unavailable,true,false,true],
    ['The lettering is still different.'+unavailable,true,false,true],
    ['The lettering is still different.'+unavailable,true,true,false],
    ['The lettering is still different.\nSC_AD_UNAVAILABLE: '+'b'.repeat(64),true,false,false],
    ['The lettering is still different.'+unavailable,false,false,false],
    ['The lettering is still different.\n'+done,true,false,false],
    ['The original could not be verified'+unavailable,false,false,false],
    ['Tool timed out'+unavailable,false,false,false],
    ['Image blocked'+unavailable,false,true,false],
    ['Image blocked\nSC_AD_UNAVAILABLE: '+'b'.repeat(64),false,false,false],
    ['Image blocked earlier\n'+done,true,false,false],
    ['Image blocked earlier but recovered',true,false,false],
    ['Network request rejected by browser'+unavailable,false,false,false],
  ]){
    const f=fixture({ads:true,assistantMarker,returnedImage,generating});
    const state=await f.invoke({type:'project:room-state',marker,anchor:marker,complete:done});
    assert.equal(Boolean(state.providerRejected),expected,assistantMarker);
    if(expected){
      assert.equal(state.unavailable,true);
      const refresh=await f.invoke({type:'project:room-state',marker,anchor:marker,complete:done,detectRejection:false});
      assert.equal(Boolean(refresh.providerRejected),false);
    }
  }
});

test('prepared Ads resume requires the matching reference, brief and unmodified assignment through permit',async()=>{
  for(const variant of ['valid','text','file','brief','intervene','overlay','orphan','edited-orphan','visible-orphan']){
    const f=fixture({ads:true,intervene:variant==='intervene',openAfterPermit:variant==='overlay',
      dialogs:[{getClientRects:()=>variant==='visible-orphan'?[{}]:[]}]});
    const id='b'.repeat(64),marker='SC_AD_STAGE: '+id,anchor='SC_AD_STAGE: '+'a'.repeat(64);
    const stage={id,marker,index:1,anchor,previousMarker:anchor,previousComplete:'SC_AD_GENERATED: '+'a'.repeat(64)};
    const assignment='Companion message 2/4. Generate ONLY image 2 in this turn.';
    if(!variant.endsWith('orphan'))f.files.push({getAttribute:()=>variant==='file'?'Remove different.webp':'Remove original(1).webp'},
      {getAttribute:()=> 'Remove pasted text attachment',preview:(variant==='brief'?anchor:marker)+' C...'});
    f.editor.innerText=marker+'\n\nRead the attached brief. '+assignment+(['text','edited-orphan'].includes(variant)?' manual':'');
    const result=await f.invoke({type:'project:send',id,stage,preparedCheck:true,continuation:true,
      chatUrl:f.location.href,reference,prompt:marker+'\n'+assignment+'\nFrozen brief'});
    if(variant==='orphan'){
      assert.equal(result.sent,true,result.reason);assert.deepEqual(f.attached,['original.webp']);
      assert.equal(f.sent.length,1);assert.equal(f.permits(),1);continue;
    }
    assert.equal(result.sent,variant==='valid',variant+' '+result.reason);
    assert.equal(f.sent.length,variant==='valid'?1:0);assert.equal(f.pasted.length,0);
    if(['text','file','brief','visible-orphan','edited-orphan'].includes(variant))assert.equal(f.permits(),0);
  }
});
