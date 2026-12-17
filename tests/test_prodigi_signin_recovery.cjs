'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const read=name=>fs.readFileSync(path.join(__dirname,'../windows-upload-companion/',name),'utf8');
const order='https://dashboard.prodigi.com/orders/99/detail';
const login='https://dashboard.prodigi.com/login?redirect=%2Forders%2F99%2Fdetail';
const wait={key:'prodigi_prepare:1',kind:'product',id:'w'.repeat(32),order_url:order,login_url:login,mode:'unused'};
const plan={kind:'product',environment:'live',order_id:'99',item_id:'88',order_url:order,key:'product:prodigi_prepare:1',
 token:'a'.repeat(43),sha256:'b'.repeat(64),sku:'GLOBAL-CFP-A2',colour:'Natural',reference:'#SC1'};
function worker(url=login){
 const saved={staffQueueCredential:'p'.repeat(43),ordersWorkerTabs:{[order]:9}},calls=[],actions=[],listeners=[];
 const tabs=new Map([[9,{id:9,url}]]);let next=10;
 const state={waits:[{...wait}],automatic:true,incident:'incident'};
 const chrome={storage:{local:{get:async()=>saved,set:async value=>Object.assign(saved,value),remove:async key=>{delete saved[key];}}},
  runtime:{id:'extension',onMessage:{addListener:fn=>listeners.push(fn)},onStartup:{addListener(){}},onInstalled:{addListener(){}}},
  action:{setBadgeText:async v=>actions.push(['badge',v.text]),setTitle:async()=>{},setBadgeBackgroundColor:async()=>{}},
  alarms:{get:async()=>({}),create:async()=>{},onAlarm:{addListener(){}}},
  tabs:{get:async id=>{if(!tabs.has(id))throw Error('closed');return {...tabs.get(id)};},
   create:async options=>{const tab={id:next++,url:options.url};tabs.set(tab.id,tab);actions.push(['create',options.url]);return tab;},
   update:async(id,options)=>{actions.push(['update',id,options]);if(options.url)tabs.get(id).url=options.url;return tabs.get(id);},
   reload:async()=>assert.fail('No reload during sign-in'),
   sendMessage:async(id,message,options)=>{actions.push(['message',id,message.type]);
    if(message.type==='prodigi:ready')return {ready:true};
    if(message.type==='prodigi:signin:notice')return {step:'email'};
    if(message.type==='prodigi:signin:fill'){assert.equal(options.frameId,0);assert.equal(message.password,'synthetic-password-only');return {submitted:true};}
    throw Error('Unexpected supplier message');}}};
 const context=vm.createContext({chrome,URL,AbortSignal,Date,setTimeout,clearTimeout,setInterval,clearInterval,
  osOrigin:'https://sports-cave-image-factory.onrender.com',
  fetch:async(url,options)=>{const data=JSON.parse(options.body);calls.push({url,data});
   if(data.action==='pending')return {ok:true,json:async()=>({...state,waits:state.waits.map(w=>({...w}))})};
   if(data.action==='credentials'){state.automatic=false;return {ok:true,json:async()=>({available:true,username:'hello@sportscave.com.au',password:'synthetic-password-only'})};}
   if(data.action==='wait')return {ok:true,json:async()=>({status:'waiting',wait})};
   if(data.action==='resume'){state.waits=state.waits.filter(w=>w.id!==data.id);return {ok:true,json:async()=>({status:'resumed'})};}
   return {ok:true,json:async()=>({enabled:true,job:null,browser:null})};}});
 vm.runInContext(read('prodigi-browser.js'),context);vm.runInContext(read('prodigi-signin.js'),context);
 context.plan={...plan};return {context,saved,calls,actions,tabs,state,listeners,chrome};
}
for(const mode of ['product','signin','unrelated','wrong-order','incognito','extra-tab','blocked','wrong-window']){
 test('missing current Edge window: '+mode,async()=>{
  const w=worker();w.tabs.clear();
  let creates=0;
  w.chrome.tabs.create=async()=>{throw Error(mode==='unrelated'?'Denied':'No current window');};
  w.chrome.windows={create:async options=>{
    creates++;
    assert.deepEqual({...options},{url:order,type:'normal',focused:false,incognito:false});
    if(mode==='blocked')throw Error('Window unavailable');
    const tab={id:20,windowId:mode==='wrong-window'?43:42,pendingUrl:mode==='wrong-order'?order.replace('/99/','/88/'):order};
    w.tabs.set(tab.id,{...tab,url:order});
    return {id:42,incognito:mode==='incognito',tabs:mode==='extra-tab'?[tab,{id:21}]:[tab]};
  }};
  w.context.wait=wait;
  const open=()=>vm.runInContext(mode==='signin'?'prodigiSigninOwnedTab(wait)':'prodigiWorkerTab(plan)',w.context);
  if(['product','signin'].includes(mode)){
    assert.equal((await open()).id,20);
    assert.equal((await open()).id,20);
    assert.equal(w.saved.ordersWorkerTabs[order],20);
  }else{
    await assert.rejects(open(),mode==='unrelated'?/Denied/:mode==='blocked'?/worker window unavailable/:/verify the new/);
    assert.equal(w.saved.ordersWorkerTabs[order],9);
  }
  assert.equal(creates,mode==='unrelated'?0:1);
  assert.deepEqual(w.actions,[]);assert.deepEqual(w.calls,[]);
 });
}
test('expired authentication becomes a durable wait without finishing or clicking the supplier',async()=>{
 const w=worker();const result=await vm.runInContext('prodigiBrowserRun(plan)',w.context);
 assert.equal(result.status,'Waiting for Prodigi sign-in');assert(!w.saved.ordersBrowserPending);
 assert.deepEqual(w.calls.map(c=>c.data.action),['wait']);
 assert(!w.actions.some(a=>a[0]==='message'));
});
test('library JWT expiry navigates only the owned exact order to pinned login',async()=>{
 const w=worker(order);
 assert.equal(await vm.runInContext("prodigiSigninNeeded(plan,Error('Prodigi image library authentication expired before image selection.'))",w.context),true);
 await vm.runInContext('prodigiPauseForSignin(plan)',w.context);
 assert.equal(w.tabs.get(9).url,login);
 assert.deepEqual(w.actions.filter(a=>a[0]==='update').map(a=>a[1]),[9]);
});
test('failed wait acknowledgement retains the sign-in outbox over worker restart',async()=>{
 const w=worker();w.context.fetch=async()=>{throw Error('offline');};
 await assert.rejects(vm.runInContext('prodigiBrowserRun(plan)',w.context),/offline/);
 assert.equal(w.saved.ordersBrowserPending.ordersSignInDetected,true);
 assert.equal(w.saved.ordersBrowserPending.token,plan.token);
});
test('a retired sign-in outbox is released without navigation or another supplier action',async()=>{
 const w=worker();w.context.fetch=async()=>({ok:true,json:async()=>({status:'retired'})});
 const result=await vm.runInContext('prodigiPauseForSignin(plan)',w.context);
 assert.equal(result.status,'Handoff unavailable');assert(!w.saved.ordersBrowserPending);
 assert.equal(w.actions.length,0);
});
test('saved password enters only the top-frame pinned login and is absent from persistent state and requests',async()=>{
 const w=worker();await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending','credentials']);
 assert.equal(w.actions.filter(a=>a[2]==='prodigi:signin:fill').length,1);
 assert(!JSON.stringify(w.saved).includes('synthetic-password-only'));
 assert(!JSON.stringify(w.calls).includes('synthetic-password-only'));
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.equal(w.calls.filter(c=>c.data.action==='credentials').length,1);
 assert.equal(w.actions.filter(a=>a[0]==='update'&&a[2].active).length,1);
});
test('a redirect changed during credential retrieval receives no password',async()=>{
 const w=worker(),fetch=w.context.fetch;
 w.context.fetch=async(url,opts)=>{const result=await fetch(url,opts);if(JSON.parse(opts.body).action==='credentials')w.tabs.get(9).url='https://evil.example/login';return result;};
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert(!w.actions.some(a=>a[2]==='prodigi:signin:fill'));
});
test('manual sign-in resumes the original wait and clears the alert on the next poll',async()=>{
 const w=worker(order);await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending','resume']);
 assert.equal(w.calls[1].data.id,wait.id);
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert(!w.saved.ordersSigninAlert);assert(w.actions.some(a=>a[0]==='badge'&&a[1]===''));
});
test('a ready signed-in page wakes sibling login tabs without issuing supplier authority',async()=>{
 const w=worker();w.saved.ordersSigninReady=Date.now();
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.equal(w.tabs.get(9).url,order);assert.deepEqual(w.calls.map(c=>c.data.action),['pending']);
});
test('foreign and closed tabs are preserved while a fresh worker-owned order tab recovers',async()=>{
 for(const closed of [false,true]){
  const w=worker('https://example.invalid/user-page');if(closed)w.tabs.delete(9);
  await vm.runInContext('prodigiSigninRecover()',w.context);
  assert.equal(w.saved.ordersWorkerTabs[order],10);
  if(!closed)assert.equal(w.tabs.get(9).url,'https://example.invalid/user-page');
  assert(w.actions.some(a=>a[0]==='create'&&a[1]===order));
 }
});
test('pending navigation to login is never mistaken for completed sign-in',async()=>{
 const w=worker(order);w.tabs.get(9).pendingUrl=login;
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert(!w.calls.some(c=>c.data.action==='resume'));
});
test('extension reload restores a missing order receiver using a fresh owned tab',async()=>{
 const w=worker(order);w.chrome.tabs.sendMessage=async()=>{throw Error('Receiving end does not exist');};
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert(w.actions.some(a=>a[0]==='create'&&a[1]===order));
 assert.equal(w.tabs.get(9).url,order);assert.equal(w.saved.ordersWorkerTabs[order],10);
});

