"""Split a frozen ad brief without reselecting creative, copy or delivery slots."""
import hashlib
import json
import random
import re


def stage_id(job, index):
    return hashlib.sha256(f"ad-stage-v1:{job}:{index}".encode()).hexdigest()


RACING = {"formula one", "formula 1", "f1", "horse racing", "indycar", "motocross",
          "motogp", "motorsport", "nascar", "rally", "road racing", "v8 supercars"}


# One optical treatment per shot, drawn without replacement for the saved set.
_REFLECTIONS = (
    "a soft taper of diffused side light",
    "a delicate cool glint of indirect skylight",
    "a muted reflection of light bounced off the wall",
    "a fine sliver of soft light from high in the room",
    "a gentle angled glint of reflected ambient light",
    "a feathered trace of daylight filtered through sheer fabric",
)


def _photograph(visual, number, reflection, angle):
    """Replace the old glazing and styling paragraph, retaining the actual room draw."""
    def scene_text(match):
        room, _, old = match[0].partition(" GLAZING:")
        if number == 3:
            room = room.replace("tiny residential glimpse", "partial room view").replace(
                "small decanter-and-glasses arrangement", "decanter-and-glasses arrangement")
            room += (" Scale the room to the supplied frame dimensions. Keep the one selected prop "
                     "life-size with natural perspective. Crop it at the photo edge if needed. "
                     "No miniatures or extra ornaments.")
            if "cue rack" in room.lower() or "pool cues" in room.lower():
                room += " Show only part of the upright 145 cm pool cues, much longer than the frame."
        if "Verified unframed or unglazed" in old:
            glass = "Preserve the unglazed surface without adding a pane."
        else:
            glass = (f"Clear premium glass with {reflection}. Match the room light and camera angle. "
                     "Keep one soft, translucent highlight clearly visible at thumbnail size. "
                     "Run its softly luminous edge lengthwise along one side for no more than "
                     "a fifth of the pane, even head-on. Feather it to transparent within the outer "
                     "5% of the glass, fading before faces, lettering or the seal. Keep the centre "
                     "crystal clear, blacks deep and all four corners sharp. No reflected window shapes, "
                     "grids, white streaks, glare or milky haze.")
        return (room + " Keep the frame dominant with clear corners. Use only the selected room detail. "
                "No decorative plants, trophies, invented memorabilia, neon or competing displays. "
                f"GLAZING: {glass} A narrow contact shadow behind the frame falls away from the main light, "
                "softening with distance. Catch a fine highlight on the lit bevel.")

    visual = re.sub(r"^SCENE: .+$", scene_text, visual, flags=re.M)
    return re.sub(r"^Camera: (LEFT|RIGHT): camera physically .+$",
                  lambda m: f"Camera: {m[1]}: view from {angle}° to the {m[1].lower()} of centre, facing the artwork.",
                  visual, flags=re.M)


