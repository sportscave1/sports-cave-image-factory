'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const read=name=>fs.readFileSync(require.resolve('../windows-upload-companion/'+name),'utf8');
const origin='https://dashboard.prodigi.com',url=origin+'/sales-channels';
const ticket=()=>({type:'ordersChannelRefresh',nonce:'a'.repeat(32),expires:Math.floor(Date.now()/1000)+45});
function page(problem){
  const clicks=[];
  const node=(innerText,extra={})=>({innerText,getClientRects:()=>[{}],getAttribute:()=>null,
    click:()=>clicks.push(innerText),...extra});
  const trigger=node('Options',{id:'channel',parentElement:{querySelectorAll:selector=>
    [node('Sports Cave',{href:problem==='other'?url:origin+selector.split('"')[1]})]}});
  const menu=node('Menu',{getAttribute:()=>problem==='menu'?'wrong':'channel',
    querySelectorAll:()=>[node('Sync settings'),node('Remove channel')]});
  const sync=node('Sync channel data',{type:'button',disabled:problem==='cooldown'});
  const panel=node('Products & orders are synchronised automatically. Manual syncs are limited to once per hour.',
    {querySelectorAll:s=>s==='button'?[sync,node('Save'),...(problem==='duplicate'?[sync]:[])]:[{...node(''),value:'Sports Cave'}]});
  const document={querySelector:()=>true,querySelectorAll:s=>s.includes('aria-label')?[trigger]:s.includes('menu')?[menu]:[panel]};
  const window={};window.top=window;
  let listen;
  vm.runInNewContext(read('prodigi-channel.js'),{window,document,location:{origin,href:url},Date,
    chrome:{runtime:{id:'paired',onMessage:{addListener:fn=>listen=fn}}}});
  return {clicks,send:(msg,sender={id:'paired'})=>new Promise(resolve=>{if(!listen(msg,sender,resolve))resolve(null);})};
}
test('exact Sports Cave menu can request only one native sync',async()=>{
  const p=page();
  assert.equal(await p.send(ticket(),{id:'foreign'}),null);
  assert.equal(await p.send({...ticket(),expires:1}),null);
  assert.equal(await p.send(ticket()),'requested');
  assert.equal(await p.send(ticket()),null);
  assert.deepEqual(p.clicks,['Options','Sync settings','Sync channel data']);
});
for(const reason of ['other','menu','cooldown','duplicate'])
  test('skip changed or ambiguous UI '+reason,async()=>{
    const p=page(reason);
    assert.equal(await p.send(ticket()),'unavailable');
    assert(!p.clicks.includes('Sync channel data'));
  });
test('uncertain response is spent before the click and cannot be replayed',async()=>{
  const saved={},events=[];
  const chrome={runtime:{onInstalled:{addListener(){}},onStartup:{addListener(){}}},
    storage:{local:{get:async()=>saved,set:async v=>Object.assign(saved,v)}},
    alarms:{onAlarm:{addListener(){}}},tabs:{
      create:async opts=>{assert.deepEqual({...opts},{url,active:false});events.push('create');return {id:91};},
      get:async id=>({id,url,status:'complete'}),
      sendMessage:async()=>{assert.equal(saved.ordersChannelAttempt.status,'uncertain');events.push('send');throw Error();},
      remove:async()=>events.push('close')}};
  const scope=vm.createContext({chrome,Date});
  vm.runInContext(read('orders-queue.js'),scope);
  await scope.ordersRefreshChannel(ticket());
  await scope.ordersRefreshChannel(ticket());
  assert.deepEqual(events,['create','send','close']);
});
