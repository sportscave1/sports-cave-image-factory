const {test}=require('node:test');
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const job='00000000-0000-0000-0000-000000000001',repair='00000000-0000-0000-0000-000000000002';
const chat='https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2-sports-cave-meta-ads/c/'+job;
function harness(label,{draft='',attached=false,generating=false}={}) {
 const journal=new Map(),turns=[],insertions=[],clicks=[];let listener;
 const node={innerText:draft,closest:()=>form,focus(){document.activeElement=node;}};
 const send={disabled:false,getAttribute:()=>null,click(){clicks.push(node.innerText);turns.push({textContent:node.innerText,matches:()=>false});node.innerText='';}};
 const form={querySelector:selector=>selector.includes('send-button')?send:attached?{}:null};
 const document={activeElement:null,querySelectorAll:()=>turns,
  querySelector:selector=>selector.includes('stop-button')?(generating?{}:null):
   (label==='prompt-textarea'?selector.includes('#prompt-textarea'):selector.includes('[aria-label="'+label+'"]'))?node:null,
  execCommand(_command,_ui,text){insertions.push(text);node.innerText=text;}};
 const c=vm.createContext({document,location:{href:chat},Date,setTimeout,
  sessionStorage:{getItem:key=>journal.get(key),setItem:(key,value)=>journal.set(key,value)},
  chrome:{runtime:{id:'fixture',onMessage:{addListener:fn=>{listener=fn;}}}}});
 vm.runInContext(fs.readFileSync('windows-upload-companion/ad-repair.js','utf8'),c);
 const message={job,repair,chat,names:['man-cave.jpg']};
 const call=extra=>new Promise(resolve=>listener({...message,...extra},{id:'fixture'},resolve));
 return {call,node,insertions,clicks,journal};
}
for(const label of ['Ask ChatGPT','Work with ChatGPT','prompt-textarea'])test(label+' repairs once using the exact saved job permit',async()=>{
 const h=harness(label);
 assert.equal((await h.call({type:'project:ad-repair-status'})).ready,true);
 await h.call({type:'project:ad-repair-send'});assert.equal(h.clicks.length,0);
 const result=await h.call({type:'project:ad-repair-send',permit:true});
 assert.equal(result.found,true);assert.equal(h.clicks.length,1);assert.equal(h.insertions.length,1);
 assert.ok(h.clicks[0].includes('Sports Cave automatic ad job '+job));
 assert.ok(h.clicks[0].includes('SC_AD_REPAIR: '+repair));
 await h.call({type:'project:ad-repair-send',permit:true});assert.equal(h.clicks.length,1);
});
for(const options of [{draft:'Existing staff draft'},{attached:true},{generating:true}])test('current textbox preserves other in-progress work '+JSON.stringify(options),async()=>{
 const h=harness('Ask ChatGPT',options);
 assert.equal((await h.call({type:'project:ad-repair-status'})).ready,false);
 await h.call({type:'project:ad-repair-send',permit:true});
 assert.equal(h.clicks.length,0);assert.equal(h.insertions.length,0);
 assert.equal(h.node.innerText,options.draft||'');
});
test('current textbox rejects a different chat before editing',async()=>{
 const h=harness('Ask ChatGPT');
 assert.match((await h.call({type:'project:ad-repair-send',permit:true,chat:'https://example.test/'})).error,/Invalid repair destination/);
 assert.equal(h.clicks.length,0);assert.equal(h.insertions.length,0);
});
