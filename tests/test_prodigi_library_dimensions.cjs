'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
// A source override verifies the same regression against the retained installed
// runtime and the patched current runtime, without loading an Edge extension.
const source=fs.readFileSync(process.env.SC_PRODIGI_PAGE_SOURCE||require.resolve('../windows-upload-companion/prodigi-page.js'),'utf8');
const ctx=vm.createContext({module:{exports:{}},URL});vm.runInContext(source,ctx);
const read=ctx.module.exports.prodigiLibraryImage,text=e=>e?.textContent||'',visible=e=>e.visible!==false;
function fixture({suffix='b574a480',labels=['11340x8016px'],asset='asset-id'}={}){
 const name='SC-1062-2791741b497223c4-'+suffix;
 const caption={textContent:name};
 const tile={disabled:false,textContent:name+labels.join('')+'jpg',
   querySelector:()=>caption,querySelectorAll:s=>s==='span'?[...labels.map(textContent=>({textContent})),{textContent:'jpg'}]:
     s==='img'?[{getAttribute:()=>`https://live-services.pwinty.com/image-library/image/${asset}/thumbnail/small`}]:[]};
 const plan={filename:name+'.jpg',dimensions:[11340,8016],library_asset_id:'asset-id'};
 const scope={querySelectorAll:()=>[tile]};
 return{tile,caption,plan,scope,read:()=>read(scope,plan,text,visible)};
}
test('concatenated supplier caption never becomes part of the image width for any filename suffix',()=>{
 for(const last of '0123456789abcdef'){
   const h=fixture({suffix:'b574a48'+last});assert.equal(h.read(),h.tile,last);
 }
});
test('only complete dimension labels are accepted, including supplier multiplication typography',()=>{
 const h=fixture({labels:['11340 × 8016 px']});assert.equal(h.read(),h.tile);
});
test('caption dimension-like text cannot override missing supplier metadata',()=>{
 const h=fixture({suffix:'11340x8016px',labels:[]});assert.equal(h.read(),null);
});
test('late metadata is loading until present and correct',()=>{
 const h=fixture({labels:[]});assert.equal(h.read(),null);
 h.tile.querySelectorAll=s=>s==='span'?[{textContent:'11340x8016px'},{textContent:'jpg'}]:
   [{getAttribute:()=> 'https://live-services.pwinty.com/image-library/image/asset-id/thumbnail/small'}];
 assert.equal(h.read(),h.tile);
});
for(const labels of [['11340x8017px'],['8016x11340px'],['111340x8016px'],['11340x8016px','11340x8016px']]){
 test('wrong or ambiguous supplier metadata remains blocked: '+labels.join(','),()=>{
   const h=fixture({labels});assert.throws(h.read,/dimensions differ/);
 });
}
test('matching dimensions do not bypass unique image identity, caption or disabled controls',()=>{
 const wrong=fixture({asset:'other-id'});assert.throws(wrong.read,/identity differs/);
 const duplicate=fixture();duplicate.scope.querySelectorAll=()=>[duplicate.tile,duplicate.tile];assert.throws(duplicate.read,/ambiguous/);
 const unrelated=fixture();unrelated.caption.textContent='Other numbered artwork';assert.equal(unrelated.read(),null);
 const disabled=fixture();disabled.tile.disabled=true;assert.equal(disabled.read(),null);
});

test('only API-proved exact retained originals accept the dashboard unknown sentinel',()=>{
 const h=fixture({labels:['-1x-1px']});
 assert.throws(h.read,/dimensions differ/);
 h.plan.api_original_fallback=true;assert.equal(h.read(),h.tile);
 const wrong=fixture({labels:['-1x-1px'],asset:'other-id'});wrong.plan.api_original_fallback=true;
 assert.throws(wrong.read,/identity differs/);
 const noId=fixture({labels:['-1x-1px']});noId.plan.api_original_fallback=true;delete noId.plan.library_asset_id;
 assert.throws(noId.read,/dimensions differ/);
 for(const labels of [['0x0px'],['-1x8016px'],['11340x8017px'],['-1x-1px','11340x8016px']]){
   const bad=fixture({labels});bad.plan.api_original_fallback=true;assert.throws(bad.read,/dimensions differ/);
 }
});
