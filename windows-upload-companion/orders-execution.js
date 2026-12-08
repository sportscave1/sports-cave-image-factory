'use strict';
let ordersExecutionState=null;
const ordersExecutionUnavailable='Execution acknowledgement temporarily unavailable. The saved handoff will be retried.';
function ordersExecutionKind(plan){return plan.kind==='product'?'product':plan.kind==='qa'?'qa':plan.kind===undefined?'artwork':null;}
async function ordersExecutionRequest(plan,action,stage='received'){
  let local=await chrome.storage.local.get(['staffQueueCredential','ordersExecutionWorker']);
  if(!local.staffQueueCredential)throw Error('Desktop pairing is unavailable.');
  if(!local.ordersExecutionWorker){local.ordersExecutionWorker=crypto.randomUUID();await chrome.storage.local.set({ordersExecutionWorker:local.ordersExecutionWorker});}
  let last;
  for(let attempt=0;attempt<4;attempt++){
    try{
      const response=await fetch(osOrigin+'/api/orders-companion/execution',{method:'POST',credentials:'omit',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(8000),
        headers:{Authorization:'Bearer '+local.staffQueueCredential,'Content-Type':'application/json'},
        body:JSON.stringify({key:plan.key,token:plan.token,kind:ordersExecutionKind(plan),action,worker_id:local.ordersExecutionWorker,
          version:ordersRuntimeVersion(),stage})});
      if(!response.ok){
        const retryable=[408,429,500,502,503,504].includes(response.status);
        const retryAfter=response.headers?.get('Retry-After');
        const seconds=retryAfter===null||retryAfter===undefined?0:Number(retryAfter);
        const retryMs=Number.isFinite(seconds)?seconds*1000:Date.parse(retryAfter)-Date.now();
        throw Object.assign(Error(retryable?ordersExecutionUnavailable:'Execution acknowledgement returned HTTP '+response.status+'.'),
          {code:retryable?'EXECUTION_UNAVAILABLE':'EXECUTION_REJECTED',retryAfterMs:Math.max(0,Math.min(10000,retryMs||0))});
      }
      const result=await response.json();
      if(action==='renew'&&result.status==='completed')return result;
      if(result.status!=='accepted')throw Object.assign(Error('Browser execution was retired; reconciling the saved item.'),{code:'EXECUTION_RETIRED'});
      return result;
    }catch(error){
      if(error.code==='EXECUTION_RETIRED'||error.code==='EXECUTION_REJECTED')throw error;
      // Accept/renew are idempotent for this exact claim and durable worker ID.
      // A lost response never starts supplier work until accept is acknowledged.
      last=Object.assign(Error(ordersExecutionUnavailable),{code:'EXECUTION_UNAVAILABLE'});
      if(attempt<3)await new Promise(resolve=>setTimeout(resolve,Math.max(1000*2**attempt,error.retryAfterMs||0)));
    }
  }
  throw last;
}
async function ordersExecutionBegin(plan){
  if(plan.lease_required!==true)return;
  await ordersExecutionRequest(plan,'accept');
  const state={plan,seen:Date.now(),renewing:false,lost:false,timer:null};ordersExecutionState=state;
  state.timer=setInterval(()=>{
    if(state.renewing||ordersExecutionState!==state)return;state.renewing=true;
    const stage=typeof ordersProgressState!=='undefined'&&ordersProgressState?.stage||'received';
    void ordersExecutionRequest(plan,'renew',stage).then(result=>{
      if(ordersExecutionState!==state)return;
      if(result.status==='completed'){clearInterval(state.timer);state.timer=null;return;}
      state.seen=Date.now();state.lost=false;
    },error=>{
      if(ordersExecutionState!==state)return;
      state.lost=['EXECUTION_RETIRED','EXECUTION_REJECTED'].includes(error.code)||Date.now()-state.seen>90000;
      void chrome.storage.local.set({ordersQueueDiagnostic:{code:'EXECUTION_RENEW_FAILED',at:Date.now(),retry_at:Date.now()+10000}});
    }).finally(()=>{state.renewing=false;});
  },10000);
}
function ordersExecutionEnd(){if(ordersExecutionState?.timer)clearInterval(ordersExecutionState.timer);ordersExecutionState=null;}
