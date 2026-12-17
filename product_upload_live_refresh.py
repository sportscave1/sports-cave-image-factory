"""Queue an image-only refresh of a verified Designs Live master on the paired desktop."""
import json
from uuid import UUID, uuid4

from product_upload_dropbox import selected_data
from auto_editions_source_limits import MAX_SOURCE_BYTES


def queue_revision(data):
    # The queue has a unique (source_id, source_rev) constraint. Keep the original
    # Publish Now record and any ad link separate from each later media request.
    revision = data['source']['rev']
    if data.get('live_media_update'):
        return 'media:' + revision + ':' + data['live_media_update']
    return revision


def check_master(provider, saved):
    source = saved['source']
    current = provider.metadata_if_present(source['id'])
    if not current or any(current.get(k) != source[k] for k in ('id', 'rev', 'content_hash', 'path_display')):
        raise ValueError('The live master changed. Recheck the current PSD before updating.')


def checked_product(source, pid, product):
    from auto_editions import source_identity
    from product_upload_mapping import tags
    from sports_categories import infer_sport_category

    source_identity(pid, source)
    if (product.get('shopify_product_id') != pid or product.get('status') != 'ACTIVE'
            or not product.get('online_store_url') or not product.get('title')):
        raise ValueError('The mapped Shopify listing must be active and available on the Online Store.')
    values = tags(product)
    codes = [v.upper()[9:].replace('_', ' ') for v in values if v.upper().startswith('SC_SPORT_')]
    sport = infer_sport_category(codes or values)
    if not sport:
        raise ValueError('No unique sport was found on this product. Check its Shopify sport tags.')
    return dict(design_name=product['title'], sport=sport, shopify_product_id=pid,
                gallery_before=[i['url'] for i in product.get('images', []) if i.get('url')],
                shopify_handle=product.get('handle'), update_scope='media_only',
                upload_intent='existing_product_refresh')


def mapped_id(cur, source, *, lock=False):
    from product_upload_mapping_hold import held
    cur.execute('SELECT shopify_product_gid,file_path FROM product_psd_mappings WHERE dropbox_file_id=%s'
                + (' FOR SHARE' if lock else ''), (source['id'],))
    matches = cur.fetchall()
    if len(matches) != 1 or matches[0]['file_path'] != source['path_display']:
        raise ValueError('Select a Designs Live master linked to exactly one product in Edition Ops.')
    pid = matches[0]['shopify_product_gid']
    if held(cur, pid, source['id']):
        raise ValueError('The original PSD mapping is pending. Finish mapping before refreshing images.')
    return pid


def queue_update(user, file_id, revision, request_id):
    import os_accounts
    from design_review_metadata import is_working_file
    from product_upload_services import Dropbox
    from product_upload_staff_queue import connect, _lock_upload_queue, _HEADER_DISPLAYS, _enabled
    from psd_directory import approved_file
    from shopify_sync import fetch_product_by_shopify_id

    if not os_accounts.is_admin(user) or not os_accounts.can_access_page(user, 'Files'):
        raise PermissionError('An administrator with Files access must queue a live image update.')
    request_id = str(UUID(str(request_id)))
    if not isinstance(file_id, str) or not file_id.startswith('id:') or not revision:
        raise ValueError('Choose a current Designs Live PSD.')
    source = Dropbox().metadata_if_present(file_id)
    if (not source or not approved_file(source) or source['id'] != file_id or source.get('rev') != revision
            or is_working_file(source['name'])):
        raise ValueError('Select the final current PSD directly in Designs Live.')
    # This path streams a pinned Dropbox master through the preparation worker.
    # Browser uploads and ordinary PSD selection keep their separate intake cap.
    if type(source.get('size')) is not int or not 40 <= source['size'] <= MAX_SOURCE_BYTES:
        raise ValueError('Select a Designs Live PSD up to 2 GiB for an image update.')
    with connect() as conn, conn.cursor() as cur:
        pid = mapped_id(cur, source)
    details = checked_product(source, pid, fetch_product_by_shopify_id(pid))
    title = details['design_name']
    intake, job = uuid4(), uuid4()
    data = selected_data(intake, source)
    data.update(metadata=details, live_media_update=request_id, staff_upload_attempt=str(job),
                gallery_before=details.pop('gallery_before'),
                design_review=dict(decision='approved', at=data['selected_at']))
    with connect() as conn, conn.cursor() as cur:
        _lock_upload_queue(cur)
        if mapped_id(cur, source, lock=True) != pid:
            raise ValueError('The product mapping changed. Select the current PSD again.')
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        device = cur.fetchone()
        if not device:
            raise ValueError('Pair the Upload Companion before queuing an update.')
        cur.execute('''SELECT id,stage,source_rev FROM product_upload_staff_jobs WHERE source_id=%s
                       AND (stage BETWEEN 0 AND 5 OR source_rev=%s) ORDER BY created_at DESC LIMIT 1''',
                    (file_id, queue_revision(data)))
        prior = cur.fetchone()
        if prior:
            if prior['source_rev'] != queue_revision(data) and not prior['source_rev'].startswith('media:' + revision + ':'):
                raise ValueError('Another upload is processing this PSD. Check Uploads before updating.')
            job = prior['id']
            message = 'Already submitted to Uploads'
        else:
            cur.execute("""INSERT INTO product_upload_intakes(id,actor_id,mode,data)
                           VALUES(%s,%s,'UPDATE',%s::jsonb)""",
                        (intake, device['actor_id'], json.dumps(data)))
            cur.execute("""INSERT INTO product_upload_staff_jobs(id,source_id,source_rev,title,sport,intake_id,dispatch_id)
                           VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                        (job, file_id, queue_revision(data), title, details['sport'], intake, job))
            message = 'Image update queued' if _enabled(cur) else 'Image update queued · Uploads paused'
        cur.execute('INSERT INTO product_upload_staff_requests(requester,job_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',
                    (user['id'], job))
    _HEADER_DISPLAYS.invalidate_matching(lambda _: True)
    return dict(job=str(job), title=title, message=message)
