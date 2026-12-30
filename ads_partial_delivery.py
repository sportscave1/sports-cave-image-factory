"""Collect existing successful exports after a rejection, without generation."""
import time


def saved_count(value):
    import design_publish_ad as ads
    return sum(name in (value.get('artifacts') or {}) for name in ads.COVERS.values())


def refresh_rejections(value):
    """Only confirmed, slot-specific refusals from a completed staged export."""
    import re
    from design_publish_ad import COVERS

    missing = value.get('unavailable_covers') or {}
    blocker = value.get('blocked_collection') or {}
    if (value.get('source') != 'creative_refresh' or value.get('cover_index') != 4
            or value.get('posting_id') or value.get('partial_posting') or not missing
            or value.get('review_failed_covers') or not set(missing) <= {'0', '1', '2'}):
        return []
    names = list(COVERS.values())
    slots = sorted(map(int, missing))
    excluded = blocker.get('excluded') or []
    if len(excluded) != len(slots) or set(excluded) != {names[i] for i in slots}:
        return []
    for i in slots:
        if (names[i] in (value.get('artifacts') or {}) or str(i) in value.get('studio_covers', {})
                or not re.match(rf"Image {i+1} was (?:rejected|blocked) by the (?:image )?provider['’]s "
                                r"safety system \(moderation_blocked\)\. No image was returned\.",
                                str(missing[str(i)]), re.I)):
            return []
    return slots


def resume_saved_stages(value, *, play=False):
    """Lift the old staged review hold only on an explicit resume, never a poll."""
    if not play and (value.get('blocked_collection') or {}).get('photoshop'):
        raise ValueError('Use Play to resume the saved Photoshop recovery.')
    if (value.get('stage') == 'failed' and value.get('cover_index') == 4
            and value.get('unavailable_covers') and not value.get('posting_id')):
        blocker = value.get('blocked_collection') or {}
        if blocker:
            # A queued Play gets its full download window on first claim.
            blocker.pop('started_at', None)
            blocker.update(state='collecting')
            if play and refresh_rejections(value):
                blocker['photoshop'] = True
            if not blocker.get('photoshop'):
                blocker.pop('review_only', None)


def _available_routes(value):
    """Require a complete set of receipts for every non-rejected slot."""
    import design_publish_ad as ads
    blocker = value.get('blocked_collection') or {}
    excluded = blocker.get('excluded') or []
    if (blocker.get('state') != 'saved' or len(excluded) not in (1, 2)
            or any(name not in ads.COVERS.values() for name in excluded)
            or len(set(excluded)) != len(excluded)):
        return []
    if 'cover_index' in value:
        # Never infer a rejected slot from a failed download or a missing file.
        rejected = {str(i) for i, name in enumerate(ads.COVERS.values()) if name in excluded}
        if value['cover_index'] != 4 or set(value.get('unavailable_covers') or {}) != rejected:
            return []
    receipts = value.get('artifacts') or {}
    routes = [route for route, name in ads.COVERS.items() if name not in excluded]
    names = ['ad_copy.csv', *(ads.COVERS[route] for route in routes)]
    if any(not all(receipts.get(name, {}).get(k) for k in ('id','rev','hash','size')) for name in names):
        return []
    if len({receipts[ads.COVERS[route]]['hash'] for route in routes}) != len(routes):
        return []
    return routes


def posting_routes(value):
    """Recheck the frozen routes before posting or resuming the same submission."""
    import design_publish_ad as ads
    routes = _available_routes(value)
    if not value.get('partial_posting') or not routes or routes != value.get('partial_routes'):
        raise ValueError('Partial posting requires the saved original, non-rejected routes.')
    return [(route, ads.COVERS[route]) for route in routes]


def prepare_available(value):
    if refresh_rejections(value) or (value.get('blocked_collection') or {}).get('photoshop'):
        return False
    if value.get('source') == 'new_ads':
        return False  # Keep completed exports for review. Never submit a partial New Ads pack.
    routes = _available_routes(value)
    if not routes or value.get('posting_id'):
        return False
    value.update(partial_posting=True, partial_routes=routes)
    return True


def begin(value, reason):
    import design_publish_ad as ads
    # Only an exact saved chat and named missing slots authorize collection.
    # An unknown blocker retains the normal terminal review behavior.
    excluded = [name for name in ads.COVERS.values() if name in reason]
    if (value.get('posting_id') or not value.get('folder') or not excluded
            or not ads.CHAT.fullmatch(value.get('chat_url', ''))):
        return False
    value.setdefault('blocked_collection', dict(reason=reason, excluded=excluded,
                                               started_at=time.time()))
    value.update(stage='generating', collect_only=True, chat_generating=False)
    value.pop('prompt', None)
    return True


def advance(value, event):
    import design_publish_ad as ads
    from ads_companion_transfer import delivery
    blocker = value['blocked_collection']
    # Queued collection starts its deadline when it first owns the worker slot.
    blocker.setdefault('started_at', time.time())
    payload = delivery(value)
    if blocker.get('photoshop'):
        if not refresh_rejections(value):
            raise ValueError('Check the saved rejection and cover receipts before Photoshop placement.')
        payload.update(preflight=True, export_recovery=True)
        if not payload['missing']:
            from ads_studio import recover_export
            reply = recover_export(value, payload)
            ads.write(ads.PREFIX+value['upload'], value)
            return reply
        # A previous download failure may still be in Edge before it sees Play.
        if event.get('resume_token') != value.get('resume_token'):
            event = {}
    if not payload['missing'] or event.get('transfer_failed') is True or time.time()-blocker['started_at'] > 600:
        blocker['state'] = 'saved' if not payload['missing'] else 'needs_download_review'
        if not payload['missing'] and not blocker.get('review_only') and prepare_available(value):
            covers = 'one saved cover' if len(value['partial_routes']) == 1 else 'two saved covers'
            value['detail'] = f'Continuing with {covers} and matching copy. ' + blocker['reason']
            ads.write(ads.PREFIX+value['upload'], value)
            return None
        value.update(stage='failed', recovery_checked_version=1,
            detail=blocker['reason'] + (' Completed exports saved; missing images require review.'
                if not payload['missing'] else ' Existing export collection needs review; saved files retained.'))
        ads.write(ads.PREFIX+value['upload'], value)
        return {}
    value['detail'] = 'Saving available images and CSV; rejected slots remain blocked for review.'
    ads.write(ads.PREFIX+value['upload'], value)
    return payload
