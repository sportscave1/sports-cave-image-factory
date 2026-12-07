"""Selected product reference, using New Ads' catalogue image selection."""
from html import escape
import json


def image_html(url):
    payload = json.dumps(url).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return """<style>body{margin:0;font:14px system-ui;color:#332b20}img{display:block;max-width:100%;height:210px;object-fit:contain;margin-bottom:10px}button{background:#d6a548;border:0;border-radius:8px;padding:10px 16px;font:600 14px system-ui;cursor:pointer}a{display:inline-block;margin:10px;color:#755215}#status{margin-top:8px}</style>
<img src=""" + '"' + escape(url, quote=True) + '"' + """ alt="Selected product reference from New Ads">
<button id="copy" type="button">Copy image</button>
<a href=""" + '"' + escape(url, quote=True) + '"' + """ target="_blank" rel="noopener noreferrer">Open full-size image</a>
<div id="status" role="status" aria-live="polite"></div>
<script>
const url = """ + payload + """;
const button = document.getElementById('copy'), status = document.getElementById('status');
function pngBlob() {
  return new Promise((resolve, reject) => {
    const image = new Image();
    const timer = setTimeout(() => { image.src = ''; reject(new Error('Image load timed out')); }, 15000);
    image.crossOrigin = 'anonymous';
    image.onerror = () => { clearTimeout(timer); reject(new Error('Image unavailable')); };
    image.onload = () => {
      clearTimeout(timer);
      try {
        const canvas = document.createElement('canvas');
        canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
        const context = canvas.getContext('2d');
        context.drawImage(image, 0, 0);
        canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('Conversion failed')), 'image/png');
      } catch (error) { reject(error); }
    };
    image.src = url;
  });
}
button.onclick = async () => {
  button.disabled = true; status.textContent = 'Copying image…';
  try {
    if (!navigator.clipboard?.write || typeof ClipboardItem === 'undefined') throw new Error('Clipboard unavailable');
    await navigator.clipboard.write([new ClipboardItem({'image/png': pngBlob()})]);
    status.textContent = 'Image copied! Paste it alongside your prompt.';
  } catch (_) {
    status.textContent = 'Open the full-size image, then right-click and choose Copy image.';
  } finally { button.disabled = false; }
};
</script>"""


def render_reference(st, choice):
    from ads_product_catalog import product_reference_image_url
    import streamlit.components.v1 as components
    url = product_reference_image_url(choice.get('context') or {})
    st.caption('Black-frame product reference · same image as New Ads')
    if not url:
        st.info('No catalogue reference image is available for this product.')
        return
    components.html(image_html(url), height=330)
