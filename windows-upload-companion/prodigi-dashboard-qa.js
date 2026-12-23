'use strict';
function prodigiShippingQuotes(select) {
  return Array.from(select.options).filter(o=>!o.disabled).map(o=>{
    const m=o.textContent.trim().match(/^(Budget|Standard(?: ?Plus)?|Express|Overnight):\s*([$£€])\s*([0-9]+(?:,[0-9]{3})*)(?:\.([0-9]{2}))?$/i);
    if(!m)throw Error('An available shipping quote cannot be read.');
    return {service:m[1].toLowerCase().replace(/\s/g,''),cents:Number(m[3].replaceAll(',',''))*100+Number(m[4]||0),currency:m[2]};
  });
}
function prodigiCheapestShipping(options,intent,current) {
  if(!options.length||new Set(options.map(o=>o.currency)).size!==1||new Set(options.map(o=>o.service)).size!==options.length)throw Error('Shipping quotes are ambiguous.');
  if(intent==='express') {if(!options.some(o=>o.service==='express'))throw Error('Express is unavailable.');return 'express';}
  if(intent!=='standard')throw Error('Customer shipping service is unknown.');
  const minimum=Math.min(...options.map(o=>o.cents)),choices=options.filter(o=>o.cents===minimum).map(o=>o.service);
  return choices.includes(current)?current:choices[0];
}
function prodigiInsertSummary(main){
  if(!main)return null;
  const clean=e=>(e?.innerText||e?.textContent||'').replace(/\s+/g,' ').trim();
  const selector='h1,h2,h3,h4,h5,h6,[role="heading"]';
  const headings=Array.from(main.querySelectorAll(selector)).filter(h=>clean(h)==='Inserts'&&h.getClientRects().length);
  if(headings.length!==1)return null;
  for(let scope=headings[0].parentElement,depth=0;scope&&depth<6;scope=scope.parentElement,depth++){
    if(Array.from(scope.querySelectorAll(selector)).length!==1)continue;
    const lines=String(scope.innerText||'').split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
    const at=lines.findIndex(s=>/^\d{1,3}\s+inserts?\b/i.test(s));if(at<0)continue;
    const count=Number(lines[at].match(/^\d+/)[0]);if(count<1||count>100)return null;
    const next=lines.slice(at+1).find(s=>!/^,?\s*[$£€][\d.,]+$/.test(s));
    if(!next||/availability|unavailable|dependent on|view\s*&\s*edit/i.test(next))return null;
    const names=next.split(',').map(s=>s.trim());
    if(names.length!==count||names.some(s=>!s||s.length>200||!/[\p{L}]/u.test(s)))return null;
    return {set_name:'',saved:names.map(name=>({name,asset:null})),expected:[],readback_source:'summary',available:!lines.some(s=>/inserts are unavailable|inserts are not available/i.test(s))};
  }
  return null;
}
function prodigiInsertDialogRequired(main){
  const headings=Array.from(main?.querySelectorAll('h1,h2,h3,h4,h5,h6,[role="heading"]')||[]).filter(h=>(h.innerText||h.textContent||'').trim()==='Inserts');
  if(headings.length!==1)return false;
  for(let scope=headings[0].parentElement,depth=0;scope&&depth<6;scope=scope.parentElement,depth++){
    if(scope.querySelectorAll('h1,h2,h3,h4,h5,h6,[role="heading"]').length!==1)continue;
    if(/inserts are unavailable|inserts are not available|will not be charged for unavailable inserts/i.test(scope.innerText||''))return true;
  }
  return false;
}
function prodigiOpenInsertInspection(control){
  if(!control?.isConnected||control.disabled)throw Error('The saved inserts control changed before inspection.');
  control.scrollIntoView?.({block:'center',inline:'nearest'});control.focus?.({preventScroll:true});
  const rect=control.getBoundingClientRect?.();
  const at={bubbles:true,cancelable:true,composed:true,button:0,buttons:1,
    ...(rect?{clientX:rect.left+rect.width/2,clientY:rect.top+rect.height/2}:{})};
  if(typeof PointerEvent==='function')control.dispatchEvent(new PointerEvent('pointerdown',{...at,pointerType:'mouse',isPrimary:true}));
  if(typeof MouseEvent==='function')control.dispatchEvent(new MouseEvent('mousedown',at));
  if(typeof PointerEvent==='function')control.dispatchEvent(new PointerEvent('pointerup',{...at,buttons:0,pointerType:'mouse',isPrimary:true}));
  if(typeof MouseEvent==='function')control.dispatchEvent(new MouseEvent('mouseup',{...at,buttons:0}));
  control.click();
}
if(typeof module!=='undefined')module.exports={prodigiShippingQuotes,prodigiCheapestShipping,prodigiInsertSummary,prodigiInsertDialogRequired};
(() => {
  if(typeof document==='undefined')return;
  function reportStage(stage,plan){if(plan?.progress===true)void Promise.resolve(chrome.runtime.sendMessage({type:'prodigi:progress',stage})).catch(()=>{});}
  const delay=ms=>new Promise(r=>setTimeout(r,ms));
  const text=e=>(e?.innerText||e?.textContent||'').replace(/\s+/g,' ').trim();
  const visible=e=>e&&e.isConnected&&e.getClientRects().length;
  async function wait(fn,timeout=120000){if(typeof prodigiObserveReady==='function')return prodigiObserveReady(fn,{timeout});const end=Date.now()+timeout;do{const v=fn();if(v)return v;await delay(200);}while(Date.now()<end);throw Error('The expected QA control did not finish loading.');}
  function uniqueButton(scope,label){const all=Array.from(scope.querySelectorAll('button')).filter(e=>visible(e)&&!e.disabled&&(e.getAttribute('aria-label')||text(e))===label);if(all.length!==1)throw Error('A unique '+label+' control is required.');return all[0];}
  function shippingSelector(){
    const all=Array.from(document.querySelectorAll('main select')).filter(s=>Array.from(s.options).some(o=>/^(Budget|Standard(?: ?Plus)?|Express|Overnight):\s*[$£€]/.test(o.textContent)));
    if(all.length>1)throw Error('A unique shipping selector is required.');
    return all.length===1&&!all[0].disabled?all[0]:null;
  }
  function pin(plan){
    const actual=new URL(location.href),wanted=new URL(plan.order_url);
    if(actual.origin!==wanted.origin||actual.pathname!==wanted.pathname||actual.search||actual.hash||
       !Array.from(document.querySelectorAll('main h1')).some(e=>text(e).startsWith(plan.order_id))||
       !text(document.querySelector('main')).includes(plan.reference))throw Error('The exact QA order changed.');
  }
  const dialogs=()=>Array.from(document.querySelectorAll('[role="dialog"]')).filter(visible);
  function insertDialog(all=dialogs()){
    if(all.length!==1)return null;
    return Array.from(all[0].querySelectorAll('h1,h2')).some(h=>text(h)==='Inserts on this order')?all[0]:null;
  }
  const controlTimeout=error=>['The expected QA control did not finish loading.','The expected Prodigi control did not finish loading.'].includes(error.message);
  async function wakeInspection(plan,inspection){
    let closed=false;
    const ready=()=>{
      if(inspection){
        // A dialog seen after an observed gap is a new editor, even if
        // the application reused its ID and saved rows.
        if(!inspection())closed=true;
        else if(closed)throw Error('Saved inserts inspection changed before closing.');
      }else{
        pin(plan);
        if(dialogs().length)throw Error('Close the existing order editor before QA.');
      }
      return !document.hidden && (closed?'closed':'visible');
    };
    // Tab activation can be acknowledged while Edge still reports a hidden
    // document. Recheck ownership through the worker once, without replaying QA.
    for(let attempt=0;attempt<2;attempt++){
      const state=ready();
      if(state)return state;
      const wake=await chrome.runtime.sendMessage({type:'prodigi:inspect-wake',foreground:attempt===1});
      if(!wake?.ready)throw Error('Could not wake the owned saved-inserts page.');
      try{return await wait(ready,attempt===0?5000:10000);}
      catch(error){if(attempt||!controlTimeout(error))throw error;}
    }
  }
  async function closeInspection(plan,original,saved){
    const id=original.id,rows=JSON.stringify(saved);
    let firstCancel,escapePending=false;
    const inspection=()=>{
      pin(plan);
      const all=dialogs();
      if(!all.length)return null;
      const modal=insertDialog(all);
      // Matching names alone cannot establish ownership of a new editor.
      if(!modal||modal.id!==id||(!saved.length&&modal!==original)||
         (modal!==original&&!id&&uniqueButton(modal,'Cancel')!==firstCancel)||
         (saved.length&&JSON.stringify(insertRows(modal))!==rows))
        throw Error('Saved inserts inspection changed before closing.');
      return modal;
    };
    const closed=()=>{
      const modal=inspection();
      if(!modal)return true;
      if(document.hidden)return false;
      if(modal.getAttribute('data-state')==='closed'){
        // Finish only the pinned dialog's own finite exit animation.
        for(const animation of modal.getAnimations?.()||[]){
          if(animation.effect?.target===modal&&animation.playState==='running'&&
             Number.isFinite(animation.effect.getComputedTiming().endTime))animation.finish();
        }
      }else if(escapePending&&modal.getAttribute('data-state')==='open'){
        // React may replace Cancel or the whole panel during the second click.
        // Resolve it again within the existing deadline, at most one Escape.
        let cancel;
        try{cancel=uniqueButton(modal,'Cancel');}catch{return false;}
        escapePending=false;
        cancel.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',bubbles:true,cancelable:true}));
      }
      return dialogs().length===0;
    };
    for(const timeout of [5000,10000]){
      if(!inspection())return;
      if(await wakeInspection(plan,inspection)==='closed')return;
      const modal=inspection();
      if(!modal)return;
      if(modal.getAttribute('data-state')!=='closed'){
        const cancel=uniqueButton(modal,'Cancel');
        firstCancel??=cancel;
        prodigiOpenInsertInspection(cancel);
        escapePending=timeout===10000&&typeof KeyboardEvent==='function';
      }
      if(await wait(closed,timeout).catch(error=>{
        if(!controlTimeout(error))throw error;
        return false;
      }))return;
    }
    throw Error('Saved inserts dialog did not close.');
  }
  function insertRows(scope){
    const rows=Array.from(scope.querySelectorAll('[data-test^="insert-item-"][data-test$="-name"]')).filter(visible).map(n=>{
      return {name:text(n),asset:null};
    });
    return rows;
  }
  async function inspectInserts(plan){
    pin(plan);
    const summary=await wait(()=>{const main=document.querySelector('main');return prodigiInsertSummary(main)||(prodigiInsertDialogRequired(main)?{dialog_required:true}:null);},8000).catch(()=>null);
    pin(plan);if(summary&&!summary.dialog_required)return summary;
    // Radix relies on a rendered frame for both opening and dismissal.
    // A summary-only check never needs to change the active tab.
    await wakeInspection(plan);
    const findEdit=()=>{
      const all=Array.from(document.querySelectorAll('button[data-test="add-inserts-button"]')).filter(e=>e.isConnected&&!e.disabled);
      if(all.length>1)throw Error('The saved inserts control is ambiguous.');
      if(all.length===1)return all[0];
      try{return uniqueButton(document.querySelector('main'),'View & edit');}catch{return null;}
    };
    let saved=[],modal;
    try {
      if(dialogs().length)throw Error('Close the existing order editor before QA.');
      for(let attempt=0;!modal&&attempt<2;attempt++){
        const edit=await wait(findEdit,15000).catch(()=>{throw Error('Saved inserts button did not become ready.');});
        // Only a previous click in this inspection can have opened a late dialog.
        pin(plan);modal=attempt?insertDialog():null;
        if(!modal){
          if(document.hidden)await wakeInspection(plan);
          if(dialogs().length)throw Error('Close the existing order editor before QA.');
          if(findEdit()!==edit)throw Error('Saved inserts button did not become ready.');
          prodigiOpenInsertInspection(edit);modal=await wait(insertDialog,8000).catch(()=>null);
        }
      }
      if(!modal)throw Error('Saved inserts dialog did not open after two attempts.');
      // Read the currently saved selection only. Never select, assign or save a set.
      if(typeof requestAnimationFrame==='function'){
        await Promise.race([new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))),delay(1000)]);
      }
      saved=await wait(()=>{
        const current=insertDialog();
        if(!current||current.getAttribute('data-state')==='closed')return null;
        const rows=insertRows(current),count=text(current).match(/\b(\d+) inserts?\s*,?\s*total cost/i);
        return rows.length&&(!count||rows.length===Number(count[1]))?rows:null;
      },20000).catch(()=>{throw Error('Saved insert names did not finish loading.');});
    } finally {
      if(modal)await closeInspection(plan,modal,saved);
    }
    pin(plan);
    const main=text(document.querySelector('main'));
    return {set_name:'',saved,expected:[],readback_source:'dialog',available:!(/inserts are unavailable|inserts are not available|will not be charged for unavailable inserts/i.test(main))};
  }

  function taxControl(){
    const controls=Array.from(document.querySelectorAll('#taxCollectedCheckbox')).filter(visible);
    if(controls.length!==1)return null;
    const e=controls[0],label=text(e.parentElement);
    if(label!=='I declare that this order has already had sales tax collected.')return null;
    if(e.getAttribute('role')!=='checkbox'&&!(e.tagName==='INPUT'&&e.type==='checkbox'))return null;
    return e;
  }
  function taxChecked(e){return e.getAttribute('role')==='checkbox'?e.getAttribute('aria-checked')==='true':e.checked===true;}
  async function declareTax(plan,permit){
    if(!plan.tax_declaration)return null;
    if(permit?.tax_declaration!==true)throw Error('The sales-tax declaration was not authorised for this draft.');
    let control=plan.tax_required?await wait(taxControl):taxControl();
    if(!control)return null;
    pin(plan);
    if(!taxChecked(control)){if(control.disabled)throw Error('The sales-tax declaration is disabled.');control.click();await wait(()=>{const e=taxControl();return e&&taxChecked(e);});await delay(700);}
    pin(plan);control=taxControl();
    if(!control||!taxChecked(control))throw Error('The sales-tax declaration was not saved.');
    return true;
  }
  async function run(plan){
    let stage='product-row';reportStage(stage,plan);
    try {
      pin(plan);
      if(Array.from(document.querySelectorAll('[role="dialog"]')).some(visible))throw Error('Close the existing order editor before QA.');
      const items=[];
      for(const pinned of plan.items||[plan]){
        stage='product-row-'+(pinned.item_id||'single');reportStage(stage,plan);
        // React can render the row before the quality badge. Wait for evidence,
        // resolving the exact item again if Prodigi replaces the row meanwhile.
        const quality=await wait(()=>{
          const row=prodigiPinnedRow(document.querySelectorAll('table tbody tr'),{...plan,...pinned,exact_item:plan.items?true:plan.exact_item});
          return row&&(pinned.api_quality_verified===true?'Verified original':text(row.querySelector('[title="Image quality"]')));
        });
        items.push({item_id:pinned.item_id,sku:pinned.sku,colour:pinned.colour,quality});
      }
      const quality=items[0].quality;
      // Shipping, tax and inserts belong to the whole order. Prodigi may not
      // expose those controls while another product is still unconfigured.
      if(plan.item_only===true)return {evidence:items[0]};
      stage='inserts';reportStage(stage,plan);
      const inserts=await inspectInserts(plan);
      stage='shipping';reportStage(stage,plan);
      const select=await wait(shippingSelector),options=prodigiShippingQuotes(select),current=select.value.toLowerCase();
      if(!options.some(o=>o.service===current))throw Error('Selected shipping service is unknown.');
      const target=prodigiCheapestShipping(options,plan.shipping_intent,current);
      pin(plan);
      if(dialogs().length)throw Error('Close the existing order editor before QA.');
      const permit=await chrome.runtime.sendMessage({type:'prodigi:qa-permit',evidence:{options,current,target}});
      if(permit?.permitted!==true)throw Error('The exact draft or shipping quotes changed before QA.');
      pin(plan);
      if(target!==current){const option=Array.from(select.options).find(o=>o.value.toLowerCase()===target);if(!option)throw Error('Chosen shipping quote disappeared.');select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));await delay(1000);}
      pin(plan);
      const shippingNow=await wait(()=>{const current=shippingSelector();return current&&current.value.toLowerCase()===target?current:null;});
      stage='tax-declaration';reportStage(stage,plan);
      const tax_collected=await declareTax(plan,permit);
      return {evidence:{...(plan.exact_item?{item_id:plan.item_id}:{}),...(plan.items?{items}:{}),tax_collected,quality,sku:plan.sku,colour:plan.colour,shipping:{options:prodigiShippingQuotes(shippingNow),selected:target},inserts}};
    }catch(error){return {error:('QA '+stage+': '+String(error.message||'Dashboard QA stopped')).slice(0,240)};}
  }
  let running=false;
  chrome.runtime.onMessage.addListener((message,sender,reply)=>{
    if(sender.id!==chrome.runtime.id||message?.type!=='prodigi:qa')return;
    if(running){reply({error:'A QA pass is already running.'});return;}
    running=true;run(message.plan).then(reply,()=>reply({error:'Dashboard QA stopped.'})).finally(()=>{running=false;});return true;
  });
})();
