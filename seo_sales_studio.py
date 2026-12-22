"""Journal-only adapter to the existing single-room Photoshop worker."""
from io import BytesIO
import re
from uuid import uuid4

from PIL import Image

from seo_sales_blog import Review, empty_hero

# Reviewed published photos, in test order. Bind each to its original
# Companion receipt and the Shopify revision inspected before repair.
REPAIRS = (
    ('607066620211', '2addd2a7813edfcaa10c09127b531927', '2026-12-22T10:25:16Z'),
    ('608340476211', '99fea84f840dc78ad702b9db8dd7a0e9', '2026-12-22T10:38:49Z'),
    ('611735372083', 'f19c0177ca4b51645f179c5f5b81bacb', '2026-12-22T10:57:36Z'),
    ('616503345459', 'b008347c1772a01c91f9f315eb46eb30', '2026-12-22T11:28:36Z'),
    ('616666235187', 'e3e56cee9d5c4997d080d4b3d89b0fed', '2026-12-22T11:39:39Z'),
    ('617898410291', 'a25cbe9c89e38d6929a949067e9c3964', '2026-12-22T11:52:10Z'),
)

# Same rail geometry as Uploads (emptyFramePrompt). The server supplies the
# prompt to the SEO worker, which runs separately from the Uploads group.
RAILS = 'Match the Sports Cave black product frame. Use a single flat-faced satin-black timber moulding, with the face of each rail about one twentieth of the long outside edge before perspective. Give it a restrained fine grain along each rail, flush 45-degree mitres and a small clean bevel where the glass meets the timber. The lit rail picks up soft charcoal highlights while the opposite rail stays deep black. Keep the side return shallow. All four rails have the same physical width, naturally foreshortened by the camera. Show the complete inner rectangle with four distinct corners and the glass seated just inside the rails.'


def plate_brief(visual, portrait):
    from mockup_studio_prompts import room_prompt
    fields = []
    for key in ('Camera', 'SCENE', 'Framing'):
        lines = re.findall('^' + key + r': .+$', visual, re.M)
        if len(lines) != 1:
            raise Review('Could not recover the assigned Journal room.')
        fields.append(lines[0])
    scene = '\n'.join([RAILS, *fields, 'Full bleed. No footer or added words. '
                       'Use only this room brief. Ignore prior images. The black frame with '
                       'a completely black insert behind reflective glass is required.'])
    return room_prompt('', scene, portrait).lstrip()


def check_wall(job):
    import requests
    import seo_sales_shopify as shop
    row = shop.repair_target(job)
    url = row['image']['url']
    if not url.startswith('https://cdn.shopify.com/'):
        raise Review('Check the original Shopify image.')
    response = requests.get(url, timeout=15, allow_redirects=False)
    response.raise_for_status()
    with Image.open(BytesIO(response.content)) as image:
        if not empty_hero(image):
            raise Review('The live image already looks populated. No change made.')


def start(job):
    import mockup_studio as studio
    from product_upload_services import Dropbox
    from mockup_studio_prompts import ADS
    from os_accounts import DEFAULT_STORE
    studio.admin(DEFAULT_STORE.get_user(job['owner']))
    store = Dropbox()
    try:
        source = studio._master(store, job['gid'])
        portrait = studio._portrait(store, source)
    except ValueError as exc:
        raise Review('Check the approved Edition Ops PSD for this product.') from exc
    visual = job['photos'][job['copy']['room']-1]
    prompt = plate_brief(visual, portrait)
    folder = store.context['root_path'].rstrip('/') + '/Mockup Studio/Journal/' + uuid4().hex
    job.update(prompt=prompt, attempts=job.get('attempts', 0)+1,
               studio=dict(source=source, portrait=portrait, pid=job['gid'], mode=ADS,
                           review=False, folder=folder, rooms=[], outputs=[]))


def transfer(job, action, data):
    import mockup_studio as studio
    from ads_studio import _ad_room
    from ads_companion_transfer import content_hash
    from product_upload_services import Dropbox
    from os_accounts import DEFAULT_STORE
    studio.admin(DEFAULT_STORE.get_user(job['owner']))
    task = job['studio']
    if task['pid'] != job['gid']:
        raise Review('The linked edition changed.')
    if action == 'plate':
        room = _ad_room(data)
        task['rooms'].append(studio._file(task, room, False))
    elif action == 'plan':
        plan = studio._plan(task, single=True)
        task['planned'] = True
        return plan
    elif action == 'output':
        if (not task.get('planned') or content_hash(data) == task['rooms'][0]['content_hash']
                or studio._master(Dropbox(), task['pid']) != task['source']):
            raise Review('Check the PSD revision and Photoshop export.')
        with Image.open(BytesIO(data), formats=('JPEG',)) as image:
            if image.size != (1024, 1024):
                raise Review('Unexpected Photoshop export size.')
            image.verify()
