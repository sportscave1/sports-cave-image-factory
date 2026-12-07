'use strict';
(function(root){
  // Ephemeral display data only. Full reviews and action/file data never enter
  // this cache; every navigation still revalidates with the authorised feed.
  class PageCache{
    constructor(){this.scope='';this.pages=new Map();this.bytes=0;}
    clear(scope=this.scope){this.scope=scope;this.pages.clear();this.bytes=0;}
    use(scope){if(scope!==this.scope)this.clear(scope);}
    get(scope,filter,page){
      this.use(scope);const key=filter+':'+page,item=this.pages.get(key);
      if(!item)return null;
      if(Date.now()-item.at>=15000){this.pages.delete(key);this.bytes-=item.bytes;return null;}
      this.pages.delete(key);this.pages.set(key,item);
      return JSON.parse(item.json);
    }
    put(scope,result){
      this.use(scope);
      if(result.delayed||!result.rows.length||result.rows.some(r=>r.pinned||r.detached||r.details_loaded!==false))return;
      const key=result.page_info.filter+':'+result.page_info.page,json=JSON.stringify(result),bytes=json.length*2;
      if(bytes>256*1024)return;
      const old=this.pages.get(key);if(old)this.bytes-=old.bytes;
      this.pages.delete(key);this.pages.set(key,{json,bytes,at:Date.now()});this.bytes+=bytes;
      while(this.pages.size>3||this.bytes>512*1024){const first=this.pages.keys().next().value;this.bytes-=this.pages.get(first).bytes;this.pages.delete(first);}
    }
  }
  if(typeof module!=='undefined')module.exports=PageCache;else root.OrdersPageCache=PageCache;
})(typeof globalThis!=='undefined'?globalThis:this);
