"""Concise, isolated image calls for Product Uploads; no provider side effects."""
import re
IMAGE_BUDGET = '''IMAGE GENERATION LIMIT — THREE ROLES, ONE IMAGE EACH
For EVERY new upload attempt, including a restarted upload, make exactly THREE image-generation requests that start rendering, in order: Man Cave, Office, Living Room. Request exactly ONE output image in each call; set the tool's image-count field to 1 only when the current tool schema supports it. The three roles are the entire rendering budget, not three accepted images plus extra attempts.
Start at most ONE rendering job per role in this attempt. No automatic correction, variation, alternate, test render or second rendering job is authorised. Keep each returned image in its assigned role and continue the next independent card. Creative differences are advisory feedback, never a reason to reject a returned image or stop conversion, saving or Shopify publication. Do not generate corrections or relabel one role as another.
One narrowly bounded pre-start recovery is allowed per role only when the actual tool result explicitly confirms generation has NOT STARTED, returns no generation/request ID and returns no image. Journal that exact result and the pre-start retry count before retrying the same role once with the same original reference and focused visual request. Missing IDs or images alone are not evidence that generation never started. This exception never applies to a timeout, an uncertain response, a quality failure or a safety rejection, and must not create a second rendering job. Follow the current tool schema; identify a request-format problem only when the actual error establishes it. Preserve this retry count while this same attempt is running.
Use the supplied original reference and begin Man Cave immediately, then Office, then Living Room. Each new upload attempt has its own three-image budget. Do not search previous chats, checkpoints, Dropbox folders or Shopify media before generating. Do not recover, inspect or reuse room images from earlier attempts. Existing saved images remain untouched. Within this running attempt, a timeout is handled by waiting for the same request, never by submitting a duplicate render.
If a provider returns unsolicited extra images, select one returned image for that assigned role, record the extra outputs, and do not make a replacement call to compensate. Never use those extras for another role or add them to the three-row delivery manifest.
This generation limit takes precedence over saved correction/retry mechanics. Transfer, conversion, Dropbox and Shopify recovery may retry independently without generating more images. Actual tool safety decisions and required approvals still apply.
END IMAGE GENERATION LIMIT'''

CREATIVE_FEEDBACK = ('If the output differs from a creative preference, record a concise advisory note '
                     'without another image-generation call. Keep the returned image for its assigned role '
                     'and continue conversion, Dropbox saving, Shopify publication and Companion handoff. '
                     'Room, wall, camera, decor, greenery, glass, scale and artwork-fidelity differences '
                     'must not reject an available image, leave its role pending or emit SC_UPLOAD_BLOCKED: GENERATION.')


