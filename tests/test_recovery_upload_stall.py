"""Synthetic checks for the room receipt timeout. No network or browser."""
from datetime import datetime, timezone, timedelta
import json
from uuid import uuid4

import pytest

import product_upload_staff_queue as queue
import recovery_signals as signals
from scripts.studio import recovery_fix as controller


def upload(age=11, room='Living Room', message=None):
    return queue.public(dict(id=str(uuid4()), stage=5, title='Test', storefront='',
        updated_at=datetime.now(timezone.utc)-timedelta(minutes=age),
        message=message or f'{room} · Companion preparing empty frame and Photoshop placement'))


def test_room_stall_is_visible_nonterminal_and_clears_on_progress():
    job = upload()
    assert job['stalled'] and job['placement_stalled'] and job['stage'] == 5
    assert not job['restartable'] and job['cancellable']
    assert job['label'] == 'Needs attention · Living Room stalled' and '3/3' in job['detail']
    assert [upload(1, room)['checkpoint'] for room in ('Man Cave', 'Office', 'Living Room')] == [1, 2, 3]
    assert not upload(1)['placement_stalled']
    assert not upload(1, message='Other · Companion preparing empty frame and Photoshop placement')['checkpoint']


@pytest.mark.parametrize('message', [queue.APPROVAL_WAIT, 'Room held for manual review.',
    'Office · Check Companion for empty frame or Photoshop review'])
def test_review_is_not_a_stall(message):
    job = upload(45, message=message)
    assert not job['stalled']
    assert signals.checkpoint('upload', dict(job, state='running'))['state'] == 'review'


def test_upgrade_reopens_only_an_explicit_pre_push_stop_once():
    row = upload()
    job = signals.checkpoint('upload', dict(row, state='running'))
    old = dict(job, placement_stalled=False, step=None, evidence=[])
    key = 'upload:' + row['id']
    now = int(datetime.now(timezone.utc).timestamp())
    def observe(state, n):
        signals.observe(state, {'upload':dict(enabled=True,online=True,jobs=[job])}, n)
        return signals.candidate(state, n)
    def prior(**changes):
        w = dict(lane='upload', status='Needs attention', incident='old', latest=old, sent=old,
                 message='Stopped: Job or production changed. Retained tested task.', since=now, trail=[])
        w.update(changes)
        return dict(watches={key:w})
    for state in (prior(commit='live'), prior(status='Diagnosing'), prior(message='unknown'), prior(retry='sent')):
        assert not observe(state,now)
    state = prior()
    w = observe(state,now)
    assert w['incident'] != 'old' and w['reason']=='Room 3/3 placement stalled'
    assert w['latest']['error'] and w['latest']['step']==3 and state['history'][0]['incident']=='old'
    w.update(status='Needs attention',sent=job,message='Stopped: Job or production changed.')
    assert not observe(state,now+600)
    assert observe({},now) is not None


def test_contact_failure_supersedes_stall_only_once():
    row = upload()
    first = signals.checkpoint('upload', dict(row, state='running'))
    key = 'upload:' + row['id']
    now = int(datetime.now(timezone.utc).timestamp())
    old = dict(lane='upload', status='Verifying', sent=first, latest=first, since=now,
               incident='old', commit='live', trail=[], placement_rechecked=True)
    state = dict(watches={key:old})
    failure = signals.checkpoint('upload',dict(row,stage=7,state='failed',placement_stalled=False,
        detail='Room generation lost contact with the upload chat for too long. Review the saved conversation.'))
    feeds = dict(upload=dict(jobs=[failure],enabled=True,online=True))
    signals.observe(state, feeds, now)
    w = signals.candidate(state,now)
    assert w['previous_room']==3 and w['placement_released'] and w['incident']!='old'
    assert w['latest']['room_contact_lost'] and w['reason']=='Room chat contact lost'
    assert state['history'][0]['commit']=='live' and 'commit' not in w
    assert state['lanes']['upload']=='Needs attention'
    w.update(sent=failure,status='Needs attention')
    signals.observe(state,feeds,now+2)
    assert not signals.candidate(state,now+2) and len(state['history'])==1


