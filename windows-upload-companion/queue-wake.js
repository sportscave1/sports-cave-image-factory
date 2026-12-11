// Wake the paired queue after a Home enqueue has committed. The alarm remains
// the durable fallback if the tab closes or the request takes longer.
const wakeDesignQueue=()=>{
  // Reloading an unpacked extension invalidates scripts in existing tabs.
  // A synchronous missing-runtime error is not a rejected Promise.
  try {
    const runtime=globalThis.chrome?.runtime;
    if(runtime?.id && typeof runtime.sendMessage==='function')
      void runtime.sendMessage({type:'os:wake-designs'})?.catch(()=>{});
  } catch { /* The next page load and durable alarm restore contact. */ }
};
document.addEventListener('click',event=>{
  if(!event.isTrusted)return;
  const button=event.target?.closest?.('button');
  if(!button || !/^add to queue$/i.test(button.textContent.trim()))return;
  for(const ms of [1000,4000])setTimeout(()=>{
    wakeDesignQueue();
  },ms);
},true);
document.addEventListener('sc-design-edit-queued',()=>{
  wakeDesignQueue();
});

document.addEventListener('sc-upload-cancelled', event => {
  const id = event.detail?.dispatch_id;
  if (!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(id || '')) return;
  try {
    const runtime = globalThis.chrome?.runtime;
    if (runtime?.id && typeof runtime.sendMessage === 'function')
      void runtime.sendMessage({type:'os:cancel-upload', id})?.catch(() => {});
  } catch { /* The durable alarm retries after an extension reload. */ }
});
document.addEventListener('sc-upload-queue-changed', () => {
  try {
    const runtime = globalThis.chrome?.runtime;
    if (runtime?.id && typeof runtime.sendMessage === 'function')
      void runtime.sendMessage({type:'os:wake-uploads', immediate:true})?.catch(() => {});
  } catch { /* The durable alarm remains available. */ }
});

// Upload recovery must work from any OS page, even when the Upload queue tab
// has never been opened. This is a wake hint, never a prompt or restart request.
(() => {
  let timer = null, stopped = false;
  const wake = () => {
    if (stopped || document.hidden) return;
    try {
      const runtime = globalThis.chrome?.runtime;
      if (runtime?.id && typeof runtime.sendMessage === 'function')
        void runtime.sendMessage({type:'os:wake-uploads'})?.catch(()=>{});
    } catch { /* Reloaded content scripts reconnect on the next page load. */ }
  };
  const start = () => {
    stopped = false;
    wake();
    if (timer === null) timer = setInterval(wake, 30000);
  };
  document.addEventListener('visibilitychange', wake);
  window.addEventListener('online', wake);
  window.addEventListener('pageshow', start);
  window.addEventListener('pagehide', () => {
    stopped = true;
    clearInterval(timer);
    timer = null;
  });
  start();
})();
