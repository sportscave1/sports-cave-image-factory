// Offline fault injection against the actual PSD component; no browser/service.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
function fixture(){
 const events={},els={},timers=new Map(),messages=[],calls=[];let serial=0;
 const element=id=>els[id]??={value:'DRAFT',style:{},children:[],hidden:true,innerHTML:'',textContent:'',addEventListener(){},setAttribute(){},removeAttribute(){},replaceChildren(){},append(){}};
 const parent={postMessage:m=>messages.push(m)};
 const ctx={parent,document:{hidden:false,getElementById:element,body:{getBoundingClientRect:()=>({height:400})},addEventListener(){},createElement:()=>element('temporary')},location:{origin:'https://offline.test'},AbortController,URL,crypto:require('node:crypto').webcrypto,ResizeObserver:class{observe(){}},Image:class{},navigator:{},console,
 setTimeout:fn=>{timers.set(++serial,fn);return serial},clearTimeout:id=>timers.delete(id),
 fetch:async(url,options)=>{calls.push({url,body:options.body});return {ok:true,status:200,json:async()=>({enabled:true,upload:null})}},
 ProductUploadMapping:()=>({reset(){},sync(){},dispose(){}}),addEventListener:(name,fn)=>events[name]=fn};
 ctx.window=ctx;vm.runInNewContext(fs.readFileSync('components/product_uploads/app.js','utf8'),ctx);
 return {events,parent,messages,calls,timers,step(){const pending=[...timers];timers.clear();for(const [,fn]of pending)fn()},ready(){return messages.filter(m=>m.type==='streamlit:componentReady').length},render(source=parent){events.message({source,data:{type:'streamlit:render',args:{section:'upload'}}})}};
}
(async()=>{
 let h=fixture();assert.equal(h.ready(),1);h.step();assert.equal(h.ready(),2);h.render();const n=h.ready();for(let i=0;i<12;i++)h.step();assert.equal(h.ready(),n);assert.equal(h.timers.size,0);
 console.log('PASS dropped initial readiness recovered; parent render stops retries');
 h=fixture();h.render({});h.step();assert.equal(h.ready(),2);h.render();h.step();assert.equal(h.ready(),2);
 console.log('PASS foreign-window render cannot acknowledge handshake');
 h=fixture();for(let i=0;i<15;i++)h.step();assert.equal(h.ready(),10);assert.equal(h.timers.size,0);
 console.log('PASS retries bounded when parent never responds');
 h=fixture();h.events.pagehide();h.step();assert.equal(h.ready(),1);assert.equal(h.timers.size,0);
 console.log('PASS unload cancels pending retry');
 await new Promise(resolve=>setImmediate(resolve));
 for(const call of h.calls)assert(call.url.endsWith('/state'));
 assert(!h.messages.some(m=>m.type==='streamlit:setComponentValue'));
 console.log('PASS readiness causes no product action or selection notification');
})().catch(e=>{console.error(e);process.exitCode=1});
