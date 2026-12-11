"""September 24 Product Upload room prompts, restored by the owner.

Creative text is from image_factory.LIFESTYLE_PROMPT_SPECS at 8ff097ca.
Keep modern transfer/publication plumbing outside these three visual requests.
"""
SOURCE_COMMIT = '8ff097ca'
LABELS = ('Man Cave', 'Office', 'Living Room')
HISTORICAL_BRIEFS = (
    '''Create a 1024 x 1024 ultra-realistic lifestyle mockup using the uploaded image as the exact reference for the framed artwork.
The artwork and frame must remain exactly the same as the uploaded image.
Do not redesign the artwork.
Do not change the colours.
Do not change the layout.
Do not change the text.
Do not change the badge.
Do not crop the artwork.
Do not blur the artwork.
Do not stretch, warp, bend, squash, or distort the frame or artwork.

Place the exact uploaded Sports Cave landscape frame realistically inside a premium man cave interior.

The space must feel masculine, minimal, premium, and collector-driven.
Use a clean man cave setting with subtle realism only.
Keep the background restrained and believable.

Use a neutral premium palette:
black, charcoal, warm timber, off-white, soft beige, concrete, plaster, or matte painted walls.

The frame must look physically real:
premium black timber frame, realistic depth, sharp corners, subtle texture, and believable wall shadows.

Add realistic glass over the frame.
The glass should have soft natural reflections and subtle premium glare from the room lighting.
The glare must feel believable and must not cover or ruin the artwork.

Use premium cinematic lighting:
soft natural light, controlled highlights, and realistic shadow falloff behind and below the frame.

The frame should feel mounted on a real wall, not pasted on.

Composition:
square 1024 x 1024 canvas.
The framed artwork is the hero.
Place it at realistic eye-level height.
Show believable scale.
A slight natural viewing angle is allowed, but the frame and artwork must keep correct landscape proportions and must not look perspective-distorted.

Background styling:
minimal premium man cave only.
You may include subtle realistic decor such as a blurred leather chair, a simple shelf, or a soft foreground object, but keep it minimal.
Do not add clutter.
Do not add neon signs.
Do not add random sports logos.
Do not add extra wall art.
Do not add people.
Do not add text overlays.
Do not add watermarks.

Final result:
photorealistic premium man cave mockup with the exact uploaded design and frame, realistic glass, premium shadows, and believable lighting.''',
    '''Using the design and frame from the last image created, create another 1024 x 1024 ultra-realistic lifestyle mockup.

Keep the exact same artwork and the exact same black landscape frame.
Do not redesign the artwork.
Do not change the colours, layout, text, badge, crop, or composition inside the frame.
Do not blur, stretch, warp, or distort the artwork or frame.

This version must place the framed artwork in a premium office setting.

The office should feel like a different house or location from the previous image.
Use a different wall colour from the last image so it feels like a new environment.
Also use a different viewing angle so it feels like a fresh perspective.

The frame must remain physically realistic:
premium black timber frame, real depth, sharp corners, subtle texture, and realistic wall mounting.

Add realistic glass over the artwork with soft premium reflections and subtle glare.
The glare should feel natural and believable, without blocking the artwork too much.

Use premium cinematic lighting with realistic highlights and shadows.
The lighting and shadows should feel different from the previous image while still looking premium and natural.

Room style:
minimal premium office.
Clean, refined, masculine, and realistic.
Use a neutral palette with a different wall tone than the last scene.
You may use off-white, warm grey, beige, matte olive-grey, charcoal, concrete, or soft plaster tones.

Keep the background minimal and realistic.
You may include subtle office details only if they help realism, such as a desk edge, chair, bookshelf, or side table.
Do not clutter the space.
Do not add random sports logos.
Do not add extra artwork.
Do not add text overlays.
Do not add watermarks.

Composition:
square 1024 x 1024 canvas.
The framed artwork is the hero.
Show believable scale and realistic eye-level placement.
Use a different angle from the previous image, but preserve the correct landscape proportions of the frame and artwork.

Final result:
photorealistic premium office mockup using the same exact design and frame as the previous image, with a different wall colour, different angle, and different premium lighting so it feels like a different house and a different view.''',
    '''Using the design and frame from the last image created, create another 1024 x 1024 ultra-realistic lifestyle mockup. Use a different angle and different wall colour so it looks like a different house and camera angle to the previous generation.
Keep the exact same artwork and the exact same black landscape frame.
Do not redesign the artwork.
Do not change the colours, layout, text, badge, crop, or composition inside the frame.
Do not blur, stretch, warp, or distort the artwork or frame.

This version must place the framed artwork in a premium living room setting.

The living room should feel like a different house or location from the previous images.
Use a different wall colour again so it feels like a fresh new space.
Also use a different angle so this mockup feels like a new premium view.

The frame must look physically real:
premium black timber frame, realistic depth, sharp corners, subtle texture, and believable mounting on the wall.

Add realistic glass over the artwork.
The glass should have soft natural reflections and subtle premium glare from the room lighting.
The glare must feel realistic and controlled without hiding the artwork.

Use premium cinematic lighting:
soft natural light, controlled highlights, and realistic shadows behind and below the frame.
The scene should feel bright enough to look premium, but still warm and realistic.

Room style:
minimal premium living room.
Clean, restrained, masculine, collector-driven, and believable.
Use a refined neutral palette with a different wall colour from the office and man cave versions.
You may use warm beige, light greige, soft concrete, off-white, muted taupe, or matte painted plaster walls.

Keep the background minimal.
You may include subtle realistic decor such as part of a sofa, side table, floor lamp, or soft foreground object, but keep everything understated.
Do not add clutter.
Do not add neon signs.
Do not add random sports logos.
Do not add extra wall art.
Do not add people.
Do not add text overlays.
Do not add watermarks.

Composition:
square 1024 x 1024 canvas.
The framed artwork is the hero.
Show believable scale.
Place it at realistic eye-level height.
Use a different angle from the previous versions, while preserving the correct landscape proportions of the frame and artwork.

Final result:
photorealistic premium living room mockup using the same exact design and frame as the previous image, with real glass, premium shadows, different wall colour, and a fresh angle so it feels like a different house and a different premium scene.''',
)

