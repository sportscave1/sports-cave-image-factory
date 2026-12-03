import hashlib

from auto_editions_asset_cache import AssetCache


def test_cache_reuses_verified_bytes_and_rejects_corruption(tmp_path):
    cache = AssetCache(8)
    source = tmp_path / 'source'; source.write_bytes(b'asset')
    digest = hashlib.sha256(b'asset').hexdigest()
    cache.remember(digest, source)
    out = tmp_path / 'copy'
    assert cache.copy(digest, out) and out.read_bytes() == b'asset'
    cache.entries[digest].write_bytes(b'wrong')
    assert not cache.copy(digest, out)
    assert not cache.entries


def test_cache_bounds_and_wrong_digest(tmp_path):
    cache = AssetCache(5)
    source = tmp_path / 'source'
    source.write_bytes(b'first')
    first = hashlib.sha256(b'first').hexdigest()
    cache.remember(first, source)
    source.write_bytes(b'next')
    second = hashlib.sha256(b'next').hexdigest()
    cache.remember(first, source)
    cache.remember(second, source)
    assert list(cache.entries) == [second]
    source.write_bytes(b'too large')
    cache.remember(hashlib.sha256(source.read_bytes()).hexdigest(), source)
    assert list(cache.entries) == [second]


def test_a_slow_copy_does_not_hold_the_shared_cache_lock(tmp_path,monkeypatch):
    import threading
    cache=AssetCache(32);source=tmp_path/'source';source.write_bytes(b'first')
    digest=hashlib.sha256(b'first').hexdigest();cache.remember(digest,source)
    entered,release=threading.Event(),threading.Event();original=cache._verified_copy
    def blocked(src,dst,sha):
        if str(dst).endswith('slow'):
            entered.set();assert release.wait(3)
        return original(src,dst,sha)
    monkeypatch.setattr(cache,'_verified_copy',blocked)
    thread=threading.Thread(target=lambda:cache.copy(digest,tmp_path/'slow'));thread.start()
    try:
        assert entered.wait(1)
        assert cache.copy(digest,tmp_path/'fast')
    finally:release.set();thread.join(2)
    assert not thread.is_alive() and (tmp_path/'slow').read_bytes()==b'first'