def generation_rules(text):
    """Retire known saved retry mechanics without rewriting authored scene details."""
    # Saved editor overrides may still contain the retired orchestration blocks.
    text = re.sub(r'FIRST — INVENTORY VERIFIED WORK BEFORE ANY IMAGE CALL.*?END VERIFIED WORK INVENTORY', '', text, flags=re.S)
    text = re.sub(r'SAME OPERATION — RESUME THE EXISTING THREE-IMAGE BUDGET.*?END SAME OPERATION RECOVERY', '', text, flags=re.S)
    replacements = {
        'Correct material errors by regenerating the complete card with the original reference before presenting it.': CREATIVE_FEEDBACK,
        'If an output fails, correct the relevant issue before recommending it as final.': CREATIVE_FEEDBACK,
        'A missing or distorted feature must be corrected before recommending use.': CREATIVE_FEEDBACK,
        'Inspect rendered pixels when available; flag oversized, bulky, floating, pasted-on or CGI construction for correction.': 'Inspect rendered pixels when available; note physical differences as advisory feedback and retain the returned image without automatic correction or a quality stop.',
        'Never present an empty room, blank wall, placeholder frame or background-only image as a completed mockup.': 'Describe any missing artwork or frame as advisory feedback; export the returned image for this role and continue the authorised upload.',
        'Present only completed mockups containing the artwork and full black frame.': 'Use the returned image for each role and describe any creative differences honestly.',
        'If the output has a material issue, record it and leave that role pending without another image-generation call; preserve accepted cards and continue the next independent card.': CREATIVE_FEEDBACK,
        'A wrong room, damaged product or unusable result leaves that role pending with the precise reason; never relabel it as another role or publish an incomplete package.': CREATIVE_FEEDBACK,
        'Faithfully preserve the original artwork; inspect the result and correct material errors without promising pixel-identical reproduction.':
            'Faithfully preserve the original artwork; inspect the result and record material issues without promising pixel-identical reproduction or automatically regenerating.',
        'using the same exact design and frame as the previous image': 'using the original supplied product reference',
        'from the last image created': 'from the original supplied product reference',
        'Using the design and frame from the original supplied product reference, create another':
            'Using the design and frame from the original supplied product reference, create ONE',
        'You may use off-white, warm grey, beige, matte olive-grey, charcoal, concrete, or soft plaster tones.':
            'Use this card’s selected neutral wall colour: off-white, warm grey, beige, charcoal, concrete or soft plaster.',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    text = re.sub(
        r'Inspect the actual output for the assigned room, product fidelity and complete frame\. '
        r'If a non-safety result has a material room or product error, allow at most ONE corrected call.*?'
        r'continue the next independent card\.',
        CREATIVE_FEEDBACK, text, flags=re.S)
    return text

DEFAULT_MASTER = '''RESOLVED PRODUCT PAGE PRODUCTION BRIEF
Use the three saved scene briefs below. The room libraries and planning examples in the default editor are authoring aids, not additional room choices for this execution.
Use a different believable home, architecture, layout, wall treatment and lighting for each card. Retain the selected room subtype, camera and wall values; never redraw them at copy or retry.
Keep the complete original product the visual hero, correctly wall-mounted with straight architectural lines, readable artwork, realistic XL scale, contact shadows, natural light and transparent premium glass. Furniture must not obstruct the product. Keep all original subjects, lettering, logos, edition details, colours and frame design faithful to the reference; do not invent details or promise pixel-identical reproduction.
Use the owner-confirmed limited edition of 100 worldwide and XL outer framed dimensions only for the applicable approved product context; do not confuse physical dimensions with output resolution.
Do the planning internally. Start Man Cave immediately; do not print three preliminary prompts or a separate planning report.
END RESOLVED PRODUCT PAGE PRODUCTION BRIEF'''

CALL_ISOLATION = '''IMAGE CALL ISOLATION AND QUALITY REVIEW
Man Cave, Office and Living Room identify delivery slots and filenames. The saved Selected room determines the actual room, including a bedroom selected for the Living Room slot. Use that room's furniture and architecture; slot names and legacy default room examples do not override it. Preserve authored scene, camera, wall and physical requirements.
For each call, explicitly select the verified ORIGINAL attached black-frame product as the ONLY image reference. Resolve its actual file/path in the image tool's supported reference input. Never rely on an implicit latest-image selection, and never include a generated room image among the references. A previous output is evidence to inspect, not the source for the next card.
Missing echoed metadata alone is not a generation failure and does not authorise regeneration.
For EACH call, supply a non-empty explicit visual prompt in the tool’s supported prompt field: the current card’s exact marked IMAGE TOOL BRIEF, including its saved custom requirements. Never pass a null or empty prompt, a generic variation request or an instruction to repeat the last scene. Each call creates a NEW room with this card’s own architecture and furniture; a previous room image is never an editing target or reference. Use only the current card's IMAGE TOOL BRIEF as the visual request, plus its saved custom requirements. Do not pass this full upload workflow, other cards, room libraries, previous room descriptions, Dropbox operations or Shopify instructions into the image generator. Keep the original image reference attached to that individual call. These execution rules resolve legacy default conflicts about repeated correction calls, preliminary prompt reports and native image dimensions; authored card-specific creative requirements remain applicable.
The marked IMAGE TOOL BRIEF is a self-contained single-room request: its compiled visual contract resolves the known default realism, glass, fidelity and scene rules, and includes this card's full physical/custom requirements. Copy that exact marked body into the actual image tool's prompt input. Do not ask the image tool to select a role, read this orchestration, continue other cards or look up shared blocks. After a generated image exists, the NEXT call still uses the original reference, never the most recent image.
Inspect the returned image and report creative differences as advisory notes. Keep that image for its assigned role and continue the complete upload workflow without a correction call or quality-approval gate. Never repeat an explicit moderation or safety rejection, reword it to evade a decision, or bypass an approval or denied tool access.
Request a square 1024 × 1024 image when supported. A larger native square output is acceptable: convert it to the required final square WebP in the export step, preserving the complete scene and aspect ratio. Native pixel dimensions alone are not a reason to regenerate an otherwise acceptable image. Do not crop, stretch or upscale an unsuitable output.
Generate all three fresh cards first, then convert and save this attempt’s outputs and continue the Shopify upload. Earlier room images never substitute for this attempt’s three outputs. Keep existing saved files intact. Resolve the exact Shopify target at the Shopify step to avoid duplicate listings.
END IMAGE CALL ISOLATION'''

VISUAL = '''Create ONE standalone square photorealistic ecommerce interior photograph for this assigned room. Display the supplied original Sports Cave black-framed print physically mounted on the wall, complete and unobstructed, as the focal product.
Keep the original artwork's subjects, faces, vehicles, uniforms, lettering, logos, badges, edition number, colours, composition, orientation and complete frame design faithful to the supplied reference. Treat the whole frame as one rigid rectangle in natural perspective; no cropping, stretching, mirroring, redesign or invented product details.
The default XL outer framed product is 87 cm wide × 62 cm high for landscape, reversed for portrait; retain an explicit saved card-specific physical specification when supplied. Use realistic scale beside furniture at comparable depth. Use camera placement for prominence rather than inflating the product. Keep it wall-mounted, never leaning on furniture or the floor.
Show one continuous pane of premium clear glass, broad soft transparent window/room reflections, readable artwork, natural frame highlights, narrow wall-contact shadows and coherent mounting and room light. No opaque glare, isolated corner streak, artificial halo or CGI finish.
Use believable residential architecture, natural window light, restrained practical lights, tactile furniture and slight lived-in imperfections. Keep the product sharp and room naturally resolved. No people, plants, foliage, green room accents, distracting memorabilia, extra wall art, added typography, watermarks, collage or triptych. Preserve any green printed inside the original product.
Honour this card's saved room, wall, camera, lighting and custom physical requirements below. Produce the complete product and room together in one image-generation call, never a background-only scene or a product pasted onto a finished room.'''

ANCHORS = (
    'Make this a residential entertainment/collector room within the selected subtype, with appropriate restrained seating or media furniture.',
    'Make this unmistakably a working office or study within the selected subtype: a functional desk/work surface, chair and a notebook, books or monitor establish its purpose.',
    'Make this unmistakably a domestic living/sitting room within the selected subtype: upholstered seating, a side or coffee table and a soft throw establish its purpose.',
)


def execution_master(instructions, default, sequential):
    """Retire only the known default library; retain complete authored masters."""
    normalized = sequential(instructions)
    if normalized == default:
        # The common execution/fidelity contracts precede the default library.
        opening = default[:default.index('# SPORTS CAVE — ULTIMATE')].rstrip()
        return opening + '\n\n' + DEFAULT_MASTER
    if normalized.startswith(default):
        return execution_master(default, default, sequential) + normalized[len(default):]
    return normalized


def selected_value(text, field):
    """Read the resolved scene block before any older surrounding template text."""
    import mockup_product_prompts as scenes
    scene = scenes.SCENE.search(text)
    source = scene.group() if scene else text
    found = re.search(r'^' + re.escape(field) + r':[^\S\n]*(.+)$', source, re.M)
    value = found.group(1).strip() if found else ''
    # July's saved cards defer to their editable prose instead of naming a room.
    # Recognise only their exact room statements; never infer over an authored room.
    if field == 'Selected room' and value.casefold() == 'as specified in the editable prompt':
        legacy_rooms = {
            'This version must place the framed artwork in a premium office setting.': 'Office',
            'This version must place the framed artwork in a premium living room setting.': 'Living Room',
            'Place the exact uploaded Sports Cave landscape frame realistically inside a premium man cave interior.': 'Man Cave',
        }
        for sentence, room in legacy_rooms.items():
            if sentence in text:
                return room
    return value


def visual_brief(index, label, saved, *, known_rooms=(), shared=''):
    room = selected_value(saved, 'Selected room').casefold()
    # Add furniture only for recognised presets. Authored rooms must not inherit
    # an unrelated slot's furniture (e.g. a sofa forced into a saved bedroom).
    if room in ('minimal bedroom', 'hotel-style bedroom suite'):
        anchor = 'Make this unmistakably a bedroom within the selected subtype: a bed and restrained bedside furniture establish its purpose.'
    elif room and room in {str(value).casefold() for value in (*known_rooms, label)}:
        anchor = ANCHORS[index - 1]
    else:
        anchor = 'Establish the authored room through its saved architecture and furniture requirements.'
    resolved = '\n'.join(f'{field}: {value}' for field in
                         ('Selected room', 'Selected camera angle', 'Selected wall colour', 'Selected wall finish')
                         if (value := selected_value(saved, field)))
    return (f'BEGIN IMAGE TOOL BRIEF {index} — DELIVERY SLOT {label.upper()}\n'
            + (resolved + '\n' if resolved else '') + 'Create a NEW independent room for this call, not a variation of any earlier room.\n' + anchor + '\n' + VISUAL + '\n'
            + ('Resolved shared visual requirements for THIS image only:\n' + shared + '\n' if shared else '')
            + 'Saved scene/composition/output requirements:\n' + saved
            + f'\nEND IMAGE TOOL BRIEF {index}')


def share_identical_defaults(texts, normalize):
    """Share known identical template blocks, never arbitrary authored passages."""
    import mockup_product_prompts as scenes
    from sports_cave_prompt_blocks import (
        SPORTS_CAVE_GLOBAL_PHOTOGRAPHIC_REALISM_BLOCK,
        SPORTS_CAVE_PREMIUM_GLASS_LIGHTING_V4,
    )
    shared = []
    for original in (SPORTS_CAVE_GLOBAL_PHOTOGRAPHIC_REALISM_BLOCK,
                     SPORTS_CAVE_PREMIUM_GLASS_LIGHTING_V4, scenes.TEMPLATE):
        block = normalize(original).strip()
        if block and all(text.count(block) == 1 for text in texts):
            shared.append(block)
            texts = [text.replace(block, 'Apply the shared unchanged image-template requirements.', 1)
                     for text in texts]
    return texts, '\n\n'.join(shared)
