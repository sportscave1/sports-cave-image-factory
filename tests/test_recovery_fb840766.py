"""Room three, using the installer transformations entirely in memory."""
import json
from pathlib import Path
import runpy
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def split():
    with pytest.MonkeyPatch.context() as env:
        env.setenv("LOCALAPPDATA", ".")
        install = runpy.run_path(str(ROOT / "scripts/install_empty_rooms.py"))
    js = install["js"]
    return json.dumps({
        "worker": install["worker"](install["read"](js / "upload-stages.js")),
        "page": install["page"](install["read"](js / "composer.js")),
    })


HARNESS = r"""
const vm = require('node:vm'), assert = require('node:assert/strict');
const chat = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/c/'+'1'.repeat(36);
const job = {id:'job', receipt:'session', chatTab:7, chatUrl:chat};
const tab = {id:7, windowId:4, url:chat};
const stages = ['man-cave','office','living-room','shopify'].map((role,i)=>{
  const id = String(i+1).repeat(64);
  return {id, role, filename:role+'.webp', marker:'SC_UPLOAD_STAGE: '+id};
});
const ticket = {index:2, job:job.id, stage:stages[2].id, role:stages[2].role,
  filename:stages[2].filename, nonce:'a'.repeat(32), failure:'plate_only'};
const marker = 'SC_UPLOAD_STAGE: '+ticket.nonce.repeat(2);
const key = 'uploadStages:'+job.receipt;
const store = {job, [key]:{job:job.id, state:'submitted', index:2, chatUrl:chat,
  protocol:{version:2, stages}, roomOrigin:{tab:7, window:4}, roomFailure:ticket.failure,
  plate:{ticket:structuredClone(ticket), marker, reserved:123, prompt:marker+'\nbrief'}}};
const status = {version:2, index:2, hold:true, room_ticket:ticket, source_path:'/fake.psd'};
const user = {innerText:marker, getAttribute:()=> 'user', contains:()=>false,
  compareDocumentPosition:()=>4};
const users = [user];
const cards = [{complete:true,naturalWidth:1024,naturalHeight:1024,currentSrc:'blob:https://chatgpt.com/test'}];
const ops = [], reads = [], native = [], writes = [], timers = [];
let receive, fetching = ()=>{}, after = ()=>{}, draftReads = 0, generating = false;
const document = {
  querySelectorAll:q=>q.includes('message-author-role')?users:q.startsWith('img')?cards:[],
  querySelector:q=>{
    if(q.includes('stop-button')) return generating;
    draftReads++;
    return {innerText:'user draft'};
  }
};
const page = vm.createContext({document, location:new URL(chat), URL, Node:{DOCUMENT_POSITION_FOLLOWING:4},
  chrome:{runtime:{id:'fixture',onMessage:{addListener:fn=>receive=fn}}},
  AbortSignal:{timeout:ms=>({ms})},setTimeout:(fn,ms)=>timers.push({fn,ms}),clearTimeout(){},
  fetch:async(url,opts)=>{
    reads.push(url.href);
    await fetching(opts);
    return {ok:true,blob:async()=>({size:3,type:'image/png'})};
  },
  FileReader:class {readAsDataURL(){this.result='data:image/png;base64,YWJj';this.onload();}}
});
vm.runInContext(source.page,page);
const tabs = {get:async id=>id===7?structuredClone(tab):null};
const worker = vm.createContext({groupTabs:tabs,staffStops:new Set(),staffJobKey:'job',
  staffRead:async k=>structuredClone(store[k]), staffDiagnostic:async()=>{},
  chrome:{tabs,storage:{local:{
    get:async k=>({[k]:structuredClone(store[k])}),
    set:async value=>{writes.push(value); Object.assign(store,structuredClone(value));}
  }},runtime:{sendNativeMessage:async(_,plan)=>{
    native.push(plan.empty_room);
    return {state:'saved',receipt:{ticket,qa:true,empty_frame:true}};
  }}},
  companionMessage:async(id,msg,opts)=>{
    ops.push([id,msg.op,opts.frameId]);
    const reply = await new Promise(resolve=>receive(msg,{id:'fixture'},resolve));
    return after(msg,reply) ?? reply;
  }});
vm.runInContext(source.worker,worker);
const tick = ()=>worker.continueUploadStages(structuredClone(job),status);
const observe = ()=>worker.observeUploadStage(structuredClone(job));
(async()=>{
"""


