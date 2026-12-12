from pathlib import Path

from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient

from product_upload_gallery_assets import UploadGalleryAssets


BASE = "/component/product_upload_gallery.product_upload_gallery/"
client = TestClient(UploadGalleryAssets(PlainTextResponse("unregistered", status_code=404)))


def test_gallery_can_boot_without_a_streamlit_session():
    for name, mime in (("index.html", "text/html"), ("app.js", "javascript")):
        response = client.get(BASE + name + "?streamlitUrl=https%3A%2F%2Fexample.org")
        assert response.status_code == 200
        assert response.content == (Path("components/product_upload_gallery") / name).read_bytes()
        assert mime in response.headers["content-type"]
        assert response.headers["cache-control"] == "no-cache"
        assert client.head(BASE + name).content == b""


def test_only_public_gallery_assets_are_served():
    for path in ("app.js.map", "other/index.html", "index.html/extra", "%2e%2e%2fapp.py"):
        assert client.get(BASE + path).text == "unregistered"
    assert client.get("/api/product-uploads/asset").text == "unregistered"
    assert client.post(BASE + "index.html").text == "unregistered"