def test_placement_scope_and_private_evidence(tmp_path, monkeypatch):
    js = 'windows-upload-companion/empty-room-worker.js'
    test = 'tests/test_recovery_case.py'
    assert controller.scope('upload', [js,test], True)
    assert not controller.scope('upload', [js,test])
    for path in ['windows-upload-companion/composer.js','product_upload_staff_queue.py','../worker.js']:
        assert not controller.scope('upload', [js,test,path], True)
    home=tmp_path/'RecoveryFix'
    home.mkdir()
    monkeypatch.setattr(controller, 'HOME', home)
    sent=dict(dispatch=str(uuid4()),step=3,updated='time')
    nonce=uuid4().hex
    room=tmp_path/'Companion/ProductUploadRooms'/nonce
    room.mkdir(parents=True)
    (room/'request.json').write_text(json.dumps(dict(job=sent['dispatch'],index=2,nonce=nonce,
        failure='plate_only',filename='private')))
    (room/'source.psd').touch()
    observation=dict(job=sent['dispatch'],nonce=nonce,updated='time',at=controller.time.time(),
                     matching_turn_image=True,other_tab_draft='private')
    (home/'room-observation.json').write_text(json.dumps(observation))
    assert controller.placement_evidence(sent)==dict(source_cached=True,qa_present=False,
        empty_saved=False,matching_turn_image=True)
    assert 'matching_turn_image' not in controller.placement_evidence(dict(sent,updated='new'))
    assert not controller.placement_evidence(dict(sent,step=1))


def test_stale_or_draft_tab_defers_reload_before_install(tmp_path, monkeypatch):
    (tmp_path/'report.json').write_text(json.dumps(dict(sent=dict(placement_stalled=True))))
    monkeypatch.setattr(controller,'poll',lambda **kw:dict(idle=False,placement_idle=True,allowed=True))
    for extra in ({},dict(other_tab_draft=True,separate_stale_tab=False),
                  dict(other_tab_draft=False,separate_stale_tab=True)):
        monkeypatch.setattr(controller,'placement_evidence',lambda sent:dict(source_cached=True,
            matching_turn_image=True,empty_saved=False,qa_present=False,**extra))
        with pytest.raises(ValueError,match='Room reload deferred'):
            controller.reload_edge(tmp_path,'base',['windows-upload-companion/empty-room-worker.js'],
                                   tmp_path,'test')


def test_reload_gate_protects_other_active_work():
    import recovery_companion as server
    target = signals.checkpoint('upload', dict(upload(), state='running'))
    feeds = {k:dict(jobs=[], enabled=True, online=True) for k in signals.LANES}
    feeds['upload']['jobs'] = [target, dict(state='waiting')]
    assert not server.browser_idle(feeds)
    assert server.placement_idle(feeds, target)
    original=target['updated']
    target['updated']=(datetime.now(timezone.utc)-timedelta(minutes=30)).isoformat()
    assert not server.placement_idle(feeds,target)
    target['updated']=original
    for lane in ('design', 'ads', 'upload'):
        for state in ('running', 'review'):
            feeds[lane]['jobs'].append(dict(state=state))
            assert not server.placement_idle(feeds, target)
            feeds[lane]['jobs'].pop()
    assert not server.placement_idle(feeds, dict(target, step=1))
    feeds['upload']['enabled'] = False
    assert not server.placement_idle(feeds, target)


def test_superseding_deploy_requires_unchanged_edge_and_main(tmp_path):
    import subprocess
    remote = tmp_path/'remote.git'
    repo = tmp_path/'fixture'
    subprocess.run(['git','init','--bare',str(remote)],check=True)
    subprocess.run(['git','init','-b','main',str(repo)],check=True)
    def git(*args):
        return controller.run(repo,'git',*args)
    git('config','user.email','test@example.invalid')
    git('config','user.name','Offline')
    git('config','commit.gpgsign','false')
    git('remote','add','origin',str(remote))
    git('commit','--allow-empty','-m','base')
    base=git('rev-parse','HEAD')
    for f in ('windows-upload-companion/empty-room-page.js','tests/test_recovery_demo.py'):
        (repo/f).parent.mkdir()
        (repo/f).write_text('first')
    git('add','.')
    git('commit','-m','tested')
    patch=git('rev-parse','HEAD')
    git('commit','--allow-empty','-m','later')
    later=git('rev-parse','HEAD')
    git('push','origin','main')
    assert controller.published_placement(git,patch,later)
    assert not controller.published_placement(git,patch,base)
    (repo/'recovery_companion.py').write_text('# updated server')
    runtime=repo/'scripts/studio/recovery_fix.py'
    runtime.parent.mkdir(parents=True)
    runtime.write_text('# different controller')
    git('add','.')
    git('commit','-m','mismatch')
    git('push','origin','main')
    assert not controller.published_placement(git,patch,git('rev-parse','HEAD'))
    runtime.write_bytes(controller.Path(controller.__file__).read_bytes())
    git('commit','-am','matching controller')
    git('push','origin','main')
    assert controller.published_placement(git,patch,git('rev-parse','HEAD'))
    reload_script=runtime.with_name('recovery_edge.ps1')
    reload_script.write_text('# other reload helper')
    git('add','.')
    git('commit','-m','changed reload helper')
    git('push','origin','main')
    assert not controller.published_placement(git,patch,git('rev-parse','HEAD'))
    reload_script.write_bytes((controller.HERE/'recovery_edge.ps1').read_bytes())
    git('commit','-am','matching reload helper')
    git('push','origin','main')
    assert controller.published_placement(git,patch,git('rev-parse','HEAD'))
    (repo/'windows-upload-companion/empty-room-page.js').write_text('other')
    git('commit','-am','changed')
    git('push','origin','main')
    assert not controller.published_placement(git,patch,later)
    assert not controller.published_placement(git,patch,git('rev-parse','HEAD'))


