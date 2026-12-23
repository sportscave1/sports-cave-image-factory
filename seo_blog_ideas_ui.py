"""The existing SEO Blog route, with a lightweight Ideas view before the project editor."""
from datetime import date
import html
import uuid

import streamlit as st

import os_accounts
import seo_blog_workflow as blog
import seo_phase1 as model
from seo_navigation import SEO_BLOG_ROUTE
from sports_sales_calendar import sydney_date

VIEW = "seo-blog-section"
OPEN = "seo-blog-open-project"


def _start(user, store, idea, day):
    import seo_page

    projects = (model.LocalBlogProjects(store) if model.local_mode()
                else blog.PostgresBlogProjectStore())
    owned = projects.list_projects(owner_id=user["id"], include_all=os_accounts.is_admin(user))
    for project in owned:
        if (project.get("title") or "").casefold() == idea["title"].casefold():
            return project["project_id"]
    brief = blog.normalize_brief({
        "working_article_title": idea["title"], "fan_questions": [idea["question"]],
        "target_title": idea["target_title"], "target_url": idea["target_url"],
        "internal_links": [idea["target_url"]], "publication_preference": "Draft",
        "gsc_seed_query": idea["gsc_query"],
        "weekly_idea": {**idea, "date": day},
    })
    created = projects.save_project({
        "project_id": str(uuid.uuid4()), "owner_id": user["id"],
        "owner_name": seo_page._actor_name(user), "status": "Idea", "title": idea["title"],
        "brief": brief, "opportunity_snapshot": {"query": idea["gsc_query"]} if idea["gsc_query"] else {},
    })
    seo_page._blog_activity(projects, created, user, "seo_blog_brief_created", "Blog brief from Ideas")
    return created["project_id"]


def render_blog(user, store):
    import seo_page

    pending = st.session_state.pop(OPEN, None)
    if pending:
        st.session_state[VIEW] = "Blog projects"
        st.session_state[blog.STATE_PREFIX + "project"] = pending
    review = st.query_params.get("review", "")
    if review and not pending and st.session_state.get("seo-blog-linked-review") != review:
        st.session_state["seo-blog-linked-review"] = review
        st.session_state[VIEW] = "Article review"
    section = st.radio("Blog", ("Ideas", "Blog projects", "Article review"), horizontal=True, key=VIEW,
                       label_visibility="collapsed")
    if section == "Article review":
        from seo_blog_review import render_review
        render_review(user, store, review)
        return
    if section == "Blog projects":
        if model.local_mode():
            from seo_phase1_ui import load_analytics_state
            state = load_analytics_state(store)
            if state is not None:
                seo_page._render_blog_v2(state, user, project_store=model.LocalBlogProjects(store),
                    reporting_reader=model.LocalResearch(st.session_state.get("seo-phase1-scan-evidence")))
        else:
            import seo_workspace
            import supabase_backend as db
            try:
                with db.read_connection() as conn, conn.cursor() as cur:
                    cur.execute("SELECT payload->'target_library' AS targets FROM seo_workspace_state WHERE workspace_key=%s",
                                (seo_workspace.SEO_WORKSPACE_KEY,))
                    targets = (cur.fetchone() or {}).get('targets') or []
            except Exception:
                st.warning('Saved targets are temporarily unavailable. Please retry.')
                return
            seo_page._render_blog_v2({'target_library': targets}, user)
        return

    seo_page._header(SEO_BLOG_ROUTE, title="Blog ideas")
    if not model.local_mode():
        import seo_sales_ui
        seo_sales_ui.controls(user)
    st.caption("Daily at 3:00 am Sydney time · One fresh, verified idea goes straight to SEO Companion.")
    try:
        if model.local_mode():
            batch = store.load().get("settings", {}).get("weekly_blog_ideas")
        else:
            import seo_fast
            context = seo_fast.display_index()
            if context is None:
                st.caption("Opening saved blog ideas…")
                return
            batch = context['ideas']
    except Exception:
        st.warning("Blog ideas couldn’t be loaded. Your Blog projects are still available.")
        return
    if not batch:
        st.info("The first idea will appear here after Companion delivers it.")
        return

    day = date.fromisoformat(batch["date"])
    st.caption(f"{day.day} {day:%B %Y}")
    if sydney_date() > day:
        st.caption("Showing the last successful delivery. No new idea has arrived today.")
    if batch.get("job_id"):
        st.info("Automatically queued. After Shopify publishes, Pinterest and eligible buyer emails run independently. Follow progress in SEO Companion.")
    elif not model.local_mode():
        mode = seo_sales_ui.publication_mode(user)
    for rank, idea in enumerate(batch["ideas"], 1):
        with st.container(border=True):
            copy, action = st.columns([4, 1], vertical_alignment="center")
            copy.caption(f"{rank} / {idea['format'].capitalize()}")
            copy.markdown(f"<strong>{html.escape(idea['title'])}</strong>", unsafe_allow_html=True)
            copy.write(idea["question"])
            copy.caption(idea["evidence"])
            copy.link_button(idea["target_title"], idea["target_url"])
            if batch.get("job_id"):
                continue
            if not model.local_mode():
                seo_sales_ui.create_button(action, user, idea, mode)
            if action.button("Start brief", key=f"seo-idea-{day}-{rank}"):
                try:
                    st.session_state[OPEN] = _start(user, store, idea, day.isoformat())
                except Exception:
                    st.warning("Couldn’t open the brief. Check Blog projects before trying again.")
                else:
                    st.rerun()
    if not batch["ideas"]:
        st.info("No new ideas had enough evidence and an available edition or collection that day.")
    if batch["source_gaps"]:
        with st.expander("Source coverage"):
            for gap in batch["source_gaps"]:
                st.write(gap)
