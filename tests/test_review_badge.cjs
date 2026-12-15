const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../scripts/photoshop/verify_review_badge.jsx'), 'utf8');

function inspect(change) {
  const bounds = (...coords) => coords.map(x => ({as: () => x}));
  const number = {name:'SC_EDITION_NUMBER', visible:true, kind:'text', textItem:{contents:'001 / 100'}, bounds:bounds(1,2,8,9)};
  const plaque = {name:'SC_EDITION_PLAQUE', visible:true, kind:'smart', bounds:bounds(0,0,10,10)};
  const group = {typename:'LayerSet', visible:true, layers:[number, plaque]};
  const prior = {}, app = {documents:[prior], activeDocument:prior, displayDialogs:'prior',
    open() { this.documents.push(doc); this.activeDocument = doc; return doc; }};
  const doc = {layers:[group], width:{as:()=>10}, height:{as:()=>10}, close(){app.documents.pop();}};
  change({doc,group,number,plaque});
  const result = vm.runInNewContext(source, {app, File:function(){}, SC_PSD_INSPECT_REQUEST:{},
    LayerKind:{TEXT:'text',SMARTOBJECT:'smart'}, DialogModes:{NO:0}, SaveOptions:{DONOTSAVECHANGES:0}});
  assert.deepEqual(app.documents,[prior]);
  assert.equal(app.activeDocument,prior);
  assert.equal(app.displayDialogs,'prior');
  return result;
}
test('nested, visible, unique pair verifies',()=>assert.match(inspect(()=>{}),/^verified\|/));
test('hidden, ambiguous, missing and invalid pairs cannot pass',()=>{
  for (const change of [({group})=>group.visible=false, ({group})=>group.layers.pop(),
    ({number,doc})=>doc.layers.push(number), ({number})=>number.textItem.contents='bad',
    ({plaque})=>plaque.kind='pixel', ({number})=>number.bounds[3]={as:()=>11}])
    assert.doesNotMatch(inspect(change),/^verified\|/);
});
test('inspection exception handled, cleanup exception propagates',()=>{
  assert.match(inspect(({number})=>number.textItem=null),/^inspection failed/);
  assert.throws(()=>inspect(({doc})=>doc.close=()=>{}),/cleanup uncertain/);
});
