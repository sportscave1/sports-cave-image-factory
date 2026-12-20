"""Collector layers for unnumbered legacy landscape prints only."""
from pathlib import Path
import re
import shutil

from auto_editions import file_hash
from auto_editions_onboarding import detect, NeedsRepair
from auto_editions_role_evidence import resolution

TEMPLATE = Path.home() / 'Sportscave Dropbox/Sportscave Team Folder/03_ASSETS/Auto Editions/Templates/SC_Auto_Editions_Base_Template_V1.psd'
DIGEST = '257422386b980bfaac7cad1501574a01fc1ff53f03b4577ee59926d3c210b4be'
NUMBER = 'SC_EDITION_NUMBER'
PLAQUE = 'SC_EDITION_PLAQUE'
MARK = re.compile(r'edition|plaque|collector|number|badge|seal\b|serial|matting|#\s*\d|\d\s*(?:/|of)\s*\d|^\s*0\d\d\s*$', re.I)


# This reviewed revision contains a rasterised gold 001 / 100 between two rules.
EMBEDDED = 'crichton-gold-v1'
CRICHTON = dict(product_gid='gid://shopify/Product/8757728444723',
                file_id='id:u1tYiAa2O-AAAAAAAAD5dA', revision='01662dcc3fa61b4000000036d367e13',
                content_hash='7429ac728f5891512084476a5d52af8efb036c2f14069c11d20becd516d00dc0')


def embedded_allowed(source,total,policy):
    return (source==CRICHTON and total==100 and policy is not None
            and policy.get('pixels_converted') is False and policy.get('icc_sha256')==
            '2b3aa1645779a9e634744faf9b01e9102b0c9b88fd6deced7934df86b949af7e')


def corner(inspection, total, source, policy=None):
    doc = inspection.get('document', {})
    if embedded_allowed(source,total,policy):
        if ([doc.get(k) for k in ('width_px','height_px','resolution','mode','bits_per_channel')]==
                [7016,4961,300,'DocumentMode.RGB','BitsPerChannelType.EIGHT']
                and doc.get('profile_state') in ('untagged','tagged')
                and [r.get('text') for r in inspection.get('layers',[])
                     if r.get('visible') and r.get('kind')=='text']==['CRICHTON']):
            return EMBEDDED
        return None
    if (total != 100 or resolution(source) or not inspection.get('layers') or
            (inspection.get('complete') is False and not inspection.get('warnings')) or
            [doc.get(k) for k in ('width_px','height_px','resolution','profile','mode','bits_per_channel')] !=
            [7016,4961,300,'sRGB IEC61966-2.1','DocumentMode.RGB','BitsPerChannelType.EIGHT'] or
            doc.get('profile_state') != 'tagged' or
            any(w['code'] != 'smart_object_limit' for w in inspection.get('warnings', []))):
        return None
    # Reserve a margin around the whole 1200 x 391 badge, including effects.
    zones = {'right': (5440,4140,6780,4680), 'left': (236,4140,1576,4680)}
    title = False
    for row in inspection['layers']:
        name = row['path'][-1]['name']
        if MARK.search(name) or MARK.search(row.get('text') or ''):
            return None  # Includes hidden and nested roles.
        if not row.get('visible'):
            continue
        text = row.get('kind') == 'text'
        if text or re.search('sign|autograph|logo|title|credit|watermark',name,re.I):
            bounds = row.get('bounds_px')
            if not bounds:
                return None
            title |= text and bool(re.search('[a-z]',row.get('text') or '',re.I))
            x,y,r,b = bounds
            zones = {k:z for k,z in zones.items() if r<=z[0] or b<=z[1] or x>=z[2] or y>=z[3]}
    return next(iter(zones), None) if title else None


def automatic_roles(inspection, total, source, policy):
    try:
        return detect(inspection,total,colour_policy=policy,source=source), None
    except NeedsRepair:
        side = corner(inspection,total,source,policy)
        if not side:
            raise
        return dict(number_layer=NUMBER,plaque_layer=PLAQUE,source_dimensions=[7016,4961]), side


def stage_template(stage, side):
    if side not in ('left','right'):
        raise ValueError('Invalid print overlay placement.')
    path = stage/'collector.psd'
    shutil.copyfile(TEMPLATE,path)
    if file_hash(path) != DIGEST:
        raise NeedsRepair('Collector template changed. Verify the official print asset.')
    return dict(path=str(path),side=side)


def check_bleed(alpha, after):
    from PIL import ImageChops
    w,h=alpha.size
    if (alpha.getextrema()[0]<238 or alpha.crop((0,3,w,h-3)).getextrema()!=(255,255)
            or ImageChops.difference(alpha,after).getbbox()):
        raise NeedsRepair('Artwork transparency requires review.')


def prepare_base(root, stage, side, icc):
    """Keep native RGB samples. Only faint top/bottom bleed may lose alpha."""
    from PIL import Image, ImageChops
    with Image.open(root/'before-overlay.png') as a, Image.open(root/'preflight-original.png') as b:
        if a.mode not in ('RGB','RGBA') or a.mode != b.mode or a.size!=b.size or a.size!=(7016,4961):
            raise NeedsRepair('Unexpected print overlay geometry.')
        if a.mode=='RGBA':
            alpha=a.getchannel('A')
            check_bleed(alpha,b.getchannel('A'))
            b.convert('RGB').save(stage/'opaque-proof.png',icc_profile=icc,dpi=(300,300))
        rgb=a.convert('RGB')
        diff=ImageChops.difference(rgb,b.convert('RGB')).getbbox()
        x=5516 if side=='right' else 300
        if side==EMBEDDED:
            if (not diff or not (1260<=diff[0]<diff[2]<=1820 and 1614<=diff[1]<diff[3]<=1726)
                    or rgb.crop((1260,1730,1820,1842)).convert('L').getextrema()[1]>80):
                raise NeedsRepair('Embedded number or background no longer matches the reviewed field.')
        elif not diff or not (x<=diff[0]<diff[2]<=x+1200 and 4200<=diff[1]<diff[3]<=4610):
            raise NeedsRepair('Print overlay changed pixels outside the collector area.')
        rgb.save(stage/'print-base.png',icc_profile=icc,dpi=(300,300))
    if a.mode=='RGBA':
        (stage/'opaque-proof.png').replace(root/'preflight-original.png')
    return diff


def verify_base(root, number_bounds):
    from PIL import Image, ImageChops
    with Image.open(root/'preflight-original.png') as expected, Image.open(root/'print-proof.png') as actual:
        if expected.size!=actual.size or actual.mode!='RGB':
            raise NeedsRepair('Invalid native print proof.')
        # Text effects reflow when duplicated into the RGB base. The only
        # permissible difference is inside the inspected editable text layer.
        diff=ImageChops.difference(expected.convert('RGB'),actual).getbbox()
        x,y,r,b=number_bounds
        if diff and not (x<=diff[0]<diff[2]<=r and y<=diff[1]<diff[3]<=b):
            raise NeedsRepair('Prepared print differs outside the verified number layer.')
