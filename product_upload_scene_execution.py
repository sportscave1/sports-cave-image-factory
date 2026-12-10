"""Concise, isolated image calls for Product Uploads; no provider side effects."""

REUSE_VERIFIED = '''FIRST — INVENTORY VERIFIED WORK BEFORE ANY IMAGE CALL
Before generating a card, read the existing saved checkpoint, the exact reserved Dropbox folder, and the listing identified by the operation tag or verified linked Shopify ID. Resolve that same-product recovery target now, not only after generation. Never use an athlete name, similar title or a nearby folder as identity proof.
If an earlier package for this same upload is available, verify its original black-frame content hash and byte size against the pinned reference below, and verify the remaining core identities/content against the current source. Inspect the actual saved lifestyle images for the correct role, same edition, complete frame and acceptable product fidelity. A matching filename, alt text, product tag or gallery position alone is insufficient provenance. An ambiguous or changed source does not authorise reuse.
On an upload retry, reuse acceptable, source-verified completed role images before making any new image calls. They may retain their previous room/camera settings unless the user explicitly requested new settings or a new image for that role. Generic or randomized default scene selections are not themselves a request to regenerate an already acceptable image. Explicit authored new-scene requirements still take precedence.
Preserve completed files in the reserved folder. If a missing role exists only in the verified earlier Dropbox package, copy its original bytes into the exact existing reserved folder under the required role filename using a supported create-only operation; verify the resulting size and content hash. Do not overwrite existing files, rename or remove the earlier originals, create another product folder, or substitute a Shopify thumbnail for a Dropbox original. Generate only roles that remain missing or actually fail the applicable quality checks.
For the exact existing Shopify product, retain matching media IDs and completed commercial setup; attach or repair only missing/incorrect roles and their required mappings/order. Do not reupload an already attached matching file or create another listing. The existing eight-file, publication, ready-tag and PSD-mapping checks remain required. A complete earlier image package does not prove that the current product gallery or PSD mapping is complete.
END VERIFIED WORK INVENTORY'''

DEFAULT_MASTER = '''RESOLVED PRODUCT PAGE PRODUCTION BRIEF
Use the three saved scene briefs below. The room libraries and planning examples in the default editor are authoring aids, not additional room choices for this execution.
Use a different believable home, architecture, layout, wall treatment and lighting for each card. Retain the selected room subtype, camera and wall values; never redraw them at copy or retry.
Keep the complete original product the visual hero, correctly wall-mounted with straight architectural lines, readable artwork, realistic XL scale, contact shadows, natural light and transparent premium glass. Furniture must not obstruct the product. Keep all original subjects, lettering, logos, edition details, colours and frame design faithful to the reference; do not invent details or promise pixel-identical reproduction.
Use the owner-confirmed limited edition of 100 worldwide and XL outer framed dimensions only for the applicable approved product context; do not confuse physical dimensions with output resolution.
Do the planning internally. Start the first unfinished card immediately; do not print three preliminary prompts or a separate planning report.
END RESOLVED PRODUCT PAGE PRODUCTION BRIEF'''

CALL_ISOLATION = '''IMAGE CALL ISOLATION AND BOUNDED QUALITY RECOVERY
For each call, explicitly select the verified ORIGINAL attached black-frame product as the ONLY image reference. Resolve its actual file/path in the image tool's supported reference input. Never rely on an implicit latest-image selection, and never include a generated room image among the references, including for corrections. A previous output is evidence to inspect, not the source for the next card.
Use only the current card's IMAGE TOOL BRIEF as the visual request, plus its saved custom requirements. Do not pass this full upload workflow, other cards, room libraries, previous room descriptions, Dropbox operations or Shopify instructions into the image generator. Keep the original image reference attached to that individual call. These execution rules resolve legacy default conflicts about repeated correction calls, preliminary prompt reports and native image dimensions; authored card-specific creative requirements remain applicable.
Inspect the actual output for the assigned room, product fidelity and complete frame. If a non-safety result has a material room or product error, allow at most ONE corrected call for that card, again using only the original product reference and the current card brief. A second quality failure leaves that card pending; preserve successes and continue the next independent card. Never repeat an explicit moderation or safety rejection, reword it to evade a decision, or bypass an approval or denied tool access.
Request a square 1024 × 1024 image when supported. A larger native square output is acceptable: convert it to the required final square WebP in the export step, preserving the complete scene and aspect ratio. Native pixel dimensions alone are not a reason to regenerate an otherwise acceptable image. Do not crop, stretch or upscale an unsuitable output.
Save and verify each accepted card before advancing. On resume, verify existing files and generate only missing roles using the same operation tag, product identity and original reference. Do not restart a verified card or create another product folder or Shopify listing.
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


def visual_brief(index, label, saved):
    return (f'BEGIN IMAGE TOOL BRIEF {index} — {label.upper()}\n'
            + VISUAL + '\n' + ANCHORS[index - 1] + '\n'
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
