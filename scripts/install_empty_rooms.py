"""Patch the supported split Companion in place, keeping the installed local fixes."""
from pathlib import Path
import hashlib, os, shutil, subprocess, sys, tempfile
from datetime import datetime

src=Path(__file__).resolve().parent
js=src.parent/'windows-upload-companion'
base=Path(os.environ['LOCALAPPDATA'])/'SportsCave'
ext=base/'UploadCompanion/1.1.0'
host=base/'Companion/MockupStudio'
backup=base/'UploadCompanion/backups'/('empty-rooms-'+datetime.now().strftime('%Y%m%d-%H%M%S'))

def read(path):
    return path.read_text(encoding='utf-8-sig')

def replace(s,a,b):
    if s.count(a)!=1:
        raise ValueError(a)
    return s.replace(a,b)

def worker(s):
    a='  const stage=record.protocol.stages[record.index];\n  const result=await companionMessage'
    s=replace(s,a,"""  const stage=record.protocol.stages[record.index];
  if(!local.adJob && record.plate && record.index<3 && sameRoomOrigin(record,local.chatTab,tab)){
    const p=record.plate;
    const check=record.roomReceipt && await companionMessage(local.chatTab,{type:'project:empty-room',
      op:'check',marker:p.marker,chatUrl:record.chatUrl,anchor:record.protocol.stages[0].marker},{frameId:0}).catch(()=>null);
    return {id:stage.id,index:record.index,plate_client:1,failure:record.roomFailure,image:false,complete:false,
      review:Boolean(p.review),receipt:check?.state==='bound'?record.roomReceipt:undefined};
  }
  const result=await companionMessage""")
    s=replace(s,'{failure,receipt:current.roomReceipt}', '{failure,plate_client:1,receipt:current.roomReceipt}')
    s=replace(s,'if(status.room_ticket && status.index===record.index)',"""if(status.room_ticket && status.source_path && record.roomReceipt?.ticket?.nonce!==status.room_ticket.nonce){
      await runEmptyRoom(local,record,key,status);return;
    }
    if(status.room_ticket && status.index===record.index)""")
    s=replace(s,'const prior=record.protocol.stages[status.index-1];',"""const emptyFinish=!local.adJob && status.index===3 && record.plate && record.roomReceipt?.empty_frame &&
    status.recovered?.includes(record.protocol.stages[2].id);
  const prior=emptyFinish?{...record.protocol.stages[2],marker:record.plate.marker}:record.protocol.stages[status.index-1];""")
    s=replace(s,'const observed=await companionMessage(local.chatTab,{type:\'project:room-state\'',"""const observed=emptyFinish ? {owned:true,complete:(await companionMessage(local.chatTab,
    {type:'project:empty-room',op:'check',chatUrl:record.chatUrl,marker:prior.marker,
     anchor:record.protocol.stages[0].marker},{frameId:0}))?.state==='bound'} :
    await companionMessage(local.chatTab,{type:'project:room-state'""")
    s=replace(s,'previousMarker:prior.marker,previousComplete:prior.complete,previousUnavailable,',
              'previousMarker:prior.marker,previousComplete:prior.complete,previousUnavailable,emptyFinish:Boolean(emptyFinish),')
    return s+'\n'+read(js/'empty-room-worker.js')

def page(s):
    s=replace(s,"if(message?.type==='project:room-state' && conversation.test(location.href)){","""if(message?.type==='project:empty-room' && !ad && !design){
      emptyRoomPage(message).then(reply,()=>reply(null));return true;
    }
    if(message?.type==='project:room-state' && conversation.test(location.href)){""")
    s=replace(s,'if(!ad && stage?.recoveredFailure)',"""if(!ad && stage?.emptyFinish && stage.index===3)
        return prior.owned && !prior.generating && prior.userBody && Array.from(document.querySelectorAll('img[alt^="Generated image" i]')).some(
          img=>img.naturalWidth>=768 && (prior.userBody.compareDocumentPosition(img)&Node.DOCUMENT_POSITION_FOLLOWING));
      if(!ad && stage?.recoveredFailure)""")
    return replace(s,'  watchDesignResponse();\n})();',read(js/'empty-room-page.js')+'\n  watchDesignResponse();\n})();')

def native(s):
    s=replace(s,'length <= 65536','length <= 21*1024**2')
    return replace(s,"        if set(plan) == {'product_room'}:", """        if set(plan) == {'empty_room'}:
            from automatic_product_room import run
            try:
                send(**run(plan['empty_room'], HERE.parent/'ProductUploadRooms', render))
            except Exception as exc:
                import traceback
                with (HERE.parent/'ProductUploadRooms'/'placement.log').open('a',encoding='utf8') as log:
                    traceback.print_exc(file=log)
                send(state='review')
            return
        if set(plan) == {'product_room'}:""")

