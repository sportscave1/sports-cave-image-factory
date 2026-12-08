"""Seeded RGB pixels with real ICC and a delayed in-memory Dropbox substitute."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import random
import threading
import time

from PIL import Image,ImageCms,ImageDraw
import auto_editions as ae
from auto_editions_cloud import DropboxAssets
from tests.test_auto_editions import package


def preparation(root,count=100,large=False):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    m=package(root);rng=random.Random(847)
    dimensions=[2048,1024] if large else [200,100]
    patch_size=[128,64] if large else [20,10]
    profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    names=['master.png']+[f'number-{n}.png' for n in range(1,count+1)]
    for name in names:
        dims=dimensions if name=='master.png' else patch_size
        im=Image.frombytes('RGB',tuple(dims),rng.randbytes(dims[0]*dims[1]*3))
        if name!='master.png':ImageDraw.Draw(im).text((1,1),name[7:-4],fill='white')
        im.save(root/name,icc_profile=profile);im.close()
    m.update(dimensions=dimensions,source_dimensions=dimensions,edition_total=count,
        number_region=[70,60,70+patch_size[0],60+patch_size[1]],
        plaque_bounds=[60,50,min(dimensions[0],80+patch_size[0]),min(dimensions[1],70+patch_size[1])],source_modified=False)
    asset=lambda name:dict(name=name,sha256=ae.file_hash(root/name))
    m['master']=asset('master.png');m['patches']={str(n):asset(f'number-{n}.png') for n in range(1,count+1)}
    digest=ae.fingerprint(m)
    return dict(hash=digest,manifest=m,proofs=[dict(preparation_hash=digest,number=n,pixel_exact=True,outside_number_exact=True) for n in (1,count)])


class Provider:
    def __init__(self,delay=0,bytes_per_second=100_000_000):
        self.delay=delay;self.bytes_per_second=bytes_per_second
        self.records={};self.data={};self.calls=Counter();self.lock=threading.Lock()
        self.active=0;self.peak=0;self.uploaded=0;self.downloaded=0;self.partial=False

    def tick(self,kind,size=0):
        with self.lock:self.calls[kind]+=1
        time.sleep(self.delay+(size/self.bytes_per_second if size else 0))

    def lookup(self,token,path,**kwargs):
        self.tick('metadata')
        if path.startswith('id:'):path=next((p for p,r in self.records.items() if r['id']==path),path)
        return deepcopy(self.records.get(path))

    def listing(self,token,path,**kwargs):
        self.tick('listing')
        values=[deepcopy(r) for p,r in self.records.items() if p.rsplit('/',1)[0]==path]
        return dict(entries=values[:1] if self.partial else values,has_more=self.partial)

    def upload(self,data,path,**kwargs):
        assert kwargs['mode']=='add' and kwargs['autorename'] is False
        with self.lock:self.active+=1;self.peak=max(self.peak,self.active)
        try:
            self.tick('upload',len(data))
            with self.lock:
                if path in self.records:raise ValueError('conflict: fixture refuses overwrite')
                # Dropbox's block-hash algorithm, calculated from the exact bytes.
                import hashlib
                digest=hashlib.sha256()
                for i in range(0,len(data),4*1024*1024):digest.update(hashlib.sha256(data[i:i+4*1024*1024]).digest())
                name=path.rsplit('/',1)[-1]
                self.records[path]=dict(name=name,id='id:'+name,rev='r1',size=len(data),content_hash=digest.hexdigest(),path_display=path)
                self.data[path]=bytes(data);self.uploaded+=len(data)
                return deepcopy(self.records[path])
        finally:
            with self.lock:self.active-=1

    def download(self,token,path):
        data=self.data[path];self.tick('download',len(data));self.downloaded+=len(data)
        return deepcopy(self.records[path]),SimpleNamespace(iter_content=lambda chunk_size:(data[i:i+chunk_size] for i in range(0,len(data),chunk_size)),close=lambda:None)

    def integration(self,module,*,optimized=True):
        # Exercise the actual upload helper/stream code, with only SDK/network
        # boundaries replaced. Nothing can read credentials or contact Dropbox.
        module.team_space_client=lambda token:SimpleNamespace(files_upload=self.upload)
        module._dropbox_sdk=lambda:SimpleNamespace(files=SimpleNamespace(WriteMode=SimpleNamespace(add='add',overwrite='overwrite')))
        module._metadata_to_dict=lambda value:value
        module.get_metadata_if_exists=self.lookup
        methods=dict(ensure_folder_path=lambda *a,**k:None,list_folder_page=self.listing,
            get_metadata_if_exists=self.lookup,psd_open_metadata=self.lookup,
            get_file_response=self.download,upload_local_file=module.upload_local_file)
        # Current production publisher already supplies strict immutable add.
        # This fixture mocks that SDK boundary; its existing separate contracts
        # cover retry/conflict/streaming. Both benchmark revisions use it.
        def factory(token):
            def create(path,source):
                return self.upload(Path(source).read_bytes(),path,mode='add',autorename=False,strict_conflict=True)
            create.metrics=dict(provider_calls=0,reconciliation_reads=0,recovered_assets=0,retry_cycles=0,rate_limits=0)
            return create
        methods['immutable_asset_uploader']=factory
        return SimpleNamespace(**methods)
