(function(root){
  'use strict';
  const PAGE_SIZE=50;
  function closedLabel(row){return [row.cells?.prodigi,row.review?.status].find(value=>['Refunded','Cancelled'].includes(value))||'';}
  function certificateComplete(row){return row.certificate_complete===true||row.review?.status==='Complete'||row.cells?.prodigi==='Complete';}
  function submissionRecorded(row){return row.review?.submission_recorded===true||['Submitted','Certificate pending','Complete','Submission uncertain'].includes(row.review?.status);}
  function checkpoints(row){
    const q=row.review||{}, proof=q.checkpoints||{}, current=q.supplier_status;
    const production={in_production:'In production',partially_shipped:'Partially shipped',shipped:'Shipped',completed:'Completed'};
    const held={paused:'Paused',on_hold:'On hold',cancelled:'Cancelled',failed:'Failed'};
    const payment={paid:'Paid',review:'Check billing',unverified:'Invoice unverified'};
    const title={failed:'Download failed',retrieved:'Downloaded',pending:'Awaiting download'};
    const revision=proof.revision?' (revision '+proof.revision+')':'';
    const delivered=proof.retrieval==='retrieved';
    const submitted=proof.submitted===true;
    return [
      ['Submitted to Prodigi',submitted?'pass':'pending'],
      ['Supplier payment \u00b7 '+(payment[proof.payment]||'Unconfirmed'),proof.payment==='paid'?'pass':'pending'],
      ['Final print'+revision+' \u00b7 '+(title[proof.retrieval]||'Unconfirmed'),delivered?'pass':proof.retrieval==='failed'?'fail':'pending'],
      [proof.matched?'Attachment matches saved reference':'Attachment verification pending',proof.matched?'pass':'pending'],
      ['Production \u00b7 '+(production[current]||held[current]||'Unconfirmed'),production[current]?'pass':'pending'],
      ['Customer certificate',certificateComplete(row)?'pass':'pending']
    ];
  }
  function supplierAction(row){
    if(row.review?.customer_hold)return {label:'View held order',title:'Review the customer request before releasing this held supplier order.'};
    if(releaseReview(row.review))return {label:'Review pause in Prodigi',title:'Check the existing order and its artwork before manual release. Do not submit again.'};
    if(submissionRecorded(row))return {label:'View Prodigi order',title:'View this existing order’s latest production and shipping status.'};
    return {label:'Approve edition',title:'Open this Prodigi order to view its countdown or payment status'};
  }
  function releaseReview(q){
    return q?.status==='Submitted'&&q.protected_save&&q.adopted_paused&&!q.manual_production&&!q.customer_hold&&!q.has_error&&['paused','on_hold'].includes(q.supplier_status);
  }
  function category(row){if(closedLabel(row))return 'complete';if(row.review?.customer_hold)return 'attention';if(row.review?.artwork?.active)return 'progress';if(row.review?.artwork?.repairable)return 'attention';if(releaseReview(row.review)||row.review?.has_error||['cancelled','failed'].includes(row.review?.supplier_status))return 'attention';if(row.review?.status==='Submitted')return 'ready';if(row.review?.status==='Complete'||row.state?.tone==='complete')return 'complete';if(String(row.cells?.prodigi||'').toLowerCase()==='complete')return 'complete';if(row.state?.tone==='success')return 'ready';if(row.review&&!row.review.can_restart)return 'progress';return 'attention';}
  function fulfilmentLabel(row){
    if(closedLabel(row))return closedLabel(row);
    const q=row.review||{},s=row.state||{};
    if(['Prodigi import missing','Prodigi line missing','Prodigi lookup delayed','Artwork lookup delayed'].includes(q.status))return (q.has_error?'× ':'')+q.status;
    if(q.status==='Customer hold')return 'Customer hold';
    if(q.manual_production&&q.status==='Submitted'&&q.supplier_status==='on_hold'&&!q.customer_hold)return 'In production · manually confirmed';
    if(releaseReview(q))return 'Paused · review release'+(q.supplier_delayed?' · sync delayed':'');
    if(q.status==='Submitted'&&q.adopted_paused&&['paused','on_hold'].includes(q.supplier_status))return 'QA passed · paused'+(q.supplier_delayed?' · sync delayed':'');
    const supplier={paused:'Paused',submitted:'Submitted',in_production:'In production',partially_shipped:'Partially shipped',shipped:'Shipped',completed:'Completed',cancelled:'Cancelled',failed:'Failed',on_hold:'On hold'};
    const label=q.status==='Complete'||s.tone==='complete'?'✓ Complete':q.status==='Submitted'?'Submitted':(q.has_error??q.can_restart)?'× Needs attention':q.status==='Waiting for order'?'Waiting for other items':['Waiting','Queued','Preparing JPG','Awaiting product selection','Awaiting browser upload','Awaiting dashboard QA','Checking QA','Awaiting certificate browser'].includes(q.status)?'Queued':q.status==='Ready for manual payment'?(q.submission_enabled?'Submitting':'Ready · submit paused'):q.status||'Queued';
    const current=q.status==='Submitted'&&q.supplier_status==='on_hold'?'Submitted · on hold':supplier[q.supplier_status]||label;
    if(q.supplier_delayed&&supplier[q.supplier_status])return current+' · sync delayed';
    if(q.has_error&&q.artwork_warning&&supplier[q.supplier_status])return current+' · '+q.artwork_warning;
    if(q.has_error&&['in_production','partially_shipped','shipped','completed','on_hold'].includes(q.supplier_status))
      return current+(q.status==='Submission uncertain'?' · verify artwork':' · needs review');
    return current;
  }
  function filtered(rows,filter){return filter==='all'?rows:rows.filter(r=>category(r)===filter);}
  function pageRows(rows,page){return rows.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE);}
  function togglePage(ids,rows,checked){const next=new Set(ids);for(const r of rows)checked?next.add(r.id):next.delete(r.id);return next;}
  function groupKey(row){return row.review?.order_url||String(row.cells?.order||'').replace(/^â§‰\s*/,'').trim()||row.id;}
  function orderGroups(rows){const groups=new Map();for(const row of rows){const key=groupKey(row);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(row);}return [...groups.values()].flat();}
  function siblings(rows,row){const key=groupKey(row);return rows.filter(r=>groupKey(r)===key);}
  function visible(rows,filter,query=''){return orderGroups(filtered(rows,filter).filter(r=>Object.values(r.cells||{}).join(' ').toLowerCase().includes(query.toLowerCase())));}
  function preserveReview(old,fresh){
    const prior=old?.review,next=fresh.review;
    if(closedLabel(fresh)||closedLabel(old||{}))return fresh;
    const upgrading=fresh.details_loaded===true&&old?.details_loaded===false;
    const priorNewer=prior?.updated_at&&(!next?.updated_at||Date.parse(prior.updated_at)>Date.parse(next.updated_at));
    if(!old?.detached&&prior?.updated_at&&(priorNewer||!upgrading&&Date.parse(prior.updated_at)>=Date.parse(next?.updated_at))){
      fresh={...fresh,review:prior,...(upgrading?{details_loaded:false}:{})};
      if(prior.status==='Complete')fresh={...fresh,cells:{...fresh.cells,prodigi:'Complete'},certificate:'/api/orders/certificate?allocation_id='+prior.allocation_id};
    }
    return fresh;
  }
  function mergeDelta(rows,delta,selection,opened){
    if(!delta||!Array.isArray(delta.order)||!Array.isArray(delta.rows)||!Array.isArray(delta.removed)||delta.order.length>2000||new Set(delta.order).size!==delta.order.length)throw Error('Invalid Orders update');
    const old=new Map(rows.map(r=>[r.id,r])),next=new Map(old),changed=new Set(),selected=new Set(selection);
    const newIds=new Set();
    for(const item of delta.rows){
      if(!item||typeof item.id!=='string'||newIds.has(item.id)||!delta.order.includes(item.id)||!/^[a-f0-9]{64}$/.test(item.revision))throw Error('Invalid Orders row');
      newIds.add(item.id);const prior=old.get(item.id),fresh=preserveReview(prior,item);
      if(prior&&JSON.stringify({...prior,revision:fresh.revision})===JSON.stringify(fresh)){next.set(item.id,{...prior,revision:fresh.revision});}
      else{next.set(item.id,fresh);changed.add(item.id);}
    }
    if(delta.order.some(id=>!next.has(id))||delta.removed.some(id=>delta.order.includes(id)))throw Error('Missing Orders row');
    // Transfer local review only across one exact immutable unit, never a name.
    for(const id of delta.removed){
      const prior=old.get(id);if(!prior?.unit_key)continue;
      const before=rows.filter(r=>r.unit_key===prior.unit_key),after=delta.order.map(k=>next.get(k)).filter(r=>r.unit_key===prior.unit_key);
      if(before.length===1&&after.length===1&&after[0].id!==id){if(selected.delete(id))selected.add(after[0].id);if(opened===id)opened=after[0].id;}
    }
    const result=delta.order.map(id=>next.get(id));
    for(const id of delta.removed){const prior=old.get(id);if(!prior||(!selected.has(id)&&opened!==id))continue;
      const detached=prior.detached?prior:{...prior,detached:true,state:{label:'Outside current results',tone:'muted',action:'',url:''},review:{...prior.review,status:'Outside current results',can_restart:false,can_reset:false,can_merge_restart:false,message:'This edition is outside the current results. Search its order to refresh it.'}};
      result.push(detached);if(detached!==prior)changed.add(id);
    }
    return {rows:result,selected,opened,changed};
  }
  function anchoredPage(rows,page,anchor){const index=anchor?rows.findIndex(r=>r.id===anchor):-1;return Math.min(index>=0?Math.floor(index/PAGE_SIZE):page,Math.max(0,Math.ceil(rows.length/PAGE_SIZE)-1));}
  function statusIds(rows,opened,filter,page,query=''){
    rows=rows.filter(r=>!r.detached&&!closedLabel(r));
    const active=rows.find(r=>r.id===opened),priority=[...(active?[active,...siblings(rows,active)]:[]),...pageRows(visible(rows,filter,query),page),...rows];
    return [...new Set(priority.map(r=>r.review?.allocation_id).filter(v=>/^[1-9][0-9]*$/.test(v||'')))].slice(0,200);
  }
  const api={checkpoints,PAGE_SIZE,closedLabel,certificateComplete,submissionRecorded,supplierAction,category,fulfilmentLabel,filtered,pageRows,togglePage,orderGroups,siblings,visible,preserveReview,mergeDelta,anchoredPage,statusIds};
  if(typeof module!=='undefined')module.exports=api;else root.OrdersGridCore=api;
})(typeof globalThis!=='undefined'?globalThis:this);
