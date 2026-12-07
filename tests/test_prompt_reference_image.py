import json
import re
import subprocess
import unittest
from unittest.mock import Mock, patch
from prompt_reference_image import image_html, render_reference
from prompt_test_inputs import edition_choices
from tests.test_prompt_tests import InputTests


class ReferenceTests(unittest.TestCase):
    def test_catalogue_uses_same_image_column_as_new_ads(self):
        cur = Mock()
        cur.fetchall.return_value = [{'handle': 'edition', 'title': 'Edition', 'image_url': 'https://cdn.shopify.com/black-frame.webp'}]
        rows = edition_choices(InputTests().connection(cur))
        self.assertEqual(rows[0]['context']['image_url'], 'https://cdn.shopify.com/black-frame.webp')
        self.assertIn('LEFT JOIN shopify_products sp ON sp.handle = ep.shopify_handle', cur.execute.call_args.args[0])

    def test_empty_reference_never_reuses_previous_image(self):
        st = Mock()
        with patch('streamlit.components.v1.html') as html:
            render_reference(st, {'context': {}})
        html.assert_not_called()
        st.info.assert_called_once()

    def test_clipboard_copies_full_resolution_png_and_handles_blocked_browser(self):
        url = 'https://cdn.shopify.com/black-frame.webp?x=1&y=2'
        html = image_html(url)
        self.assertIn('Open full-size image', html)
        self.assertIn('&amp;y=2', html)
        script = re.search(r'<script>(.*?)</script>', html, re.S)[1]
        harness = r'''const fs=require('fs'), vm=require('vm'), assert=require('assert');
const script=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
 for (const mode of ['ok','blocked','missing','broken']) {
  const button={}, status={}; let canvas, copied;
  const document={getElementById:id=>id==='copy'?button:status, createElement:()=>canvas={getContext:()=>({drawImage(){}}),toBlob:fn=>fn({type:'image/png'})}};
  class Image {constructor(){this.naturalWidth=4000;this.naturalHeight=5000} set src(value){if(mode==='broken')this.onerror();else this.onload()}}
  class ClipboardItem {constructor(items){this.items=items}}
  const navigator=mode==='missing'?{}:{clipboard:{write:async items=>{const blob=await items[0].items['image/png']; if(mode==='blocked')throw Error();copied=blob;}}};
  vm.runInNewContext(script,{document,Image,ClipboardItem,navigator,setTimeout,clearTimeout});
  await button.onclick();
  assert.strictEqual(button.disabled,false);
  if(mode==='ok'){assert.strictEqual(canvas.width,4000);assert.strictEqual(canvas.height,5000);assert.strictEqual(copied.type,'image/png');assert(status.textContent.includes('Image copied!'))}
  else assert(status.textContent.includes('right-click'));
 }
})().catch(e=>{console.error(e);process.exit(1)});'''
        result=subprocess.run(['node','-e',harness],input=json.dumps(script),text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
