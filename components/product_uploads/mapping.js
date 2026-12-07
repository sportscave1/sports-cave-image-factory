/* Mapping opens the existing Edition Ops workspace; no PSD side effects. */
'use strict';
window.ProductUploadMapping = ({request, getRow}) => {
  const $ = id => document.getElementById(id);
  let key='', visible=false, serial=0, busy=false;
  function paint(){ $('map').textContent='Mapping'; $('map').disabled=!visible||busy; $('mapping-refresh').disabled=!visible||busy; }
  async function lookup(navigate=false){
    if(!key||!visible||busy)return;
    const id=key, version=serial; busy=true; paint();
    $('mapping-status').textContent='Checking Edition Ops…';
    let popup;
    let openedEditionOps=false;
    try{
      // Reserve the window while the click still grants permission to open it.
      if(navigate){
        popup=window.open('about:blank','_blank','popup,width=1280,height=850');
        if(popup){
          popup.opener=null;
          popup.document.title='Edition Ops';
          popup.document.body.textContent='Checking Edition Ops…';
        }
      }
      const result=await request('mapping-status?id='+encodeURIComponent(id));
      if(id!==key||version!==serial||!visible)return;
      $('mapping-status').textContent=result.mapping.state;
      $('mapping-reason').textContent=result.mapping.reason;
      if(navigate){
        const url=new URL(result.mapping.url,window.location.origin);
        if(url.origin!==window.location.origin||url.searchParams.get('page')!=='edition_ops')throw new Error('Edition Ops navigation unavailable.');
        if(popup&&!popup.closed){
          popup.location.replace(url.href);
          openedEditionOps=true;
        }else if(!popup){
          $('mapping-reason').textContent='Allow popups for Sports Cave OS, then click Mapping again. '+result.mapping.reason;
        }
      }
    }catch(error){if(id===key&&version===serial){$('mapping-status').textContent='Status unavailable';$('mapping-reason').textContent=error.message;}}
    finally{
      if(popup&&!openedEditionOps&&!popup.closed)popup.close();
      if(version===serial){busy=false;paint();}
    }
  }
  function reset(){serial++;busy=false;key='';visible=false;$('mapping-status').textContent='Open Edition Ops to attach a PSD';$('mapping-reason').textContent='';paint();}
  $('map').onclick=()=>lookup(true);$('mapping-refresh').onclick=()=>lookup(false);
  return {reset,dispose:reset,clearRecoveryURL(){},sync(row,enabled){
    if(row?.id!==key){reset();key=row?.id||'';}
    visible=!!enabled&&!!key;paint();
  }};
};
