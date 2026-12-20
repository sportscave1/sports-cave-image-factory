"""Revision-aware application of an inspected Design Studio staging file."""
from contextlib import nullcontext
import json
import logging
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from design_review_metadata import read_handoff_record
from product_upload_dropbox import REVIEW, approved, within, validate_structure
from product_upload_intake import MAX_BYTES


class ArtworkStructureError(ValueError):
    """A controlled layer diagnostic safe to display in the delivery queue."""


def _same(actual, expected, keys=('id', 'rev', 'path_display', 'content_hash')):
    return bool(actual and all(actual.get(key) == expected.get(key) for key in keys))


def _staged(provider, original, path, kind, *, allow_missing=False):
    original_path = PurePosixPath(original['path_display'])
    candidate = PurePosixPath(path.strip())
    prefix = f'{original_path.stem} - EDIT-{original["rev"]} - {kind}'
    if (candidate.parent != original_path.parent or candidate.suffix.lower() != '.psd'
            or not (candidate.stem == prefix or candidate.stem.startswith(prefix + ' - '))):
        raise ValueError(f'Choose this revision’s {kind.lower()} PSD from the Review folder.')
    metadata = provider.metadata_if_present(str(candidate))
    if metadata is None and allow_missing:
        return None
    if not metadata or not approved(metadata) or metadata['path_display'] != str(candidate):
        raise ValueError(f'The {kind.lower()} PSD is unavailable.')
    return metadata


def _verify_saved(provider, source):
    with provider.api.get_verified_psd_stream(provider.token, source['id'], source['rev']) as receipt:
        if not _same(receipt, source, ('id', 'rev', 'content_hash', 'size')):
            raise ValueError('The retained PSD could not be reopened at its verified revision.')


def _cleanup(provider, canonical, temporary_files):
    warnings = []
    for temporary in temporary_files:
        path = temporary['path_display']
        try:
            if not _same(provider.metadata_if_present(canonical['id']), canonical):
                raise ValueError('The canonical PSD changed before cleanup.')
            if not _same(provider.metadata_if_present(path), temporary):
                raise ValueError('The temporary PSD changed before cleanup.')
            try:
                provider.api.delete_path_recoverable(provider.token, path, root_path=provider.context['root_path'],
                                                     expected_revision=temporary['rev'])
            except Exception:
                if provider.metadata_if_present(temporary['id']) is not None:
                    raise
            if provider.metadata_if_present(temporary['id']) is not None:
                raise ValueError('Dropbox did not confirm removal of the temporary PSD.')
        except Exception:
            warnings.append(f'Could not remove {PurePosixPath(path).name}.')
    return warnings


def keep_original(provider, original, paths):
    """Retain the exact original and remove only the selected drafts for this revision."""
    if not approved(original) or not within(original['path_display'], REVIEW):
        raise ValueError('Only originals inside the Review folder can be kept here.')
    paths = list(dict.fromkeys(path.strip() for path in paths if path.strip()))
    if not paths:
        raise ValueError('Enter the exact Dropbox paths of the PSD drafts from the completed edit.')
    prefix = f'{PurePosixPath(original["path_display"]).stem} - EDIT-{original["rev"]} - '
    temporary = []
    for line in paths:
        # The Edit run can carry its own receipts through to the fallback control.
        fields = [field.strip() for field in line.split(' | ', 2)]
        path = fields[0]
        if len(fields) not in (1, 3) or (len(fields) == 3 and not all(fields)):
            raise ValueError('Enter a draft path or a path followed by its Dropbox file ID and revision.')
        kind = PurePosixPath(path).stem.removeprefix(prefix).split(' - ', 1)[0]
        if kind not in ('TRIAL', 'STAGING', 'BACKUP'):
            raise ValueError('Choose only trial, staging or backup PSDs for this exact edit revision.')
        draft = _staged(provider, original, path, kind, allow_missing=True)
        if len(fields) == 3:
            _, file_id, revision = fields
            if (draft and (draft['id'], draft['rev']) != (file_id, revision)) or (
                    not draft and provider.metadata_if_present(file_id) is not None):
                raise ValueError('A draft differs from its recorded Dropbox identity or revision.')
        if draft:
            if draft['id'] == original['id'] or (kind == 'BACKUP' and draft.get('content_hash') != original.get('content_hash')):
                raise ValueError('A selected draft or backup could not be verified for this edit.')
            temporary.append(draft)
    if not _same(provider.metadata_if_present(original['id']), original):
        raise ValueError('The original PSD changed. Refresh Design Studio and review the current revision.')
    _verify_saved(provider, original)
    return _cleanup(provider, original, temporary)


