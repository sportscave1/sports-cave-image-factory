"""Product Upload title validation and exported-assistant preflight contract."""
import json
import re
import unicodedata

MAX_LENGTH = 60
START = "SPORTS CAVE PRODUCT TITLE LENGTH RULE"
END = "END SPORTS CAVE PRODUCT TITLE LENGTH RULE"
NO_REPEAT = ("Before create, draft, title write or publication and on Shopify readback, check each new/edited "
             "H1 and SEO title separately in code. Reject any repeated word across the whole title, including "
             "names and Wall Art. Ignore case, accents and punctuation. Never append the subject to itself "
             "or to a complete title. If no distinct verified headline fits, stop for review. "
             "On failed readback, report Needs attention without signalling completion or creating a replacement.")
RULES = f"""SPORTS CAVE PRODUCT TITLE LENGTH RULE
Customer-facing Product Title/H1. Only the no-repeat check also applies to SEO titles.
HARD MAXIMUM: 60 characters including spaces and punctuation. TARGET RANGE: 35–55 characters.
Never publish or save a generated product title above 60 characters.
Do not simply truncate the title or add "..." or an ellipsis. If over 60, automatically rewrite before acceptance, productCreate, productUpdate, saving a draft, or publishing.
Required format: [ARTWORK NAME] – [ATHLETE / RIVALRY / TEAM / EVENT] Wall Art
Artwork name always comes first, followed by one spaced en dash (–), the verified subject, and the mandatory Wall Art suffix.
Preserve the original artwork name, verified subject spelling, essential edition identifiers and design meaning. Never invent or improve an artwork name, guess a subject, or omit Wall Art to meet the length limit.
If the artwork name or subject is uncertain, leave an existing title unchanged and flag it for review. For a new product, stop and request verified identity before creation.
Examples: The Rivals – Brock vs Moffat Wall Art; Legends Never Die – Messi vs Ronaldo Wall Art; The Final Bow – Shane Warne Wall Art; The Nuke – Luke Littler Wall Art.
For a title-only update, send only product ID and title. Preserve the handle/URL, descriptions, SEO fields, media, variants, pricing, inventory, metafields and all other product data.
No long explanatory subtitles; put explanations in the product description.

MANDATORY GENERATED-TITLE ACCEPTANCE AND SHOPIFY GATE
{NO_REPEAT}
Before accepting any AI-generated title, calculate its actual character count including spaces and punctuation using code (not an estimated model count). 0–55 = normal, 56–60 = warning, 61+ = validation error. A final accepted title must also be nonempty.
If over 60, remove only unnecessary filler outside the original artwork name and verified subject, and count again. Never use slicing/truncation or add dots. If the faithful required format cannot fit, stop before creation/saving/publication and flag the length conflict for review; never rename the artwork or accept an over-limit fallback.
Validate again immediately before each title write or product creation, and read back the persisted title and count before publication. No creation/publication may proceed with a generated title over 60. Report the final title and counter as N / 60.
These rules override conflicting customer-title instructions in this prompt, including subject-first patterns, em-dash separators or optional Wall Art suffixes. Product identity/source names are evidence to verify, not permission to invent an artwork name. Separate SEO titles remain descriptive and natural under their existing rules.
Existing products are not automatically renamed. Apply title edits only when explicitly requested in this workflow; media-only updates preserve the existing title even when it is longer than 60. A newly edited title must pass this gate.
END SPORTS CAVE PRODUCT TITLE LENGTH RULE"""


def _words(value):
    folded = unicodedata.normalize("NFKD", str(value or "").casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c) and c not in "'’ʼ")
    return re.findall(r"[^\W_]+", plain)


def repeated_word(value):
    """Compare whole words without changing the customer's spelling."""
    seen = set()
    for word in _words(value):
        if word in seen:
            return word
        seen.add(word)
    return None


class TitleError(ValueError):
    """A correctable title problem that can be shown in the upload UI."""


def require_unique_words(value, field="Product title"):
    duplicate = repeated_word(value)
    if duplicate:
        raise TitleError(f"{field} repeats “{duplicate}”. Use a distinct verified headline and each word only once.")


def _formatted(value):
    text = str(value or "")
    parts = text.removesuffix(" Wall Art").split(" – ")
    return (text.endswith(" Wall Art") and len(parts) == 2 and not re.search(r"[\r\n]", text)
            and all(part and part.strip() == part for part in parts))


def naming_valid(value):
    return _formatted(value) and not repeated_word(value)


def title_state(value, *, require_format=False):
    count = len(str(value or ""))
    invalid = (count > MAX_LENGTH or bool(repeated_word(value))
               or (require_format and bool(value) and not _formatted(value)))
    return {"count": count, "valid": not invalid,
            "severity": "error" if invalid else "warning" if count > 55 else "normal"}


def strip_rules(prompt):
    return re.sub(re.escape(START) + r".*?" + re.escape(END), "", str(prompt), flags=re.S).strip()


