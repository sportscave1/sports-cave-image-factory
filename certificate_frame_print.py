"""Current A4 print presentation of an existing issued certificate identity."""
import hashlib
from functools import lru_cache
from pathlib import Path

FORMAT = 'current-certificate-a4-v1'
DIMENSIONS = [3508, 2480]


@lru_cache(maxsize=1)
def _presentation():
    import certificate_service as service
    import PIL
    root = Path(__file__).parent
    files = [service.CERTIFICATE_TEMPLATE_PRINT_PATH, root/'certificate_service.py',
             root/'certificate_typography.py', Path(__file__),
             root/'assets/fonts/SourceSerif4-Regular.ttf', root/'assets/fonts/SourceSerif4-Semibold.ttf']
    return dict(format=FORMAT, dimensions=DIMENSIONS, dpi=300, pillow=PIL.__version__,
                files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def presentation():
    from copy import deepcopy
    return deepcopy(_presentation())


def specification(unit, certificate, request):
    title = str(certificate.get('product_title') or request.get('artwork_title') or '').strip()
    if not title or not str(certificate.get('certificate_id') or '').strip():
        raise ValueError('The issued certificate title and identity are required for its current print format.')
    return dict(presentation=presentation(), certificate_row_id=unit['certificate_row_id'],
        certificate_id=certificate['certificate_id'], original_order_id=request['original_shopify_order_id'],
        title=title, number=unit['edition_number'], total=unit['edition_total'])


def spec_hash(spec):
    from auto_editions import fingerprint
    return fingerprint(spec)


def render(job, destination):
    import certificate_service as service
    from PIL import ImageCms
    from auto_editions import file_hash
    spec = job['source']['print_spec']
    if (spec.get('presentation') != presentation() or spec.get('number') != job['number']
            or spec.get('total') != job['total'] or not spec.get('title')
            or not 1 <= job['number'] <= job['total']):
        raise ValueError('The current certificate print format or issued edition identity changed.')
    # Use the same current master and typography as newly issued certificates.
    # Never stretch/crop the historical PDF or allocate another edition.
    with service.render_template_certificate_image(product_title=spec['title'],
            edition_number=spec['number'], edition_total=spec['total'], target_size=DIMENSIONS) as image:
        if image.mode != 'RGB' or list(image.size) != DIMENSIONS:
            raise ValueError('The current certificate renderer returned a different A4 canvas.')
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        image.save(destination, 'JPEG', quality=100, subsampling=0, dpi=(300,300), icc_profile=profile)
    return dict(source_dimensions=DIMENSIONS, dimensions=DIMENSIONS, scale=1,
        source_sha256=spec_hash(spec), sha256=file_hash(destination), print_format=FORMAT,
        print_spec_sha256=spec_hash(spec), template_sha256=spec['presentation']['files'][service.CERTIFICATE_TEMPLATE_PRINT_PATH.name])