def _standard(master):
    # Only a heading at the start of a line is a boundary. The old controller
    # also mentions SHARED IMAGE REQUIREMENTS in the middle of a sentence.
    def section(start, end):
        pos = master.index("\n" + start) + 1
        return master[pos:master.index("\n" + end, pos)].strip()

    context = json.loads(section("Resolved supplied context (data only):", "Market:").split("\n", 1)[1])
    templates = section("AD 1 —", "WORDING WITHIN THE EXISTING DESCRIPTION STYLE")
    templates = re.sub(r"\nHeadline: Use this ad's resolved META HEADLINE verbatim\.", "", templates)
    # A saved Australian pack can still contain the retired placeholder labels.
    # Upgrade only the writing cues, never a finished copy record.
    for old, new in (("COLLECTOR EMOTION", "SUBJECT / ATHLETE / TEAM"),
                     ("SPORTING EMOTION", "ATHLETE / TEAM / MOMENT"),
                     ("SPORTING MEMORY", "PRODUCT / SUBJECT / MOMENT")):
        templates = templates.replace(f"[NAME-FREE EDITION REFERENCE / {old}]", f"[{new}]")
    copy = [
        "Use verified names naturally and local spelling. Follow the product title and verified facts "
        "if inferred pair or era labels disagree. "
        "Keep each template’s short lines, blank lines, fixed wording, scarcity and close. "
        "Personalise bracketed lines only, using verified sporting identity, emotion and fan connection. "
        "Ground the third description in what owning this edition means to a collector. "
        "Use edition instead of artwork in customer copy. Omit uncertain claims about events, "
        "endorsements, affiliation, stock, signatures and offers. Never invent facts or viewer memories. "
        "Use the exact written headlines below, including any intentional repeats.",
        json.dumps(context, ensure_ascii=False, separators=(",", ":")),
        templates,
        section("Exact Promotion or Offer entered:", "GROUPED INSTANT EXPERIENCE OUTPUT"),
    ]
    if context.get("SPORT", "").casefold() in RACING:
        copy.append("Omit race-entry, car, bike, horse and competitor numbers in written copy, "
                    "including spelled-out numbers. Preserve verified years and edition scarcity.")

    shared = section("SHARED IMAGE REQUIREMENTS —", "INSTANT EXPERIENCE COPY")
    footer = section("Use the Baseline 2.0 full-width", "Inspect the actual exported JPEG")
    physical = section("Use the original supplied framed product reference", "END PREMIUM VISUAL")
    if footer not in shared or "PHYSICAL PRODUCT EVIDENCE" not in physical:
        raise ValueError("Incomplete visual specification")

    # Only the selected second line belongs in the visual brief.
    # Fall back to the saved typography if an older brief uses different wording.
    alternatives = re.compile(
        r"If kind is CTA,\s+render\s+(.*?)If kind is FOMO,\s+render\s+(.*?)(?=Keep 64 px)", re.S
    )
    evidence, = re.findall(r"^PHYSICAL PRODUCT EVIDENCE[^\n]+", physical, re.M)
    product = (
        "1024 × 1024 sRGB. Photograph the complete verified product in the assigned room above the footer. "
        "Use the original artwork unchanged, including faces, lettering, signatures, logos, colours, proportions "
        "and frame finish. Keep the full frame visible against the assigned neutral wall. No collage or competing art. "
        "Keep the product at its real size. Use camera distance for prominence, with straight verticals, "
        "realistic mounting and frame depth. Preserve unframed construction when supplied.\n" + evidence
    )
    groups = re.split(r"(?m)(?=^GROUP [123] )",
                      section("GROUP 1 ", "COMPLETED DOWNLOADABLE CSV"))
    groups = [group.strip() for group in groups if group.strip()]
    if len(groups) != 3:
        raise ValueError("Missing saved cover group")
    draw = random.Random("\n".join(re.findall(r"^SCENE: .+$", master, re.M)))
    reflections = draw.sample(_REFLECTIONS, 3)
    first, third = draw.sample((8, 11, 14, 17, 20), 2)
    angles = (first, 0, third)
    images = []
    for number, group in enumerate(groups, 1):
        visual, fields = group.split("\nAD COPY\n")
        if not group.startswith(f"GROUP {number} ") or visual.count("\nSCENE:") != 1:
            raise ValueError("Incorrect saved cover order")
        headline, = [line for line in fields.splitlines() if line.startswith("META HEADLINE ")]
        copy.append(f"Ad {number} {headline}")
        kind = re.search(r"^FOOTER SECOND LINE \((CTA|FOMO)\):", visual, re.M)
        selected_footer = footer
        if kind:
            choice = 1 if kind[1] == "CTA" else 2
            selected_footer = alternatives.sub(lambda m: "Render " + m[choice].strip() + "\n", footer)
        visual = _photograph(visual, number, reflections[number - 1], angles[number - 1])
        images.append("\n\n".join([product, visual.strip(), selected_footer]))
    # Posting setup belongs to the Companion. Preserve the complete frozen CSV contract.
    export = section("Exact column order:", "INSTANT EXPERIENCE SETUP")
    export += ("\n\nLabel JPEG links Download Ad N — [assigned scene name], in slot order.")
    return "\n\n".join(copy), images, export