def visual_briefs():
    # The original attachment is always the product source. Do not chain edits
    # through the most recent generated room or force portrait products sideways.
    return tuple(text.replace('from the last image created', 'from the ORIGINAL supplied framed-product attachment')
                 .replace('using the same exact design and frame as the previous image',
                          'using the ORIGINAL supplied framed-product attachment')
                 .replace('black landscape frame', 'black frame in its original orientation')
                 .replace('Sports Cave landscape frame', 'Sports Cave frame in its original orientation')
                 .replace('correct landscape proportions', 'correct original proportions')
                 for text in HISTORICAL_BRIEFS)


def compose():
    from product_upload_scene_execution import IMAGE_BUDGET, CREATIVE_FEEDBACK
    opening = ("SEPTEMBER 24 THREE-ROOM WORKFLOW\n"
               "Generate three NEW standalone images in this order: Man Cave, Office, Living Room. "
               "Use these three individual room prompts exactly, one per separate rendering call. "
               "Start immediately; do not inspect previous chats or old room images. "
               "Use the ORIGINAL attached product as the only image reference for EACH call, "
               "never a generated room. Supply the current room brief as a non-empty explicit "
               "prompt in the tool's supported prompt input; do not pass null, an empty string "
               "or a request for variations of the previous image. "
               "Change the room, wall colour and camera as the individual briefs request. "
               "Do not make a collage or triptych. After all three return, convert, save and "
               "continue the Shopify upload without a creative-approval stop.\n\n")
    blocks = '\n\n'.join(f'BEGIN IMAGE TOOL BRIEF {i} — {label.upper()}\n{text}\nEND IMAGE TOOL BRIEF {i}'
                          for i, (label, text) in enumerate(zip(LABELS, visual_briefs()), 1))
    return opening + IMAGE_BUDGET + '\n\n' + CREATIVE_FEEDBACK + '\n\n' + blocks
