(function(root){
  'use strict';
  const pending=new Set(),requests=new Map(),errors=new Map(),accepted=new Map();
  // A listing refresh started before the POST can still arrive after the
  // acknowledgement. Keep its exact unit disabled until the feed catches up.
  function observed(artwork){
    if(!artwork)return artwork;
    const key=artwork.product_gid+':'+artwork.allocation_id;
    const local=accepted.get(key);
    if(!local)return artwork;
    if(Date.now()>=local.until)accepted.delete(key);
    else if(artwork.repairable && artwork.request_id===local.before &&
            artwork.updated_at===local.stamp)return local.artwork;
    else if(artwork.request_id===local.artwork.request_id && artwork.active)local.artwork=artwork;
    else accepted.delete(key);
    return artwork;
  }
  function state(row){
    const a=observed(row.review?.artwork);
    if(row.detached||!a||['Submitted','Complete','Certificate pending','Submission uncertain'].includes(row.review?.status)
      ||String(row.cells?.prodigi||'').toLowerCase()==='complete'
      ||!/^gid:\/\/shopify\/Product\/[1-9][0-9]*$/.test(a.product_gid)||String(a.allocation_id)!==String(row.review?.allocation_id))return null;
    if(a.active)errors.delete(a.product_gid);
    const active=a.active||pending.has(a.product_gid);
    if(!a.repairable&&!active)return null;
    const stage={'Queued':'PSD queued','Codex queued':'Diagnosis queued','Codex repairing':'Diagnosing PSD',
      'Diagnosing':'Diagnosing PSD','Waiting':'PSD checks'}[a.state];
    return {...a,active,canSubmit:!active&&a.repairable,label:active?(pending.has(a.product_gid)?'Queueing PSD':stage||'PSD repairing'):'PSD repair',
      message:errors.get(a.product_gid)||(pending.has(a.product_gid)?'PSD repair is being added to the queue.':a.message)};
  }
  async function submit(row,changed){
    const current=state(row);if(!current?.canSubmit)return;
    const pid=current.product_gid;
    if(!requests.has(pid))requests.set(pid,crypto.randomUUID());
    pending.add(pid);errors.delete(pid);changed();
    const abort=new AbortController(),deadline=setTimeout(()=>abort.abort(),15000);
    try{
      const response=await fetch('/api/auto-editions/repair',{method:'POST',credentials:'same-origin',
        headers:{'Content-Type':'application/json'},signal:abort.signal,
        body:JSON.stringify({product_gid:pid,allocation_id:current.allocation_id,request_id:requests.get(pid)})});
      const result=await response.json();if(!response.ok||!result.ok||!result.repair)throw Error(result.error||'Repair request was not acknowledged.');
      const d=result.repair,active=['Queued','Diagnosing','Waiting','Codex queued','Codex repairing'].includes(d.state);
      row.review={...row.review,status:active?'PSD repairing':'PSD repair',can_restart:false,can_reset:false,
        updated_at:d.changed_at,message:d.message,artwork:{...row.review.artwork,active,repairable:!active,
          state:d.state,message:d.message,request_id:d.request_id,updated_at:d.changed_at}};
      if(active && accepted.size>=50)accepted.delete(accepted.keys().next().value);
      if(active)accepted.set(pid+':'+current.allocation_id,{
        before:current.request_id,stamp:current.updated_at,artwork:row.review.artwork,until:Date.now()+30000});
      requests.delete(pid);
      if(active && root.parent && root.location){
        try{root.parent.postMessage({type:'sports-cave-order-repair-accepted'},root.location.origin);}
        catch(_){/* The normal status timer still runs. */}
      }
    }catch(error){
      errors.set(pid,'PSD repair was not queued: '+(error.name==='AbortError'?'Connection timed out. Click PSD repair to check the same request again.':error.message));
    }finally{clearTimeout(deadline);pending.delete(pid);changed();}
  }
  const api={state,submit};if(typeof module!=='undefined')module.exports=api;else root.OrdersArtworkRepair=api;
})(typeof globalThis!=='undefined'?globalThis:this);