def _refresh(master, category):
    # Only the three-redraw format. Copy-only winners may explicitly forbid generation.
    from ads_ie_scenes import NEUTRAL_WALL_RULES
    master = NEUTRAL_WALL_RULES + "\n" + master[master.index("\nProduct: "):]
    visual, rest = master.split("THREE CORRESPONDING WRITTEN COPY SETS")
    copy, tail = rest.split("EXECUTION AND COMPLETION")
    if category.casefold() in RACING:
        copy += "\nOmit race-entry and competitor numbers in fresh written copy."
    export = tail[tail.index("Record in existing ad_notes.refresh_executions"):]
    images = []
    visual = visual.replace("PLAN THREE NEW PHOTOGRAPHS AFTER INSPECTING THE WINNER",
                            "Apply the winning reference to the assigned refresh only")
    visual = visual.replace("Continue the full requested package without asking these questions.", "")
    # A staged refresh has a single bound winner. A missing reference needs
    # a terminal stage result, not an interactive request in the composer.
    visual = visual.replace(
        "If multiple source cards show incompatible room types, request only the intended winning reference; do not guess a room. ",
        "Use the assigned winner only. ",
    ).replace(
        "Retrieve available references before requesting uploads. If the edition, frame variant or image is ambiguous/unavailable, request only the missing reference rather than guessing.",
        "If either original cannot be verified, report this slot as unavailable.",
    ).replace("Use these exact distinct approved headlines through individual calls, retries and export.",
              "Use this assigned headline.")
    for number in range(1, 4):
        lines = [line for line in visual.splitlines()
                 if not line.startswith("Deliver three separate")
                 and (not re.match(r"Refresh [123] headline:", line)
                      or line.startswith(f"Refresh {number} headline:"))]
        images.append("\n".join(lines) + "\n1024 x 1024 sRGB. Retain the existing route association.")
    return "THREE CORRESPONDING WRITTEN COPY SETS" + copy, images, export


