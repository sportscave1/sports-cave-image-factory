"""Scoped creative exception for new two-rival face-off artwork only."""
import re

MARKER = "RIVALRY FACE-OFF — CONTROLLED PHOTO-REFERENCED CONFRONTATION"
RULES = MARKER + """
New two-rival face-offs only: this is the sole exception to shared gaze, expression, pose and background-only rules. Prefer verified naturally opposing photos; if necessary, use both real references in the existing single generation to subtly refine head/shoulder angle, gaze and fierce focus in the derived artwork. Keep the originals unchanged, exact likeness, facial structure, age, skin texture, kit, equipment and anatomy. Tight, co-equal portraits, aligned eyes, near nose-to-nose tension; no face swaps, mirror, new likeness or invented event. Compare both originals at full size and 250 px; fall back to authentic sources if fidelity fails. No exception for solo, documentary, rear-jersey, edits, refreshes or protected originals. All other rules remain."""



def is_new_rivalry_brief(title, brief=""):
    """A title/explicit face-off request, not a passing mention of an opponent."""
    text = str(title or "")
    if re.search(r"\b(?:rivalry|rivalries|rivals|face[ -]?off|stare[ -]?down|head[ -]?to[ -]?head|vs\.?|versus)\b", text, re.I):
        return True
    return bool(re.search(r"\b(?:rivalry face[ -]?off|face[ -]?off (?:design|artwork|portrait)|stare[ -]?down|head[ -]?to[ -]?head)\b", str(brief or ""), re.I))


def apply_scope(prompt):
    """Qualify shared pose rules only in the selected new-rivalry prompt.
    Original source files, identity and unrelated style prompts stay immutable.
    """
    if MARKER in prompt:
        return prompt
    # Consolidate duplicated shared pose locks only in a rivalry rendering.
    # The new scope and rivalry-specific contract retain the identity and asset protections.
    from design_studio_styles import AUTHENTIC_SOURCE_ASSET_LOCK
    prompt = prompt.replace(
        AUTHENTIC_SOURCE_ASSET_LOCK,
        "AUTHENTIC SOURCE ASSET LOCK - IMMUTABLE AFTER APPROVAL\n"
        "Keep approved originals unchanged. "
        "only the expressly scoped rivalry adjustment is permitted in the derived render. "
        "No face swapping, invented anatomy or changed kit.",
    )
    old = ("Every selected final-use photograph is an immutable source asset. Composite the actual photograph. "
           "Never redraw, reconstruct, face-swap, re-pose or approximate a person, vehicle, uniform, trophy or historical moment. "
           "Do not invent missing limbs, extend a crop with a generated body, or combine a face from one image with a body from another. "
           "Preserve faces, expressions, pose, anatomy, uniform, jersey numbers, equipment, vehicle liveries, perspective and photographic texture.")
    prompt = prompt.replace(old, "Preserve original sources; apply only the scoped rivalry adjustment.")
    return RULES + "\n\n" + prompt
