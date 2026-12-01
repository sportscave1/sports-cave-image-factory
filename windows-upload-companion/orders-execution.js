'use strict';
let ordersExecutionState=null;
function ordersExecutionKind(plan){return plan.kind==='product'?'product':plan.kind==='qa'?'qa':plan.kind===undefined?'artwork':null;}
async function ordersExecutionRequest(plan,action,stage='received'){
  let local=await chrome.storage.local.get(['staffQueueCredential','ordersExecutionWorker']);
  if(!local.staffQueueCredential)throw Error('Desktop pairing is unavailable.');
  if(!local.ordersExecutionWorker){local.ordersExecutionWorker=crypto.randomUUID();await chrome.storage.local.set({ordersExecutionWorker:local.ordersExecutionWorker});}
  let last;
  for(let attempt=0;attempt<3;attempt++){
    try{
      const response=await fetch(osOrigin+'/api/orders-companion/execution',{method:'POST',credentials:'omit',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(8000),
        headers:{Authorization:'Bearer '+local.staffQueueCredential,'Content-Type':'application/json'},
        body:JSON.stringify({key:plan.key,token:plan.token,kind:ordersExecutionKind(plan),action,worker_id:local.ordersExecutionWorker,
          version:ordersRuntimeVersion(),stage})});
      if(!response.ok)throw Error('Execution acknowledgement returned HTTP '+response.status+'.');
      const result=await response.json();
      if(action==='renew'&&result.status==='completed')return result;
      if(result.status!=='accepted')throw Object.assign(Error('Browser execution was retired; reconciling the saved item.'),{code:'EXECUTION_RETIRED'});
      return result;
    }catch(error){last=error;if(error.code==='EXECUTION_RETIRED')break;}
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
      state.lost=error.code==='EXECUTION_RETIRED'||Date.now()-state.seen>90000;
      void chrome.storage.local.set({ordersQueueDiagnostic:{code:'EXECUTION_RENEW_FAILED',at:Date.now(),retry_at:Date.now()+10000}});
    }).finally(()=>{state.renewing=false;});
  },10000);
}
function ordersExecutionEnd(){if(ordersExecutionState?.timer)clearInterval(ordersExecutionState.timer);ordersExecutionState=null;}
