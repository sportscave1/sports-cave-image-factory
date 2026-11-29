from copy import deepcopy
import json,time
import pytest
import orders_feed as feed


def catalog(count):
    raw=[dict(edition_order_id=i,order='#SYN'+str(i),shopify_order_id=str(i),shopify_line_item_id=str(i)) for i in range(1,count+1)]
    rows=[dict(id='allocation:'+str(i),revision=('a' if i%2 else 'b')*64,cells={'order':'#SYN'+str(i),'prodigi':''},
               review={'status':'Queued','can_restart':False},state={'tone':'pending'}) for i in range(1,count+1)]
    return dict(raw=raw,rows=rows,version='c'*64)


@pytest.fixture
def page_source(monkeypatch):
    data=catalog(10000)
    feed._windows.clear()
    monkeypatch.setattr(feed,'snapshot',lambda *a,**kw:(deepcopy(data),False))
    return data,{r['id']:r for r in data['rows']}


def test_history_is_returned_as_50_units_with_full_counts_and_bounded_recall(page_source):
    data,initial=page_source;actor={'id':'synthetic'}
    start=time.perf_counter()
    result=feed.page_window(actor,'',page=37,initial=initial)
    assert len(result['rows'])==50 and result['order'][0]=='allocation:1851'
    assert result['page_info']['counts']['all']==10000 and result['page_info']['total']==10000
    assert len(feed.recalled(actor,'',result['version'])['raw'])==50
    assert feed.recalled({'id':'different'},'',result['version']) is None
    assert len(json.dumps(result))<50000
    print('QA_BENCH '+json.dumps(dict(history_units=10000,page_units=50,response_bytes=len(json.dumps(result)),local_elapsed_ms=round((time.perf_counter()-start)*1000,2))))


def test_filters_are_global_and_open_siblings_are_pinned_without_changing_page_counts(page_source):
    data,initial=page_source
    for row in data['rows'][:3]:row['review'].update(status='Needs review',can_restart=True)
    for row in data['rows'][10:23]:row['review']['order_url']='https://fixture.invalid/order/1'
    initial.update({r['id']:r for r in data['rows']})
    result=feed.page_window({'id':'synthetic'},'',page=1,filter='attention',opened='allocation:11',initial=initial)
    assert result['page_info']['page']==0 and result['page_info']['total']==3
    assert sum(not r['pinned'] for r in result['rows'])==3
    assert sum(r['pinned'] for r in result['rows'])==13
    assert len(result['rows'])==16


def test_pin_transitions_are_included_even_when_the_underlying_row_revision_is_unchanged(page_source):
    _,initial=page_source;actor={'id':'synthetic'}
    before=feed.page_window(actor,'',opened='allocation:70',initial=initial)
    known={r['id']:r['revision'] for r in before['rows']}
    after=feed.page_window(actor,'',page=1,opened='allocation:70',known=known,initial=initial)
    assert next(r for r in after['rows'] if r['id']=='allocation:70')['pinned'] is False


def test_current_attention_counts_use_small_status_projection_without_reloading_history(page_source,monkeypatch):
    import orders_prodigi_grid as grid,orders_page,orders_display_reads,psd_directory
    data,_=page_source;reads=[]
    monkeypatch.setattr(feed,'allowed',lambda _:True)
    def states(ids,**kw):
        reads.append(kw)
        return {'1':{'status':'Needs review','message':'Synthetic changed source','checks':{}}}
    monkeypatch.setattr(grid,'batch_status',states)
    monkeypatch.setattr(orders_page,'_display_rows',lambda rows,**kw:rows)
    monkeypatch.setattr(orders_display_reads,'download_links',lambda _: {})
    monkeypatch.setattr(psd_directory,'page_directory',lambda: {})
    result=feed.page_window({'id':'synthetic'},'',filter='attention')
    assert result['page_info']['counts']['attention']==1 and result['page_info']['total']==1
    assert any(v.get('summary') is True for v in reads)
    assert result['order']==['allocation:1']


@pytest.mark.parametrize('page,filter',[(-1,'all'),(True,'all'),(1,'unknown'),(10001,'all')])
def test_invalid_page_requests_are_rejected(page_source,page,filter):
    with pytest.raises(ValueError):feed.page_window({'id':'synthetic'},'',page=page,filter=filter)
