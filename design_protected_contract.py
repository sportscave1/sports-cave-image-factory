"""Authenticated desktop attestations for opt-in new designs. No live default."""
from hashlib import sha256
import json
import os
import re
import time

VERSION = "1.7.114"
MARKER = "SC_PROTECTED_V1 "
KEY = "SC_DESIGN_PROTECTED_PUBLIC_KEY"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode()


def fingerprint(value):
    return sha256(canonical(value)).hexdigest()


def signed(key, purpose, value):
    return dict(value=value, signature=key.sign(canonical([purpose, value])).hex())


def verified(envelope, purpose):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(os.environ[KEY]))
        value = envelope["value"]
        key.verify(bytes.fromhex(envelope["signature"]), canonical([purpose, value]))
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (InvalidSignature, ValueError, KeyError, TypeError) as exc:
        raise ValueError("Invalid protected design attestation") from exc


def source_from(value):
    from design_protected_handoff import MASTER, ApprovedSource, product_title
    source = ApprovedSource(**value["source"])
    if (source.template_hash != MASTER or not re.fullmatch("[a-f0-9]{64}", source.original_hash)
            or value.get("rights_confirmed") is not True or value.get("source_verified") is not True
            or not re.fullmatch(r"[0-9a-f-]{36}", source.output)
            or not all(isinstance(v, str) and v.strip() and len(v) <= limit and v.isprintable()
                       for v, limit in ((source.title, 160), (source.subject, 160),
                                        (source.source_ref, 500), (source.rights_note, 1000)))):
        raise ValueError("Independently verified source and usage permission required")
    product_title(source)
    return source


def offer_for(version, envelope):
    if version != VERSION or not os.getenv(KEY) or not envelope:
        return None
    try:
        value = verified(envelope, "source-v1")
        if value["version"] != VERSION or not 0 <= time.time() - value["issued"]:
            return None
        source_from(value)
        return value
    except (ValueError, TypeError, KeyError):
        return None


def enroll(job, offer):
    if not offer or str(job["id"]) != offer["source"]["output"]:
        return None
    source = source_from(offer)
    if (job["title"] != source.title or not 0 <= job["created_at"].timestamp() - offer["issued"] <= 3600
            or job["section"] not in ("manual", "design_recommendations")
            or "Queue retry receipt:" in job["prompt"]):
        return None
    from design_collector_titles import APPROVED_DISPLAY_TITLE, NEW_DESIGN_TITLE_GUIDANCE
    queued = dict(job, stage=1)
    if APPROVED_DISPLAY_TITLE not in queued["prompt"]:
        if NEW_DESIGN_TITLE_GUIDANCE not in queued["prompt"]:
            return None  # This prompt does not support signed assembly.
        # The verified one-job offer explicitly locks the title independently of the Morning Brief.
        queued["prompt"] = queued["prompt"].replace(
            NEW_DESIGN_TITLE_GUIDANCE, APPROVED_DISPLAY_TITLE + source.title + "\n\n", 1)
    from design_protected_handoff import creative_prompt
    prompt = creative_prompt(source, queued)
    return MARKER + fingerprint(offer) + "\n" + prompt


def binding(job):
    prompt = job.get("prompt", "")
    return prompt[len(MARKER):].split("\n", 1)[0] if prompt.startswith(MARKER) else None


def matches(job, offer):
    return not binding(job) or bool(offer and binding(job) == fingerprint(offer))


def verify_start(job, payload):
    from design_protected_handoff import product_title
    proof = verified(payload.get("attestation"), "assembly-v1")
    approved = proof.get("approval")
    if not isinstance(approved, dict) or fingerprint(approved) != binding(job):
        raise ValueError("Original approval changed")
    src = source_from(approved)
    from product_upload_lifecycle import filename
    if (src.output != str(job["id"]) or src.title != job["title"]
            or payload["name"] != filename(product_title(src))
            or any(proof.get(k) != payload[k] for k in ("size", "content_hash"))
            or not re.fullmatch("[0-9a-f]{64}", proof.get("review_hash", ""))):
        raise ValueError("Mismatched protected design descriptor")
    return proof["review_hash"]


def delivery_metadata(value):
    # Accept signed receipts from older installed helpers, never a publication verdict.
    return "review_status" not in value or value["review_status"] == "needs_attention"


def check_review(state, value):
    if (not delivery_metadata(value) or
            fingerprint(value) != state.get("review_hash")):
        raise ValueError("Protected review metadata changed")


def saved_pair(job, source, sidecar, value):
    from design_delivery_upload import _load, PREFIX
    from morning_design_queue import connect
    with connect() as conn, conn.cursor() as cur:
        state = _load(cur, PREFIX + str(job["id"])) or {}
    if state.get("binding") != binding(job) or state.get("state") != "complete":
        return False
    for actual, role in ((source, "metadata"), (sidecar, "receipt")):
        if any(not actual.get(k) or actual[k] != state.get(role, {}).get(k)
               for k in ("id", "rev", "path_display")):
            return False
    return (source.get("content_hash") == state.get("content_hash")
            and delivery_metadata(value))