def _source_objects(layers):
    """Pin the editable source behind a flattened Companion retouch reference."""
    objects = tuple((layer.layer_id, layer.name, layer.bbox) for layer in layers
                    if layer.kind == 'smartobject')
    ids = {identity for identity, _, _ in objects}
    if not ids or len(ids) != len(objects) or min(ids) < 0:
        return ()
    return objects


def _original_objects(document, plaque):
    # An earlier Companion edit already moved the source under this group.
    # Match both those objects and any ungrouped originals, excluding the badge.
    sources = [layer for layer in document if layer.name == 'ORIGINAL REVIEW SOURCE']
    if not sources:
        return _source_objects(layer for layer in document if layer is not plaque)
    if len(sources) != 1 or not sources[0].is_group() or sources[0].is_visible():
        return ()
    return _source_objects(layer for layer in document.descendants() if layer is not plaque)


def _retouch_reference(document, original_objects):
    sources = [layer for layer in document if layer.name == 'ORIGINAL REVIEW SOURCE']
    # The description after the separator comes from the current edit brief.
    prefix = 'GENERATION 1 | '
    references = [layer for layer in document if layer.name.startswith(prefix)
                  and layer.name[len(prefix):].strip()]
    if not original_objects or len(sources) != 1 or len(references) != 1:
        return False
    source, reference = sources[0], references[0]
    return (source.is_group() and not source.is_visible()
            and _source_objects(source.descendants()) == original_objects
            and reference.kind == 'pixel' and not reference.is_visible() and reference.has_pixels()
            and reference.bbox == (0, 0, document.width, document.height))


def _draft_layers(layers):
    """Fingerprint a flat, editable draft without holding two PSDs in memory."""
    from hashlib import sha256
    layers = list(layers)
    if (not _source_objects(layers) or len({layer.layer_id for layer in layers}) != len(layers)
            or any(layer.layer_id < 0 or layer.kind not in ('pixel', 'smartobject') for layer in layers)):
        return ()
    result = []
    for layer in layers:
        embedded = None
        if layer.kind == 'smartobject':
            obj = layer.smart_object
            if obj.kind != 'data':
                return ()
            embedded = sha256(obj.data).digest()
        result.append((layer.layer_id, sha256(layer._record.tobytes()).digest(),
                       sha256(layer._channels.tobytes()).digest(), embedded))
    return tuple(result)


def _complete_draft_archive(document, expected):
    if not expected:
        return False
    sources = [layer for layer in document if layer.name == 'ORIGINAL REVIEW SOURCE']
    finals = [layer for layer in document if layer.name == 'FINAL POLISHED ARTWORK']
    if (len(sources) != 1 or not sources[0].is_group() or sources[0].is_visible()
            or len(finals) != 1 or not finals[0].is_group() or not finals[0].is_visible()):
        return False
    return (_draft_layers(sources[0]) == expected
            and any(layer.kind == 'pixel' and layer.is_visible() and layer.has_pixels()
                    and layer.bbox == (0, 0, document.width, document.height) for layer in finals[0]))


def _pixel_master(layers):
    """Create exports can have anonymous pixel layers (all IDs -1). Pin bytes in order."""
    from hashlib import sha256
    layers = list(layers)
    if (any(layer.kind != 'pixel' for layer in layers)
            or sum(layer.name == 'ORIGINAL EDITABLE ARTWORK' and not layer.is_visible()
                   for layer in layers) != 1):
        return ()
    return tuple((sha256(layer._record.tobytes()).digest(), sha256(layer._channels.tobytes()).digest())
                 for layer in layers)


