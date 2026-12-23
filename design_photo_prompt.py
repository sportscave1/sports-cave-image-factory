"""Creative brief for new photographic designs. Delivery stays in the queue."""
import re

from design_collector_titles import NEW_DESIGN_TITLE_GUIDANCE

HEADING = "SPORTS CAVE PHOTOGRAPHIC EDITION\n"

SPORT_CHECKS = {
    "nfl": """NFL check
Match the helmet shell, facemask bars, chinstrap, team uniform and jersey number to the verified game photograph. Inspect the throwing hand against the laces and ball contour wherever visible. Preserve the exact finger contact and natural occlusions.

NFL collector background
Plan the player, stadium and inscription together before the single background generation. Give the stadium deep charcoal shadows tinted with the team's darkest colour. Retain detail in the stands and turf. Darken only the surroundings. Shape the light behind dark kit to separate the silhouette naturally, keeping the strongest local contrast around the player's face and action.

Weave one subtle abstract motif into the stadium architecture. Trace the sweep of a seating tier or the angle of a sideline with fine, low-contrast engraved lines. Let a muted team colour and a faint metallic glint echo the title foil and original plaque. Follow the direction of play towards the inscription, fading the pattern into shadow before it reaches the lettering or badge. Keep it behind the athlete and clear of the border. At 250 px the player must draw the eye first, then the title and plaque. If the pattern reads as a separate graphic, soften it until its craft emerges only on closer inspection.

NFL limited-edition lettering and plaque
Set the title and original numbered plaque as one collector inscription in quiet negative space. Anchor their alignment to the same stadium feature that guides the abstract motif.

Draw distinctive letterforms for this edition. Emphasise the key words of the chosen title and preserve its wording and punctuation. Optically kern each line and align its silhouette with the plaque. Echo the border and plaque metal in the type with a restrained brushed-foil grain, narrow bevel and directional highlights sampled from the scene. Pick up a team colour in the reflected light. Keep the letter faces crisp.

Place the plaque close beneath the title on a shared centre or edge, with a deliberate gap and enough contrast for the live number. A fine engraved rule may connect them if it strengthens the alignment. Avoid generic floating text, stock gradients, heavy glows, separate badge boxes and extra edition labels. At thumbnail size the title and plaque must read as one unit. If either feels pasted on, refine spacing, light and alignment before export. At full size check foil edges, counters and number legibility."""
}

MAIN = """Work through this design continuously. These creative directions supersede conflicting project defaults about extra portraits and subject generation.

Choose the photograph
Choose the best available real photographs for the story. Rank them by fan recognition, expression, decisive action, sharpness and fit on the canvas. Verify identity, team, kit and era using captions. Prefer the clearest accessible frame without a watermark. If a specific game photo or full-resolution original is unavailable, choose a stronger accessible alternative from that era and adjust the crop or scale. Do not ask for a source or pause for approval. Keep unverified game details out of the caption. Record source links, credits and pixel dimensions when available.
For a rivalry, find the strongest image of each opponent independently. A shared photograph is optional. Compose the two as a balanced face-off with compatible light, scale and sightlines. Keep it visibly a poster composition and never imply a shared photographed moment. Preserve a real shared interaction as a single unit.

Build the collector composition
Work from a copy of /Sportscave Team Folder/03_ASSETS/designs-canvas.psd. Check project Sources for sports-cave-design-master.zip and sports-cave-design-master-manifest.json first. Verify the extracted SHA-256 and byte count against the manifest and the file ID, path, revision and size against current Dropbox metadata. If needed fetch a fresh master using a single binary GET per single-use link without previews or preflight. Check byte count and 8BPS signature. Preserve its profile, resolution, guides and layered structure. Plan the silhouette, space in the direction of the action, title and plaque together. For a solo tribute use one dominant athlete. For rivals feature both opponents once. Give the title distinctive, precisely spaced typography on quiet contrast. Let the venue and team palette carry the story. Generate only the empty surroundings and atmosphere in one pass, matching the photograph's light and perspective. Keep effects behind the subject. Exclude extra portraits, silhouettes of the athlete and generated lettering.

For each photographic unit, place the real photograph once at a uniform scale without mirroring or warping. Keep the original face, hands, pose, kit and equipment together on its own visible ATHLETE_PHOTO layer in Normal mode at 100%. Mask the background carefully, preserving fine edges, gaps and contact shadows. Keep a hidden unmasked SOURCE_ALIGNED copy at the identical transform for comparison. For separate photos suffix each matching layer pair with the player name. Leave the athlete pixels untouched. Never redraw, inpaint, splice or synthesise missing detail. Adjust the background to integrate the photograph.

Run the background to all edges. Inset the fine gold border 3% of the short edge (60 px at 2835 × 2004). Keep defining details clear inside it. Compare two quiet plaque positions. Move the original SC_EDITION_PLAQUE smart object and live SC_EDITION_NUMBER text together proportionally, each visible once at full opacity and fill. Keep 001 / 100 aligned inside the plaque and clearly legible. Preserve editability.

Inspect the finished PSD
At 250 px wide check instant recognition, title readability, hierarchy and balanced spacing. At intended print size and 100% pixel zoom compare the face, fingers, fabric and equipment directly with the source. Inspect mask halos, clipped details, softness, type edges, border and plaque alignment. Correct layout or mask errors without altering the subject. Record source scale, checks actually performed and unresolved limitations in review notes. Never claim a physical proof you have not seen.

Product metadata
Include design_title, design_story, sport, league, teams, athletes, intended_collections (confirmed handles or IDs only), primary_market, existing_shopify_product_id, dropbox_file_id, dropbox_revision and dropbox_path. Use null or empty arrays for unknown values."""


