"""Private article proofs for SEO Blog. The Blog Builder draft remains the source of truth."""
import base64
import hashlib
import html
import io
import json
import re
import zipfile

from PIL import Image
import streamlit as st

import os_accounts
import seo_phase1 as model
import seo_workspace as workspace


def drafts(state, user):
    return [d for d in workspace.active_records(state, "blog_records")
            if (d.get("article_draft") or "").strip()
            and d.get("status") not in ("Archived", "Published", "Complete")
            and (os_accounts.is_admin(user) or (user.get("id") and d.get("owner_id") == user["id"]))]


def blocks(draft):
    return [s.strip() for s in re.split(r"\n\s*\n|(?m:(?=^## ))", draft["article_draft"].replace("\r", ""))
            if s.strip()]


def placements(draft, layout):
    positions = {}
    paragraphs = blocks(draft)
    for item in layout:
        anchor = item["after"]
        matches = [i for i, p in enumerate(paragraphs) if anchor in p] if anchor else [-1]
        if len(matches) != 1 or matches[0] in positions:
            raise ValueError("An image position no longer matches a unique paragraph. Update the layout.")
        positions[matches[0]] = item
    return positions


def unpack(upload, draft):
    """Read a bounded, in-memory proof package. Never extract files to the host."""
    if upload.size > 9_000_000:
        raise ValueError("Choose a ZIP smaller than 9 MB.")
    with zipfile.ZipFile(upload) as archive:
        names = archive.namelist()
        if not 2 <= len(names) <= 7 or len(set(names)) != len(names):
            raise ValueError("Include layout.json and one to six WebP files.")
        with archive.open("layout.json") as f:
            layout = json.loads(f.read(32_769).decode("utf-8-sig"))
        if not isinstance(layout, list) or len(layout) != len(names) - 1:
            raise ValueError("List each image once in layout.json.")
        images, manifest = {}, []
        for row in layout:
            name = row["file"]
            if name in images or not re.fullmatch(r"[\w.-]{1,150}\.webp", name):
                raise ValueError("Use unique WebP filenames without folders.")
            with archive.open(name) as f:
                data = f.read(3_000_001)
            if len(data) > 3_000_000:
                raise ValueError("Use images under 3 MB each.")
            with Image.open(io.BytesIO(data), formats=["WEBP"]) as im:
                if im.width * im.height > 12_000_000 or im.is_animated:
                    raise ValueError("Use still images up to 12 megapixels.")
                im.load()
            item = {key: row.get(key, "").strip() for key in ("file", "alt", "caption", "after")}
            if not item["alt"] or max(map(len, item.values())) > 500:
                raise ValueError("Add alt text and keep each field under 500 characters.")
            item["sha256"] = hashlib.sha256(data).hexdigest()
            manifest.append(item)
            images[name] = base64.b64encode(data).decode("ascii")
        placements(draft, manifest)
        return manifest, images


def asset_key(draft):
    return "seo_blog:proof:" + draft["id"]


def verify_images(draft, images):
    for item in draft["review_images"]:
        raw = base64.b64decode(images[item["file"]], validate=True)
        if hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError("Review images have changed.")
    return placements(draft, draft["review_images"])


def read_reviews(store):
    if model.local_mode():
        return store.load()
    with store._backend().read_connection() as conn:
        return conn.execute("""SELECT payload->'blog_records' AS blog_records,
            payload->'review_decisions' AS review_decisions FROM seo_workspace_state
            WHERE workspace_key=%s""", (workspace.SEO_WORKSPACE_KEY,)).fetchone() or {}


def read_images(conn, draft):
    row = conn.execute("SELECT value FROM app_settings WHERE key=%s", (asset_key(draft),)).fetchone()
    return (row or {}).get("value") or {}