def pane_detection(body):
    if 'from empty_frame_geometry import locate' in body:
        return body
    source=read(src/'product_room_host.py')
    start='        points = mockup_corners.detect(gray, w/h)'
    end="            raise ValueError('Review glass geometry')"
    if body.count(start)!=1 or body.count(end)!=1:
        raise ValueError('Unexpected room host')
    return body[:body.index(start)]+source[source.index('        if __package__:',source.index('def place(')):source.index(end)]+body[body.index(end):]


if __name__=='__main__':
    changes={host/'empty_frame_geometry.py':read(src/'empty_frame_geometry.py'),
             host/'product_room_host.py':pane_detection(read(host/'product_room_host.py')),
             host/'automatic_product_room.py':read(src/'automatic_product_room.py')}
    jsx=host/'photoshop/mockup_studio.jsx'
    candidate=read(src/'photoshop/mockup_studio.jsx')
    if read(jsx)!=candidate:
        if hashlib.sha256(read(jsx).encode()).hexdigest()!='be8456c48540ab7f7b86dddb7cc09062baa2d5f01b591de00b96a3f0f91730e0':
            raise RuntimeError('Unknown Photoshop placement script. Reconcile before updating.')
        changes[jsx]=candidate
    installed=read(ext/'group-upload-stages.js')
    if 'async function runEmptyRoom(' in installed:
        marker='// A ticket is never a permit to submit twice.'
        composer=read(ext/'composer.js')
        current=read(js/'empty-room-page.js')
        if current not in composer:
            start=composer.index('// Included inside the Product Upload composer')
            stop=composer.index('  watchDesignResponse();',start)
            previous=composer[start:stop].rstrip()+'\n'
            if hashlib.sha256(previous.encode()).hexdigest()!='73d8442016315be2411c31e3676632e2c4e4d3be8ca03a956a8a3ddee93e7318':
                raise RuntimeError('Unknown installed empty room composer')
            changes[ext/'composer.js']=replace(composer,previous,current)
        if (installed.count(marker)!=1
                or "set(plan) == {'empty_room'}" not in read(host/'mockup_host.py')):
            raise RuntimeError('Different recovery version installed. Reconcile before updating.')
        changes[ext/'group-upload-stages.js']=installed.split(marker)[0]+read(js/'empty-room-worker.js')
    else:
        changes.update({host/'mockup_host.py':native(read(host/'mockup_host.py')),
                        ext/'composer.js':page(read(ext/'composer.js')),
                        ext/'group-upload-stages.js':worker(installed)})
    composer_path=ext/'composer.js'
    composer=changes.get(composer_path, read(composer_path))
    original="(refusal.some(pattern=>pattern.test(answer)) ? 'refusal' :"
    source=read(js/'composer.js')
    updated=source[source.index('(refusal.some(pattern=>pattern.test(answer)) ||'):source.index(" ? 'refusal' :")+len(" ? 'refusal' :")]
    if updated not in composer:
        changes[composer_path]=replace(composer,original,updated)
    stages=ext/'group-upload-stages.js'
    transfer=ext/'group-upload-shopify.js'
    contact=read(js/'room-contact-resume.js')
    changes[stages]=changes[stages].rstrip()+'\n\n'+contact
    body=read(transfer)
    source=read(js/'upload-shopify.js')
    start="  // Multiple tabs may share this URL."
    stop="  if(ready.marker)stage.previousMarker"
    new=source[source.index(start):source.index(stop)]
    if new not in body:
        old="""  const ready=await companionMessage(tab.id,{type:'project:shopify-ready',stage,chatUrl:resume.chat_url},{frameId:0}).catch(()=>null);
  if(!ready?.ready){await staffDiagnostic('shopify-resume-refresh-existing-chat');return;}
"""
        changes[transfer]=replace(body,old,new)
    if '--contact-only' in sys.argv:
        if (read(js/'empty-room-worker.js').rstrip() not in installed or
                read(js/'empty-room-page.js').rstrip() not in read(composer_path) or
                (not installed.endswith(contact) and not installed.rstrip().endswith(read(js/'empty-room-worker.js').rstrip()))):
            raise RuntimeError('Unexpected split worker. Preserve existing files.')
        changes={p:body for p,body in changes.items() if p in (stages,transfer)}
    changes={p:body for p,body in changes.items() if not p.exists() or read(p)!=body}
    if '--contact-only' in sys.argv:
        print('Checked upload group files:',[p.name for p in changes])
    if not changes:
        print('Empty room recovery already installed')
        sys.exit(0)
    with tempfile.TemporaryDirectory() as tmp:
        for path,body in changes.items():
            check=Path(tmp)/path.name
            check.write_text(body,encoding='utf8')
            if path.suffix in ('.js','.jsx'):
                subprocess.run(['node','--check'],input=check.read_bytes(),check=True)
            else:
                compile(body,str(check),'exec')
        if '--install' in sys.argv:
            backup.mkdir()
            for path,body in changes.items():
                if path.exists():
                    shutil.copy2(path,backup/path.name)
                stage=path.with_suffix('.empty-stage')
                shutil.copyfile(Path(tmp)/path.name,stage)
                stage.replace(path)
            print(backup)
