const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const project = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/project';

async function run({readyAt=35000,state='loading',address=project,cancelAt=Infinity}={}) {
  let now=0, created=0, reloaded=0, sends=0;
  const records={},job={sending:false};
  const chrome={runtime:{onMessage:{addListener(){}}},storage:{local:{
    get:async key=>({[key]:records[key]}),set:async rows=>Object.assign(records,rows)}},tabs:{
    create:async()=>{created++;return {id:4};},get:async()=>({id:4,url:address,status:'complete'}),
    reload:async id=>{assert.equal(id,4);reloaded++;}}};
  const ctx={chrome,importScripts(){},setInterval:()=>1,clearInterval(){},
    Date:{now:()=>now},setTimeout(fn,ms){now+=ms;if(now>=cancelAt)job.cancelled=true;queueMicrotask(fn);},
    companionMessage:async(id,message)=>{
      assert.equal(id,4);
      if(message.type==='project:ready')return {ready:now>=readyAt,state:now>=readyAt?'ready':state};
      sends++;job.sending=true;return {sent:true};
    }};
  vm.runInNewContext(fs.readFileSync('windows-upload-companion/worker.js','utf8')+'\nglobalThis.runFixture=run;',ctx);
  await ctx.runFixture('receipt','synthetic prompt',job);
  return {now,created,reloaded,sends,record:records['upload:receipt']};
}

test('project that loads after old 18-second deadline submits exactly once',async()=>{
  const f=await run();assert.equal(f.sends,1);assert.equal(f.created,1);
  assert.equal(f.reloaded,0);assert.equal(f.record.state,'submitted');
});
test('slow pre-send project refreshes only its original tab once',async()=>{
  const f=await run({readyAt:65000});assert.equal(f.sends,1);assert.equal(f.created,1);assert.equal(f.reloaded,1);
});
test('explicit sign-in or existing conversation stops without Send or reload',async()=>{
  for(const state of ['signed-out','existing-conversation']) {
    const f=await run({readyAt:Infinity,state});assert.equal(f.sends,0);assert.equal(f.reloaded,0);
    assert.equal(f.record.state,'failed');assert.ok(f.now<1000);
  }
});
test('bounded timeout retains tab and explains loading rather than inventing sign-out',async()=>{
  const f=await run({readyAt:Infinity});assert.equal(f.sends,0);assert.equal(f.reloaded,1);
  assert.ok(f.now>=90000 && f.now<91000);assert.match(f.record.reason,/readiness timed out/);
  assert.doesNotMatch(f.record.reason,/Sign in/);
});
test('a redirected or unrelated tab is never refreshed',async()=>{
  const f=await run({readyAt:65000,address:'https://example.invalid/'});
  assert.equal(f.reloaded,0);assert.equal(f.created,1);
});
test('cancellation during loading creates no send or failure overwrite',async()=>{
  const f=await run({readyAt:65000,cancelAt:5000});assert.equal(f.sends,0);assert.equal(f.record,undefined);
});