def exercise(split, case):
    script = "const source=" + split + ";\n" + HARNESS + case + """
    assert.equal(draftReads,0);
    for(const [id,op,frame] of ops) {
      assert.equal(id,7);
      assert.equal(frame,0);
      assert.ok(['collect','check'].includes(op));
    }
    console.log('complete');
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    result = subprocess.run(["node", "-"], input=script, encoding="utf8", cwd=ROOT,
                            capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "complete", "fixture stopped before its assertions"


def test_lost_collection_reply_and_expired_blob(split):
    exercise(split, """
    fetching = ()=>{if(reads.length>1) throw Error('blob URL revoked')};
    after = ()=>{throw Error('reply lost')};
    await tick();
    assert.equal(writes.length+native.length,0);
    after = ()=>{};
    await tick();
    await tick();
    assert.equal(reads.length,1);
    assert.equal(native.length,1);
    assert.equal(native[0].bytes,'YWJj');
    assert.equal(writes.length,1);
    assert.equal((await observe()).receipt.ticket.nonce,ticket.nonce);
    """)


@pytest.mark.parametrize("invalidate", [
    "store[key].plate.reserved++", "cards[0].currentSrc+='-changed'",
    "users[0]={...user}", "timers.find(t=>t.ms===30000).fn()",
])
def test_old_bytes_are_not_reused(split, invalidate):
    exercise(split, f"""
    after = ()=>{{throw Error('reply lost')}};
    await tick();
    assert.equal(reads.length,1);
    after = ()=>{{}};
    {invalidate};
    fetching = ()=>{{throw Error('no new bytes')}};
    await tick();
    assert.equal(native.length+writes.length,0);
    """)


def test_wrong_reserved_marker_cannot_collect_another_turn(split):
    exercise(split, """
    store[key].plate.marker=user.innerText=stages[1].marker;
    await tick();
    assert.equal(ops.length+native.length+writes.length,0);
    """)


def test_changed_page_during_collection(split):
    exercise(split, """
    fetching = ()=>cards.push({...cards[0],currentSrc:'blob:https://chatgpt.com/second'});
    await tick();
    assert.equal(native.length+writes.length,0);
    """)


def test_missing_bytes_is_not_a_native_request(split):
    exercise(split, """
    after = m=>m.op==='collect'?{state:'image'}:undefined;
    await tick();
    assert.equal(native.length+writes.length,0);
    """)


def test_slow_read_survives_page_deadline(split):
    exercise(split, """
    let finish;
    fetching = ({signal})=>{
      if(signal.ms<9000) throw Error('timed out before image arrived');
      return new Promise(resolve=>{finish=resolve});
    };
    const first=tick();
    await new Promise(setImmediate);
    assert.ok(finish);
    assert.equal(native.length,0);
    timers.find(t=>t.ms===6500).fn();
    await first;
    finish();
    await tick();
    assert.equal(reads.length,1);
    assert.equal(native.length,1);
    """)


def test_changed_during_final_check_does_not_overwrite_journal(split):
    exercise(split, """
    after = m=>{if(m.op==='check')job.stopRequested=true};
    await tick();
    assert.equal(native.length,1);
    assert.equal(writes.length,0);
    """)


@pytest.mark.parametrize("change", [
    "store[key].plate.review=true", "store[key].plate.reserved++",
    "store[key].plate.ticket.nonce='b'.repeat(32)", "store[key].state='uncertain'",
    "store[key].roomReceipt={ticket}", "job.stopRequested=true",
    "tab.discarded=true", "tab.windowId++", "job.chatTab=9",
])
def test_stale_collection_cannot_place(split, change):
    exercise(split, f"""
    fetching = ()=>{{ {change}; }};
    await tick();
    assert.equal(reads.length,1);
    assert.equal(native.length+writes.length,0);
    """)


def test_stale_tab_and_other_draft_are_never_targets(split):
    exercise(split, """
    tab.pendingUrl=chat;
    await tick();
    assert.equal(ops.length,0);
    delete tab.pendingUrl;
    users.push({...user,innerText:'later turn'});
    await tick();
    users.pop();
    generating=true;
    await tick();
    assert.equal(reads.length+native.length+writes.length,0);
    """)
