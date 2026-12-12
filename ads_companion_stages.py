"""Split a frozen ad brief without reselecting creative, copy or delivery slots."""
import hashlib
import re


def stage_id(job, index):
    return hashlib.sha256(f"ad-stage-v1:{job}:{index}".encode()).hexdigest()


def _standard(master):
    def section(start, end):
        pos = master.index(start)
        return master[pos:master.index(end, pos)].strip()

    common = "\n\n".join((
        section("Treat supplied product references", "Continue all independent"),
        section("GLAZING CHECK:", "Read the complete brief"),
        section("IE PREMIUM SCARCITY", "AUTOMATIC EXECUTION"),
        section("Always describe the product", "When the supplied task"),
        section("For each image call, combine", "OUTPUT REVIEW AND DELIVERY"),
        section("SHARED IMAGE REQUIREMENTS", "INSTANT EXPERIENCE COPY"),
    ))
    copy = section("INSTANT EXPERIENCE COPY", "GROUPED INSTANT EXPERIENCE OUTPUT")
    groups = re.split(r"(?m)(?=^GROUP [123] )",
                      section("GROUP 1 ", "COMPLETED DOWNLOADABLE CSV"))
    groups = [group.strip() for group in groups if group.strip()]
    images = []
    if len(groups) != 3:
        raise ValueError("Missing saved cover group")
    for number, group in enumerate(groups, 1):
        visual, fields = group.split("\nAD COPY\n")
        title = group.splitlines()[0]
        if not title.startswith(f"GROUP {number} "):
            raise ValueError("Incorrect saved cover order")
        images.append(common + "\n\n" + visual.strip())
        copy += f"\n\n{title}\nAD COPY\n{fields.strip()}"
    export = section("COMPLETED DOWNLOADABLE CSV", "Improve weak copy and regenerate")
    export += "\n" + section("After review, export", "RESERVE ROOMS")
    export += "\n" + section("SPORTS CAVE FINAL IMAGE DOWNLOAD LINKS", "ADS_IE_COMBINED_EXECUTION_V1")
    return copy, images, export


def _refresh(master):
    # Only the three-redraw format. Copy-only winners may explicitly forbid generation.
    visual, rest = master.split("THREE CORRESPONDING WRITTEN COPY SETS")
    copy, tail = rest.split("EXECUTION AND COMPLETION")
    export = tail[tail.index("Record in existing ad_notes.refresh_executions"):]
    images = []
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
        before, review = value["prompt"].split(master)
        reference, delivery = before.split("\n\nApply the ", 1)
        reference = reference.split("\n\n", 1)[1]
        reference = reference.replace("Follow the existing Creative Refresh brief below, including its reference roles and complete three-cover/copy output.", "Keep the assigned reference roles for this image.")
        delivery = delivery[delivery.index("For a complete package"):].split("COVER CALL ISOLATION")[0]
        copy, images, export = (_refresh if refresh else _standard)(master)
    except (ValueError, IndexError) as exc:
        raise ValueError("Could not separate the saved Ads brief safely. No prompt sent.") from exc

    review = review.replace("Use the existing final creative\nreview to correct defects, then verify", "Verify")
    stages = []
    for index, visual in enumerate(images):
        identity = stage_id(job, index)
        marker = "SC_AD_STAGE: " + identity
        complete = "SC_AD_GENERATED: " + identity
        writing = ("First display all THREE final ad descriptions, written Meta headlines and CTAs "
                   "in route order. Keep these exact records for the final CSV.\n" + copy
                   if index == 0 else "Keep the first message’s copy and headlines unchanged. Do not repeat them.")
        prompt = f"""{marker}
Companion message {index+1}/4. Generate ONLY image {index+1} in this turn.
{reference}

{writing}

{visual}

Use only the original verified input for the product, never a previous generated cover.
Pass only this slot’s visual requirements to one image call requesting one standalone output.
Retain its original in this chat as image {index+1}. No CSV, delivery or further calls this turn.
If blocked, report SC_AD_BLOCKED: with the actual cause and stop. Only after returning
the actual image, end this response with this exact line and wait for the Companion:
{complete}"""
        stages.append(dict(id=identity, marker=marker, complete=complete, prompt=prompt))
    marker = "Sports Cave automatic ad job " + job
    prompt = f"""{marker}
Companion message 4/4. Text-only handoff. Generate no images and do not regenerate or
replace any cover. Use this chat’s three retained originals in prompt order and the exact
copy, written headlines and CTAs from message one. Review for export only.

{delivery}
{export}
{review}
No new image calls or copy rewrites. Report any unresolved defects honestly."""
    stages.append(dict(id=stage_id(job, 3), marker=marker, text_only=True, prompt=prompt))
    return dict(version=2, stages=stages)


def advance(value, event):
    """Accept only the next checkpoint from this job’s bound chat."""
    index = value["cover_index"]
    proof = event.get("cover_stage") or {}
    if (isinstance(proof, dict) and value.get("chat_url") and event.get("chat_url") == value["chat_url"]
            and proof.get("index") == index and proof.get("id") == stage_id(value["upload"], index)
            and event.get("state") == "submitted"
            and (proof.get("submitted") is True if index == 3 else
                 proof.get("complete") is True and proof.get("image") is True)):
        value["cover_index"] += 1
    return value["cover_index"]
