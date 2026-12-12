"""Split a frozen ad brief without reselecting creative, copy or delivery slots."""
import hashlib
import json
import re


def stage_id(job, index):
    return hashlib.sha256(f"ad-stage-v1:{job}:{index}".encode()).hexdigest()


RACING = {"formula one", "formula 1", "f1", "horse racing", "indycar", "motocross",
          "motogp", "motorsport", "nascar", "rally", "road racing", "v8 supercars"}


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
        "Use the supplied athlete, player or team names naturally. Use local spelling. "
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
    physical = "\n".join(line for line in physical.splitlines() if not line.isupper())
    # The exact resolved scene includes the wall, camera, glazing and framing.
    # Keep its full text and the actual footer spec, not the selection library.
    if footer not in shared or "PHYSICAL PRODUCT EVIDENCE" not in physical:
        raise ValueError("Incomplete visual specification")
    common = [
        "One coherent 1024 x 1024 sRGB interior photograph and footer. Use the original framed "
        "edition as the explicit reference. Render room, product, glazing, shadows and lighting "
        "together. Keep verticals straight, the full frame visible, furniture peripheral and the "
        "assigned neutral wall distinct from the frame. No competing art, memorabilia or collage. "
        "Follow the saved camera and scene exactly. Only the two assigned footer lines appear "
        "outside the edition. Keep long descriptions and written headlines out of the image.",
        footer, physical,
    ]
    groups = re.split(r"(?m)(?=^GROUP [123] )",
                      section("GROUP 1 ", "COMPLETED DOWNLOADABLE CSV"))
    groups = [group.strip() for group in groups if group.strip()]
    if len(groups) != 3:
        raise ValueError("Missing saved cover group")
    images = []
    for number, group in enumerate(groups, 1):
        visual, fields = group.split("\nAD COPY\n")
        if not group.startswith(f"GROUP {number} ") or visual.count("\nSCENE:") != 1:
            raise ValueError("Incorrect saved cover order")
        headline, = [line for line in fields.splitlines() if line.startswith("META HEADLINE ")]
        copy.append(f"Ad {number} {headline}")
        images.append("\n\n".join([*common, visual.strip()]))
    export = section("Exact column order:", "SPORTS CAVE COMPLETE AD REVIEW")
    export = export.replace("- Upload the three completed covers using the existing workflow.\n", "")
    export += ("\nProvide real download links for available originals in slot order. "
               "Label each Download Ad N — [existing scene name], with the actual number and assigned scene.")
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
        copy, images, export = (_refresh(master, value["result"].get("category", ""))
                                if refresh else _standard(master))
    except (ValueError, IndexError) as exc:
        raise ValueError("Could not separate the saved Ads brief safely. No prompt sent.") from exc

    stages = []
    for index, visual in enumerate(images):
        identity = stage_id(job, index)
        marker = "SC_AD_STAGE: " + identity
        complete = "SC_AD_GENERATED: " + identity
        writing = ("First display all THREE final ad descriptions, written Meta headlines and CTAs "
                   "in route order. Keep these exact records for handoff.\n" + copy
                   if index == 0 else "")
        task = ("First print all three descriptions, headlines and CTAs in chat. Then "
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
Companion message {index+1}/4. {task} End with the matching status line from the brief.
{reference}

{writing}

{visual}

Make one image call for this slot only. Use the verified source, never a previous cover.
Give the image tool the assigned scene, camera, product reference and exact footer together.
Keep the written Meta copy separate.
Retain the original here as image {index+1}. The Companion handles the next message.
If no image returns or the result fails review, keep any rejected draft out of delivery.
In that case only, state the reason and end with SC_AD_UNAVAILABLE: {identity}
Only on success, return the image and end with this exact line:
{complete}"""
        stages.append(dict(id=identity, marker=marker, complete=complete, prompt=prompt))
    marker = "Sports Cave automatic ad job " + job
    prompt = f"""{marker}
Companion message 4/4. Export only. Generate no images. Attach the approved JPEGs and ad_copy.csv as instructed.
Use the retained approved originals in
their assigned slots, with the exact descriptions, written headlines and CTAs from turn 1.
If any copy record is missing, complete just that record from the first brief before export.
Exclude every slot marked SC_AD_UNAVAILABLE even if a draft is visible.
Verify the assigned footer, product and image association at full and thumbnail size.
Attach the original full-resolution JPEG exports and populated UTF-8 ad_copy.csv together.
Keep the CSV schema unchanged. Use these filenames and slot associations:
{paths}

{export}

Verify actual downloadable files. Include a table of filenames and original Library links
where available. The Companion handles downloads, Dropbox, targeting and posting.
For an unavailable image, keep its copy row, attach all available files and the CSV,
and identify the missing filename and reason. Never substitute another cover.
Only for a complete verified package end with SC_AD_READY: {job}."""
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
