"""Creative brief for a single new-design pilot. Delivery stays in the queue."""
import re

PILOT_ID = "88a86946-f44e-502a-99eb-fae236ca10a9"
HEADING = "SPORTS CAVE PHOTOGRAPHIC EDITION\n"

SPORT_CHECKS = {
    "nfl": """NFL check
Match the helmet shell, facemask bars, chinstrap, team uniform and jersey number to the verified game photograph. Inspect the throwing hand against the laces and ball contour wherever visible. Preserve the exact finger contact and natural occlusions."""
}

MAIN = """Work through this authorised job continuously. These creative directions supersede conflicting project defaults about title exploration, extra portraits and subject generation.

Choose the photograph
Verify the subject, team, era and moment against a reliable caption and an independent source. Compare available original photographs at native resolution. Choose one authorised, sharp action frame with a readable expression, intact pose and enough detail for the intended crop. Reject watermarks, synthetic images, motion blur over key features and low-resolution previews. Record the source URL, credit, pixel dimensions and any uncertain rights or attribution. Never claim an unverified event or licence.

Build the collector composition
Work from a copy of /Sportscave Team Folder/03_ASSETS/designs-canvas.psd. Check project Sources for sports-cave-design-master.zip and sports-cave-design-master-manifest.json first. Verify the extracted SHA-256 and byte count against the manifest and the file ID, path, revision and size against current Dropbox metadata. If needed fetch a fresh master using a single binary GET per single-use link without previews or preflight. Check byte count and 8BPS signature. Preserve its profile, resolution, guides and layered structure. Plan the silhouette, space in the direction of the action, title and plaque together. Use one dominant athlete. Give the title distinctive, precisely spaced typography on quiet contrast. Let the venue and team palette carry the story. Generate only the empty surroundings and atmosphere in one pass, matching the photograph's light and perspective. Keep effects behind the subject. Exclude extra portraits, silhouettes of the athlete and generated lettering.

Place the real photograph once at a uniform scale without mirroring or warping. Keep the original face, hands, pose, kit and equipment together on one visible ATHLETE_PHOTO layer in Normal mode at 100%. Mask the background carefully, preserving fine edges, gaps and contact shadows. Keep a hidden unmasked SOURCE_ALIGNED copy at the identical transform for comparison. Leave the athlete pixels untouched. Never redraw, inpaint, splice or synthesise missing detail. Adjust the background to integrate the photograph.

Run the background to all edges. Inset the fine gold border 3% of the short edge (60 px at 2835 × 2004). Keep defining details clear inside it. Compare two quiet plaque positions. Move the original SC_EDITION_PLAQUE smart object and live SC_EDITION_NUMBER text together proportionally, each visible once at full opacity and fill. Keep 001 / 100 aligned inside the plaque and clearly legible. Preserve editability.

Inspect the finished PSD
At 250 px wide check instant recognition, title readability, hierarchy and balanced spacing. At intended print size and 100% pixel zoom compare the face, fingers, fabric and equipment directly with the source. Inspect mask halos, clipped details, softness, type edges, border and plaque alignment. Correct layout or mask errors without altering the subject. Record source scale, checks actually performed and unresolved limitations in review notes. Never claim a physical proof you have not seen.

Product metadata
Include design_title, design_story, sport, league, teams, athletes, intended_collections (confirmed handles or IDs only), primary_market, existing_shopify_product_id, dropbox_file_id, dropbox_revision and dropbox_path. Use null or empty arrays for unknown values."""


def creative_prompt(title, brief, market):
    match = re.search(r"^Sport:[ \t]*(.+)$", brief, re.MULTILINE | re.IGNORECASE)
    sport = match[1].strip().casefold() if match else ""
    addon = SPORT_CHECKS.get(sport)
    context = (f'Use the exact supplied title "{title}" throughout. Keep the wording locked.\n'
               f'Primary market = {market}\n{brief}')
    return HEADING + "\n\n".join(filter(None, (context, MAIN, addon)))
