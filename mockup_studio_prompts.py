"""Read the normal scene draws, without starting either production workflow."""
import re

ADS = 'Ads'
UPLOADS = 'Upload mockups'
LABELS = {ADS: ('Collector hallway', 'Front hallway', 'Man cave'),
          UPLOADS: ('Man cave', 'Office', 'Living room')}


def _ads(record, seed, portrait):
    import ads_page as ads
    from ads_companion_stages import _standard
    from ads_product_catalog import recommend_new_ads_category

    title = ads._product_name_from_edition_ops_row(record['row'])
    sport = recommend_new_ads_category(record['row'], title)
    selection = ads.resolve_ads_product_selector_value(record['identity'], records=[record])
    result = ads.build_ads_result_record(
        title, sport, 'Australia', 'Instant Experience', product_id=record['product_id'],
        product_url=record['product_url'], variation_token=seed, recent_instant_experience_fingerprints=[],
        product_metadata=ads.instant_experience_product_metadata_from_selection(selection, category=sport))
    for visual in _standard(result['master_prompt'])[1]:
        yield ad_scene(visual, portrait)


def ad_scene(visual, portrait):
    # Carry over only the chosen scene fields and the two approved footer lines.
    # The standard prompt's artwork lock, original-file request and publishing
    # controller would contradict an empty frame.
    def field(key):
        match = re.search(r'^' + key + r': (.+)$', visual, re.M)
        if not match:
            raise ValueError('The ad scene format has changed. Check Studio before generating.')
        return match[1]

    scene, _, glass = field('SCENE').partition(' GLAZING:')
    # AU briefs name the source, other markets embed it in the lighting rule.
    # US briefs can specify only the light in SCENE. Never copy product rules.
    reflection = 'the assigned room lighting, soft and peripheral'
    for prefix in ('Resolved reflection source: ', 'glazing requirement using '):
        if prefix in glass:
            reflection = glass.partition(prefix)[2].split(', consistent with', 1)[0].split('. ', 1)[0]
            break
    optics = f"Glass reflection from {reflection}."
    if glass.strip().startswith("Clear premium glass with "):
        optics = glass.strip().replace(", fading before faces, lettering or the seal", "")
    second = re.search(r'^FOOTER SECOND LINE \((CTA|FOMO)\): (.+)$', visual, re.M)
    if not second:
        raise ValueError('Missing selected footer typography.')
    font = ('23 px Montserrat Medium, antique gold #C7A15A, 0.10 em tracking'
            if second[1] == 'CTA' else
            '22 px Montserrat Regular, warm off-white #C5C0B5, natural kerning')
    framing = field('Framing')
    if portrait:
        framing = re.sub(r'target width [^;]+;', 'target height 78–86% of the photograph;', framing)
    return (f"{field('Camera').replace('artwork', 'frame')}\n{scene}\n"
           f"{optics} Framing: {framing}\n"
           "Restrained collector home, realistic materials, no plants, fake memorabilia, neon or competing displays. "
           "The full frame fits in the 1024 × 864 photo above a separate 160 px opaque matte black footer. "
           "Thin champagne-gold shimmer at y=864. Only two centred lines in the footer, 64 px side margins, "
           "32 px vertical padding, 58 px title box, 10 px gap, 28 px second line box. No wrap or badge.\n"
           f"Line 1 exactly “{field('HEADLINE')}” in 50 px Baskerville Medium, warm ivory #F3EBDD, "
           "0.03 em tracking, gold 100 digits with fine underline.\n"
           f"Line 2 exactly “{second[2]}” ({font}). All wording below the photograph.")


def _uploads(seed):
    from product_upload_lifestyle import scene_texts
    from product_upload_room_stages import staged_views
    from product_upload_scene_execution import ANCHORS, selected_value
    texts = scene_texts({'run_dir': seed}, lambda _, default: default, lambda _, default: default)
    for anchor, scene in zip(ANCHORS, staged_views(texts), strict=True):
        settings = '\n'.join(field + ': ' + selected_value(scene, 'Selected ' + field)
                             for field in ('room', 'camera angle', 'wall colour', 'wall finish'))
        yield (f"{settings}\n{anchor} Believable residential architecture, natural window light, restrained "
               "practical lighting, tactile furniture, slight lived-in imperfections and realistic scale. "
               "Keep the room naturally resolved. No plants, green decor, extra wall art, memorabilia, text or footer.")


def build(record, mode, seed, portrait=False):
    scenes = _ads(record, seed, portrait) if mode == ADS else _uploads(seed)
    return [room_prompt(f"SC_STUDIO_{seed}_{i}", scene, portrait)
            for i, scene in enumerate(scenes, 1)]


def room_prompt(marker, scene, portrait):
    size = 'portrait 62 × 87 cm' if portrait else 'landscape 87 × 62 cm'
    assigned_glass = "Clear premium glass with " in scene
    mounting = "coherent mounting" if assigned_glass else "contact shadow and coherent mounting"
    pane = ("Show one continuous glass pane. " if assigned_glass else
            "Show one continuous glass pane with a soft, clearly visible "
            "peripheral window reflection and natural falloff across the black, no opaque glare. ")
    return (
        f"{marker} (tracking only, never print this code)\n"
        "Generate one standalone 1024 × 1024 sRGB photorealistic interior photograph now. "
        "One image only. Return the image directly.\n"
        f"Hero: one complete wall-mounted {size} premium satin black timber picture frame, slim "
        f"straight mitred moulding, subtle bevel, realistic depth, {mounting}. "
        "The entire opening inside the frame is solid deep black behind clear glass. No artwork, print, "
        f"mat, border, lettering or objects inside. {pane}"
        "All four inner edges and corners must be visible and sharp. Natural perspective, straight verticals. "
        "Use camera distance for prominence. No people, watermarks or collage.\n" + scene)
