"""Serve the two public upload controls even before Streamlit registers the component."""
from pathlib import Path

from starlette.responses import FileResponse


_PREFIX = "/component/product_upload_gallery.product_upload_gallery/"
_DIRECTORY = Path(__file__).resolve().parent / "components" / "product_upload_gallery"
_ASSETS = {_PREFIX + name: _DIRECTORY / name for name in ("index.html", "app.js")}


class UploadGalleryAssets:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Only static shell files. Streamlit still supplies all session-specific
        # arguments and Companion remains the sole owner of submission.
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            path = _ASSETS.get(scope["path"])
            if path is not None:
                response = FileResponse(path, headers={"Cache-Control": "no-cache"})
                return await response(scope, receive, send)
        return await self.app(scope, receive, send)
