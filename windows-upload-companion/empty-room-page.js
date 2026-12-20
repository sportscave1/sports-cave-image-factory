// Included inside the Product Upload composer so the same ownership checks apply.
const emptyRoomDrafts=new WeakMap();
// One in-page read may outlive a message deadline or a lost reply. Never
// persist image bytes or reuse them for a different chat, turn or source.
let emptyRoomRead;
async function readEmptyRoomImage(url){
  const response=await fetch(url,{credentials:'same-origin',signal:AbortSignal.timeout(25000)});
  if(!response.ok)return;
  const blob=await response.blob();
  if(!blob.size || blob.size>14*1024**2)return {state:'review'};
  const bytes=await new Promise((ok,fail)=>{
    const reader=new FileReader();
    reader.onload=()=>ok(reader.result.split(',')[1]);
    reader.onerror=fail;
    reader.readAsDataURL(blob);
  });
  return {state:'image',bytes};
}

async function emptyRoomPage(m) {
  if (ad || design || busy || cancelled || location.href!==m.chatUrl ||
      !conversation.test(location.href) || !/^SC_UPLOAD_STAGE: [a-f0-9]{64}$/.test(m.marker)) return;
  const inspect=marker=>roomState(marker,m.previousComplete,m.anchor,m.chatUrl);
  const images=state=>{
    const turn=state.userBody;
    if(!turn || !state.owned || state.generating)return [];
    const cards=[...document.querySelectorAll('img[alt^="Generated image" i]')].filter(img=>
      !turn.contains(img) && (turn.compareDocumentPosition(img)&Node.DOCUMENT_POSITION_FOLLOWING));
    for(const img of cards)if(!img.naturalWidth)img.loading='eager';
    return [...new Set(cards.filter(img=>img.complete && img.naturalWidth>=768 &&
      img.naturalHeight>=768).map(img=>img.currentSrc||img.src))];
  };
  const state=inspect(m.marker);
  if(state.owned){
    if(state.generating)return {state:'working'};
    const urls=images(state);
    if(urls.length!==1)return {state:urls.length || state.roomFailure?'review':'working'};
    if(m.op!=='collect')return {state:'bound'};
    const url=new URL(urls[0]);
    if(!(url.origin===location.origin && ['https:','blob:'].includes(url.protocol)) &&
       !(url.protocol==='https:' && url.hostname.endsWith('.oaiusercontent.com')))return;
    let read=emptyRoomRead;
    if(!read || read.chat!==m.chatUrl || read.marker!==m.marker || read.reserved!==m.reserved ||
       read.turn!==state.userBody || read.src!==urls[0]){
      read=emptyRoomRead={chat:m.chatUrl,marker:m.marker,reserved:m.reserved,turn:state.userBody,src:urls[0],
        result:readEmptyRoomImage(url).catch(()=>null)};
      setTimeout(()=>{if(emptyRoomRead===read)emptyRoomRead=null;},30000);
    }
    // Reply before companionMessage's 8s deadline, leaving a slow read
    // available to the next ordinary observation of this reserved turn.
    let timer;
    const pending=new Promise(resolve=>{timer=setTimeout(()=>resolve({state:'working'}),6500);});
    const result=await Promise.race([read.result,pending]);
    clearTimeout(timer);
    if(emptyRoomRead!==read)return;
    const current=inspect(m.marker), latest=images(current);
    if(!result || busy || cancelled || location.href!==m.chatUrl ||
       current.userBody!==read.turn || latest.length!==1 || latest[0]!==read.src){
      emptyRoomRead=null;
      return;
    }
    return result;
  }
  if(!['prepare','send'].includes(m.op) || !m.prompt?.startsWith(m.marker+'\n'))return;
  // A long visual brief can become a pasted-text file. Bind its actual
  // control to this invocation, never adopt an existing attachment or draft.
  const ready=()=>{
    const prior=inspect(m.previous), node=input(), form=node && formFor(node);
    if(!node || !form || cancelled || busy ||
        !prior.owned || prior.generating || location.href!==m.chatUrl ||
        (m.afterPlate ? images(prior).length!==1 : !m.failure || prior.roomFailure!==m.failure))return;
    return node;
  };
  const node=ready();
  if(!node)return;
  const form=formFor(node);
  const visible=m.marker+'\nRead the attached complete room brief. Generate one photograph with the specified solid black insert behind premium glass.';
  const prepared=emptyRoomDrafts.get(node);
  if(m.op==='prepare' && !prepared){
    if(hasDraft(node) || attachments(form).length)return;
    node.focus();
    if(document.activeElement!==node || ready()!==node)return;
    emptyRoomDrafts.set(node,{prompt:m.prompt});
    await fill(node,form,m.prompt,undefined,()=>ready()===node,true);
  }
  const draft=emptyRoomDrafts.get(node);
  if(!draft || draft.prompt!==m.prompt)return;
  const button=await waitFor(()=>{
    if(ready()!==node || formFor(node)!==form)return;
    const files=attachments(form);
    if(files.length){
      if(files.length!==1 || files[0].getAttribute('aria-label')!==pastedText)return;
      if(!draft.file && m.op==='prepare' && !hasDraft(node)){
        draft.file=files[0];
        node.focus();
        if(document.activeElement===node && ready()===node && !hasDraft(node))
          document.execCommand('insertText',false,visible);
        return;
      }
      if(draft.file!==files[0] || !(exactText(node,visible) || exactText(node,visible.replace('\n','\n\n'))))return;
    }else if(draft.file || !exactText(node,m.prompt))return;
    const send=sendButton(form);
    return send && !send.disabled && send.getAttribute('aria-disabled')!=='true' && send;
  },4500);
  if(!button)return;
  if(m.op==='prepare')return {state:'prepared'};
  emptyRoomDrafts.delete(node);
  button.click();
  return {state:'clicked'};
}
