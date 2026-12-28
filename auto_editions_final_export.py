"""Versioned proportional print exports; never alters an approved master."""
from copy import deepcopy
import math
import auto_editions as ae

POLICY='approved-composite-final-export-v1'


def plan(dimensions,variant='',sku=None):
    ae.dimensions(dimensions)
    from auto_editions_resolution import supplier_reference
    from auto_editions_preparation_geometry import proportional_dimensions,quality_references
    spec=supplier_reference(variant,sku)
    # Catalogue default area from Prodigi's GLOBAL-FAP-A2 QA receipts.
    # This is a final raster floor only. It does not certify the master,
    # change the shared PSD geometry or replace live catalogue validation.
    if not spec:
        from print_specifications import for_variant
        mapped=(for_variant(variant) or {}).get('prodigi_sku')
        if (sku or mapped)!='GLOBAL-FAP-A2' or (variant and mapped!='GLOBAL-FAP-A2'):
            return None
        spec=dict(sku='GLOBAL-FAP-A2',printable_mm=[594.36,419.1],recommended_ppi=300)
    physical=sorted(spec['printable_mm'],reverse=dimensions[0]>=dimensions[1])
    dpi=max(300,spec['recommended_ppi'])
    required=[math.ceil(mm*dpi/25.4) for mm in physical]
    reference=quality_references().get(spec['sku'],{}).get('dimensions')
    if reference:
        required=[max(a,b) for a,b in zip(required,sorted(reference,reverse=dimensions[0]>=dimensions[1]))]
    if all(a>=b for a,b in zip(dimensions,required)):return None
    width=max(dimensions[0],required[0],math.ceil(dimensions[0]*required[1]/dimensions[1]))
    target=proportional_dimensions(dimensions,width)
    if target[0]*target[1]>ae.WORKER_MAX_PIXELS:
        raise ValueError('Required final print export exceeds the verified worker budget.')
    return dict(policy=POLICY,prepared_dimensions=list(dimensions),dimensions=target,sku=spec['sku'],
        physical_mm=physical,minimum_ppi=dpi,resampling='lanczos',native_detail_added=False)


def bind(job,unit):
    if job.get('production'):return job # Never change an existing certified export.
    export=plan(job['manifest']['dimensions'],unit.get('variant_title',''))
    if not export:return job
    result=deepcopy(job);result['final_export']=export
    result['identity']['final_export']=ae.fingerprint(export)
    result['id']=ae.fingerprint(result['identity'])
    return result


def validate(job):
    export=job.get('final_export')
    if export is None:
        if job['identity'].get('final_export'):raise ValueError('Final print export identity is incomplete.')
        return None
    if (job.get('production') or export!=plan(job['manifest']['dimensions'],sku=export.get('sku'))
            or job['identity'].get('final_export')!=ae.fingerprint(export)):
        raise ValueError('Final print export policy or geometry changed.')
    return export
