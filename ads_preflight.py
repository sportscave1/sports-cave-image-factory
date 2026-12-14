"""New Ads only. The paired Companion supplies originals under the Ads lease."""
import csv
from io import BytesIO, StringIO
import time

from PIL import Image, ImageCms, ImageOps

import design_publish_ad as ads
from ads_companion_transfer import FILES, content_hash, progress


def identity(value, name, response):
    job = value['upload']
    chat = value.get('chat_url', '')
    if not ads.CHAT.fullmatch(chat) or not value.get('folder', '').endswith('/new-ads-' + job):
        raise ValueError('Wrong job folder or conversation.')
    if name not in FILES or not response:
        raise ValueError('Missing slot or original response.')
    return dict(job=job, chat=chat, slot=name, response=response)


def cover(data):
    try:
        with Image.open(BytesIO(data), formats=['JPEG']) as image:
            if image.width != image.height or not 1024 <= image.width <= 8192:
                raise ValueError(f'Expected square original, 1024-8192 px. Got {image.width}x{image.height}.')
            image.load()
            profile = image.info.get('icc_profile')
            if image.mode == 'CMYK' and not profile:
                raise ValueError('CMYK cover needs a colour profile.')
            if (image.mode == 'RGB' and image.width == 1024 and not profile
                    and image.getexif().get(274, 1) == 1):
                return data
            rgb = ImageOps.exif_transpose(image)
            if profile:
                rgb = ImageCms.profileToProfile(rgb, BytesIO(profile), ImageCms.createProfile('sRGB'), outputMode='RGB')
            else:
                rgb = rgb.convert('RGB')
            if rgb.width != 1024:
                rgb = rgb.resize((1024, 1024), Image.Resampling.LANCZOS)
            output = BytesIO()
            # Embed a stable sRGB profile (lcms timestamps generated profiles).
            icc = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
            icc[24:36] = bytes.fromhex('07d000010001000000000000')
            rgb.save(output, 'JPEG', quality=95, subsampling=0, icc_profile=bytes(icc))
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError, ImageCms.PyCMSError) as error:
        raise ValueError('Unreadable JPEG or colour profile.') from error


def copy_rows(data, result):
    import ads_page
    parsed = ads_page.parse_instant_experience_copy_csv(data, result)
    reader = csv.DictReader(StringIO(data.decode('utf-8-sig'), newline=''))
    rows = [{ads_page._normalise_ads_copy_csv_header(k): v for k, v in row.items()} for row in reader]
    if (len(rows) != 3 or {row.get('route_key', '').strip() for row in rows} != set(ads.COVERS)
            or any(row.get('variation', '').strip() != '1' for row in rows)):
        raise ValueError('Expected one copy row per cover, variation 1.')
    return parsed


def receipt(meta, path, data):
    digest = content_hash(data)
    if (not meta or meta.get('path_display') != path or meta.get('content_hash') != digest
            or meta.get('size') != len(data) or not meta.get('id') or not meta.get('rev')):
        raise ValueError('Saved file missing or different. Existing files preserved.')
    return dict(id=meta['id'], rev=meta['rev'], hash=digest, size=len(data))


def store(dbx, path, data):
    from dropbox.files import WriteMode
    root = dbx.context['root_path']
    if not dbx.api.path_is_within_root(path, root):
        raise ValueError('Destination outside Files root.')
    existing = dbx.api.get_metadata_if_exists(dbx.token, path, missing_only=True)
    if not existing:
        client = dbx.api.team_space_client(dbx.token)
        created = client.files_upload(data, path, mode=WriteMode.add, autorename=False, strict_conflict=True)
        existing = dbx.api._metadata_to_dict(created)
    return receipt(existing, path, data)


def save(value, name, response, data):
    from product_upload_services import Dropbox
    binding = identity(value, name, response)
    if not response.startswith('studio-') and value.get('cover_index', 4) < 4:
        raise ValueError('Wait for the approved export turn.')
    if name == 'ad_copy.csv':
        copy_rows(data, value['result'])
        final = data
    else:
        final = cover(data)
    digest = content_hash(final)
    for slot, saved in value.get('artifacts', {}).items():
        if slot == name or saved['hash'] == digest:
            raise ValueError(f'Already occupied by {slot}.')
    dbx = Dropbox()
    folder = value['folder']
    source = dict(hash=content_hash(data), size=len(data))
    if final != data:
        parent = folder + '/Originals'
        dbx.api.ensure_folder_path(dbx.token, parent, root_path=dbx.context['root_path'])
        source = store(dbx, parent + '/' + source['hash'] + '-' + name, data)
    saved = store(dbx, folder + '/' + name, final)
    value.setdefault('artifacts', {})[name] = dict(saved, binding=binding, original=source)
    value.setdefault('response_ids', {})[name] = response
    value['last_artifact_at'] = time.time()
    value['detail'] = progress(value)
    value['preflight'] = dict(state='pending', missing=[f for f in FILES if f not in value['artifacts']])


def verify(value, dbx):
    import ads_image_workflow as images
    files = value.get('artifacts') or {}
    value['preflight'] = dict(state='pending', missing=[f for f in FILES if f not in files])
    if value.get('partial_posting') or value.get('blocked_collection') or value.get('unavailable_covers'):
        raise ValueError('All three approved covers are required before Meta.')
    if any(name not in files for name in FILES):
        return None
    if set(files) != set(FILES) or value.get('ad_studio') or value.get('cover_index', 4) < 4:
        raise ValueError('Unexpected slots or unfinished Photoshop transfer.')
    verified = {}
    creatives = []
    for index, name in enumerate(FILES, -1):
        try:
            saved = files[name]
            response = value['response_ids'].get(name)
            if saved.get('binding') != identity(value, name, response):
                raise ValueError('Wrong job, chat, slot or response.')
            studio = value.get('studio_covers', {}).get(str(index))
            if bool(studio) != response.startswith('studio-'):
                raise ValueError('Photoshop source mismatch.')
            path = value['folder'] + '/' + name
            meta = dbx.metadata_if_present(path)
            if not meta or meta.get('id') != saved['id'] or meta.get('rev') != saved['rev']:
                raise ValueError('Missing file or changed revision.')
            data = ads._download(dbx, meta, (2 if index < 0 else 20) * 1024**2)
            actual = receipt(meta, path, data)
            if any(saved[k] != v for k, v in actual.items()) or actual['hash'] in verified.values():
                raise ValueError('Duplicate or changed file.')
            if index < 0:
                copy = copy_rows(data, value['result'])
            else:
                with Image.open(BytesIO(data), formats=['JPEG']) as image:
                    image.load()
                    if image.size != (1024, 1024) or image.mode != 'RGB':
                        raise ValueError('Expected 1024x1024 RGB JPEG.')
                record = images.build_meta_posting_image_record(data, original_name=name)
                if not record['valid'] or record['source_format'] != 'JPEG':
                    raise ValueError('Invalid posting JPEG.')
                creatives.append(dict(copy[list(ads.COVERS)[index]][0], image=record))
            verified[name] = actual['hash']
        except (ValueError, KeyError, OSError) as error:
            value['preflight'].update(state='invalid', slot=name, error=str(error)[:400])
            raise ValueError(f'{name}: {error}') from error
        except Exception:
            value['preflight'].update(state='pending', slot=name, error='Readback interrupted')
            raise
    value['preflight'] = dict(state='verified', job=value['upload'], chat=value['chat_url'],
                              files=verified, verified_at=time.time())
    ads.write(ads.PREFIX + value['upload'], value)
    return creatives