def save_review(store, user, shown, previous, *, package=None, decision=None):
    """Serialize with workspace saves. Commit image bytes and their versioned manifest together."""
    def apply(state, conn=None):
        draft = next((r for r in drafts(state, user) if r["id"] == shown["id"]), None)
        if draft != shown or model.valid_decision(state, draft) != previous:
            raise ValueError("This draft or its review changed. Reload before saving.")
        key = asset_key(draft)
        if package:
            layout, images = package
            verify_images({**draft, "review_images": layout}, images)
            if conn is None:
                state["settings"][key] = images
            else:
                conn.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES (%s,%s::jsonb,now())
                    ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()""",
                    (key, json.dumps(images)))
            workspace.upsert_record(state, "blog_records", {"review_images": layout},
                                    actor=user, record_id=draft["id"])
            model.event(state, "Review images saved", draft["id"], detail={"count": len(layout), "by": user["id"]})
        elif decision in ("Approved", "Changes requested"):
            if decision == "Approved":
                if not draft.get("review_images"):
                    raise ValueError("Attach review images before approval.")
                verify_images(draft, read_images(conn, draft) if conn is not None else state["settings"][key])
            model.review_decision(state, draft, decision, user)
        else:
            raise ValueError("Choose a review decision.")

    if model.local_mode():
        state = store.load()
        apply(state)
        store.save(state)
        return
    with store._backend().connect() as conn:
        state = conn.execute("SELECT payload FROM seo_workspace_state WHERE workspace_key=%s FOR UPDATE",
                             (workspace.SEO_WORKSPACE_KEY,)).fetchone()["payload"]
        apply(state, conn)
        conn.execute("""UPDATE seo_workspace_state SET payload=%s::jsonb,updated_at=now(),updated_by=%s
            WHERE workspace_key=%s""", (json.dumps(state), user["id"], workspace.SEO_WORKSPACE_KEY))
    import seo_fast
    seo_fast.PANELS.invalidate_matching(lambda key: isinstance(key, tuple) and key[0] == "history")


def inline(text):
    return re.sub(r"\[([^\]\n]+)\]\((https://(?:www\.)?sportscaveshop\.com/[^()\s]+)\)",
                  r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', html.escape(text))


def proof(draft, positions, images):
    def figure(i):
        if i not in positions:
            return ""
        item = positions[i]
        return (f'<figure><img src="data:image/webp;base64,{images[item["file"]]}" '
                f'alt="{html.escape(item["alt"])}"><figcaption>{html.escape(item["caption"])}</figcaption></figure>')

    title = html.escape(draft.get("article_title") or "Untitled")
    author = html.escape(draft.get("owner") or "Sports Cave")
    words = workspace.word_count(draft["article_draft"])
    body = ["""<style>
    .sc-proof {max-width:820px;margin:1rem auto 2rem}
    .sc-proof h1 {font-size:clamp(2rem,4vw,3.2rem);line-height:1.08;letter-spacing:-.03em}
    .sc-proof h2 {margin:2rem auto .7rem;max-width:680px;line-height:1.22}
    .sc-proof p {font:1.17rem/1.72 Georgia,serif;max-width:680px;margin:1rem auto}
    .sc-proof figure {margin:1.6rem 0}
    .sc-proof img {width:100%;height:auto;border-radius:9px}
    .sc-proof figcaption,.sc-proof small {font-size:.9rem;opacity:.8;line-height:1.6}
    </style>""", f'<article class="sc-proof"><h1>{title}</h1>',
            f'<small>By {author} &nbsp; · &nbsp; {words:,} words &nbsp; · &nbsp; {max(1, round(words / 210))} min read</small>',
            figure(-1)]
    for i, paragraph in enumerate(blocks(draft)):
        for line in paragraph.splitlines():
            if line.startswith("## "):
                body.append(f"<h2>{inline(line[3:])}</h2>")
            elif line.strip():
                body.append(f"<p>{inline(line)}</p>")
        body.append(figure(i))
    return "".join(body) + "</article>"


def render_review(user, store, requested=""):
    try:
        state = read_reviews(store)
        rows = drafts(state, user)
    except Exception:
        st.warning("Drafts could not be loaded. Please retry.")
        return
    if not rows:
        st.info("Save an article in Blog Builder to review it here.")
        return
    index = next((i for i, r in enumerate(rows) if requested in (r["id"], r.get("url_slug"))), 0)
    if requested and requested not in (rows[index]["id"], rows[index].get("url_slug")):
        st.warning("That draft is unavailable. Choose another article below.")
    selected = st.selectbox("Article", range(len(rows)), index=index,
                            format_func=lambda i: rows[i].get("article_title") or "Untitled") if len(rows) > 1 else 0
    draft = rows[selected]
    status = model.valid_decision(state, draft)
    layout = draft.get("review_images") or []
    images, positions = {}, {}
    if layout:
        try:
            if model.local_mode():
                images = state["settings"][asset_key(draft)]
            else:
                with store._backend().read_connection() as conn:
                    images = read_images(conn, draft)
            positions = verify_images(draft, images)
        except Exception:
            st.warning("Couldn’t verify the images or their positions. Reload or replace them before approval.")
    st.caption(f"{draft.get('status') or 'Draft'} · {status} · {len(positions)} images · Internal review only")
    st.html(proof(draft, positions, images))
    with st.expander("Search preview and image details"):
        for label, field in [("SEO title", "seo_title"), ("Description", "meta_description"), ("Slug", "url_slug"),
                             ("Excerpt", "excerpt"), ("Tags", "shopify_tags"), ("Reviewer notes", "reviewer_notes")]:
            if draft.get(field):
                st.caption(label)
                st.text(draft[field])
        for item in layout:
            st.caption(item["file"])
            st.text(item["alt"])
    revision = model.revision(draft) + status
    package = decision = None
    with st.expander("Replace review images" if layout else "Attach review images", expanded=not layout):
        st.caption("Upload a private ZIP with WebP images and layout.json. Use a unique phrase from the preceding paragraph for each placement. Leave it empty for the cover.")
        st.code('[{"file":"cover.webp","alt":"Describe the image","caption":"","after":""}]', language="json")
        upload = st.file_uploader("Review image package", type=["zip"], key="proof-upload-" + revision)
        if st.button("Save review images", disabled=not upload, key="proof-save-" + revision):
            try:
                package = unpack(upload, draft)
            except (ValueError, KeyError, OSError, TypeError, AttributeError, zipfile.BadZipFile, RuntimeError) as error:
                st.error(str(error) if type(error) is ValueError else "Check the ZIP, image files and layout.json.")
                return
    st.subheader("Your review")
    st.write("Approval applies to this version of the article and images. Publishing is a separate step.")
    approve, changes = st.columns(2)
    if approve.button("Approve draft", type="primary", key="proof-approve-" + revision,
                      disabled=not positions or status == "Approved"):
        decision = "Approved"
    if changes.button("Request changes", key="proof-changes-" + revision, disabled=status == "Changes requested"):
        decision = "Changes requested"
    if package or decision:
        try:
            save_review(store, user, draft, status, package=package, decision=decision)
        except ValueError as error:
            st.warning(str(error))
        except Exception:
            st.error("Couldn’t confirm the save. Reload to check the current version.")
        else:
            st.rerun()
