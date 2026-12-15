const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
test('Ads recognises the two Library ID formats only at the expected origin',()=>{
 const root='https://chatgpt.com/library?file_id=libfile_';
 const file='fde3_f-'+'4'.repeat(32)+'_'+'a'.repeat(32);
 for(const path of ['ad-queue','ad-artifacts','ad-library']){
  const line=fs.readFileSync('windows-upload-companion/'+path+'.js','utf8').split('\n').find(s=>s.includes('libfile_'));
  const pattern=vm.runInNewContext(line.slice(line.indexOf('/^'),line.indexOf('$/')+2));
  const prefix=path.endsWith('queue')?root:'libfile_';
  assert.ok(pattern.test(prefix+file));assert.ok(pattern.test(prefix+'123abc'));
  for(const suffix of [file+'#',file+'/other',file+'?account_id=other','fde3_f-bad'])assert.ok(!pattern.test(prefix+suffix));
  assert.ok(!pattern.test('https://example.com/'+file));
 }
});
