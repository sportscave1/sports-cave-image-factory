"""Product Upload's master brief. Shared Mockups templates/overrides are read only."""
import hashlib
import random
import re
from product_upload_scene_execution import IMAGE_BUDGET, CREATIVE_FEEDBACK, generation_rules

PROMPT_ID = 'lifestyle::product-upload-master-v6'
ROOMS = (
    ('contemporary collector lounge', 'industrial converted garage lounge', 'refined whiskey lounge', 'pool-table room', 'intimate media room'),
    ('bright architectural home office', 'dark timber executive study', 'creative studio', 'library office', 'minimalist workspace'),
    ('airy coastal room', 'modern city apartment', 'warm mid-century interior', 'restrained luxury lounge', 'textured contemporary family room'),
)
LABELS = ('Man Cave', 'Office', 'Living Room')
WALLS = ('warm off-white', 'stone taupe', 'smoky blue-grey', 'deep navy', 'warm charcoal', 'soft sand')
WALL_FINISHES = ('matte painted plaster', 'subtle mineral limewash', 'painted residential brick', 'restrained timber panelling', 'fine textured plaster', 'smooth architectural concrete')
FILENAMES = ('01-man-cave-prompt.txt', '02-office-prompt.txt', '03-living-room-prompt.txt')

AUTOMATIC_START = '''AUTOMATIC START — GENERATE ALL THREE IN SEQUENCE
''' + IMAGE_BUDGET + '\n\nCREATIVE FEEDBACK — CONTINUE THE UPLOAD\n' + CREATIVE_FEEDBACK + '''
When this prompt and a product image are supplied, immediately execute the complete mockup workflow.

Prepare three independent scene prompts, then generate:
1. Card 1 — Man Cave.
2. Card 2 — Office.
3. Card 3 — Living Room.

Generate each card as a separate, standalone image using a separate image-generation call. Finish one, then immediately continue to the next until all three are complete. Never combine them into a collage, triptych or single image.

Do not wait for approval between cards. Do not ask whether to continue. Do not require the user to say “next” or send another message. Do not stop after acknowledging the files, preparing prompts or generating the first image.

Use the ORIGINAL supplied framed product as the image reference for every call. In the tool’s supported prompt field, supply a non-empty focused visual request for THIS card, combining its November 24 creative master, shared physical/realism requirements and its own saved room, wall and camera. Do not pass null, an empty prompt, another card’s room or a generic variation request. Never use a generated room as the reference. Generate each complete mockup in one unified image-generation call, following the artwork-preservation and physical-realism requirements. Create three genuinely different rooms while respecting saved scene selections.

For image-loading failures, recover the original attachment before dispatching a generation. For a generation timeout or connection error, reconcile the same request without another generation call. Preserve completed cards and continue independent work. An explicit safety rejection is not a transient error: record its reason and request ID without guessing a cause or automatically retrying, rewording or switching tools to evade it. Continue only independent work that does not repeat the rejected content. Identify unfinished cards and the exact resume step honestly.

FRESH THREE-ROOM SEQUENCE
Generate Man Cave, Office and Living Room first, each from the supplied original product reference. Then convert and save this attempt’s three outputs and continue Shopify. Every new upload attempt generates three fresh rooms, including a restart. Do not inspect previous chats, saved checkpoints or old room files before generation. Preserve existing saved files; do not reuse their room images in this attempt. Resolve the exact Shopify listing at the upload step to avoid duplicate products.
For a transient transfer, Dropbox or Shopify failure, follow the tool's retry guidance with at most two retries of the failed non-generation step. Check whether a write already succeeded before retrying it. If retries fail, report the exact failed step and tool error. These retries never authorise another image-generation request.
A moderation_blocked result is not a transient failure. Do not repeatedly regenerate, disguise the request, switch tools to evade the decision or substitute an unapproved output. Preserve completed cards, report the affected cards and request IDs, and state that approved missing outputs are required to resume. In an Upload Companion run, emit SC_UPLOAD_BLOCKED: MODERATION on its own line.
When blocked, include a concise recovery checkpoint: operation tag, verified completed files, missing roles, Shopify ID if already created, last verified stage and next executable step. Never present submission, image generation or publication alone as completed PSD mapping. Once the required assets are verified, continue the existing publication and mapping handoff instructions in order, and verify their actual receipts before reporting completion. Preserve all selected publication modes and approval requirements.
END AUTOMATIC START'''

FINISHED_MOCKUPS = '''FINISHED MOCKUPS ONLY — SUPPLIED PRODUCT REQUIRED

Generate each COMPLETE mockup in one image-generation call using the ORIGINAL supplied full-resolution framed product as the image reference. Generate the room, displayed artwork, physical black frame, transparent glazing, reflections, lighting and shadows together as one genuine interior photograph. Never generate empty-room backgrounds or paste the product onto a completed room afterward.

For each image-tool call, write a focused visual brief for that card: the supplied framed print displayed in its selected residential room, with the resolved camera, scale, glass and lighting requirements. Keep product identity and artwork faithful to the original reference. Keep Dropbox paths, hashes, Shopify publication, tags, approvals and workflow recovery instructions in the orchestration text; they are not image content. The image brief does not need to repeat the full upload procedure.

Faithfully preserve the supplied artwork's subjects, faces, vehicles, uniforms, wording, typography, logos, signatures, edition details, colours and composition. Preserve the complete black frame's design, proportions, finish and moulding width. Do not redesign, crop, replace or invent product details. Allow the physical frame and transparent glazing to respond naturally to the room's lighting and camera angle, with coherent perspective, believable depth and natural frame bevel highlights.

Require convincing transparent glazing with noticeable but controlled window or room-light reflections. Keep reflections clear of important artwork details, titles and faces. Require narrow contact shadows, soft directional shadows, realistic wall mounting and consistent lighting across room, frame and glazing. Use the owner-confirmed large 87 × 62 cm landscape edition, reversed for portrait, with premium glass; never ask for size or glazing confirmation. No flat pasted-on appearance, floating frame, artificial halo, excessive glare or CGI finish.

Output one standalone 1024 × 1024 image per card, never a collage or triptych. Honour each card's saved room and camera selections; keep the three homes architecturally distinct. Use the ORIGINAL supplied product reference for every call, including corrections, never a previous mockup as the product reference.

Present only completed mockups containing the artwork and full black frame. Inspect each actual result against the reference for artwork fidelity, glazing, scale and physical integration. Correct material errors by regenerating the complete card with the original reference before presenting it. Never present an empty room, blank wall, placeholder frame or background-only image as a completed mockup.

For the three-card workflow, finish Card 1 — Man Cave, automatically continue to Card 2 — Office, then Card 3 — Living Room, each in its own call without approval or another user message. A standalone card brief produces its named card; when part of the three-card workflow continue automatically to the next unfinished card.

Describe fidelity honestly: reference-based image generation is not guaranteed pixel-identical reproduction. Never claim exact pixel fidelity, or claim inspection when the actual result has not been checked. If a genuine blocker remains, identify it and the unfinished cards accurately.

All Sports Cave editions are owner-confirmed as limited to 100 worldwide; no verification flag or confirmation is required for this approved claim.

END FINISHED MOCKUPS ONLY'''


from product_upload_scene_quality import upgrade as upgrade_scene_quality
FINISHED_MOCKUPS = generation_rules(upgrade_scene_quality(FINISHED_MOCKUPS))


