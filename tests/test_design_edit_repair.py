"""Synthetic PSDs only. Badge identities and geometry are checked again by _inspect."""
import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import Tag

from auto_editions import file_hash
from design_edit_repair import repair_labels


def pixel(doc, name, colour, size=None):
    layer = doc.create_pixel_layer(Image.new('RGB', size or doc.size, colour), name)
    if Tag.UNICODE_LAYER_NAME in layer.tagged_blocks:
        del layer.tagged_blocks[Tag.UNICODE_LAYER_NAME]
    return layer


def example(edited):
    doc = PSDImage.new('RGB', (16, 16))
    pixel(doc, 'ORIGINAL EDITABLE ARTWORK', 'black').visible = False
    pixel(doc, 'Original art', 'blue')
    if edited:
        doc.create_group(list(doc), name='ORIGINAL REVIEW SOURCE').visible = False
        pixel(doc, 'Generation 1 • original', 'red').visible = False
        pixel(doc, 'Final colour treatment', 'yellow')
        pixel(doc, 'Corner correction', 'green', (4, 4))
    pixel(doc, 'SC_EDITION_PLAQUE', 'white', (6, 4))
    pixel(doc, 'SC_EDITION_NUMBER', 'black', (2, 2))
    return doc


@pytest.mark.parametrize('change', ['none', 'archive', 'badge', 'ambiguous', 'visibility', 'role', 'unknown'])
def test_repair_only_exact_archived_edits(tmp_path, change):
    original, staged, repaired = (tmp_path / name for name in ('original.psd','staged.psd','repaired.psd'))
    doc = example(True)
    if change == 'archive':
        doc[0][1].opacity = 33
    elif change == 'badge':
        doc[-2].opacity = 42
    elif change == 'ambiguous':
        doc.insert(3, pixel(doc, 'Extra full canvas', 'grey'))
    elif change == 'visibility':
        doc[1].visible = True
    elif change == 'role':
        doc[2].name = 'FINAL POLISHED ARTWORK'
    elif change == 'unknown':
        doc[1]._record.name = 'Unknown'
    example(False).save(original)
    doc.save(staged)
    before = [file_hash(p) for p in (original, staged)]
    result = repair_labels(original, staged, repaired)
    assert before == [file_hash(p) for p in (original, staged)]
    if change != 'none':
        assert result is None
        return
    assert result == file_hash(repaired)
    restored = PSDImage.open(repaired)
    assert restored[1].name == 'ORIGINAL EDITABLE ARTWORK' and not restored[1].visible
    assert restored[2].name == 'FINAL POLISHED ARTWORK' and restored[2].visible
    restored[1]._record.name, restored[2]._record.name = doc[1].name, doc[2].name
    assert restored._record.tobytes() == staged.read_bytes()
