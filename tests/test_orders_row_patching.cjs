'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync(require('node:path').join(__dirname,'../components/orders_prodigi_grid/index.html'),'utf8');
const patch=html.slice(html.indexOf('function patchOrderRows('),html.indexOf('function render(){'));
const restart=html.slice(html.indexOf('async function restart('),html.indexOf('async function repairArtwork('));

test('Reset reports an existing production order without claiming another upload is queued',async()=>{
 let requests=0,refreshes=0;const status={textContent:'old failure'},button={disabled:false};
 const scope=vm.createContext({document:{querySelector:()=>status},
  fetch:async(url,opts)=>{requests++;assert.equal(JSON.parse(opts.body).allocation_id,1054);return {ok:true,json:async()=>({status:'Submitted'})}},
  refreshProgress:async()=>{refreshes++}});
 vm.runInContext(restart,scope);
 await scope.restart({review:{allocation_id:'1054'}},button);
 assert.equal(status.textContent,'Supplier production confirmed; existing order preserved');
 assert.equal(requests,1);assert.equal(refreshes,1);assert.equal(button.disabled,false);
});

test('an editable draft Reset still reports queued and a rejected Reset keeps its error',async()=>{
 for(const ok of [true,false]){
  const status={textContent:'old',classList:{add:()=>{}}},button={disabled:false};
  const scope=vm.createContext({document:{querySelector:()=>status},
   fetch:async()=>({ok,json:async()=>ok?{status:'Queued'}:{error:'Wrong supplier identity'}}),refreshProgress:async()=>{}});
  vm.runInContext(restart,scope);await scope.restart({review:{allocation_id:'1'}},button);
  assert.equal(status.textContent,ok?'Reset queued \u00b7 starting product, artwork upload and all QA again':'Wrong supplier identity');
  assert.equal(button.disabled,false);
 }
});
test('a status update replaces only its own row and preserves table and other row objects',()=>{
 const replaced=[],rows=[{id:'allocation:1',review:{}},{id:'allocation:2',review:{}}];
 const old=rows.map(r=>({dataset:{unitId:r.id},replaceWith(next){replaced.push(next.id)}}));
 const scope=vm.createContext({args:{rows},filter:'all',opened:'',orderRow:r=>r,
  core:{filtered:r=>r},render:()=>assert.fail('No table rebuild for one status change'),
  document:{activeElement:{id:''},querySelector:s=>s==='.layout'?{}:null,
   querySelectorAll:s=>s==='tr[data-unit-id]'?old:[]}});
 vm.runInContext(patch,scope);scope.changed=new Set(['allocation:2']);
 vm.runInContext('patchOrderRows(changed)',scope);
 assert.deepEqual(replaced,['allocation:2']);assert.equal(old[0].dataset.unitId,'allocation:1');
});
test('filtered membership changes use a full render so rows cannot remain in the wrong filter',()=>{
 let renders=0;const scope=vm.createContext({args:{rows:[]},filter:'attention',document:{querySelector:()=>({})},render:()=>renders++});
 vm.runInContext(patch,scope);vm.runInContext('patchOrderRows(new Set())',scope);assert.equal(renders,1);
});