def _described_pixel_edit(document, expected):
    """Verify a labelled correction over a full-size base against the exact Create master."""
    if not expected:
        return False
    sources = [layer for layer in document if layer.name == 'ORIGINAL REVIEW SOURCE']
    if len(sources) != 1 or sources[0].is_visible():
        return False
    source = sources[0]
    canvas = (0, 0, document.width, document.height)
    if source.is_group():
        originals = source
    else:
        # Earlier exports kept the editable stack in place with a hidden full-canvas copy.
        if source.kind != 'pixel' or not source.has_pixels() or source.bbox != canvas:
            return False
        originals = list(document)[:len(expected)]
    if _pixel_master(originals) != expected:
        return False

    for role, visible in (('ORIGINAL EDITABLE ARTWORK', False), ('FINAL POLISHED ARTWORK', True)):
        prefix = role + ' | '
        matches = [layer for layer in document if layer.name == role or layer.name.startswith(prefix)]
        if len(matches) != 1:
            return False
        layer = matches[0]
        if (layer.kind != 'pixel' or not layer.has_pixels() or layer.is_visible() != visible
                or (layer.name != role and not layer.name[len(prefix):].strip())):
            return False
    return any(layer.kind == 'pixel' and layer.is_visible() and layer.has_pixels()
               and layer.bbox == canvas for layer in document)


def _inspect(original, trial, staged, *, collector_layers=None, companion_edit=False, confirmed_draft=False,
             scene_background=None):
    from auto_editions_colour_source import inspect_psd
    from psd_tools import PSDImage

    for path in dict.fromkeys((original, trial, staged)):
        validate_structure(path)
    first, final = (inspect_psd(p) for p in (original, staged))
    for field in ('width', 'height', 'icc', 'mode', 'depth'):
        if first[field] != final[field]:
            raise ValueError('Staging dimensions, colour profile or pixel format differ from the original.')

    if scene_background is not None:
        if not companion_edit or not confirmed_draft or collector_layers:
            raise ValueError('Only an unnumbered, confirmed draft can receive a new collector pair.')
        from design_scene import scene_source, verify_scene
        import gc
        expected = scene_source(PSDImage.open(original))
        gc.collect()
        verify_scene(PSDImage.open(staged), expected, scene_background)
        return

    def collector(path):
        document = PSDImage.open(path)
        layers = list(document.descendants())
        items = {}
        for name in ('SC_EDITION_PLAQUE', 'SC_EDITION_NUMBER'):
            matches = [layer for layer in layers if layer.is_visible() and layer.name == name]
            if not matches and companion_edit and path == original and not collector_layers:
                # A normal Create ZIP has no edit-specific layer map. Resolve
                # the legacy pair on the source and still compare both IDs.
                if name == 'SC_EDITION_PLAQUE':
                    matches = [layer for layer in layers if layer.is_visible() and layer.kind == 'smartobject'
                               and layer.name == 'limited-edition-plaque']
                else:
                    import re
                    matches = [layer for layer in layers if layer.is_visible() and layer.kind == 'type'
                               and layer.name == layer.text and re.fullmatch(r'[0-9]+\s*/\s*[0-9]+', layer.text)]
            if not matches and collector_layers:
                selected = collector_layers[name]
                matches = [layer for layer in layers if layer.is_visible()
                           and layer.layer_id == selected['layer_id'] and layer.name == selected['name']]
                if name == 'SC_EDITION_PLAQUE' and any(layer.kind != 'smartobject' for layer in matches):
                    raise ValueError('The legacy collector plaque must remain its original smart object.')
            if len(matches) != 1:
                raise ValueError(f'The PSD must contain exactly one visible {name} layer.')
            items[name] = matches[0]
        number, plaque = items['SC_EDITION_NUMBER'], items['SC_EDITION_PLAQUE']
        if number.kind != 'type' or not number.text.strip():
            raise ValueError('SC_EDITION_NUMBER must contain editable text.')
        return document, number, plaque

    # Retain scalar collector facts, not a second large PSD's layer tree.
    def original_collector():
        doc, number, plaque = collector(original)
        objects = _original_objects(doc, plaque) if companion_edit else ()
        archive = ()
        if companion_edit and confirmed_draft and number.parent is doc and plaque.parent is doc:
            try:
                archive = _draft_layers(layer for layer in doc if layer is not plaque and layer is not number)
            except (AttributeError, ValueError, KeyError, TypeError):
                # Unsupported embedded data cannot prove this optional archive.
                # The ordinary named layers and retouch checks still apply.
                archive = ()
        pixels = _pixel_master(layer for layer in doc if layer is not plaque and layer is not number) if companion_edit else ()
        return number.text, number.layer_id, plaque.kind, plaque.layer_id, objects, archive, pixels

    (original_text, original_number_id, original_plaque_kind, original_plaque_id,
     original_objects, archive, pixels) = original_collector()
    # psd-tools layers reference their parent document; release cycles before
    # loading another master, especially for large layered Review files.
    import gc
    gc.collect()
    document, number, plaque = collector(staged)
    if (number.text != original_text or number.layer_id < 0 or number.layer_id != original_number_id
            or plaque.kind != original_plaque_kind or plaque.layer_id < 0 or plaque.layer_id != original_plaque_id):
        raise ValueError('The staged PSD must preserve the original plaque and editable number layers.')
    if not (plaque.left <= number.left < number.right <= plaque.right
            and plaque.top <= number.top < number.bottom <= plaque.bottom):
        raise ValueError('The editable edition number must be aligned inside the plaque.')
    if pixels and any(layer.name.startswith(('ORIGINAL EDITABLE ARTWORK | ', 'FINAL POLISHED ARTWORK | '))
                      for layer in document):
        if not _described_pixel_edit(document, pixels):
            raise ArtworkStructureError('Check the preserved source layers, hidden editable artwork and visible final artwork.')
        return
    for name, visible in (('ORIGINAL REVIEW SOURCE', False),
                          ('ORIGINAL EDITABLE ARTWORK', False),
                          ('FINAL POLISHED ARTWORK', True)):
        matches = [layer for layer in document if layer.name == name]
        if (not matches and companion_edit and name == 'ORIGINAL EDITABLE ARTWORK'
                and (_retouch_reference(document, original_objects) or _complete_draft_archive(document, archive))):
            continue
        if len(matches) != 1 or matches[0].is_visible() != visible:
            raise ArtworkStructureError(f'The staged PSD must contain one {"visible" if visible else "hidden"} {name} layer or group.')


