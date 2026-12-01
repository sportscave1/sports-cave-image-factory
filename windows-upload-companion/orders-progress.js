'use strict';
let ordersProgressState=null;
let ordersProgressJournal=Promise.resolve(),ordersProgressFlushing=false;
function ordersProgressUpdate(change){
  const job=ordersProgressJournal.catch(()=>{}).then(async()=>{
    const saved=(await chrome.storage.local.get('ordersProgressOutbox')).ordersProgressOutbox;
    const rows=Array.isArray(saved)?saved:[];
    await chrome.storage.local.set({ordersProgressOutbox:change(rows).slice(-20)});
  });ordersProgressJournal=job;return job;
}
async function ordersProgressFlush(){
  if(ordersProgressFlushing)return;ordersProgressFlushing=true;
  try{
    const saved=await chrome.storage.local.get(['staffQueueCredential','ordersProgressOutbox']);
    if(!saved.staffQueueCredential)return;
    for(const row of (Array.isArray(saved.ordersProgressOutbox)?saved.ordersProgressOutbox:[]).filter(r=>r.next_at<=Date.now()).slice(0,3)){
      let ok=false,retired=false,code='PROGRESS_NETWORK';
      try{
        const response=await fetch(osOrigin+'/api/orders-companion/progress',{method:'POST',headers:{Authorization:'Bearer '+saved.staffQueueCredential,'Content-Type':'application/json'},
          body:JSON.stringify(row.data),credentials:'omit',signal:AbortSignal.timeout(5000)});
        ok=response.ok;retired=[403,409].includes(response.status);code='PROGRESS_HTTP_'+response.status;
      }catch{}
      const match=r=>r.data.token===row.data.token&&r.data.sequence===row.data.sequence&&r.data.kind===row.data.kind;
      await ordersProgressUpdate(rows=>ok||retired?rows.filter(r=>!match(r)):rows.map(r=>match(r)?{...r,tries:(r.tries||0)+1,
        next_at:Date.now()+Math.min(30000,1000*2**Math.min(r.tries||0,5)),error_code:code}:r));
      if(!ok)await chrome.storage.local.set({ordersQueueDiagnostic:{code,at:Date.now(),retry_at:retired?null:Date.now()+30000}});
    }
  }finally{ordersProgressFlushing=false;}
}
function ordersRuntimeVersion(){return typeof chrome.runtime.getManifest==='function'?chrome.runtime.getManifest().version:'1.7.48';}
function ordersProgressBegin(plan){
  const kind=plan.kind==='product'?'product':plan.kind==='qa'?'qa':plan.kind===undefined?'artwork':null;
  if(!kind||! /^(product:)?prodigi_prepare:\d+$/.test(plan.key))return;
  ordersProgressState={plan,kind,stage:'received',sequence:0,started:Date.now(),sending:false,pending:false,attempt:0,next_at:0};
  void ordersProgressSend();
}
async function ordersProgressSend(){
  const s=ordersProgressState;if(!s)return;
  if(s.sending){s.pending=true;return;}
  s.sending=true;s.pending=false;
  try{
    const data={key:s.plan.key,token:s.plan.token,kind:s.kind,stage:s.stage,sequence:++s.sequence,
      elapsed_ms:Math.min(3600000,Math.max(0,Date.now()-s.started)),version:ordersRuntimeVersion(),attempt:s.attempt,retry_in_ms:Math.min(5000,Math.max(0,s.next_at-Date.now()))};
    await ordersProgressUpdate(rows=>[...rows.filter(r=>r.data.token!==data.token||r.data.kind!==data.kind),{data,tries:0,next_at:0}]);
    await ordersProgressFlush();
  }catch{}finally{s.sending=false;if(s.pending&&ordersProgressState===s)void ordersProgressSend();}
}
function ordersProgressStage(stage){
  const s=ordersProgressState;if(!s)return;
  if(/^product-row-/.test(stage))stage='product-row';
  if(stage!=='retrying'){s.attempt=0;s.next_at=0;}
  if(s.stage===stage)return;s.stage=stage;void ordersProgressSend();
}
function ordersProgressRetry(attempt,delay){if(!ordersProgressState)return;ordersProgressState.attempt=attempt;ordersProgressState.next_at=Date.now()+delay;ordersProgressStage('retrying');}
function ordersProgressEnd(){ordersProgressState=null;}
