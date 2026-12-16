const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const script = require('node:fs').readFileSync(require('node:path').join(
  __dirname, '../scripts/photoshop/mockup_studio.jsx'), 'utf8');

function place(corners, snap, drift=0) {
  let points=[0,0,100,0,100,80,0,80], saved=false, closed=false;
  class Descriptor {
    putPath() {}
    putReference() {}
    putList(key, list) { this[key]=list.values; }
    getObjectValue() { return this; }
    getList() { return {getDouble:i=>points[i]}; }
  }
  const doc={activeLayer:{}, flatten(){}, saveAs(){saved=true;}, close(){closed=true;}};
  const result=vm.runInNewContext(script, {
    StudioJob:{corners}, app:{documents:[],preferences:{},open:()=>doc},
    stringIDToTypeID:x=>x, charIDToTypeID:x=>x, DialogModes:{}, Units:{},
    ActionReference:class {putEnumerated(){}}, ActionDescriptor:Descriptor,
    ActionList:class {values=[]; putUnitDouble(_,v){this.values.push(v);}},
    executeActionGet:()=>new Descriptor(),
    executeAction(action,d) {
      if(action!=='Trnf')return;
      points=d.quadrilateral;
      if(snap)for(let i=0;i<2;i++) points[i+4]=points[i+2]+points[i+6]-points[i];
      points[4]+=drift;
    },
    File:class {}, BlendMode:{LIGHTEN:1}, ColorProfile:{}, JPEGSaveOptions:class {},
    Extension:{}, SaveOptions:{}
  });
  assert.ok(closed);
  return {result,points,saved};
}

const front=[317.53,238.1,938.63,236.96,938.86,641.23,318.27,643.15];
test('front-on glass stays within 0.2 px even when Photoshop snaps bottom right',()=>{
  const {result,points,saved}=place(front,true);
  assert.equal(result,'aligned');
  assert.ok(saved && points.every((v,i)=>Math.abs(v-front[i])<0.2));
});
test('preserves true perspective',()=>{
  const angled=[100,100,700,150,700,600,100,650];
  assert.deepEqual(place(angled,false).points,angled);
});
test('rejects actual drift without saving or throwing across the dispatcher',()=>{
  const {result,saved}=place(front,true,0.4);
  assert.equal(result,'misaligned');
  assert.equal(saved,false);
});