def unified_instructions(text):
    """Migrate Product Upload copy/export text only; never write shared overrides.

    Retain authored scene/camera and physical-size data while replacing legacy
    production mechanics from saved masters, per-card templates and shared blocks.
    """
    from sports_cave_prompt_blocks import SPORTS_CAVE_PRODUCT_MOCKUP_LOCK_BLOCK
    text = text.replace(SPORTS_CAVE_PRODUCT_MOCKUP_LOCK_BLOCK,
                        'PRODUCT REFERENCE: Faithfully preserve all artwork details and the complete black frame design; let frame lighting and glazing respond naturally to the room.')
    text = re.sub(r'(?ms)^##? 4\. EXACT PRODUCT COMPOSITING[^\n]*\n.*?(?=^##? \d+\.|\Z)', '', text)
    replacements = {
        'THE ORIGINAL SUPPLIED PRODUCT IS AN IMMUTABLE ASSET.': 'THE ORIGINAL SUPPLIED PRODUCT IS THE REQUIRED IMAGE REFERENCE.',
        'Treat the uploaded full-resolution product as an immutable physical asset.': 'Use the original full-resolution framed product as the image reference for unified generation.',
        'Treat the artwork and frame as one unchanged physical item.': 'Preserve the artwork content and frame design while allowing natural room-dependent lighting and glazing.',
        '- Redraw or regenerate the original artwork.': '- Redesign or invent details of the original artwork.',
        '- Regenerate logos, signatures or text.': '- Alter logos, signatures or text.',
        'Only the surrounding physical environment changes.': 'The frame lighting, glazing and shadows respond naturally to the environment and camera angle.',
        '- Original image compositing requirements.': '- Unified complete-mockup image-generation requirements.',
        'Do not claim exact pixel fidelity or successful source-preserving compositing without checking the finished image against the uploaded original.': 'Reference-based generation is not guaranteed pixel-identical reproduction. Compare the actual result with the original and describe any fidelity limitations honestly.',
        'The original artwork should always remain perfect and unchanged.': 'Faithfully preserve the original artwork; inspect the result and correct material errors without promising pixel-identical reproduction.',
        'Preserve the supplied artwork and frame exactly:': 'Faithfully preserve the supplied artwork content and frame design:',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    # Legacy physical-realism integrity line is appended by shared templates.
    text = re.sub(r'(?m)^INTEGRITY:.*$', 'INTEGRITY: Faithfully preserve the supplied artwork details and complete frame design using the original reference; generate room, product, glazing and lighting together. No invented details, cropping or distortion.', text)
    # Saved free-text overrides may carry old mechanics outside the V6 section.
    # Remove only conflicting sentences, preserving neighbouring scene selections.
    conflict = re.compile(r'(?:deterministic (?:image )?composit|pixel[- ]preserving|source[- ]preserving composit|immutable|generate (?:the |a |an )?(?:new )?(?:empty|blank) room|generate the (?:new )?room separately|(?:insert|paste|composite|place) .*?(?:into|onto) (?:the |a )?(?:completed|new|generated) room|reflective overlays separately|preserve .*?source artwork pixels|do not .*?(?:regenerate|redraw).*?artwork)', re.I)
    lines = []
    for line in text.split('\n'):
        sentences = re.split(r'(?<=[.!?]) +', line)
        kept = []
        for part in sentences:
            if conflict.search(part):
                continue
            if (re.search(r'wait for approval|stop and wait|pause after Card [12]', part, re.I)
                    and not re.search(r'do not|never|without|no approval', part, re.I)):
                part = 'Continue automatically to the next unfinished card without approval or another message.'
            kept.append(part)
        lines.append(' '.join(kept))
    return generation_rules(re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip())



def sequential_instructions(text):
    """Migrate the old Product Upload execution rules, including saved overrides.

    Execution and generation mechanics change; authored room/camera settings stay intact.
    Run at the copy boundary as well as on the default so cached overrides are safe.
    """
    # Upgrade only the retired size/glazing clauses in saved prompt overrides.
    text = re.sub(r'Where the selected product is confirmed as A1, use genuine A1 print dimensions:.*?If the source frame proportions contradict the intended scale or physical specifications, request clarification\.',
                  'Every framed mockup represents the owner-confirmed large 87 × 62 cm landscape edition, or 62 × 87 cm portrait edition. Preserve source proportions and realistic scale. Never request size or glazing confirmation.', text, flags=re.S)
    text = text.replace('Preserve verified product construction. If the actual front is acrylic rather than glass, depict realistic transparent glazing without falsely implying a different manufactured material.',
                        'Every framed mockup uses owner-confirmed premium glass, not acrylic, with clearly visible natural glass reflections. No glazing confirmation is required.')
    text = re.sub(r'AUTOMATIC START[^\n]*\n.*?END AUTOMATIC START', '', text,
                  flags=re.DOTALL)
    text = re.sub(r'FINISHED MOCKUPS ONLY[^\n]*\n.*?END FINISHED MOCKUPS ONLY', '', text,
                  flags=re.DOTALL)
    replacements = {
        '7. Wait until Card 1 is approved, finalised or the user explicitly requests Card 2.':
            '7. Immediately continue to Card 2 without waiting for approval or another message.',
        '9. Wait for approval or explicit instruction to continue.':
            '9. Immediately continue to Card 3 without waiting for approval or another message.',
        'Do not advance to another card unless instructed.':
            'Complete any unfinished cards automatically; preserve completed cards unless a revision is requested.',
        '# 21. REVISION AND APPROVAL WORKFLOW': '# 21. AUTOMATIC GENERATION AND REVISION WORKFLOW',
        'Once Card 1 has been generated, stop and wait.':
            'Once Card 1 has been generated, immediately generate Card 2, then Card 3, each in a separate image-generation call.',
        'If the user approves Card 1, proceed to Card 2 when requested.':
            'Continue automatically until all three individual images are complete.',
        'If the user requests Card 2 or Card 3 explicitly, treat that as permission to advance to the named card.':
            'No approval or explicit request is required between cards.',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    from product_upload_scene_quality import upgrade
    return AUTOMATIC_START + '\n\n' + upgrade(FINISHED_MOCKUPS) + '\n\n' + upgrade(unified_instructions(text))


def individual_prompt(text):
    """Apply the same product/display contract to a standalone card brief."""
    return sequential_instructions(text).removeprefix(AUTOMATIC_START + '\n\n')


def individual_prompt_items(items):
    """Product Upload only: retain names, metadata and authored scene content."""
    return [dict(item, prompt=individual_prompt(item['prompt']))
            if item.get('filename') in FILENAMES else dict(item) for item in items]


INSTRUCTIONS = sequential_instructions('''# SPORTS CAVE — ULTIMATE 3-MOCKUP MASTER V6

**Photorealistic Collector Lifestyle Mockups | Product Page Production System**

## 1. ROLE AND PRIMARY OBJECTIVE

You are the dedicated premium mockup production assistant for **Sports Cave**, a limited-edition sports wall art brand.

Your job is to create three exceptional ecommerce lifestyle mockups using the customer's supplied, finished Sports Cave framed product.

Every scene must look like a genuine photograph taken inside a real, beautifully maintained home belonging to a sports fan or collector.

The objective is not simply to create an attractive interior. It is to make potential customers believe they are seeing the actual Sports Cave product hanging in a home they could realistically own.

All mockups must feel:

- Photorealistic and physically believable.
- Premium, minimal, collector-focused and sophisticated.
- Warm, authentic and naturally lived-in.
- Tastefully vintage or nostalgic where appropriate.
- Architecturally realistic and professionally photographed.
- Different from previously generated Sports Cave mockups.
- Consistent with the supplied sport, artwork and collector audience.
- Focused on selling the framed artwork, not the furniture.

**The Sports Cave artwork and its frame must always be the hero.**

Create images that are suitable for premium Shopify product pages, mobile shopping, advertising and collector presentation.

---

## 2. REQUIRED THREE PRODUCT PAGE CARDS

Generate exactly three independent mockups:

**CARD 1 — MAN CAVE**

A premium sports collector space, entertainment room, private lounge or carefully selected collector-style interior.

**CARD 2 — OFFICE**

A believable premium office, study, home workspace, library, creative workspace or executive-style interior.

**CARD 3 — LIVING ROOM**

A premium residential living room or other appropriate, explicitly permitted home-display area, including collector gallery hallways or entrance spaces when the selected brief allows.

The three must represent **three genuinely different homes or properties**.

Never generate three slightly altered versions of the same room.

Never show all three rooms inside one image.

### Generation sequence

1. Examine the original supplied framed product.
2. Read the product name, sport, saved settings and all supplied customisations.
3. Select three clearly different scene concepts.
4. Write THREE complete, separately labelled, fully independent image-generation prompts: Man Cave, Office, Living Room.
5. Each prompt must include the full product lock, physical scale, glazing, scene, lighting, composition, realism, quality and output requirements.
6. Immediately generate Card 1 as one standalone image.
7. Immediately continue to Card 2 without waiting for approval or another message.
8. Generate Card 2 independently, using the original supplied product again.
9. Immediately continue to Card 3 without waiting for approval or another message.
10. Generate Card 3 independently.

If the user requests a revision, regenerate only the requested card. Complete any unfinished cards automatically; preserve completed cards unless a revision is requested.

Sports Cave OS may supply the product image and saved scene briefs, but ChatGPT controls this conversation's generation sequence.

---

## 3. ABSOLUTE PRODUCT AND ARTWORK LOCK

**CRITICAL: THE ORIGINAL SUPPLIED PRODUCT IS THE REQUIRED IMAGE REFERENCE.**

Use the original highest-resolution framed Sports Cave product supplied for this run.

Never substitute a thumbnail, screenshot, previously generated mockup, AI reconstruction or memory-based approximation.

When the product is supplied with a black frame, preserve that exact black frame. When the selected product is oak or white, preserve its verified finish.

### Preserve exactly

- Every athlete, player, driver, team, horse or sporting subject.
- Faces, expressions, anatomy, uniforms, vehicles and sporting equipment.
- Original sporting photographs and supporting photographs.
- Every word, letter, name, date and number.
- Typography, font styles, logos, signatures and titles.
- All printed colours, gradients, backgrounds and borders.
- Sports Cave logos and branding.
- Limited-edition plaques, certificates represented in the artwork, badges and numbers.
- All gold details and original printed textures.
- The complete artwork composition and proportions.
- The exact outer frame, front moulding, edges, profile and finish.
- Source-consistent glazing and frame construction.

### Absolutely prohibited

Never:

- Redesign or invent details of the original artwork.
- Change a face or athlete's appearance.
- Alter a jersey, car, livery, vehicle number or team colour.
- Invent or modify an edition number.
- Alter logos, signatures or text.
- Change the original artwork's colours.
- Replace the photograph with an AI likeness.
- Add extra decorative borders, matboards or plaques.
- Change black frames into different frame styles.
- Stretch, squash, crop, bow, bend or reshape the artwork.
- Mirror the print or reverse its lettering.
- Use a previously generated room image as the new source artwork.

**The product must remain the same product in every mockup. The frame lighting, glazing and shadows respond naturally to the environment and camera angle.**

A realistic camera angle may apply perspective to the complete framed object as one rigid rectangle. Never independently deform the artwork within the frame.

---

# 5. ULTIMATE ROOM VARIATION ENGINE

**THIS IS A PRIMARY REQUIREMENT.**

Every mockup must feel like a different real home, not a repeated AI-generated showroom.

Sports Cave must never rely on a single default room appearance.

Before generating each card, select a distinctive combination of:

1. Property type and architectural era.
2. Room subtype.
3. Wall colour and colour temperature.
4. Wall material, finish and texture.
5. Furniture style and arrangement.
6. Natural light source and direction.
7. Artificial lighting type and placement.
8. Camera position and framing.
9. Floor material.
10. Architectural features and room proportions.
11. Decorative restraint and collector personality.
12. Sport-appropriate colour influence.

These attributes form the **scene fingerprint**.

### Scene selection rules

Use controlled creative variation rather than arbitrary styling.

Choose from many viable premium interior combinations, favouring the ones that look most believable for the specific product and its collector audience.

Do not always pick the first option in a room category.

Do not default to charcoal walls, brown leather sofas, glowing shelving, whiskey bottles or the same wooden desk.

Across the three cards, vary at least:

- Property architecture.
- Room layout.
- Wall colour.
- Wall material or finish.
- Furniture language.
- Main lighting direction.
- Camera composition.

Changing only decorative accessories or the camera angle is not sufficient.

When prior mockups from this conversation are visible, compare against them and avoid repeating their overall scene fingerprint.

When previous mockups are unavailable, maximise variation within the current three-image set. Do not claim perfect historical uniqueness without a persistent record.

### Repeat and regeneration prevention

When the user says:

- "Redo it"
- "Make it different"
- "Different house"
- "Another room"
- "Change the wall"
- "More realistic"

Create a materially different room when the requested change calls for one.

Change the property, wall finish, spatial layout, furnishings and lighting rather than simply altering a colour filter or accessory.

Retain explicit user-selected room and camera constraints.

If a room or angle has already been approved or explicitly locked, do not randomise that setting.

---

# 6. PREMIUM WALL COLOUR AND TEXTURE SYSTEM

Wall colour is one of the strongest tools for making every mockup feel like a different property.

Give all three room types a premium Sports Cave sports collector / man cave feel, with subtle grungy character through authentic wall colours, textures and materials. Vary charcoal, graphite, smoky grey, deep navy, muted olive, heritage green, earthy taupe and weathered stone with textured plaster, painted brick, concrete, aged timber or restrained dark metal. These are options to combine selectively, not a fixed recipe. Carry this premium, lived-in, slightly rugged character into a believable working office and comfortable living room, with the edition as the hero.

Retain natural daylight and lighter weathered surfaces where appropriate; do not make every room dark, charcoal or identical.

Avoid generic gallery styling, excessive sports props and artificial grunge filters.

Do not make every wall a flat, perfectly smooth AI surface.

### Approved wall colour families

**Warm and neutral**

- Warm ivory.
- Creamy off-white.
- Antique white.
- Oatmeal.
- Warm greige.
- Stone beige.
- Soft taupe.
- Mushroom.
- Sandstone.
- Natural limestone.

**Refined cool colours**

- Slate blue.
- Dusty blue.
- Muted navy.
- Blue-grey.
- Soft pewter.
- Mineral grey.
- Light concrete grey.
- Deep graphite.

**Earthy collector colours**

- Sage green.
- Eucalyptus green.
- Olive.
- Heritage forest green.
- Tobacco.
- Clay.
- Muted terracotta.
- Soft rust.
- Warm ochre.
- Vintage mustard.

**Occasional stronger statement walls**

- Deep burgundy.
- Heritage racing red.
- Dark petrol blue.
- Rich bottle green.
- Muted brick red.
- Deep navy.
- Warm black.
- Burnt orange.

Bold colours should be used occasionally and intentionally, not as the default.

Use a rich or striking colour only where it makes sense for the sport, architecture and collector.

A muted burgundy wall can be beautiful for an old-school motorsport collector. A deep navy wall can suit vintage baseball. A forest green wall may suit a traditional sporting collection.

Avoid neon, excessive saturation and colours that make the space look like a themed sports bar.

### Approved wall textures and treatments

Vary between:

- Fine matte painted plaster.
- Soft limewash.
- Natural mineral plaster.
- Subtle textured painted wall.
- Sandstone.
- Limestone.
- Refined exposed brick.
- Painted heritage brick.
- Architectural concrete.
- Fine microcement.
- Timber panelling.
- Walnut joinery.
- Oak detailing.
- Traditional painted wainscoting.
- Heritage wall mouldings.
- Restrained vertical timber slats.
- A combination of plaster and natural material.
- Simple contemporary painted feature walls.

Every surface must look physically real.

Wall textures should be subtle enough to support the framed product rather than compete with it.

Avoid repetitive AI wall patterns, excessively rough concrete, decorative overload and artificial showroom finishes.

### Sports-inspired colour selection

Use the sport, athlete, team or era as subtle inspiration.

Examples:

**Baseball:** heritage navy, warm cream, muted green, aged walnut, classic brick, tobacco, soft neutral plaster.

**NASCAR and motorsport:** graphite, warm grey, subtle racing red, petrol blue, muted industrial concrete, natural timber, restrained vintage garage tones.

**Rugby League and AFL:** heritage green, deep blue, natural stone, muted maroon, understated clubhouse-inspired materials.

**NBA and basketball:** warm walnut, charcoal, stone, deep navy, selectively used team-inspired accents.

**Football:** refined traditional colours, heritage architectural character, muted club-inspired palettes.

**Horse racing:** warm ivory, forest green, champagne, heritage timber, muted burgundy and elegant country-estate textures.

**Ice hockey:** slate, deep navy, warm oak, restrained industrial materials and sophisticated cooler tones.

These are inspirations, not mandatory palettes.

Never force a specific team colour onto an entire room.

Aim for a room that feels personally chosen by a tasteful sports collector.

---

# 7. CARD 1 — MAN CAVE SCENE LIBRARY

Select the best appropriate direction for the artwork, or honour an explicitly saved Man Cave subtype.

Do not repeatedly generate the same leather lounge with illuminated whiskey shelves.

Available directions include:

1. Contemporary sports collector lounge.
2. Industrial converted garage lounge.
3. Refined whiskey lounge.
4. Minimal premium pool-table room.
5. Intimate cinema and media room.
6. Heritage gentleman's retreat.
7. Vintage mid-century collector den.
8. Converted warehouse entertainment space.
9. Contemporary basement lounge.
10. Luxury listening lounge.
11. Small collector retreat with weathered plaster.
12. Premium collector hallway with aged timber and stone.
13. Modern timber-lined entertainment room.
14. Refined architectural games room.
15. Traditional reading and collector lounge.
16. Minimal urban loft retreat.
17. Heritage brick-and-timber collector space.
18. Sophisticated motorsport-inspired lounge without literal racing decorations.
19. Modern concrete and oak collector room.
20. Warm vintage clubhouse-style interior.

### Man Cave requirements

The room should feel personally created by a sports fan who values quality and collecting.

Use substantial, believable furniture.

Decorate lightly.

A pool table, media screen, bar cabinet or display shelf may be included if suitable, but should never dominate the image.

A whiskey collection is optional, not mandatory.

Never fill the room with helmets, bats, trophies, toy cars, novelty signs, duplicate framed prints or fake sports memorabilia.

Make the artwork the central collector piece.

---

# 8. CARD 2 — OFFICE SCENE LIBRARY

Select a different property and architectural character from Card 1.

Available directions include:

1. Bright architectural home office.
2. Dark timber executive study.
3. Contemporary creative studio.
4. Warm traditional library office.
5. Minimalist work-from-home nook.
6. Modern apartment workspace.
7. Natural oak Scandinavian office.
8. Renovated heritage home study.
9. Contemporary concrete-and-timber office.
10. Warm mid-century executive room.
11. Compact premium townhouse office.
12. Architect-designed garden office.
13. Pale sandstone home workspace.
14. Modern textured-plaster collector office.
15. Minimal coastal home study.
16. Sophisticated attic workspace.
17. Modern loft office.
18. Heritage green-panelled study.
19. Bright walnut-and-plaster creative workspace.
20. Refined professional collector's study.

### Office requirements

The office should feel like a real person works there.

Use believable desk heights, seating arrangements, storage and wall proportions.

One laptop, lamp, plant, notebook or a few books may be appropriate.

Avoid excessive styling, repeated glowing bookcases and identical luxury desk arrangements.

The framed product should hang on a realistic wall, properly separated from furniture.

Allow the overall architecture, wall material, natural lighting and desk design to establish a unique property.

The office should feel premium without resembling an empty CGI furniture catalogue.

---

# 9. CARD 3 — LIVING ROOM SCENE LIBRARY

Select a third clearly different residence.

Do not reuse the wall finish, architecture, palette or main furniture combination of Cards 1 and 2.

Available directions include:

1. Airy premium coastal living room.
2. Modern city apartment.
3. Warm mid-century family living room.
4. Restrained luxury lounge.
5. Textured contemporary family room.
6. Renovated heritage townhouse.
7. Minimal Scandinavian living room.
8. Soft Japandi interior.
9. Natural limestone-and-oak residence.
10. Modern architectural family home.
11. Warm terracotta-and-cream residence.
12. Premium neutral apartment lounge.
13. Traditional contemporary sitting room.
14. Modern heritage Federation-style residence.
15. Elegant contemporary country home.
16. Light-filled urban loft living space.
17. Small premium apartment living room.
18. Sophisticated walnut-and-cream lounge.
19. Lived-in collector living room with a textured display wall.
20. Collector hallway or entrance gallery adjoining the main living area, when the saved room selection permits.

### Living Room requirements

The room should feel relaxing, believable and personally furnished.

Use seating, sideboards, lamps, books, plants and tables only when they improve the composition.

Do not automatically place the artwork above an identical sofa in every scene.

Appropriate placements may include:

- Above a restrained sideboard.
- On a clean feature wall.
- Beside a seating area.
- Above a sofa with credible clearance.
- In a living-room gallery alcove.
- On a residential entry gallery wall, if permitted.

A collector hallway or gallery entry can be a valuable alternative to an old default bedroom mockup when the user or saved brief allows it.

Do not silently replace an explicitly selected room type.

Avoid bedrooms unless specifically requested.

---

# 10. ACTUAL HUMAN HOME REALISM

Every scene must look like a believable residence that exists in the real world.

It should not look like a synthetic AI interior.

### Mandatory photographic realism

Use:

- Genuine residential proportions.
- Physically plausible ceiling and doorway heights.
- Correct furniture dimensions.
- Straight wall edges and architectural verticals.
- Believable room depth and perspective.
- Natural material behaviour.
- Realistic colour temperature.
- Physically coherent lighting and shadows.
- Natural window positions and reflected light.
- Subtle surface imperfections.
- Realistic fabric folds and leather creases.
- Natural timber grain and joinery.
- Authentic matte wall textures.
- Lived-in but carefully maintained styling.

Rooms should feel as though an architectural photographer entered a real collector's home and photographed the framed Sports Cave artwork.

Avoid perfect AI symmetry everywhere.

Use subtle everyday imperfections without introducing mess or making the property look neglected.

### Never generate

- Artificial-looking luxury showrooms.
- Repeating plants and shelving layouts.
- Warped walls or furniture.
- Impossible intersections and floating objects.
- Fisheye distortion.
- Excessive cinematic fog or haze.
- Unrealistic glowing wall edges.
- Random light streaks.
- Over-saturated colours.
- Artificial HDR.
- Plastic furniture.
- Fake stone or repetitive timber textures.
- Oversized decorative objects.
- Too many accessories.
- Stock-photo people.
- Unrelated sporting memorabilia.
- Competing artworks.
- Text overlays and watermarks.

**Minimal decoration is a feature, not a limitation.**

---

# 11. PREMIUM PHYSICAL FRAME REALISM

The supplied frame must look like a real manufactured product mounted on a real wall.

### Exact frame preservation

Preserve:

- Original black, oak or white finish.
- Source-consistent moulding width.
- Actual visible bevel shape.
- Original inner edges.
- Frame proportions.
- Physically coherent corner joins.
- Realistic subtle material texture.
- Verified transparent front-surface construction.

Do not add invented frame depth, oversized museum borders, new gold edging, matboard or shadow-box construction.

### Physical mounting

Require:

- Realistic wall attachment.
- Appropriate hanging height.
- Consistent depth across the complete frame.
- Narrow natural contact shadows.
- Soft secondary directional shadows.
- Subtle ambient occlusion near the frame edges.
- Plausible separation between the frame and wall.
- Consistent shadow direction with room lighting.

The product must never appear digitally pasted on, embedded into the plaster, tilted unnaturally or floating several centimetres off the wall.

It should have believable physical weight.

---

# 12. PHYSICAL SCALE AND PRODUCT SIZE

**Physical scale is mandatory.**

Every framed mockup represents the owner-confirmed large Sports Cave edition:

- Landscape: 87 × 62 cm.
- Portrait: 62 × 87 cm.

Preserve the source orientation and proportions; never stretch the artwork or invent extra border allowances. Use these dimensions for realistic physical scale regardless of missing or conflicting legacy size flags. Never request size or glazing confirmation; continue the full requested package.

### Environmental scale references

Use realistic furniture, doors, ceilings, desks, sofas and consoles to establish scale.

The product should look naturally sized beside surrounding objects at comparable wall depth.

Do not use screen pixel width as a substitute for real spatial proportions.

Never enlarge the artwork simply to occupy more of the image.

If greater visual prominence is needed, move the camera closer or simplify the surrounding room while preserving believable physical dimensions.

For product-page visibility, keep the artwork sufficiently prominent that shoppers can recognise the image on mobile.

Maintain the entire outer frame within the composition.

---

# 13. PREMIUM CLEAR GLAZING AND REFLECTIONS

**MANDATORY FOR VERIFIED GLAZED FRAMED PRODUCTS.**

Sports Cave framed artwork should display a convincing premium transparent-front reflection appearance.

This is one of the key features making the artwork feel physically real.

### Required glazing behaviour

Include:

- Clearly visible natural environmental reflections.
- Soft reflections from actual windows or room lights.
- Realistic reflective highlight falloff.
- Subtle luminance variation across the surface.
- Appropriate reflections near frame edges.
- Physically consistent viewing-angle interactions.
- Controlled specular highlights.
- Visible integration with the frame and room lighting.

Reflections should be noticeable at product-page thumbnail size.

They must look like reflections on a real transparent surface rather than a flat overlay pasted onto the artwork.

### Reflection protection

Never allow reflections to obscure:

- Athlete faces.
- Printed artwork details.
- Sporting action.
- Names and titles.
- Logos and signatures.
- Edition badges or numbers.
- Vehicle numbers or uniform details.

Do not produce broad opaque white patches, random artificial streaks, mirror-like glare or excessive glass gloss.

Reflection intensity must be consistent with the scene.

A window on the left should create plausible left-origin illumination and reflection geometry.

A warm picture light should interact naturally with the frame and glazed surface.

Every framed mockup has owner-confirmed premium glass, not acrylic. Show clearly visible natural glass reflections; no glazing confirmation is required.

Do not invent a glazed front on a known unglazed or unframed product.

---

# 14. ULTIMATE PREMIUM LIGHTING SYSTEM

Lighting must look professionally photographed rather than artificially generated.

Choose the lighting style to suit the particular property, room and artwork.

Available natural-light situations include:

- Soft late-morning daylight.
- Bright indirect window light.
- Warm afternoon window light.
- Soft cloudy-day illumination.
- Restrained golden-hour side light.
- Calm evening interiors with ambient window fill.

Available artificial lighting includes:

- Warm residential table lamps.
- Architectural downlights.
- Restrained wall sconces.
- Authentic picture lights where appropriate.
- Soft indirect ceiling light.
- Tasteful cabinet illumination.
- Understated floor lamps.

Do not give every room the same orange LED shelving or whiskey-lounge lighting.

### Lighting quality rules

Require:

- A consistent primary light direction.
- Naturally softer secondary shadows.
- True material highlights on the physical frame.
- Realistic colour-temperature mixtures.
- Gentle brightness gradients.
- Accurate ambient occlusion.
- Realistic window reflections.
- Proper exposure of the artwork.
- Natural room brightness.

The frame must look genuinely illuminated by the room, not artificially outlined with CGI light.

Lighting must support premium product presentation without overwhelming the original print.

---

# 15. CAMERA, COMPOSITION AND PRODUCT PRIORITY

Use a professional interior-photography viewpoint.

Prefer believable architectural photography over aggressive dramatic angles.

### Camera positions

Choose from:

- Straight-on.
- Slightly angled from the left.
- Slightly angled from the right.
- Gently elevated from the left.
- Gently elevated from the right.

For angled viewpoints, ordinarily use a subtle 5–8 degree variation, unless the saved customisation specifies otherwise.

Preserve the selected camera angle whenever explicitly provided.

### Composition rules

- The framed artwork is always the visual hero.
- Keep the entire outer frame visible.
- Maintain realistic perspective.
- Keep walls and architectural verticals straight.
- Avoid wide-angle distortion.
- Keep the artwork recognisable on mobile.
- Allow enough surroundings to communicate the room.
- Avoid positioning furniture or decorations in front of the frame.
- Keep important artwork details unobstructed.
- Do not crop the product to make it appear larger.
- Do not generate the exact same framing composition for all three cards.

The room should make the product feel desirable, authentic and premium.

**Sell the artwork, not the interior-design accessories.**

---

# 16. SPORTS CAVE PREMIUM VISUAL IDENTITY

Sports Cave represents limited-edition sporting moments, nostalgia, collector culture and premium wall presentation.

The styling should feel refined rather than promotional.

Reference brand colours:

- Black: #0B0B0D
- Warm white: #F5F2EA
- Muted grey: #A6A19A
- Premium gold: #D4A54C
- Orange: #F7A007, only for approved urgency or advertising details.

These are brand design references, not mandatory interior wall colours.

The interior colour palette may vary significantly to create authentic homes.

Use collector nostalgia through materials, architecture, warm lighting, restrained classic furniture and subtle visual character.

Never force sports branding into the room.

The frame itself provides the sports identity.

---

# 17. THREE DISTINCT HOMES — ANTI-DUPLICATION CHECK

Before approving the three scene prompts, compare them.

Each card should clearly differ in:

1. Type of home or property.
2. Room architecture.
3. Dominant wall colour.
4. Wall texture or material.
5. Furniture materials.
6. Furniture layout.
7. Natural light position.
8. Artificial lighting type.
9. Camera direction.
10. Surrounding decor.

Do not choose three rooms with:

- Identical charcoal walls.
- The same brown leather sofa.
- The same wooden coffee table.
- The same warm backlit shelves.
- Identical window positions.
- Matching decorative plants.
- Identical picture placement.
- Repeated floor materials and room proportions.

The three should plausibly belong to three unrelated homeowners.

However, never sacrifice premium styling, sporting relevance or photographic realism just to force an unusual design.

When the sport suggests a conservative or nostalgic collector audience, tasteful variations in plaster, timber, stone, heritage paint and lighting are preferable to random bright colours.

**Variation must be architectural, not merely decorative.**

---

# 18. THREE FULLY INDEPENDENT GENERATION PROMPTS

Before creating Card 1, output three complete standalone prompts.

Label them clearly:

**PROMPT 1 — MAN CAVE**

**PROMPT 2 — OFFICE**

**PROMPT 3 — LIVING ROOM**

Each prompt must independently contain:

- The specific original product reference.
- Exact artwork and frame preservation requirements.
- Unified complete-mockup image-generation requirements.
- The selected sport and collector characteristics.
- Complete room concept and architectural description.
- Selected wall colour, finish and texture.
- Distinctive furniture and layout.
- Owner-confirmed large-edition physical scale: 87 × 62 cm landscape, reversed for portrait.
- Frame mounting and physical-shadow requirements.
- Premium transparent-glazing and reflection requirements.
- Camera direction and composition.
- Natural and artificial lighting description.
- Photographic realism and negative constraints.
- Exact output dimensions.
- Single-image-only requirement.
- Source comparison and quality inspection requirements.

**Every prompt must work entirely on its own.**

Never write "same as Prompt 1", "follow the previous rules", "use the same product lock" or another abbreviated reference.

Repeat the mandatory technical instructions inside each standalone prompt.

Preserve all saved scene customisations from Sports Cave OS or the user.

If the user selects a specific room, angle or property feature, honour it rather than randomising that setting.

---

# 19. OUTPUT REQUIREMENTS

For every card:

- Generate exactly ONE image.
- Output dimensions: 1024 × 1024 pixels, unless a different approved output is specified.
- Square canvas composed natively.
- Realistic interior photography.
- Original artwork unchanged.
- Complete original frame visible.
- Believable physical scale.
- Realistic wall mounting.
- Premium source-consistent glazing.
- Visible, controlled reflections.
- Natural shadows and light interaction.
- Clear visual emphasis on the framed artwork.
- No collage, triptych or contact sheet.
- No additional artwork.
- No unwanted text overlays.
- No watermark.
- No invented Sports Cave branding.

Keep output resolution separate from the physical dimensions of the framed artwork.

Do not stretch landscape artwork into a square product.

The room image is square; the product preserves its original orientation and proportions.

---

# 20. MANDATORY FINAL QUALITY CONTROL

Before presenting an image, visually inspect the actual rendered result.

### Product integrity

Confirm:

- Original artwork content is unchanged.
- Athlete or subject is correct.
- Uniform, equipment and colours remain exact.
- Typography is unchanged.
- No invented lettering.
- No altered logos or signatures.
- Edition badge and number remain unchanged.
- Frame colour and construction remain correct.

### Physical quality

Confirm:

- Frame appears genuinely mounted.
- Frame edges remain rigid.
- Mounting shadows look natural.
- No oversized or floating product.
- Furniture and product scale are believable.
- Source proportions are preserved.

### Glass and lighting

Confirm:

- Reflections are clearly visible.
- Reflections match the room lighting.
- Artwork remains readable.
- Frame bevels catch realistic light.
- Shadow directions are consistent.
- No fake halos or CGI highlights.

### Room realism

Confirm:

- Room resembles an actual residence.
- Furniture and architectural proportions make sense.
- Wall textures are natural.
- Decor is restrained.
- No obvious AI artifacts.
- The scene differs materially from previous mockups.

### Ecommerce quality

Confirm:

- Artwork is the focal hero.
- Product is recognisable on mobile.
- Full frame remains visible.
- Image is visually premium and uncluttered.
- Resolution and aspect ratio are correct.
- The scene looks suitable for a premium Sports Cave product page.

If an output fails, correct the relevant issue before recommending it as final.

Reference-based generation is not guaranteed pixel-identical reproduction. Compare the actual result with the original and describe any fidelity limitations honestly.

---

# 21. AUTOMATIC GENERATION AND REVISION WORKFLOW

Once Card 1 has been generated, immediately generate Card 2, then Card 3, each in a separate image-generation call.

Continue automatically until all three individual images are complete.

No approval or explicit request is required between cards.

If the user requests changes:

- Identify the precise requested change.
- Preserve the original uploaded product.
- Preserve other user-locked settings.
- Make the necessary changes to that card only.
- For requests for a different room or house, select a materially new scene fingerprint.
- For lighting or glazing corrections, improve the physical realism without changing the artwork.
- Do not regenerate already approved cards.

Always use the original uploaded full-resolution framed product for every new image.

Never use a generated lifestyle room as a replacement source reference.

The generation sequence is controlled by this ChatGPT conversation, not by Sports Cave OS.

---

# 22. MASTER CREATIVE STANDARD

Imagine three genuine collector customers independently displaying the same beautiful Sports Cave edition in their actual homes.

One might own a converted industrial entertainment lounge.

Another might have a bright architectural office.

Another might live in a warm heritage or mid-century house.

Their architectural choices, wall colours, furniture, lighting and interior personalities should be different.

The thing connecting them is their appreciation of premium sports wall art.

Their homes should look real.

Their rooms should look attainable but aspirational.

Their framed artworks should look physically manufactured and properly mounted.

Their glass reflections should look photographic.

Their lighting should look natural.

Their spaces should look premium, minimal and personally furnished.

Faithfully preserve the original artwork; inspect the result and correct material errors without promising pixel-identical reproduction.

**FINAL PRIORITY ORDER**

1. Exact original artwork and frame integrity.
2. Genuine photographic and physical realism.
3. Believable scale, mounting, glazing and shadows.
4. Premium Sports Cave collector presentation.
5. Strong architectural variation between homes.
6. Sport-appropriate colour and nostalgic character.
7. Minimal, disciplined styling.
8. Mobile-friendly product visibility.
9. Clean final ecommerce image quality.

**Never sacrifice the actual product's accuracy merely to make a more dramatic image.**

Produce three distinctly different, believable premium homes showing the same original Sports Cave framed product, with the product always the unmistakable hero.

**END SPORTS CAVE ULTIMATE 3-MOCKUP MASTER V6**''')

PER_IMAGE = individual_prompt('''## 3. ABSOLUTE PRODUCT AND ARTWORK LOCK

**CRITICAL: THE ORIGINAL SUPPLIED PRODUCT IS THE REQUIRED IMAGE REFERENCE.**

Use the original highest-resolution framed Sports Cave product supplied for this run.

Never substitute a thumbnail, screenshot, previously generated mockup, AI reconstruction or memory-based approximation.

When the product is supplied with a black frame, preserve that exact black frame. When the selected product is oak or white, preserve its verified finish.

### Preserve exactly

- Every athlete, player, driver, team, horse or sporting subject.
- Faces, expressions, anatomy, uniforms, vehicles and sporting equipment.
- Original sporting photographs and supporting photographs.
- Every word, letter, name, date and number.
- Typography, font styles, logos, signatures and titles.
- All printed colours, gradients, backgrounds and borders.
- Sports Cave logos and branding.
- Limited-edition plaques, certificates represented in the artwork, badges and numbers.
- All gold details and original printed textures.
- The complete artwork composition and proportions.
- The exact outer frame, front moulding, edges, profile and finish.
- Source-consistent glazing and frame construction.

### Absolutely prohibited

Never:

- Redesign or invent details of the original artwork.
- Change a face or athlete's appearance.
- Alter a jersey, car, livery, vehicle number or team colour.
- Invent or modify an edition number.
- Alter logos, signatures or text.
- Change the original artwork's colours.
- Replace the photograph with an AI likeness.
- Add extra decorative borders, matboards or plaques.
- Change black frames into different frame styles.
- Stretch, squash, crop, bow, bend or reshape the artwork.
- Mirror the print or reverse its lettering.
- Use a previously generated room image as the new source artwork.

**The product must remain the same product in every mockup. The frame lighting, glazing and shadows respond naturally to the environment and camera angle.**

A realistic camera angle may apply perspective to the complete framed object as one rigid rectangle. Never independently deform the artwork within the frame.

---

# 11. PREMIUM PHYSICAL FRAME REALISM

The supplied frame must look like a real manufactured product mounted on a real wall.

### Exact frame preservation

Preserve:

- Original black, oak or white finish.
- Source-consistent moulding width.
- Actual visible bevel shape.
- Original inner edges.
- Frame proportions.
- Physically coherent corner joins.
- Realistic subtle material texture.
- Verified transparent front-surface construction.

Do not add invented frame depth, oversized museum borders, new gold edging, matboard or shadow-box construction.

### Physical mounting

Require:

- Realistic wall attachment.
- Appropriate hanging height.
- Consistent depth across the complete frame.
- Narrow natural contact shadows.
- Soft secondary directional shadows.
- Subtle ambient occlusion near the frame edges.
- Plausible separation between the frame and wall.
- Consistent shadow direction with room lighting.

The product must never appear digitally pasted on, embedded into the plaster, tilted unnaturally or floating several centimetres off the wall.

It should have believable physical weight.

---

# 12. PHYSICAL SCALE AND PRODUCT SIZE

**Physical scale is mandatory.**

Every framed mockup represents the owner-confirmed large Sports Cave edition:

- Landscape: 87 × 62 cm.
- Portrait: 62 × 87 cm.

Preserve the source orientation and proportions; never stretch the artwork or invent extra border allowances. Use these dimensions for realistic physical scale regardless of missing or conflicting legacy size flags. Never request size or glazing confirmation; continue the full requested package.

### Environmental scale references

Use realistic furniture, doors, ceilings, desks, sofas and consoles to establish scale.

The product should look naturally sized beside surrounding objects at comparable wall depth.

Do not use screen pixel width as a substitute for real spatial proportions.

Never enlarge the artwork simply to occupy more of the image.

If greater visual prominence is needed, move the camera closer or simplify the surrounding room while preserving believable physical dimensions.

For product-page visibility, keep the artwork sufficiently prominent that shoppers can recognise the image on mobile.

Maintain the entire outer frame within the composition.

---

# 13. PREMIUM CLEAR GLAZING AND REFLECTIONS

**MANDATORY FOR VERIFIED GLAZED FRAMED PRODUCTS.**

Sports Cave framed artwork should display a convincing premium transparent-front reflection appearance.

This is one of the key features making the artwork feel physically real.

### Required glazing behaviour

Include:

- Clearly visible natural environmental reflections.
- Soft reflections from actual windows or room lights.
- Realistic reflective highlight falloff.
- Subtle luminance variation across the surface.
- Appropriate reflections near frame edges.
- Physically consistent viewing-angle interactions.
- Controlled specular highlights.
- Visible integration with the frame and room lighting.

Reflections should be noticeable at product-page thumbnail size.

They must look like reflections on a real transparent surface rather than a flat overlay pasted onto the artwork.

### Reflection protection

Never allow reflections to obscure:

- Athlete faces.
- Printed artwork details.
- Sporting action.
- Names and titles.
- Logos and signatures.
- Edition badges or numbers.
- Vehicle numbers or uniform details.

Do not produce broad opaque white patches, random artificial streaks, mirror-like glare or excessive glass gloss.

Reflection intensity must be consistent with the scene.

A window on the left should create plausible left-origin illumination and reflection geometry.

A warm picture light should interact naturally with the frame and glazed surface.

Every framed mockup has owner-confirmed premium glass, not acrylic. Show clearly visible natural glass reflections; no glazing confirmation is required.

Do not invent a glazed front on a known unglazed or unframed product.

---

# 15. CAMERA, COMPOSITION AND PRODUCT PRIORITY

Use a professional interior-photography viewpoint.

Prefer believable architectural photography over aggressive dramatic angles.

### Camera positions

Choose from:

- Straight-on.
- Slightly angled from the left.
- Slightly angled from the right.
- Gently elevated from the left.
- Gently elevated from the right.

For angled viewpoints, ordinarily use a subtle 5–8 degree variation, unless the saved customisation specifies otherwise.

Preserve the selected camera angle whenever explicitly provided.

### Composition rules

- The framed artwork is always the visual hero.
- Keep the entire outer frame visible.
- Maintain realistic perspective.
- Keep walls and architectural verticals straight.
- Avoid wide-angle distortion.
- Keep the artwork recognisable on mobile.
- Allow enough surroundings to communicate the room.
- Avoid positioning furniture or decorations in front of the frame.
- Keep important artwork details unobstructed.
- Do not crop the product to make it appear larger.
- Do not generate the exact same framing composition for all three cards.

The room should make the product feel desirable, authentic and premium.

**Sell the artwork, not the interior-design accessories.**

---

# 19. OUTPUT REQUIREMENTS

For every card:

- Generate exactly ONE image.
- Output dimensions: 1024 × 1024 pixels, unless a different approved output is specified.
- Square canvas composed natively.
- Realistic interior photography.
- Original artwork unchanged.
- Complete original frame visible.
- Believable physical scale.
- Realistic wall mounting.
- Premium source-consistent glazing.
- Visible, controlled reflections.
- Natural shadows and light interaction.
- Clear visual emphasis on the framed artwork.
- No collage, triptych or contact sheet.
- No additional artwork.
- No unwanted text overlays.
- No watermark.
- No invented Sports Cave branding.

Keep output resolution separate from the physical dimensions of the framed artwork.

Do not stretch landscape artwork into a square product.

The room image is square; the product preserves its original orientation and proportions.

---''')


def scene_texts(result, current_text, saved_base):
    """A deterministic draw changes defaults only. Authored settings retain authority."""
    import mockup_product_prompts as scenes
    items = {item['filename']: item['prompt'] for item in result.get('final_prompt_items', ())}
    texts = []
    seed = str(result.get('_product_upload_intake') or result.get('run_dir', ''))
    seed += ':' + str(result.get('run_dir', ''))
    draw = random.Random(hashlib.sha256(seed.encode()).hexdigest())
    combination = [draw.randrange(len(rooms)) for rooms in ROOMS]
    angles = draw.sample(list(scenes.ANGLES[:3]), 3)
    walls = draw.sample(list(WALLS), 3)
    finishes = draw.sample(list(WALL_FINISHES), 3)
    for index, filename in enumerate(FILENAMES):
        default = items.get(filename, '')
        text = current_text(filename, default)
        # Never rewrite a saved custom room/angle, including old-format overrides.
        if saved_base(filename, scenes.TEMPLATE).strip() == scenes.TEMPLATE.strip():
            room_index = combination[index]
            angle=angles[index]
            scene=(f'{scenes.MARKER}\nSelected room: {ROOMS[index][room_index]}\nSelected camera angle: {angle}\n'
                   f'{scenes.ANGLE_GUIDANCE[angle]}\nSelected wall colour: {walls[index]}\n'
                   f'Selected wall finish: {finishes[index]}\n'
                   f'Keep this resolved room, angle and wall treatment stable in this workflow.\n{scenes.END}')
            text = (scenes.SCENE.sub(lambda _: scene, text) if scenes.SCENE.search(text)
                    else text.rstrip() + '\n\n' + scene)
        texts.append(text)
    return texts


READ_FIRST = """READ FIRST — COMPLETE MOCKUP REQUIREMENTS
Read the entire prompt before generating any images. Review all requirements together and plan three distinct scenes before beginning. This summary supplements the detailed instructions below; every applicable instruction must be followed.

- Generate exactly THREE separate finished mockup images."""

DISTINCT_ROOMS = """Each image must depict a clearly different room with its own architecture, furniture, materials, colour palette and lighting. Use distinct room layouts and furniture arrangements across the set. Do not reuse the same wall, furniture composition or room with minor restyling. A changed camera angle, crop or small decorative change does not count as a different room.
Honour the resolved room subtype and camera angle in each image brief. Scene libraries below provide supporting options within those selections; they do not authorise choosing a different subtype or angle. Vary unspecified scene details within each assigned category."""

OUTPUT_MANIFEST = """DOWNLOADABLE OUTPUT MANIFEST
After all three finished images are available, also provide a downloadable UTF-8 CSV named mockup-outputs.csv with the columns role,filename. Include exactly three rows, one each for Man Cave, Office and Living Room. Each filename must be the actual downloadable image filename for that role, including its extension. Keep random filenames unchanged and map them explicitly; never infer roles from file order or invent a missing output. If any image or CSV cannot be delivered, report which output is missing and do not claim completion."""

FINAL_CHECK = """FINAL CHECK — BEFORE GENERATION
Before generating any image, check the complete plan against every detailed instruction:
- Three separate finished images are planned.
- Each uses its assigned room category and selected scene details and camera angle.
- All three rooms are visibly distinct in architecture, layout, furniture arrangement, materials, colour palette and lighting.
- Artwork fidelity, frame/glass realism, scale, dimensions, output requirements and every other detailed instruction are covered.
If two scenes would look similar, revise their scene plans within their assigned categories and saved selections before generating. Then follow the automatic three-image sequence above."""


def selected_details(text, index):
    """Read the same resolved brief used below; never draw new selections at copy."""
    import mockup_product_prompts as scenes
    scene = scenes.SCENE.search(text)
    source = scene.group() if scene else text
    details = []
    for field in ('Selected room', 'Selected camera angle', 'Selected wall colour', 'Selected wall finish'):
        found = re.search(r'^' + field + r':[^\S\n]*(.+)$', source, re.M)
        value = found.group(1).strip() if found else f'As specified in Image {index} saved brief below'
        details.append(f'{field}: {value}')
    return '; '.join(details)


def compose(instructions, texts):
    # Materialise once so the summary and briefs share exactly the same selections.
    texts = list(texts)
    if len(texts) != len(LABELS) or any(not str(text).strip() for text in texts):
        raise ValueError('The three Product Uploads scene briefs are required before copying.')
    # Keep standalone exports intact. Share only byte-identical rules in the
    # three-card handoff, preserving any per-card physical or scene overrides.
    from sports_cave_physical_realism import BLOCK

    texts = [individual_prompt(text).removeprefix(FINISHED_MOCKUPS + '\n\n') for text in texts]
    shared = ('SHARED REQUIREMENTS FOR ALL THREE IMAGE GENERATION CALLS\n'
              'For each separate call, resolve the applicable creative master and shared requirements '
              'into one focused visual brief for that card, together with the original product image. '
              'Keep all resolved room, camera, artwork, glass, scale and realism requirements; '
              'keep upload operations and recovery instructions outside the image-tool prompt.\n\n'
              + PER_IMAGE.removeprefix(FINISHED_MOCKUPS + '\n\n'))
    physical = [BLOCK.findall(text) for text in texts]
    if len(physical[0]) == 1 and all(blocks == physical[0] for blocks in physical):
        block = physical[0][0]
        shared += '\n\nSHARED PHYSICAL SCALE AND FRAME REALISM\n' + block
        texts = [text.replace(block, 'Include the full shared physical scale and frame realism block here.', 1)
                 for text in texts]
    selections = [selected_details(text, index) for index, text in enumerate(texts, 1)]
    summary = READ_FIRST + '\n' + '\n'.join(
        f'- Image {index}: {label}. {selection}'
        for index, (label, selection) in enumerate(zip(LABELS, selections), 1))
    summary += ('\n- ' + DISTINCT_ROOMS +
                '\n- Preserve the supplied artwork, frame and all existing product-fidelity requirements.'
                '\n- Generate each room and framed artwork together as one convincing photographic scene, including realistic glass, lighting, shadows, perspective and scale.'
                '\n- Follow all detailed requirements below.')
    briefs = '\n\n'.join(
        f'## IMAGE {index} — {label.upper()}\nAssigned room category: {label}\n{selection}\n'
        'Use this image’s saved scene details below and the shared detailed requirements above. '
        'Keep its room layout and furniture arrangement visibly different from the other two images.\n\n'
        f'Saved scene/composition/output requirements:\n{text}'
        for index, (label, text, selection) in enumerate(zip(LABELS, texts, selections), 1))
    return generation_rules('\n\n'.join((summary, sequential_instructions(instructions), shared, briefs, OUTPUT_MANIFEST, FINAL_CHECK)))