test('an older receiver reporting not ready gets a throttled fresh context without supplier authority',async()=>{
 const w=worker(order);w.chrome.tabs.sendMessage=async()=>({ready:false});
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.equal(w.saved.ordersWorkerTabs[order],10);
 assert.equal(w.tabs.get(9).url,order);
 assert.equal(w.actions.filter(a=>a[0]==='create').length,1);
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending']);
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.equal(w.actions.filter(a=>a[0]==='create').length,1);
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending','pending']);
 w.chrome.tabs.sendMessage=async(id,message)=>{assert.equal(id,10);assert.equal(message.type,'prodigi:ready');return {ready:true};};
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.equal(w.calls.at(-1).data.action,'resume');
 assert(!w.actions.some(a=>a[0]==='update'&&a[2].url));
});
test('authentication loss breaks a hung supplier message without another supplier action',async()=>{
 const w=worker(order);w.chrome.tabs.sendMessage=async()=>new Promise(()=>{});
 w.context.tab={id:9};const pending=vm.runInContext("prodigiSigninHandoff(plan,tab,{type:'prodigi:product'})",w.context);
 w.tabs.get(9).url=login;
 await assert.rejects(pending,e=>e.code==='PRODIGI_SIGNIN_REQUIRED');
 assert(!w.actions.some(a=>a[0]==='create'||a[0]==='update'));
});