def apply(provider, original, trial_path, staged_path, *, title='', review_notes='', title_guard=nullcontext, companion=None):
    """Replace the exact verified revision and keep its ID even if the title changes."""
    if not approved(original) or not within(original['path_display'], REVIEW):
        raise ValueError('Only originals inside the Review folder can be replaced here.')
    staged = _staged(provider, original, staged_path, 'STAGING')
    trial = _staged(provider, original, trial_path, 'TRIAL') if trial_path.strip() else staged
    current = provider.metadata_if_present(original['id'])
    if not _same(current, original):
        raise ValueError('The original revision changed. The current original and staged result were retained.')
    if any(type(item.get('size')) is not int or not 40 <= item['size'] <= MAX_BYTES
           for item in (original, trial, staged)):
        raise ValueError('Review replacement supports layered PSDs up to 1 GiB per file. Keep the original and staged result for a revision-aware desktop replacement.')
    api, token, root = provider.api, provider.token, provider.context['root_path']
    path = original['path_display']
    record = read_handoff_record(provider, original)
    staged_record = read_handoff_record(provider, staged)
    if staged_record and any(staged_record[0].get(field) != staged[key] for field, key in
                             (('dropbox_file_id', 'id'), ('dropbox_revision', 'rev'), ('dropbox_path', 'path_display'))):
        staged_record = None
    if companion:
        if (not record or not staged_record or not _same(staged, companion['metadata'])
                or not _same(staged_record[1], companion['receipt'])
                or staged_record[0].get('review_edit_job_id') != companion['edit_id']):
            raise ValueError('Companion staging revisions changed. Original preserved.')
    if record and staged_record:
        from psd_directory import product_id
        before, after = record[0], staged_record[0]
        if (before.get('upload_intent') != after.get('upload_intent') or
                product_id({'shopify_product_id': before.get('existing_shopify_product_id')}) !=
                product_id({'shopify_product_id': after.get('existing_shopify_product_id')})):
            raise ValueError('The staged edit must preserve the original upload intent and exact Shopify target.')
    edit_receipt = (staged_record or ({},))[0]
    if edit_receipt.get('review_edit_job_id'):
        from uuid import UUID
        try:
            UUID(edit_receipt['review_edit_job_id'])
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError('The staged edit receipt is invalid.') from error
        if (edit_receipt.get('review_edit_source_id') != original['id']
                or edit_receipt.get('review_edit_source_revision') != original['rev']):
            raise ValueError('The staged edit receipt belongs to another source revision.')
    collector_layers = edit_receipt.get('collector_source_layers')
    if collector_layers is not None:
        expected = {'SC_EDITION_PLAQUE', 'SC_EDITION_NUMBER'}
        if (not edit_receipt.get('review_edit_job_id') or not isinstance(collector_layers, dict)
                or set(collector_layers) != expected
                or any(not isinstance(item, dict) or set(item) != {'layer_id', 'name'}
                       or type(item['layer_id']) is not int or item['layer_id'] < 0
                       or not isinstance(item['name'], str) or not item['name'].strip()
                       for item in collector_layers.values())
                or len({item['layer_id'] for item in collector_layers.values()}) != 2):
            raise ValueError('Legacy collector layers require an exact source-bound edit receipt and two distinct layer identities.')
    title = title.strip() or (str(staged_record[0].get('design_title') or '').strip()
                              if record and staged_record else '')
    review_notes = review_notes.strip()
    if review_notes and not record:
        raise ValueError('A matching upload JSON is required to retain unresolved review notes during replacement.')
    if title:
        from design_review_title import title_destination
        title_destination(original, title)
        if not record:
            raise ValueError('A matching upload JSON is required to save a new design title.')
    suffix = ' - ' + companion['edit_id'] if companion else ''
    backup_path = path[:-4] + f' - EDIT-{original["rev"]} - BACKUP{suffix}.psd'
    from auto_editions import file_hash
    with TemporaryDirectory(prefix='sc-design-edit-') as directory:
        files, downloaded = [], {}
        for name, source in zip(('original', 'trial', 'staging'), (original, trial, staged)):
            identity = (source['id'], source['rev'])
            if identity in downloaded:
                files.append(downloaded[identity])
                continue
            file = Path(directory) / f'{name}.psd'
            provider.download(source, file)
            if file_hash(file, dropbox=True) != source['content_hash']:
                raise ValueError('A downloaded PSD did not match its exact Dropbox revision.')
            files.append(file)
            downloaded[identity] = file
        if companion:
            from hashlib import sha256
            with files[2].open('rb') as stream:
                digest = sha256()
                for block in iter(lambda: stream.read(1048576), b''):
                    digest.update(block)
            if digest.hexdigest() != edit_receipt.get('psd_sha256'):
                raise ValueError('Companion PSD digest does not match the staged JSON.')
        expected_copy = staged
        if companion and companion.get('scene_background_sha256'):
            if collector_layers or edit_receipt.get('review_status') != 'needs_attention':
                raise ValueError('Scene proofs require review.')
            _inspect(*files, companion_edit=True, scene_background=companion['scene_background_sha256'],
                     confirmed_draft=companion.get('confirmed_draft') is True and
                     record[0].get('upload_intent') == 'new_product')
        elif companion and collector_layers is None:
            draft = companion.get('confirmed_draft') is True and record[0].get('upload_intent') == 'new_product'
            try:
                _inspect(*files, companion_edit=True, confirmed_draft=draft)
            except ArtworkStructureError as error:
                if draft:
                    raise
                # The downloaded pair has already passed revision, identity, target and digest checks.
                # Keep the Dropbox staging receipt unchanged. Repair a separate local copy once.
                from design_edit_repair import repair_labels
                repaired = Path(directory) / 'verified-labels.psd'
                try:
                    digest = repair_labels(files[0], files[2], repaired)
                except Exception:
                    logging.getLogger(__name__).exception('Could not prove a lossless layer repair')
                    raise error
                if not digest:
                    raise
                _inspect(files[0], repaired, repaired, companion_edit=True)
                expected_copy = dict(content_hash=file_hash(repaired, dropbox=True), size=repaired.stat().st_size)
                edit_receipt['psd_sha256'] = digest
                companion['label_repair'] = dict(source_hash=staged['content_hash'], sha256=digest, **expected_copy)
                files[2] = repaired
        else:
            _inspect(*files, **({'collector_layers': collector_layers} if collector_layers is not None else {}))
        if not _same(provider.metadata_if_present(original['id']), original):
            raise ValueError('The original changed during verification. The staged result was retained.')
        backup = provider.metadata_if_present(backup_path)
        if not backup:
            backup = api.copy_path(token, path, backup_path, root_path=root)
        if not _same(backup, dict(original, path_display=backup_path), ('path_display', 'content_hash')):
            raise ValueError('The original backup could not be verified. The original was retained.')
        for temporary in (trial, staged):
            if not _same(provider.metadata_if_present(temporary['id']), temporary):
                raise ValueError('A trial or staged PSD changed during verification. The original was retained.')
        final = api.upload_revision(token, path, files[2], original['rev'])
        current = provider.metadata_if_present(original['id'])
        if not _same(current, final) or not _same(final, original, ('id', 'path_display')):
            raise ValueError('Replacement identity could not be confirmed. The backup, trial and staged file were retained.')
        try:
            if not _same(final, expected_copy, ('content_hash', 'size')):
                raise ValueError('The canonical copy does not match staging.')
            _verify_saved(provider, final)
        except Exception as error:
            restored = api.upload_revision(token, path, files[0], final['rev'])
            if not _same(restored, original, ('id', 'path_display', 'content_hash', 'size')):
                raise ValueError('Rollback verification is pending. The backup and staged files were retained.') from error
            if record:
                data, sidecar = record
                data['dropbox_revision'] = restored['rev']
                handoff = Path(directory) / 'rollback-handoff.json'
                handoff.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
                try:
                    api.upload_revision(token, sidecar['path_display'], handoff, sidecar['rev'])
                except Exception:
                    logging.getLogger(__name__).warning('Design rollback metadata update failed')
            raise ValueError('Final verification failed. The original was restored and the trial and staged files were retained.') from error
        warnings = []
        metadata_saved = False
        if record:
            data, sidecar = record
            if staged_record:
                data.update({key: staged_record[0][key] for key in
                             ('design_title', 'design_story', 'review_status', 'review_notes', 'psd_sha256')
                             if key in staged_record[0]})
                for field in ('review_edit_job_id', 'review_edit_source_id', 'review_edit_source_revision', 'collector_source_layers'):
                    data.pop(field, None)
                    if field in staged_record[0]:
                        data[field] = staged_record[0][field]
            data.update(dropbox_file_id=final['id'], dropbox_revision=final['rev'],
                        dropbox_path=final['path_display'])
            if title:
                data.update(design_title=title, product_name=title)
            if review_notes:
                previous_notes = str(data.get('review_notes') or '').strip()
                data.update(review_status='needs_attention',
                            review_notes='\n'.join(note for note in (previous_notes, review_notes) if note))
            handoff = Path(directory) / 'handoff.json'
            handoff.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            try:
                api.upload_revision(token, sidecar['path_display'], handoff, sidecar['rev'])
                saved = read_handoff_record(provider, final)
                if not saved or saved[0] != data or saved[1]['id'] != sidecar['id']:
                    raise ValueError('The updated handoff could not be verified against the saved PSD.')
                metadata_saved = True
            except Exception:
                warnings.append('The canonical PSD is verified. Its upload metadata still needs a revision update.')
                logging.getLogger(__name__).warning('Design replacement metadata update failed')
        if staged_record and not record:
            warnings.append('The verified staging JSON is retained until canonical upload metadata is created and verified.')
        if not warnings:
            temporary = (trial, staged, backup) if trial['id'] != staged['id'] else (staged, backup)
            if staged_record:
                temporary += (staged_record[1],)
            warnings.extend(_cleanup(provider, final, temporary))
        if title and metadata_saved:
            from design_review_title import sync_review_title
            try:
                final, warning = sync_review_title(provider, final, confirmed=True, guard=title_guard)
                if warning:
                    warnings.append(warning)
            except ValueError as error:
                warnings.append(str(error))
            except Exception:
                logging.getLogger(__name__).exception('Design replacement title sync failed')
                warnings.append('The new title was saved in JSON. Refresh Design Studio to retry the Dropbox rename.')
    return final, backup, warnings