@pytest.mark.parametrize('installed_build', ['', '1.7.124'])
def test_restart_only_continues_the_post_push_wait(tmp_path,monkeypatch,installed_build):
    # This must never branch on the real desktop's installed extension.
    monkeypatch.setattr(controller, 'edge_build', lambda: installed_build)
    cid=str(uuid4())
    here=tmp_path/cid
    here.mkdir()
    files=['windows-upload-companion/empty-room-page.js','tests/test_recovery_fixture.py']
    for name,obj in dict(release=dict(status='pushed',commit='patch'),
                         report=dict(lane='upload',incident=cid,sent=dict(placement_stalled=True)),
                         task=dict(worktree_path=str(tmp_path),owner='recovery-'+cid,id='test',branch='feature'),
                         answer=dict(outcome='patch',reload=True,retry=False,message='offline')).items():
        (here/(name+'.json')).write_text(json.dumps(obj))
    def run(root, cmd, *args):
        assert cmd=='git'
        return {('branch','--show-current'):'feature',('rev-parse','HEAD'):'patch',
                ('rev-parse','HEAD^'):'base',('remote','get-url','origin'):controller.REPO,
                ('status','--porcelain'):'', ('diff','--name-only','base','patch'):'\n'.join(files)}[args]
    monkeypatch.setattr(controller,'run',run)
    monkeypatch.setattr(controller,'poll',lambda **kw:dict(allowed=True))
    monkeypatch.setattr(controller,'prepare_edge',lambda *a:('1.0',[(tmp_path/'composer.js',b'old',b'tested')]))
    monkeypatch.setattr(controller,'wait_live',lambda *a:'later')
    monkeypatch.setattr(controller,'reload_edge',lambda *a:'later')
    (here/'tested-composer.js').write_bytes(b'tested')
    controller.resume_placement(here)
    result=json.loads((here/'result.json').read_text())
    assert result['ok'] and result['commit']=='later' and not result['retry']

    (here/'result.json').unlink()
    (here/'recheck').mkdir()
    (here/'release.json').write_text(json.dumps(dict(status='live',commit='patch')))
    (here/'acknowledged.json').write_text(json.dumps(dict(incident=cid,ok=False,
        message='Stopped during placement verification: CalledProcessError')))
    (here/'composer.js').write_bytes(b'old')
    target=tmp_path/'composer.js'
    calls=[]
    def preflight(root,cmd,*args,**kw):
        if cmd=='git':
            return run(root,cmd,*args)
        assert cmd=='powershell.exe' and args[-1]=='-CheckOnly'
        calls.append('check')
    monkeypatch.setattr(controller,'run',preflight)
    monkeypatch.setattr(controller,'poll',lambda **kw:calls.append(kw) or dict(allowed=True))
    target.write_bytes(b'unrelated')
    controller.resume_placement(here)
    assert not calls and not (here/'result.json').exists()
    target.write_bytes(b'old')
    controller.resume_placement(here)
    assert calls==([] if installed_build else ['check']) + [dict(check=cid,resume_edge=True)]
    assert (here/'recheck'/'rollback.json').exists()
    assert json.loads((here/'result.json').read_text())['ok']


def test_real_split_installer_contract_and_receipt(tmp_path,monkeypatch):
    import subprocess
    repo=tmp_path/'repo'
    subprocess.run(['git','init',str(repo)],check=True)
    edge=tmp_path/'edge'
    edge.mkdir()
    monkeypatch.setattr(controller,'EDGE',edge)
    (edge/'manifest.json').write_text(json.dumps(dict(name='Sports Cave Companion',version='1.2.3',
        background=dict(service_worker='split-background.js'))))
    js='windows-upload-companion/empty-room-page.js'
    (repo/js).parent.mkdir()
    (repo/js).write_text('const original=1;\n')
    controller.run(repo,'git','add',js)
    base=controller.run(repo,'git','write-tree')
    (edge/'composer.js').write_text('const other=0;\nconst original=1;\n')
    (repo/js).write_text('const original=2;\n')
    version,plan=controller.prepare_edge(repo,base,[js],tmp_path)
    assert version=='1.2.3' and len(plan)==1
    for target,before,after in plan:
        assert target.read_bytes()==before and b'original=2' in after and b'other=0' in after
        assert (tmp_path/('tested-'+target.name)).read_bytes()==after
