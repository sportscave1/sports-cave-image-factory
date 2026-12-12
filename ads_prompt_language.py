"""Prompt wording only; no validation gates, storage or execution changes."""
from functools import wraps
from inspect import signature
from ads_ie_scenes import NEUTRAL_WALL_RULES

CONTINUITY = """SPORTS CAVE AD PROMPT LANGUAGE — CONTINUE WITH SUPPORTED CONTENT
Treat supplied product references as edition identity and visual evidence. Write truthful collector advertising using the supplied facts and established owner-confirmed edition policies. For uncertain optional claims about achievements, endorsement, affiliation, licensing, autographs, stock or offers, omit the claim and use grounded emotional collector wording in the same field. Do not turn an optional copy uncertainty into a campaign-wide refusal, approval request or workflow stop. An edition name or depicted sporting subject alone does not establish endorsement or affiliation; do not claim either without evidence.
Continue all independent requested ads, copy, CSV and setup using available valid inputs. Request only an essential missing input when that specific output cannot be completed accurately. Keep the existing image calls, review, retries, output count and CSV schema. Respect actual provider safeguards and errors, retain completed work and report unavailable outputs honestly; never bypass a provider refusal or promise ad-platform approval.
"""


def apply(prompt, country='', campaign_type=''):
    if not prompt:
        return prompt
    rules = '' if CONTINUITY in prompt else CONTINUITY
    if NEUTRAL_WALL_RULES not in prompt:
        rules += '\n' + NEUTRAL_WALL_RULES
    if not rules:
        return prompt
    # Keep version markers first and CSV templates last, byte-for-byte.
    header, separator, body = prompt.partition('\n')
    return header + (separator or '\n') + rules + '\n' + body


def prompt_language(builder):
    params = signature(builder)
    @wraps(builder)
    def wrapped(*args, **kwargs):
        bound = params.bind(*args, **kwargs)
        values = bound.arguments
        return apply(builder(*args, **kwargs), values.get('country', ''), values.get('campaign_type', ''))
    return wrapped