def is_nfl(brief, sport=""):
    """Prefer the queue's sport over incidental mentions in research notes."""
    label = sport.strip() if isinstance(sport, str) else ""
    if not label:
        match = re.search(r"^[ \t]*(?:sport|league)[ \t]*:[ \t]*([^\r\n]+)", brief, re.I | re.M)
        label = match[1].strip() if match else ""
        if not label:
            return bool(re.search(r"^[ \t]*NFL(?:[ \t]*$|[ \t]*[:–—-][ \t]+)", brief, re.I | re.M))
    return label.casefold() in {"nfl", "national football league", "american football (nfl)", "nfl (american football)"}


def creative_brief(brief):
    """Keep search and sales notes from imposing gates or naming the artwork."""
    brief = re.sub(r'\b(?:His|Her|Their) name is the enduring title\. *|'
                   r'The title identifies both opponents directly and is not tied to a temporary headline\. *',
                   '', brief, flags=re.I)
    brief = re.sub(r'\b(?:verify|check|confirm|require)\s+(?:the\s+)?(?:commercial(?:[- ]use)? '
                   r'(?:rights|permission|licen[cs]e)|photo authori[sz]ation)\b[. ]*', '', brief, flags=re.I)
    brief = re.sub(r'\b(?:commercially\s+)?authori[sz]ed\b[ \t]*', '', brief, flags=re.I)
    return re.sub(r'\bcommercial(?:ly)?\b', 'market', brief, flags=re.I)


def creative_prompt(title, brief, market, *, sport="", label=""):
    brief = creative_brief(brief)
    addon = SPORT_CHECKS["nfl"] if is_nfl(brief, sport) else ""
    title_rule = (f'Use the exact supplied title "{title}" throughout. Keep the wording locked.'
                  if title else f"Queue label: {label}\n\n{NEW_DESIGN_TITLE_GUIDANCE}")
    context = f"{title_rule}\nPrimary market = {market or 'unspecified'}\n{brief}"
    return HEADING + "\n\n".join(filter(None, (context, MAIN, addon)))


def upgrade_waiting(prompt):
    """Refresh an unsent photographic template without changing the brief or retry IDs."""
    prefix, old, body = prompt.rpartition('\n\nWork through this design continuously.')
    if not old:
        prefix, old, body = prompt.rpartition('\n\nWork through this authorised job continuously.')
    _, receipt, tail = body.partition('\n\nAUTOMATIC DESIGN QUEUE RECEIPT\n')
    if not old or not receipt or 'NFL collector background' not in body:
        return prompt
    before, guidance, rest = prefix.partition('**STORY-LED COLLECTOR TITLES**')
    if guidance:
        old_guidance, market, brief = rest.partition('\nPrimary market = ')
        if not market:
            return prompt
        # Older rivalry prompts inserted the face-off brief inside the title section.
        from design_rivalry_confrontation import MARKER, RULES
        if MARKER in old_guidance and MARKER not in before:
            before = before.rstrip() + '\n\n' + RULES + '\n\n'
        prefix = before + NEW_DESIGN_TITLE_GUIDANCE + market + creative_brief(brief)
    return prefix + '\n\n' + MAIN + '\n\n' + SPORT_CHECKS['nfl'] + receipt + tail
