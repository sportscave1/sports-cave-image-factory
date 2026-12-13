const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname,'../windows-upload-companion/studio-queue.js'),'utf8');

test('Studio journals all three sends and awaits each Photoshop receipt before the next placement', async () => {
  let alarm, editor, host, disconnect, state = {id:'fixture', rooms:0, outputs:0, sent:false};
  let version=0, sends=0, claimed=0;
  const files=[], opened=[], saved=new Map([['token','paired']]);
  const chrome={
    alarms:{onAlarm:{addListener(fn){alarm=fn;}}},
    tabs:{
      create:async ({url})=>{opened.push(url);return {id:opened.length};},
      sendMessage:async (id, msg)=>{
        assert.equal(id, state.rooms+1);
        if(msg.op==='prepare') return {state:'prepared'};
        if(msg.op==='send') {sends++;assert.ok(state.sent);throw Error('lost acknowledgement');}
        return {state:'image',bytes:btoa('room')};
      }
    },
    runtime:{
      sendNativeMessage:async ()=>({version:1,type:'ready'}),
      connectNative:()=>{
        assert.equal(state.rooms,3);
        return {
          onMessage:{addListener(fn){host=fn;}}, onDisconnect:{addListener(fn){disconnect=fn;}},
          postMessage(message){
            if(message.done) return;
            if (message.source) {assert.equal(message.rooms.length,3);return;}
            const slot=message.next;
            assert.equal(slot,files.length);
            host({type:'chunk',slot,data:btoa('jpeg')});
            host({type:'ready',slot});
          },
          disconnect(){disconnect();}
        };
      }
    }
  };
  const context=vm.createContext({chrome, URLSearchParams, Blob, AbortSignal, atob, Uint8Array,
    staffAlarm:'staff',staffDeviceKey:'token',staffRead:async k=>saved.get(k),
    staffWrite:async(k,v)=>saved.set(k,v),osOrigin:'https://fixture.invalid',
    setTimeout:fn=>{editor=fn;},clearTimeout:()=>{},
    fetch:async(url,opts)=>{
      const endpoint=new URL(url);
      assert.equal(endpoint.pathname,'/api/mockup-studio/tick');
      const q=endpoint.searchParams, action=q.get('action');
      assert.equal(opts.headers.Authorization,'Bearer paired');
      if(action!=='poll')assert.equal(q.get('version'),String(version));
      if(action==='plan')return {ok:true,json:async()=>({rooms:[1,2,3],source:{},first:0})};
      if(action==='send'){claimed++;state.sent=true;version++;}
      if(action==='room'){assert.ok(state.sent);state.sent=false;state.rooms++;version++;}
      if(action==='output'){assert.equal(await opts.body.text(),'jpeg');files.push(state.outputs++);version++;}
      if(action==='pause')assert.fail('unexpected pause');
      return {ok:true,json:async()=>state.outputs===3 ? {} :
        {...state,version:String(version),marker:'room'+state.rooms,prompt:'empty room'}};
    }});
  vm.runInContext(code,context);
  alarm({name:'staff'});
  for(let i=0;i<18 && files.length<3;i++){
    await new Promise(resolve=>setImmediate(resolve));
    if(editor){const next=editor;editor=null;await next();}
    if(i===2)vm.runInContext(code,context);
  }
  assert.deepEqual(files,[0,1,2]);
  assert.equal(claimed,3);
  assert.equal(sends,3);
  assert.equal(opened.length,3);

});