for(const changed of [false,true])test('product permit requires the active owned tab, ownership changed '+changed,async()=>{
 const w=worker(order);
 vm.runInContext("prodigiBrowserTransfer={plan,tab:9,stage:'product-select'}",w.context);
 if(changed)w.saved.ordersWorkerTabs[order]=10;
 w.context.fetch=async()=>{w.actions.push(['permit']);return {ok:true,json:async()=>({permitted:true})};};
 const result=await new Promise(resolve=>w.listeners[0]({type:'prodigi:permit',sha256:plan.sha256},
   {frameId:0,tab:{id:9},url:order},resolve));
 if(changed){assert.equal(result.error,true);assert.equal(w.actions.length,0);}
 else{
   assert.equal(result.permitted,true);
   assert.deepEqual(w.actions.map(a=>a[0]),['update','permit']);
   assert.equal(w.actions[0][2].active,true);
 }
});

test('a frozen tab after Select hands off once to independent readback',async()=>{
 const w=worker(order);let clock=0,inspect,sends=0,cleared=0;
 w.context.Date={now:()=>clock};w.context.setInterval=fn=>{inspect=fn;return 1;};
 w.context.clearInterval=()=>cleared++;
 w.chrome.tabs.sendMessage=async()=>{sends++;return new Promise(()=>{});};
 vm.runInContext("prodigiBrowserTransfer={plan,tab:9,stage:'product-select'}",w.context);
 w.context.tab={id:9};
 const pending=vm.runInContext("prodigiSigninHandoff(plan,tab,{type:'prodigi:product'})",w.context);
 const rejected=assert.rejects(pending,e=>e.prodigiStage==='product-readback'&&/interrupted/.test(e.message));
 await new Promise(setImmediate);
 const tick=async ms=>{clock=ms;inspect();await new Promise(setImmediate);};
 await tick(0);await tick(30000);
 assert.equal(cleared,0);
 w.listeners[0]({type:'prodigi:progress',stage:'product-readback'},{frameId:0,tab:{id:9},url:order},()=>{});
 await tick(31000);await tick(50999);assert.equal(cleared,0);
 await tick(51000);await rejected;
 assert.equal(cleared,1);assert.equal(sends,1);
 assert.equal(w.actions.filter(a=>a[0]==='update').length,0);
});