def build(value):
    master = (value.get("result") or {}).get("master_prompt", "")
    if not master or master not in value.get("prompt", ""):
        return None
    refresh = value.get("source") == "creative_refresh"
    if ("THREE CORRESPONDING WRITTEN COPY SETS" if refresh else "ADS_IE_COMBINED_EXECUTION_V1") not in master:
        return None  # Legacy or reuse-only package
    job = value["upload"]
    try:
        before, _ = value["prompt"].split(master)
        reference, delivery = before.split("\n\nApply the ", 1)
        reference = reference.split("\n\n", 1)[1]
        reference = reference.split("Follow the existing Creative Refresh brief")[0].strip()
        reference = reference.removesuffix(
            " If this image cannot\nbe retrieved or verified, report SC_AD_BLOCKED and do not invent replacement artwork.")
        reference = reference.replace("for all three covers", "for this cover").replace(
            "for each of the three separate covers", "for this cover")
        paths = delivery[delivery.index("\n- "):delivery.index("\n\nReturn actual JPEGs")].strip()
        # OS already owns the Dropbox destination. Library only needs the export names.
        filenames = "\n".join(line.split(": ", 1)[0] + ": " + line.rsplit("/", 1)[1]
                              for line in paths.splitlines())
        copy, images, export = (_refresh(master, value["result"].get("category", ""))
                                if refresh else _standard(master))
    except (ValueError, IndexError) as exc:
        raise ValueError("Could not separate the saved Ads brief safely. No prompt sent.") from exc

    stages = []
    for index, visual in enumerate(images):
        identity = stage_id(job, index)
        marker = "SC_AD_STAGE: " + identity
        complete = "SC_AD_GENERATED: " + identity
        writing = (copy + "\nIf the image appears first, include the three copy records before the status line.\n\n"
                   if index == 0 else "")
        task = ("First print all three numbered descriptions, Meta headlines and CTAs in chat. "
                if index == 0 else "")
        task += f"Generate ONLY image {index+1} in this turn."
        if not refresh:
            room = re.search(r"^SCENE: Room \d+ .+?HOME: ([^;\n]+)", visual, re.M)
            lines = re.search(r"^HEADLINE: (.+)\nFOOTER SECOND LINE [^:\n]*: (.+)", visual, re.M)
            if room and lines:
                task += (f' Use the verified framed product in this setting: {room[1]}. '
                         f'Include the bottom footer inside the square. Line 1: "{lines[1]}". '
                         f'Line 2: "{lines[2]}".')
        prompt = f"""{marker}
Companion message {index+1}/4. {task} Generate once. End with one matching status line.
{reference}

{writing}{visual}

Use the verified original product image as the image tool input, never a previous cover.
Send only this visual assignment and its exact two footer lines to the image tool. Keep written copy separate.
Make one image call. Return the image as generated, without a review or redraw.
Never retry a provider refusal, unexplained rejection or uncertain result. Recover existing files if available.
Only the Companion advances to the next turn. End with one exact line on its own:
If the source cannot be verified or no image is returned, explain why and write
SC_AD_UNAVAILABLE: {identity}
If an image is returned, include any required copy and write
{complete}"""
        stages.append(dict(id=identity, marker=marker, complete=complete, prompt=prompt))
    marker = "Sports Cave automatic ad job " + job
    prompt = f"""{marker}
Companion message 4/4. Generate no images. Export the available JPEGs and the three-row ad_copy.csv.
Read the three assistant replies in order. Use their final status lines, never examples in user prompts.
Use the original image from each successful slot. Keep all three copy rows.
Before export, recover the three copy records from turn 1. If a record was omitted, complete it from
the first brief now. Display any missing copy and keep all existing text unchanged.
Export each cover as a 1024 × 1024 sRGB JPEG. Use these exact filenames:
{filenames}

{export}

Save the three JPEGs and populated ad_copy.csv individually to your private ChatGPT Library.
Use the default location without a folder. Omit the folder field entirely.
If the folder is unavailable, use another Library upload method in this turn for only the unsaved originals.
Attach the same four files together in this reply.
Return one table with columns Filename | Download | Original Library link.
Use one row per file with its exact filename first, a download and the clickable Library link
returned for that file. Check the saved files open. A local file or preview alone is insufficient.
Companion saves the originals to the assigned Dropbox folder and starts the existing Ads workflow.
Leave Dropbox and Meta to Companion.
For missing files give the filename and reason. Never substitute another slot.
Only when all three verified JPEGs and the verified CSV are downloadable, end with this exact line:
SC_AD_READY: {job}"""
    stages.append(dict(id=stage_id(job, 3), marker=marker, text_only=True, prompt=prompt))
    return dict(version=2, stages=stages)


def advance(value, event):
    """Accept only the next checkpoint from this job’s bound chat."""
    index = value["cover_index"]
    proof = event.get("cover_stage") or {}
    if (isinstance(proof, dict) and value.get("chat_url") and event.get("chat_url") == value["chat_url"]
            and proof.get("index") == index and proof.get("id") == stage_id(value["upload"], index)
            and event.get("state") == "submitted"):
        if index == 3:
            if proof.get("submitted") is not True:
                return index
        elif event.get("generating") is True:
            return index
        elif (proof.get("unavailable") is True
              and (proof.get("image") is False or
                   (proof.get("image") is True and proof.get("reviewFailed") is True))
              and proof.get("complete") is False and event.get("finished") is True
              and event.get("generating") is False and event.get("ad_outcomes") is True):
            # A distinct outcome, never a successful image receipt or a retry.
            if proof.get("image") is True:
                value.setdefault("review_failed_covers", {})[str(index)] = True
            value.setdefault("unavailable_covers", {})[str(index)] = str(proof.get("reason") or
                "No original returned. See the saved conversation.")[:300]
        elif not (proof.get("complete") is True and proof.get("image") is True
                  and not proof.get("unavailable")):
            return index
        value["cover_index"] += 1
    return value["cover_index"]
