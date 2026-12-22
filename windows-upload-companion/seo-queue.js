// Same paired desktop, alarm and Studio composer. No access to ad storage or publishing.
(() => {
  'use strict';
  let running=false, timer;
  globalThis.companionSeoBusy=()=>running;
  async function tick(){
    if(running)return;
    clearTimeout(timer);
    timer=null;
    running=true;
    try{
      const token=await staffRead(staffDeviceKey);
      if(!token)return;
      const request=async(action, step, body)=>{
        const query=new URLSearchParams({action,journal:'2'});
        if(step){query.set('id',step.id);query.set('marker',step.marker);}
        const response=await fetch(osOrigin+'/api/seo-blog/tick?'+query,{
          method:'POST',credentials:'omit',redirect:'error',cache:'no-store',
          headers:{Authorization:'Bearer '+token},body,signal:AbortSignal.timeout(28000)
        });
        if(!response.ok)throw Error('SEO transfer');
        return response.json();
      };
      const step=await request('poll');
      if(!step.id && !step.active)return;
      timer=true;
      if(!step.id)return;
      if(step.step==='place'){
        return await globalThis.runJournalStudio(step,{
          request:(_,action,current,params,body)=>request(action,current,body),
          pause:(_,current,reason)=>request(reason==='glass'?'glass':'fail',current)
        });
      }
      const key='seoJournalTabV2:'+step.id;
      const tab=await staffRead(key) || await staffRead('seoJournalTabV1');
      if(tab?.job!==step.id && tab?.marker!==step.marker){
        if(step.sent || step.continuation)return await request('fail',step);
        const created=await chrome.tabs.create({url:'https://chatgpt.com/?sc_studio='+step.marker,active:true});
        await staffWrite(key,{id:created.id,job:step.id,marker:step.marker,opened:Date.now(),history:[]});
        return;
      }
      if(tab.marker!==step.marker){
        if(!tab.chat || !tab.completed)return await request('fail',step);
        tab.history=[...(tab.history||[]),tab.marker];
        Object.assign(tab,{marker:step.marker,opened:Date.now(),completed:false});
        await staffWrite(key,tab);
      }
      const message=(op,ref)=>chrome.tabs.sendMessage(tab.id,
        {type:'seo:journal',op,marker:step.marker,prompt:step.prompt,ref,job:step.id,
         history:tab.history||[],chat:tab.chat},{frameId:0}).catch(()=>null);
      if(!step.sent){
        let state=await message('prepare');
        if(state?.state==='reference')state=await message('prepare',await request('reference',step));
        if(state?.state==='prepared'){
          if((await request('permit',step)).ok)await message('send');
        }else if(state?.state==='blocked' || Date.now()-tab.opened>150000)await request('fail',step);
        return;
      }
      const result=await message('collect');
      if(['image','copy','refused'].includes(result?.state)){
        if(!result.chat || (tab.chat && tab.chat!==result.chat))return await request('fail',step);
        // Persist the conversation before acknowledging this turn to the queue.
        await staffWrite(key,{...tab,job:step.id,chat:result.chat,completed:true});
      }
      if(['hero','plate'].includes(step.step) && result?.state==='image'){
        await request(step.step,step,Uint8Array.from(atob(result.bytes),c=>c.charCodeAt(0)));
      }else if(result?.state==='refused'){
        await request(step.step==='hero'?'refused':'fail',step);
      }else if(step.step==='copy' && result?.state==='copy'){
        await request('copy',step,result.text);
      // A loaded page can temporarily lose its listener when the extension updates.
      // The server deadline still bounds this step. Never re-send a permitted turn.
      }else if(result?.state==='blocked' || (!result && !await chrome.tabs.get(tab.id).catch(()=>null))){
        await request('fail',step);
      }
    }catch{ /* Paired-device alarm resumes from the server receipt. */ }
    finally{running=false;if(timer)timer=setTimeout(tick,5500);}
  }
  chrome.alarms.onAlarm.addListener(alarm=>{if(alarm.name===staffAlarm)void tick();});
  setTimeout(tick,3500);
})();