test('a stalled product permit wakes its own tab once and retains selection progress',async()=>{
 const w=worker(order);let clock=0,inspect,sends=0;
 w.context.Date={now:()=>clock};w.context.setInterval=fn=>{inspect=fn;return 1;};
 w.context.clearInterval=()=>{};
 w.chrome.tabs.sendMessage=async()=>{sends++;return new Promise(()=>{});};
 vm.runInContext("prodigiBrowserTransfer={plan,tab:9,stage:'product'}",w.context);
 w.context.tab={id:9};
 const pending=vm.runInContext("prodigiSigninHandoff(plan,tab,{type:'prodigi:product'})",w.context);
 const rejected=assert.rejects(pending,e=>e.prodigiStage==='product-readback'&&/interrupted/.test(e.message));
 await new Promise(setImmediate);
 const tick=async ms=>{clock=ms;inspect();await new Promise(setImmediate);};
 const progress=stage=>w.listeners[0]({type:'prodigi:progress',stage},{frameId:0,tab:{id:9},url:order},()=>{});
 progress('product-select');await tick(0);await tick(60000);await tick(90000);
 assert.equal(w.actions.filter(a=>a[0]==='update').length,1);
 progress('product-readback');await tick(900001);await rejected;
 assert.equal(sends,1);
});

test('a frozen content timer wakes once and reports the real uploaded stage after the page upload deadline',async()=>{
 const w=worker(order);let clock=0,inspect,cleared=0;
 w.context.Date={now:()=>clock};w.context.setInterval=fn=>{inspect=fn;return 1;};
 w.context.clearInterval=()=>{cleared++;};
 w.chrome.tabs.sendMessage=async()=>new Promise(()=>{});
 vm.runInContext("prodigiBrowserTransfer={plan,tab:9,stage:'uploaded'}",w.context);
 w.context.tab={id:9};
 const pending=vm.runInContext("prodigiSigninHandoff(plan,tab,{type:'prodigi:upload'})",w.context);
 const rejected=assert.rejects(pending,e=>e.prodigiStage==='uploaded'&&/processing stopped responding before Save/.test(e.message));
 await new Promise(setImmediate); // The owned-window check precedes the message watchdog.
 const tick=async ms=>{clock=ms;inspect();await new Promise(setImmediate);};
 await tick(0);await tick(60000);await tick(90000);
 assert.equal(w.actions.filter(a=>a[0]==='update').length,1);
 assert(!w.actions.some(a=>a[0]==='create'||a[0]==='message'));
 await tick(180000);assert.equal(cleared,0);
 await tick(600000);assert.equal(cleared,0);
 await tick(660000);await rejected;assert.equal(cleared,1);
});