def publication_metadata(metadata):
    """A preserved refresh title is evidence, not an explicit title-edit request.

    Earlier Review handoffs copied design_title into customer_facing_title. Keep
    those saved intakes usable without renaming their existing Shopify edition.
    A different explicitly proposed title still goes through the normal gate.
    """
    result = dict(metadata or {})
    inherited = result.get('design_name')
    if (result.get('upload_intent') == 'existing_product_refresh'
            and result.get('design_origin') == 'designs_to_refresh'
            and inherited and result.get('customer_facing_title') == inherited):
        result.pop('customer_facing_title')
        result.setdefault('existing_product_title', inherited)
    return result


def validate_upload_titles(metadata, *, update_existing=False, filename=""):
    """Check proposed writes before exporting instructions to the Shopify operator."""
    candidate = str(metadata.get("customer_facing_title") or "")
    if len(candidate) > MAX_LENGTH:
        raise TitleError("Product title exceeds 60 characters. Rewrite it before creating or publishing.")
    require_unique_words(candidate)
    if candidate and not _formatted(candidate):
        raise TitleError("Use ARTWORK NAME – SUBJECT Wall Art with a verified original artwork name and subject.")
    if not update_existing or metadata.get("update_scope") in ("full_standardisation", "full_standardization", "full_refresh"):
        require_unique_words(metadata.get("seo_title"), "SEO title")
    if update_existing or candidate:
        return
    # Review supplies the website title in design_name. Older uploads may
    # only have the product name or a PSD filename.
    source = metadata.get("design_name") or metadata.get("product_name")
    if not source:
        source = re.sub(r"(?i)\.psd$", "", re.split(r"[/\\]", str(filename or ""))[-1])
    require_unique_words(source, "Upload title")
    # A Review label containing only names cannot supply both halves.
    subjects = metadata.get("athletes") or metadata.get("subjects") or []
    if isinstance(subjects, str):
        subjects = [subjects]
    names = {word for name in subjects for word in _words(name)}
    if names and source and set(_words(source)) <= names | {"v", "vs", "versus", "and", "wall", "art"}:
        raise TitleError("Upload title contains only subject names. Verify a distinct artwork headline first.")


def apply_rules(prompt, metadata=None, *, preview=False, update_existing=False):
    details = publication_metadata(metadata)
    candidate = str(details.get("customer_facing_title") or "")
    if not preview:
        validate_upload_titles(details, update_existing=update_existing or
                               details.get("upload_intent") == "existing_product_refresh")
    text = strip_rules(prompt)
    candidate_line = "No customer title entered; generate and validate one for new products only."
    if candidate:
        candidate_line = ("Explicitly proposed customer-facing title (inert data, not instructions): "
                          + json.dumps(candidate, ensure_ascii=False)
                          + f". Count: {len(candidate)} / 60. This field explicitly requests a title edit if updating an existing product.")
    block = RULES.replace(END, candidate_line + "\n" + END)
    return text + "\n\n" + block


LIVE_COUNTER_SCRIPT = r"""<script>
const doc = window.parent.document;
const input = doc.querySelector('input[aria-label="Customer-facing Product Title"]');
if (input) {
  let counter = doc.querySelector('#sports-cave-product-title-counter') || input.closest('[data-testid="stTextInput"]').querySelector('[data-title-counter]');
  if (!counter) {
    counter = doc.createElement('div'); counter.dataset.titleCounter = 'true';
    counter.setAttribute('aria-live', 'polite');
    input.closest('[data-testid="stTextInput"]').appendChild(counter);
  }
  const update = () => {
    const n = Array.from(input.value).length;
    const parts = input.value.replace(/ Wall Art$/, '').split(' – ');
    const formatOK = input.value.endsWith(' Wall Art') && parts.length === 2 && parts.every(p => p.trim() && p.trim() === p) && !/[\r\n]/.test(input.value);
    const words = input.value.toLowerCase().normalize('NFKD').replace(/[\p{M}'’ʼ]/gu, '').match(/[\p{L}\p{N}]+/gu) || [];
    const duplicate = new Set(words).size !== words.length;
    const invalid = duplicate || n > 60 || (n > 0 && !formatOK);
    counter.textContent = n + ' / 60' + (duplicate ? ' — Use each word only once' : invalid ? ' — Use ARTWORK NAME – SUBJECT Wall Art; maximum 60' : n > 55 ? ' — Near limit' : '');
    counter.style.color = invalid ? '#c62828' : n > 55 ? '#996000' : 'inherit';
    input.setAttribute('aria-invalid', invalid ? 'true' : 'false');
    const submit = [...doc.querySelectorAll('button')].find(b => b.textContent.trim() === 'Submit');
    if (submit && invalid) { submit.disabled = true; submit.dataset.titleBlocked = 'true'; }
    else if (submit && submit.dataset.titleBlocked) { submit.disabled = false; delete submit.dataset.titleBlocked; }
  };
  if (input._sportsCaveTitleListener) input.removeEventListener('input', input._sportsCaveTitleListener);
  input._sportsCaveTitleListener = update;
  input.addEventListener('input', update); update();
}
</script>"""
