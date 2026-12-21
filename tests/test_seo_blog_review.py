import io
import json
import zipfile

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

import seo_blog_review as review
import seo_phase1 as model
import seo_workspace as ws

USER = {"id": "editor", "role": "worker"}
DRAFT = {"id": "d1", "owner_id": "editor", "article_title": "Test story", "status": "Draft",
         "url_slug": "test-story", "article_draft": "Opening.\n\n## A scene\n\nA red ball.\n\n"
         "[Edition](https://www.sportscaveshop.com/products/test) <script>bad()</script>"}


def package(anchor="A red ball.", data=None):
    img = io.BytesIO()
    Image.new("RGB", (16, 12)).save(img, format="WEBP")
    upload = io.BytesIO()
    with zipfile.ZipFile(upload, "w") as z:
        layout = []
        for i, after in enumerate(("", anchor, "/products/test")):
            name = f"{i}.webp"
            z.writestr(name, data or img.getvalue())
            layout.append({"file": name, "after": after, "alt": f"Alt {i}", "caption": f"Caption {i}"})
        z.writestr("layout.json", json.dumps(layout))
    upload.size = upload.tell()
    upload.seek(0)
    return review.unpack(upload, DRAFT)


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("SEO_PHASE1_MODE", "local")
    store = ws.LocalSEOStore(tmp_path / "state.json")
    state = ws.default_state()
    state["blog_records"] = [DRAFT.copy()]
    store.save(state)
    return store


def test_private_proof_order_and_validation():
    layout, images = package()
    draft = {**DRAFT, "review_images": layout}
    html = review.proof(draft, review.verify_images(draft, images), images)
    assert html.count("data:image/webp;base64,") == 3
    assert html.index("Caption 0") < html.index("Opening.") < html.index("<h2>A scene")
    assert html.index("A red ball.") < html.index("Caption 1") < html.index("href=") < html.index("Caption 2")
    assert "<script>" not in html
    with pytest.raises(ValueError):
        review.verify_images(draft, {**images, "0.webp": "AAAA"})
    with pytest.raises(ValueError):
        package(anchor="not found")
    with pytest.raises(OSError):
        package(data=b"not an image")


def test_owner_scope_conflicts_and_revision(store):
    save = review.save_review
    with pytest.raises(ValueError):
        save(store, {"role": "worker", "id": "other"}, DRAFT, "Needs review", package=package())
    with pytest.raises(ValueError):
        save(store, USER, DRAFT, "Needs review", decision="Approved")
    save(store, USER, DRAFT, "Needs review", package=package())
    with pytest.raises(ValueError):
        save(store, USER, DRAFT, "Needs review", decision="Approved")
    draft, = store.load()["blog_records"]
    save(store, USER, draft, "Needs review", decision="Approved")
    assert model.valid_decision(store.load(), draft) == "Approved"
    assert model.valid_decision(store.load(), {**draft, "article_draft": "New copy"}) == "Needs review"
    with pytest.raises(ValueError):
        save(store, USER, draft, "Needs review", decision="Changes requested")
    save(store, USER, draft, "Approved", package=package(anchor="Opening."))
    state = store.load()
    updated, = state["blog_records"]
    assert model.valid_decision(state, updated) == "Needs review"
    assert updated["article_draft"] == DRAFT["article_draft"] and updated["status"] == "Draft"


def test_blog_review_deep_link_and_decision(store):
    app = AppTest.from_string("""
import seo_blog_ideas_ui, seo_workspace
store = seo_workspace.LocalSEOStore(%r)
seo_blog_ideas_ui.render_blog(%r, store)
""" % (str(store.path), USER), default_timeout=20)
    app.query_params["review"] = "test-story"
    app.run()
    assert not app.exception and app.radio[0].value == "Article review"
    assert next(b for b in app.button if b.label == "Approve draft").disabled
    review.save_review(store, USER, DRAFT, "Needs review", package=package())
    app.run()
    assert not app.exception and "3 images" in app.caption[0].value
    assert not store.load()["review_decisions"]
    next(b for b in app.button if b.label == "Approve draft").click().run()
    assert not app.exception
    state = store.load()
    assert model.valid_decision(state, state["blog_records"][0]) == "Approved"
    assert state["blog_records"][0]["status"] == "Draft"
    assert next(b for b in app.button if b.label == "Approve draft").disabled
    app.radio[0].set_value("Ideas").run()
    assert not app.exception and app.radio[0].value == "Ideas"