test('navigation during a hung upload is distinct from an unchanged response interruption',async()=>{
 const w=worker(order);let inspect;
 w.context.setInterval=fn=>{inspect=fn;return 1;};w.context.clearInterval=()=>{};
 w.chrome.tabs.sendMessage=async()=>new Promise(()=>{});w.context.tab={id:9};
 const pending=vm.runInContext("prodigiSigninHandoff(plan,tab,{type:'prodigi:upload'})",w.context);
 await new Promise(setImmediate);
 w.tabs.get(9).url='https://dashboard.prodigi.com/orders/other/detail';
 const rejected=assert.rejects(pending,/order page changed during the supplier action/);
 inspect();await rejected;assert(!w.actions.some(a=>a[0]==='update'));
});

test('a minimized owned window is restored before a supplier handoff is sent',async()=>{
 const w=worker(order);w.context.tab={id:9};w.tabs.get(9).windowId=7;
 w.chrome.windows={get:async()=>({state:'minimized'}),update:async(id,options)=>w.actions.push(['window',id,options])};
 w.chrome.tabs.sendMessage=async()=>{w.actions.push(['message']);return {stage:'product-readback'};};
 await vm.runInContext("prodigiSigninHandoff(plan,tab,{type:'prodigi:product'})",w.context);
 const restored=w.actions.findIndex(a=>a[0]==='window'),sent=w.actions.findIndex(a=>a[0]==='message');
 assert(restored>=0&&sent>restored);assert.equal(w.actions[restored][2].focused,false);
});
test('a supplier verification page is preserved for manual completion without another login tab',async()=>{
 const w=worker('https://dashboard.prodigi.com/login/verification');
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert(!w.actions.some(a=>a[0]==='create'||a[0]==='update'||a[0]==='message'));
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending']);
});
test('malformed destinations stop before tabs or credentials are touched',async()=>{
 const w=worker();w.state.waits[0].order_url='https://evil.example/orders/99/detail';
 await assert.rejects(vm.runInContext('prodigiSigninRecover()',w.context),/Invalid Prodigi/);
 assert.equal(w.actions.length,0);assert.equal(w.calls.length,1);
});
test('a sign-in service outage does not cancel an independent Orders tick',async()=>{
 const w=worker();w.context.prodigiSigninRecover=async()=>{throw Error('unavailable');};
 vm.runInContext(read('orders-queue.js'),w.context);
 assert.equal(await vm.runInContext('ordersQueueTick()',w.context),true);
 assert(w.calls.some(c=>c.url.endsWith('/tick')));
});
test('a pending login allows preparation polls while deferring additional supplier browser claims',async()=>{
 const w=worker();w.context.prodigiSigninRecover=async()=>({waiting:true});
 const original=w.context.fetch;let header;
 w.context.fetch=async(url,options)=>{if(url.endsWith('/tick'))header=options.headers['X-Sports-Cave-Orders-Signin-Waiting'];return original(url,options);};
 vm.runInContext(read('orders-queue.js'),w.context);
 assert.equal(await vm.runInContext('ordersQueueTick()',w.context),true);assert.equal(header,'1');
});
test('reload drains a sign-in outbox through pause, never an interrupted finish',async()=>{
 const w=worker();w.saved.ordersBrowserPending={...plan,ordersSignInDetected:true};
 w.context.prodigiSigninRecover=async()=>{};w.context.prodigiPauseForSignin=async()=>{delete w.saved.ordersBrowserPending;return{status:'Waiting for Prodigi sign-in'};};
 w.context.prodigiResumeCompletion=async()=>assert.fail('No finish for a waiting login');
 vm.runInContext(read('orders-queue.js'),w.context);
 assert.equal(await vm.runInContext('ordersQueueTick()',w.context),true);
 assert(!w.saved.ordersBrowserPending);
});
function page({step='email',account='hello@sportscave.com.au',url=login,manualPassword='',formAction=null,duplicate=false,mfa=false}={}){
 const actions=[],listeners=[];let phase=step;
 class Input {constructor(type){this.type=type;this.id=type;this.name=type;this._value=type==='password'?manualPassword:'';this.disabled=false;this.form=form;}
  get value(){return this._value;}set value(v){this._value=v;}getClientRects(){return [{}];}dispatchEvent(){} }
 const button={disabled:false,textContent:'Continue',getClientRects:()=>[{}],click(){actions.push(phase);phase=phase==='email'?'password':'submitted';}};
 const form={target:'',getAttribute:()=>formAction,querySelectorAll:()=>[button]};
 const inputEmail=new Input('email'),inputPassword=new Input('password');
 const main={get innerText(){return mfa?'Enter verification code':phase==='email'?'Log in or register':`Welcome back, Nathan! ${account}`;},
  querySelectorAll(selector){if(selector==='input'){const field=phase==='email'?inputEmail:inputPassword;return duplicate?[field,field]:[field];}
   if(selector==='[title]')return [{getAttribute:()=>account}];return [];} };
 const banner={style:{},setAttribute(){}};
 const window={};window.top=window;
 const context=vm.createContext({window,URL,location:new URL(url),HTMLInputElement:Input,Event:class{},Date,
  setTimeout:fn=>{queueMicrotask(fn);return 1;},setInterval:()=>1,clearInterval(){},
  document:{querySelector:selector=>selector==='main'?main:null,getElementById:()=>null,createElement:()=>banner,body:{appendChild(){}}},
  chrome:{runtime:{id:'extension',onMessage:{addListener:fn=>listeners.push(fn)},sendMessage:async()=>{}}}});
 vm.runInContext(read('prodigi-signin-page.js'),context);
 const invoke=message=>new Promise(resolve=>{const keep=listeners[0](message,{id:'extension'},resolve);if(!keep)resolve(undefined);});
 const fill=()=>invoke({type:'prodigi:signin:fill',order_url:order,username:'hello@sportscave.com.au',password:'synthetic-password-only'});
 return {fill,invoke,actions,inputEmail,inputPassword,banner};
}
test('actual two-step Prodigi form uses the saved email then password exactly once',async()=>{
 const p=page();assert.equal((await p.fill()).submitted,true);
 assert.deepEqual(p.actions,['email','password']);assert.equal(p.inputEmail.value,'hello@sportscave.com.au');
 assert.equal((await p.fill()).submitted,false);assert.deepEqual(p.actions,['email','password']);
});
for(const options of [{step:'password',account:'other@example.invalid'},{mfa:true},{duplicate:true},{formAction:'https://evil.example/login'},
 {formAction:'/register'},{url:login+'&redirect=%2Forders%2Fother%2Fdetail'},{step:'password',manualPassword:'typed-by-user'}])
 test('changed/manual login form never receives or submits saved password: '+JSON.stringify(options),async()=>{
  const p=page(options);await p.fill();assert.deepEqual(p.actions,[]);
  assert.equal(p.inputPassword.value,options.manualPassword||'');
 });
