/* A detached download link never reaches the document's click listener.
   Connect only the requested Library original for the duration of its click. */
(() => {
  'use strict';
  let restore;
  document.addEventListener('sc-design-original',event=>{
    restore?.();
    const name=event.detail, url=location.href;
    if(location.pathname!=='/library' || !/^libfile_[A-Za-z0-9_-]{8,200}$/.test(new URL(url).searchParams.get('file_id')||'') ||
       typeof name!=='string' || (!/^[^\\/\r\n]{1,400}\.(psd|upload\.json)$/.test(name) &&
       !/^[a-f0-9-]{36}\.(mask|plate)\.png$/.test(name)))return;
    const proto=HTMLAnchorElement.prototype, click=proto.click;
    if(Object.hasOwn(proto,'click'))return;
    function connectedClick(...args) {
      if(location.href!==url || this.parentNode || this.download!==name ||
         !this.href.startsWith('blob:https://chatgpt.com/') || !document.body)return click.apply(this,args);
      document.body.appendChild(this);
      try{return click.apply(this,args);}
      finally{if(this.parentNode===document.body)this.remove();}
    }
    const timer=setTimeout(()=>restore?.(),name.endsWith('.psd')?181000:46000);
    restore=()=>{
      clearTimeout(timer);
      if(proto.click===connectedClick)delete proto.click;
      restore=null;
    };
    proto.click=connectedClick;
  });
})();
