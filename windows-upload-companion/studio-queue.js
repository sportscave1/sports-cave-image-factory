// Ads share the desktop helper but retain their original project tab.

(() => {
  'use strict';
  const key = 'mockupStudioTabV1';
  const host = 'au.com.sportscave.mockup_studio';
  let running = false;
  globalThis.companionStudioBusy=()=>running;
  let timer;
  const bytes = value => Uint8Array.from(atob(value), ch => ch.charCodeAt(0));
  async function request(token, action, step, params={}, body) {
    const query = new URLSearchParams({action, ...params});
    if (step) {
      if (step.ad) query.set('ad',step.ad);
      query.set('id', step.id);
      query.set('version', step.version);
    }
    const response = await fetch(osOrigin+'/api/mockup-studio/tick?'+query, {
      method:'POST', credentials:'omit', redirect:'error', cache:'no-store',
      headers:{Authorization:'Bearer '+token}, body, signal:AbortSignal.timeout(28000)
    });
    if (!response.ok) throw Error('Studio transfer');
    return response.json();
  }
  async function pause(token, step, reason) {
    await request(token, 'pause', step, {reason}).catch(()=>{});
  }
  globalThis.runJournalStudio=async(initial, transport)=>{
    if(running)return;
    running=true;
    try{await desktop(null,initial,null,transport);}
    finally{running=false;}
  };
  async function desktop(token, initial, ownsRoom, transport={request,pause}) {
    const plan = await transport.request(token, 'plan', initial);
    if (!plan.source || plan.rooms?.length !== 3 || initial.outputs !== plan.first) return;
    if(ownsRoom && !await ownsRoom())return;
    const port = chrome.runtime.connectNative(host);
    let step = initial, chunks = [], size = 0;
    try {
      await new Promise((resolve, reject) => {
        let closed = false;
        let chain = Promise.resolve();
        const finish = error => {
          if (closed) return;
          closed = true;
          if (error) reject(error);
          else resolve();
        };
        const next = async () => {
          const check = await transport.request(token, 'poll', step.ad ? step : undefined);
          if (!step.id || check.version !== step.version) return finish();
          if(ownsRoom && !await ownsRoom())return finish();
          port.postMessage({next:step.outputs});
        };
        async function receive(message) {
          if (closed) return;
          if (message.type === 'error') {
            await transport.pause(token, step, message.reason);
            return finish();
          }
          if (message.slot !== step.outputs) throw Error('Wrong slot');
          if (message.type === 'review') {
            step = await transport.request(token, 'review', step);
            if (!step.id) return finish();
            port.postMessage({review:step.outputs});
          } else if (message.type === 'chunk') {
            const data = bytes(message.data);
            size += data.length;
            if (size > 15*1024**2) throw Error('File too large');
            chunks.push(data);
          } else if (message.type === 'ready' && size) {
            if(ownsRoom && !await ownsRoom())return finish();
            step = await transport.request(token, 'output', step, {slot:step.outputs}, new Blob(chunks));
            chunks = [];
            size = 0;
            if (!step.id) {
              port.postMessage({done:true});
              return finish();
            }
            await next();
          } else throw Error('Invalid output');
        }
        port.onMessage.addListener(message => {chain=chain.then(()=>receive(message)).catch(finish);});
        port.onDisconnect.addListener(() => {
          void chrome.runtime.lastError;
          chain.then(()=>finish(Error('Host disconnected')));
        });
        port.postMessage(plan);
        next().catch(finish);
      });
    } catch (error) {
      await transport.pause(token, step, error.message==='Studio transfer'?'transfer':'host');
    } finally { port.disconnect(); }
  }
  async function room(token, step) {
    if(step.ad)return;
    const tabKey = key;
    let tab = await staffRead(tabKey);
    if (tab?.marker !== step.marker) {
      if (step.sent) return pause(token, step, 'chat');
      if (!step.rooms) {
        const check = await chrome.runtime.sendNativeMessage(host, {ping:true}).catch(()=>null);
        if (check?.version !== 1 || check.type !== 'ready') return pause(token, step, 'host');
      }
      const created = await chrome.tabs.create({url:'https://chatgpt.com/?sc_studio='+step.marker, active:true});
      tab = {marker:step.marker, id:created.id, opened:Date.now()};
      await staffWrite(tabKey, tab);
      return;
    }
    const message = op => chrome.tabs.sendMessage(tab.id,
      {type:'studio:room', op, marker:step.marker, prompt:step.prompt}, {frameId:0}).catch(()=>null);
    if (!step.sent) {
      const prepared = await message('prepare');
      if (prepared?.state !== 'prepared') {
        if (Date.now()-tab.opened > 120000) {
          await chrome.storage.local.remove(tabKey);
          await pause(token, step, 'chat');
        }
        return;
      }
      // Losing a Send acknowledgement must never result in another click.
      const permit = await request(token, 'send', step);
      if (permit.sent && permit.marker === step.marker) await message('send');
      return;
    }
    const result = await message('collect');
    if (result?.state === 'image') {
      await request(token, 'room', step, {marker:step.marker}, bytes(result.bytes));
    } else if (result?.state === 'blocked' || Date.now()/1000-step.sentAt > 1200) {
      await pause(token, step, 'image');
    } else if ((!result || result.state === 'waiting') && Date.now()/1000-step.sentAt > 120) {
      await pause(token, step, 'chat');
    }
  }
  async function adRoom(token,step,owner,journal) {
    const chat=owner.chat_url;
    const exported=step.exportRecovery && journal.retired && journal.index===3 &&
      journal.state==='submitted' && owner.exportRecovery;
    const stage=exported ? {marker:'Sports Cave automatic ad job '+owner.id} : journal.protocol?.stages[journal.index];
    if(!stage || (!exported && (journal.retired || !journal.providerRejected || journal.chatUrl!==chat)) || journal.job!==owner.id ||
        step.ad!==owner.id || !await ownedAdTab(owner))return;
    const rooms=owner.adRooms||{};
    const saved=rooms[step.id];
    const same=()=>ownedAdTab(owner);
    if(saved && (saved.stage!==stage.marker || saved.chat!==chat))return;
    const message=async op=>{
      if(!await same())return null;
      return chrome.tabs.sendMessage(owner.tab,{type:'studio:room',op,chat,stage:stage.marker,
        marker:step.marker||saved?.marker,prompt:step.prompt},{frameId:0}).catch(()=>null);
    };
    if(step.rooms===1) {
      if(!saved)return;
      return desktop(token,step,async()=>await same() && (await message('check'))?.state==='bound');
    }
    if(!step.marker?.startsWith('SC_STUDIO_'+step.id+'_') || (saved && saved.marker!==step.marker))return;
    if(!step.sent) {
      const ping=await chrome.runtime.sendNativeMessage(host,{ping:true}).catch(()=>null);
      if(ping?.version!==1 || ping.type!=='ready')return pause(token,step,'host');
      if((await message('prepare'))?.state!=='prepared' || !await same())return;
      const fresh=await staffRead(adStorage);
      if(!fresh || fresh.id!==owner.id || fresh.tab!==owner.tab)return;
      const adRooms={...rooms,[step.id]:{stage:stage.marker,marker:step.marker,chat,order:saved?.order??Object.keys(rooms).length}};
      await staffWrite('adOwner:'+owner.receipt,{id:owner.id,tab:owner.tab,windowId:owner.windowId,chat_url:chat,
        ...(exported?{exportRecovery:true,adRooms}:{})});
      await staffWrite(adStorage,{...fresh,adRooms});
      if(!await same())return;
      const permit=await request(token,'send',step);
      if(permit.sent && permit.marker===step.marker)await message('send');
      return;
    }
    if(!saved)return;
    const result=await message('collect');
    if(!await same())return;
    if(result?.state==='image')await request(token,'room',step,{marker:step.marker},bytes(result.bytes));
    else if(result?.state==='blocked' || Date.now()/1000-step.sentAt>1200)await pause(token,step,'image');
    else if((!result || result.state==='waiting') && Date.now()/1000-step.sentAt>120)await pause(token,step,'chat');
  }
  globalThis.runAdStudio = async (token, step, owner, journal) => {
    if (running) {
      setTimeout(()=>void adQueueTick(), 6000);
      return;
    }
    running = true;
    try {
      await adRoom(token,step,owner,journal);
    } catch {
      await pause(token, step, 'transfer');
    } finally {
      running = false;
      setTimeout(()=>void adQueueTick(), 6000);
    }
  };
  async function tick() {
    if (running) return;
    running = true;
    clearTimeout(timer);
    try {
      const token = await staffRead(staffDeviceKey);
      if (!token) return;
      const step = await request(token, 'poll');
      if (!step.id) return;
      try {
        if (step.rooms === 3) await desktop(token, step);
        else await room(token, step);
        timer = setTimeout(tick, 6000);
      } catch {
        await pause(token, step, 'transfer');
      }
    } catch { /* The existing paired-device alarm retries transport failures. */ }
    finally { running = false; }
  }
  chrome.alarms.onAlarm.addListener(alarm => {
    if (alarm.name === staffAlarm) void tick();
  });
})();