test('password step for the exact existing account is supported without another email submit',async()=>{
 const p=page({step:'password'});assert.equal((await p.fill()).submitted,true);assert.deepEqual(p.actions,['password']);
});


test('manual sign-in in a minimized owned window wakes before readiness and resumes without supplier actions',async()=>{
 const w=worker(order);w.tabs.get(9).windowId=7;let restored=false;
 w.chrome.windows={get:async()=>({state:'minimized'}),update:async(id,options)=>{restored=true;w.actions.push(['window',id,options]);}};
 w.chrome.tabs.sendMessage=async(id,message)=>{assert(restored);assert.equal(message.type,'prodigi:ready');return {ready:true};};
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending','resume']);
 const window=w.actions.find(a=>a[0]==='window');assert.equal(window[1],7);assert.equal(window[2].focused,false);
 assert(!w.actions.some(a=>a[0]==='create'));assert.equal(w.state.waits.length,0);
});

test('sign-in wake refuses changed tab ownership without resuming or creating a replacement',async()=>{
 const w=worker(order);let reads=0;const get=w.chrome.tabs.get;
 w.chrome.tabs.get=async id=>{if(++reads===2)w.saved.ordersWorkerTabs[order]=11;return get(id);};
 await vm.runInContext('prodigiSigninRecover()',w.context);
 assert.deepEqual(w.calls.map(c=>c.data.action),['pending']);
 assert(!w.actions.some(a=>['create','update','message'].includes(a[0])));
});

