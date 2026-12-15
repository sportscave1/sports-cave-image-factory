// Included inside the Product Upload composer so the same ownership checks apply.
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
    const response=await fetch(url,{credentials:'same-origin',signal:AbortSignal.timeout(6500)});
    if(!response.ok)return;
    const blob=await response.blob();
    if(!blob.size || blob.size>14*1024**2)return {state:'review'};
    const bytes=await new Promise((ok,fail)=>{
      const reader=new FileReader();
      reader.onload=()=>ok(reader.result.split(',')[1]);
      reader.onerror=fail;
      reader.readAsDataURL(blob);
    });
    if(images(inspect(m.marker))[0]===urls[0])return {state:'image',bytes};
    return;
  }
  if(!['prepare','send'].includes(m.op) || !m.prompt?.startsWith(m.marker+'\n'))return;
  const ready=()=>{
    const prior=inspect(m.previous), node=input(), form=node && formFor(node);
    if(!node || !form || cancelled || busy || attachments(form).length ||
        !prior.owned || prior.generating || location.href!==m.chatUrl ||
        (m.afterPlate ? images(prior).length!==1 : !m.failure || prior.roomFailure!==m.failure))return;
    return node;
  };
  const node=ready();
  if(!node)return;
  if(m.op==='prepare' && !hasDraft(node)){
    node.focus();
    const data=new DataTransfer();
    data.setData('text/plain',m.prompt);
    node.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
    await delay(500);
    if(ready()===node && !hasDraft(node) && document.activeElement===node)
      document.execCommand('insertText',false,m.prompt);
  }
  const button=await waitFor(()=>{
    const editor=ready();
    return editor && exactText(editor,m.prompt) && sendButton(formFor(editor));
  },3000);
  if(!button)return;
  if(m.op==='prepare')return {state:'prepared'};
  button.click();
  return {state:'clicked'};
}
