"""Owner rollback: historical creative text and independent three-call delivery."""
import hashlib
import re
from product_upload_september24 import HISTORICAL_BRIEFS, visual_briefs, compose


def test_restored_creative_text_matches_september24_git_snapshot():
    assert [hashlib.sha256(text.encode()).hexdigest() for text in HISTORICAL_BRIEFS] == [
        'a2d1a8d3e7d978555a198926a58e14608779ee91ff2ba96a805c23245f8d4214',
        'f2f9f01ecf64cccb1a163c1eb69cb41945bb1b3b3b408cdf88f02a65c6d07376',
        '5ee9752529d26e32d869436e793a973cb4de98e0ae089146025b281e07a26002']


def test_three_short_individual_rooms_and_no_later_randomized_or_master_rules():
    text = compose()
    blocks = re.findall(r'BEGIN IMAGE TOOL BRIEF \d+.*?END IMAGE TOOL BRIEF \d+', text, re.S)
    assert len(blocks) == 3
    for block in blocks:
        assert len(block) < 2800
        assert 'Dropbox' not in block and 'Shopify' not in block
        assert 'ORIGINAL' in block or 'uploaded image' in block
    assert 'premium man cave interior' in blocks[0]
    assert 'premium office setting' in blocks[1]
    assert 'premium living room setting' in blocks[2]
    assert 'ULTIMATE 3-Mockup MASTER' not in text
    assert 'Minimal bedroom' not in text and 'SCENE SELECTION' not in text
    assert 'from the last image created' not in text
    assert 'Give all three room types a premium Sports Cave sports collector / man cave feel' not in text


def test_fresh_three_call_limit_original_binding_and_nonblocking_creative_feedback():
    text = compose()
    assert 'exactly THREE image-generation requests' in text
    assert 'separate rendering call' in text
    assert 'ORIGINAL attached product as the only image reference for EACH call' in text
    assert 'non-empty explicit' in text and 'do not pass null' in text
    assert 'continue the Shopify upload without a creative-approval stop' in text
    assert 'A wrong room, damaged product or unusable result leaves that role pending' not in text
    assert 'Never repeat' not in text or 'safety' in text
    assert 'Actual tool safety decisions and required approvals still apply' in text