test('Spark checks only a fresh owned challenge once and never sends the code to Sports Cave',async()=>{
 const w=worker();
 await vm.runInContext('prodigiSigninRecover()',w.context);
 const messages=[],requests=[];
 w.chrome.runtime.connectNative=name=>{
   assert.equal(name,'au.com.sportscave.prodigi');
   let reply;
   return {onDisconnect:{addListener(){}},onMessage:{addListener(fn){reply=fn;}},
     postMessage(data){requests.push(data);reply({code:'012345'});},disconnect(){}};
 };
 w.chrome.tabs.sendMessage=async(id,message,options)=>{
   if(message.type==='prodigi:signin:notice')return {step:'verification'};
   messages.push({id,message,options});
 };
 for(let i=0;i<2;i++)await vm.runInContext('prodigiSigninRecover()',w.context);
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(requests.length,1);assert.deepEqual(Object.keys(requests[0]),['since']);
 assert.equal(messages.length,1);assert.equal(messages[0].message.code,'012345');
 assert.equal(messages[0].id,9);assert.equal(messages[0].options.frameId,0);
 assert(!JSON.stringify([w.calls,w.saved]).includes('012345'));
});
test('a stale or manually initiated verification never opens Spark',async()=>{
 const w=worker();w.state.automatic=false;
 w.chrome.tabs.sendMessage=async()=>({step:'verification'});
 let calls=0;w.chrome.runtime.connectNative=()=>{calls++;};
 for(const start of [undefined,{id:wait.id,tab:9,at:Date.now()-190000},{id:wait.id,tab:8,at:Date.now()}]){
   w.saved.ordersSparkStart=start;
   await vm.runInContext('prodigiSigninRecover()',w.context);
 }
 assert.equal(calls,0);
});
test('ownership change during Spark lookup prevents delivery',async()=>{
 const w=worker();w.context.wait=wait;
 w.chrome.runtime.connectNative=()=>{
   let reply;
   return {onDisconnect:{addListener(){}},onMessage:{addListener(fn){reply=fn;}},
     postMessage(){w.saved.ordersWorkerTabs[order]=10;reply({code:'012345'});},disconnect(){}};
 };
 await vm.runInContext('prodigiSparkVerify(wait,{id:9,url:wait.login_url},Date.now())',w.context);
 assert(!w.actions.some(a=>a[0]==='message'));
});
test('Prodigi verification submits once, never overwrites input or fills a different account',async()=>{
 for(const option of ['valid','manual','foreign','redirect','captcha','split']){
   const listeners=[],actions=[];
   class Field{
     constructor(){this.type='text';this.autocomplete='one-time-code';this.form=form;this.v=option==='manual'?'2':'';}
     get value(){return this.v;}set value(v){this.v=v;}getClientRects(){return [{}];}dispatchEvent(){}
   }
   const form={getAttribute:()=>option==='redirect'?'/elsewhere':null,querySelectorAll:()=>[button]};
   const button={form,textContent:'Verify',getClientRects:()=>[{}],hasAttribute:()=>false,click:()=>actions.push('verify')};
   const fields=Array.from({length:option==='split'?6:1},()=>new Field());
   const main={innerText:'Enter verification code '+(option==='foreign'?'other@example.com':'hello@sportscave.com.au'),querySelectorAll:()=>fields};
   const window={};window.top=window;
   const context=vm.createContext({window,location:new URL(login),URL,HTMLInputElement:Field,Event:class{},
    setTimeout:fn=>queueMicrotask(fn),document:{querySelector:s=>s==='main'?main:option==='captcha'?{}:null},
    chrome:{runtime:{id:'extension',onMessage:{addListener:fn=>listeners.push(fn)}}}});
   vm.runInContext(read('prodigi-signin-page.js'),context);
   const invoke=()=>new Promise(resolve=>listeners[0]({type:'prodigi:signin:verify',order_url:order,code:'012345'},{id:'extension'},resolve));
   await invoke();await invoke();
   const valid=['valid','split'].includes(option);
   assert.equal(actions.length,valid?1:0);
   assert.equal(fields.map(f=>f.value).join(''),valid?'012345':option==='manual'?'2':'');
 }
});
