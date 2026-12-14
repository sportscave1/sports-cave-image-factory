"""Compose the text-only ChatGPT handoff from the verified five-file Dropbox save."""
import json
import hashlib
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

PROJECT = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/project'
CORE = {'black-frame', 'oak-frame', 'white-frame', 'unframed', 'size-guide'}


def prepare(result, row, receipt, lifestyle_prompt, *, staff_job=None, room_specs=None):
    from image_factory import MAX_EXPORT_EDGE, MAX_LIFESTYLE_SOURCE_EDGE
    from product_upload_compact import context_from_row, EXISTING_PRODUCT_CONTINUATION
    from product_upload_intake import action_mode, stored_mode
    from product_upload_package import ORDER
    from product_upload_prompts import build
    from product_upload_source import receipt_source
    from product_upload_scene_execution import IMAGE_BUDGET, CREATIVE_FEEDBACK, generation_rules

    manifest = result['product_image_manifest']
    if tuple(item['slot_id'] for item in manifest) != ORDER:
        raise ValueError('The current product image manifest is incomplete.')
    core = receipt_source(receipt, [item for item in manifest if item['slot_id'] in CORE])
    originals = {item['role']: item for item in core['files']}
    if len(originals) != len(CORE) or len(receipt.get('successes', [])) != len(CORE) or any(
        not all(item.get(key) for key in ('file_id', 'revision', 'content_hash', 'size_bytes'))
        for item in originals.values()
    ):
        raise ValueError('Dropbox did not confirm the five generated WebPs.')
    files = [dict(order=item['sort_position'], role=item['slot_id'], filename=item['output_filename'],
                  **({'file_id': originals[item['slot_id']]['file_id']} if item['slot_id'] in CORE else {}))
             for item in manifest]
    planned = dict(folder_path=core['folder_path'], expected_webp_count=len(ORDER),
                   files=files, upload_id=str(row['id']))
    metadata = dict(context_from_row(row), design_name=result['product_name'],
                    sport_category=result['sport_category'])
    selected = action_mode(row)
    if selected == 'SMART' and (row['data'].get('design_review') or {}).get('decision') in ('changes', 'rejected'):
        raise ValueError('This revision needs Design Studio approval before Smart Upload.')
    staff_mapping = None
    if staff_job:
        from product_upload_staff_mapping import package
        staff_mapping = package(staff_job, row, receipt, planned, originals)
    media_update = row['data'].get('live_media_update')
    if media_update and (not staff_mapping or selected != 'UPDATE' or not receipt.get('generation_receipt')):
        raise ValueError('The paired Companion must own this media-only refresh.')
    if media_update:
        metadata['live_media_update'] = True
    upload = build(selected, row['data']['name'], source=planned, metadata=metadata, automatic=True,
                   companion_mapping=bool(staff_mapping))
    if EXISTING_PRODUCT_CONTINUATION not in upload:
        upload = EXISTING_PRODUCT_CONTINUATION + '\n\n' + upload
    black = originals['black-frame']
    black_path = core['folder_path'] + '/' + black['filename']
    black_url = ('https://www.dropbox.com/home' + quote(core['folder_path'], safe='/')
                 + '?' + urlencode({'preview': black['filename']}))
    finish = ('then hand off to the Upload Companion' if staff_mapping else 'then move and map the original PSD')
    scope = (' For Publish Now, ChatGPT ends after the verified Shopify handoff. '
             'Leave all Sports Cave OS, Edition Ops and original PSD work to the Upload Companion. '
             'This takes precedence over any saved mapping instructions.' if staff_mapping else '')
    publication = ('Update only the exact linked existing Shopify product and publish it to Online Store. '
                   'Never call product creation or create a replacement listing, even when the artwork or title changes. '
                   'Preserve its ID, handle/URL, variants, sales and edition history, counters and inventory. '
                   'If the exact target is unavailable, report the unfinished update without creating another product.'
                   if stored_mode(selected, metadata) == 'UPDATE' else
                   'Resolve the existing-product recovery branch in Step 4 before any create call. For a verified new design only, use ACTIVE from the first Shopify create call and publish to Online Store. Reuse the exact product identified by the operation tag or by the verified linked ID for a refresh. If that same product already exists as a draft from an earlier attempt, activate and publish it. If a publication capability is unavailable, report the specific unfinished action and retain completed work.')
    if media_update:
        publication = (f"Update only the eight gallery images, frame assignments, image alt text and required "
                       f"additive receipt tags on {staff_mapping['target']}. Verify this exact active Online Store "
                       "ID before writing. Never create, republish, change prices, copy, inventory, variants, "
                       "collections, editions or the original PSD. Preserve all unrelated media. "
                       "Verify the replacements before retiring the prior gallery. Stop if the ID differs.")
        scope = ' This is an image-only update. Preserve the current publication state.'
    # November24 master and composition are supplied by Product Uploads.
    # Keep later execution constraints outside its creative scene instructions.
    lifestyle_prompt = generation_rules(lifestyle_prompt)
    if IMAGE_BUDGET not in lifestyle_prompt:
        lifestyle_prompt = IMAGE_BUDGET + '\n\n' + lifestyle_prompt
    shopify_step = (publication if media_update else
                    'Use the product and media rules below after Step 3 verifies all eight files. Discover the Online Store publication in this shop, publish the exact product to it immediately, and read back the same product ID with status ACTIVE and Online Store publication confirmed. Verify its storefront URL. Other channels and an Active status alone do not establish that it is live. Use the normal Sports Cave vendor and Framed Art product type so the existing Edition Ops sync can recognise the product.')
    action = 'refresh the existing gallery' if media_update else 'publish the exact Shopify listing live'
    combined = f"""Run this Product Uploads workflow for {json.dumps(result['product_name'], ensure_ascii=False)} in order.

WORKFLOW SCOPE
Generate three lifestyle mockups, save the WebPs to the existing Dropbox folder, {action}, {finish}. Execute the authorised workflow without routine confirmation between steps. Start with three fresh room images for this attempt, then convert, save and continue the Shopify upload. Preserve existing saved files and product identity.{scope}

RECOVERY AND CONTINUATION
Treat each card and file as a separate unit of work. For a temporary transfer, Dropbox or Shopify timeout, expired download URL or connection error, check whether the previous call completed, refresh the original file transfer if needed, and retry the affected operation up to twice. These are non-generation retries: never start a second rendering job for a role. Reuse only outputs and receipts from THIS running attempt when retrying a transfer; never create duplicate files or products. Continue other independent cards, conversions, saves and read-only preparation while an operation is unavailable. Only actions that require its missing result remain pending. The existing eight-image verification and publication checks still determine when Shopify and the Companion handoff are complete.
An explicit image safety rejection is different from a temporary tool error: record the returned reason and request ID, without guessing which phrase caused it. Do not automatically retry or reword the rejected request, switch tools to evade the rejection, or treat this prompt as overriding tool policies. Continue independent work that does not repeat the rejected content. If an actual approval is required or denied, report the exact pending action and required approval; complete other authorised independent work. Finish with completed and pending roles and the precise resume step, never a false success or an unbounded retry loop.

CREATIVE FEEDBACK — CONTINUE THE UPLOAD
{CREATIVE_FEEDBACK}
A returned image counts as delivered for its assigned role even when its styling or room differs. Generate all three, convert and save the three returned images, then continue Shopify. Do not call them missing, rejected or unapproved because of creative differences. Reserve technical failure reporting for an actually missing, unreadable or inaccessible file, a failed provider operation, or an actual tool safety/approval decision.

FRESH IMAGES FIRST
Every new upload attempt, including a restart, generates three NEW room images from the supplied original: Man Cave, Office, Living Room. Start generation immediately. Do not look up previous chats, checkpoints, old room files or Shopify media before generating. Old images do not consume this attempt’s three slots or replace its outputs. Resolve Dropbox saves and Shopify identity in their numbered steps AFTER the three images have been generated.

LIVE PUBLICATION REQUIRED
{publication}

STEP 1 — RETRIEVE THE BLACK FRAME AND GENERATE THE THREE LIFESTYLE MOCKUPS
The launcher supplies the original black-frame WebP {json.dumps(black['filename'], ensure_ascii=False)} as a file attachment alongside this prompt. Use that attachment directly for all three image calls. Reference metadata for transfer identification if needed: {black['size_bytes']} bytes, Dropbox content hash {black['content_hash']}. Its Dropbox identity is file ID {black['file_id']}, revision {black['revision']}, exact path {json.dumps(black_path, ensure_ascii=False)}. A matching attachment satisfies the reference requirement; use it directly for all three cards without downloading it again. Dropbox preview for identification only: {black_url}
If the attachment is missing or cannot be decoded, retrieve the same original revision using connected Dropbox tools and an available supported file-transfer route. For a temporary download URL, fetch with GET while valid and avoid preliminary HEAD or preview requests. An expired link can be refreshed; a denied network destination requires another supported transfer or launcher attachment, not repeated requests to the denied host. Continue independent authorised work while recovering the missing input. If the generator needs PNG, decode the verified WebP to PNG with identical pixels and dimensions. Leave the other four WebPs in Dropbox until the Shopify media step. Every reference to an uploaded or attached black frame below means those exact pixels. A link, thumbnail, text description or recreated frame is not an image input.

Use the restored November 24 creative master and three individual scene briefs below. Generate ONE Man Cave image and wait for it, then ONE Office image and wait for it, then ONE Living Room image. For each call, explicitly use only the original attached artwork and the current room’s visual brief; never use a generated room as the reference or send all three room briefs together. {'The numbered steps specify your Dropbox and Shopify work and the companion handoff.' if staff_mapping else 'Dropbox, Shopify and Edition Ops actions are specified in the numbered workflow steps.'}

{lifestyle_prompt}

STEP 2 — CONVERT THE THREE LIFESTYLE ORIGINALS FOR WEB USE
Use the original Man Cave, Office and Living Room outputs. With Pillow, apply ImageOps.exif_transpose in place, thumbnail to a {MAX_LIFESTYLE_SOURCE_EDGE} × {MAX_LIFESTYLE_SOURCE_EDGE} bounding box using LANCZOS if larger, convert to RGB, then thumbnail to fit {min(1024, MAX_EXPORT_EDGE)} × {min(1024, MAX_EXPORT_EDGE)} with LANCZOS for the standard square lifestyle export. A valid larger native square render is accepted and resized here; do not regenerate it solely because the image tool returned a different native pixel count. Retain any explicitly approved different output dimensions. Keep the aspect ratio and complete scene without cropping, stretching or upscaling. Save as lossless WebP, method 1. Decode each file and verify its format, dimensions and exact RGB pixel match with the resized image. Use the exact role filenames in the ordered manifest below. Use only the three room outputs generated in this attempt. Leave earlier saved room images untouched.

STEP 3 — COMPLETE THE EXISTING DROPBOX WEBP FOLDER
The OS has reserved the product folder and saved the five core exports. Use the same exact WEBP folder {json.dumps(core['folder_path'], ensure_ascii=False)} and preserve those five files. These are their confirmed Dropbox identities, revisions, hashes and sizes:
{json.dumps(list(originals.values()), ensure_ascii=False)}
Save only the three converted lifestyle originals under their listed names. Never create a second product folder or overwrite an existing file. On retry skip a file only when its Dropbox content hash and size match the current output. Verify all eight exact WebPs, including the five unchanged core originals, before starting Shopify. Retain any confirmed files if a save fails. Do not invent a file or receipt.

STEP 4 — RUN THE EXISTING SHOPIFY UPLOAD PROMPT
{shopify_step}

{upload}"""
    # The installed Edge companion recognises this heading. The body explicitly assigns
    # the post-publication work to the companion for staff jobs only.
    combined += '\n\nSTEP 5 — VERIFY EDITION OPS AND ATTACH THE ORIGINAL PSD\n'
    if media_update:
        combined += (publication + ' After verifying all eight replacements and their order, add and read back '
                     f"the operation tag and {staff_mapping['ready_tag']} on this same product. "
                     'Return its storefront link and ID. The Companion verifies the existing mapping. '
                     'Do not move, remap or regenerate the live PSD.')
    elif staff_mapping:
        combined += (f"Upload Companion owns this step. After all required Dropbox and Shopify checks in Steps 1–4 pass, add the exact tag "
                     f"{staff_mapping['ready_tag']} to the same verified Shopify product, preserving its operation tag and all other tags. "
                     "Add this tag only at the end, never during create, an incomplete upload, or a blocked run. "
                     "Read back the tag on that product, return the storefront link and product ID, and end your work. "
                     "The companion verifies Edition Ops sync, moves and attaches the saved original PSD, and queues Auto Editions. "
                     "Leave all those actions to the companion and report that handoff as pending, using the existing blocked status if Shopify could not verify the tag.")
    else:
        from psd_directory import REVIEW_FOLDER, ROOT
        psd = json.dumps({'name': row['data']['name'], 'upload_id': str(row['id']),
                          'source': {key: row['data']['source'].get(key) for key in ('id', 'rev', 'content_hash', 'path_display')}},
                         ensure_ascii=False)
        combined += f"""Wait for the published product to appear in Sports Cave OS → Edition Ops through the existing Shopify sync. Refresh and retry by the exact Shopify product ID while sync is pending. Use the existing Edition Ops mapping tools. If the connector lacks these actions and the Sports Cave OS browser session is available with access, use Add / Attach PSD there. Keep the PSD in Review until that exact product is visible in Edition Ops.
Original PSD identity: {psd}
Read the PSD's Dropbox metadata by the saved file ID and verify the selected revision and content hash before moving it. Move that original master from {json.dumps(REVIEW_FOLDER)} to the main live folder {json.dumps(ROOT)}. Use the current filename and preserve the file ID and content hash. If the same exact file is already in the live folder, use it there. If the destination belongs to another file, stop and report the conflict. Read back the live path and verify the same file ID and content hash before attachment. Never move a lookalike or substitute a different revision.
Open Add / Attach PSD for the exact Edition Ops product and select the verified live-folder master. Read the mapping back against the exact Shopify product ID and Dropbox file ID. Resume the remaining step on retry if the move already succeeded. Edition Ops owns edition state. Preserve edition numbers, allocations, runs, counters and history. Leave Shopify's sports_cave edition metafields to the existing webhook and Edition Ops. If authorised access or sync is unavailable, report the specific unfinished step. Report success only after verifying all eight Dropbox WebPs, Shopify Online Store publication, the live PSD location and the exact Edition Ops PSD mapping. Return the Dropbox folder, storefront URL, Shopify product ID and verified mapping result."""
    dispatch_key = f"{row['id']}:{receipt['export_fingerprint']}"
    if row['data'].get('staff_upload_attempt'):
        dispatch_key += ':' + str(row['data']['staff_upload_attempt'])
    companion_id = hashlib.sha256(dispatch_key.encode('utf-8')).hexdigest()
    reference_id = hashlib.sha256(f"{dispatch_key}:{black['file_id']}".encode('utf-8')).hexdigest()
    reference_metadata = next((entry['metadata'] for entry in receipt['successes']
                               if entry.get('metadata', {}).get('id') == black['file_id']), {})
    try:
        saved_at = datetime.fromisoformat(reference_metadata.get('server_modified') or '')
    except (TypeError, ValueError):
        saved_at = None
    # The Dropbox SDK parses its UTC server timestamps as naive datetimes.
    if saved_at is not None and saved_at.tzinfo is None:
        saved_at = saved_at.replace(tzinfo=timezone.utc)
    # Keep existing receipts unless the folder was recreated, or the browser
    # can prove that the reference was saved after an older submission.
    staged = {}
    if staff_mapping and room_specs and receipt.get('generation_receipt'):
        from product_upload_room_stages import build as room_stages
        reference = combined.split('STEP 1 — RETRIEVE THE BLACK FRAME AND GENERATE THE THREE LIFESTYLE MOCKUPS\n', 1)[1].split(
            '\n\nUse the restored November 24', 1)[0]
        reference = reference.replace('all three image calls', 'this image call').replace('all three cards', 'this room')
        staged['room_stages'] = room_stages(result['product_name'], room_specs[0], room_specs[1],
            reference=reference, files=files,
            finish=combined[combined.index('STEP 2 — CONVERT THE THREE LIFESTYLE ORIGINALS FOR WEB USE'):])
    return dict(project=PROJECT, prompt=combined,
                companion_id=reference_id if receipt.get('recreated_folder') else companion_id,
                reference_companion_id=reference_id,
                reference_saved_at=saved_at.isoformat() if saved_at is not None else None,
                automatic=bool(receipt.get('generation_receipt')),
                **({'staff_mapping': staff_mapping} if staff_mapping else {}), **staged)
