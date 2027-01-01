from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import ads_navigation
import analytics_navigation
import navigation_runtime
import os_accounts
import seo_navigation
import social_media


ROOT = Path(__file__).resolve().parents[1]


def authenticated_app(page_key="seo"):
    app = AppTest.from_file(str(ROOT / "app.py"))
    app.session_state["sports_cave_authenticated"] = True
    app.session_state["startup_shell_loaded"] = True
    app.query_params["page"] = page_key
    return app.run(timeout=30)


def click_route(app, route):
    key = f"sidebar-child::{route}"
    button = next(item for item in app.sidebar.button if item.key == key)
    button.click()
    app.run(timeout=30)
    return app


def query_page(app):
    value = app.query_params["page"]
    return value[0] if isinstance(value, (list, tuple)) else value


class SEOFirstClickRoutingTests(unittest.TestCase):
    def test_every_seo_child_opens_on_first_click_and_survives_extra_rerun(self):
        app = authenticated_app()
        # SEO_ROUTES also includes legacy deep links without sidebar buttons.
        for route in seo_navigation.SEO_MENU_ROUTES[1:]:
            click_route(app, route)
            self.assertFalse(app.exception, route)
            self.assertEqual(app.session_state["current_page"], route)
            self.assertEqual(app.session_state["selected_page"], route)
            self.assertEqual(
                query_page(app),
                os_accounts.page_key_for_route(route),
            )
            self.assertEqual(app.session_state["sidebar-open-group"], "seo")
            app.run(timeout=30)
            self.assertEqual(app.session_state["current_page"], route)

        click_route(app, seo_navigation.SEO_OVERVIEW_ROUTE)
        self.assertEqual(app.session_state["current_page"], seo_navigation.SEO_OVERVIEW_ROUTE)
        self.assertEqual(query_page(app), seo_navigation.SEO_PAGE_KEY)
        self.assertEqual(app.session_state["sidebar-open-group"], "seo")

    def test_history_query_change_restores_child_and_expanded_parent(self):
        app = authenticated_app(seo_navigation.SEO_PAGE_KEY)
        click_route(app, seo_navigation.SEO_TECHNICAL_ROUTE)
        click_route(app, seo_navigation.SEO_CONTENT_ROUTE)

        app.query_params["page"] = seo_navigation.SEO_PAGE_KEYS[
            seo_navigation.SEO_TECHNICAL_ROUTE
        ]
        app.run(timeout=30)
        self.assertEqual(app.session_state["current_page"], seo_navigation.SEO_TECHNICAL_ROUTE)
        self.assertEqual(app.session_state["sidebar-open-group"], "seo")

        app.query_params["page"] = seo_navigation.SEO_PAGE_KEYS[
            seo_navigation.SEO_CONTENT_ROUTE
        ]
        app.run(timeout=30)
        self.assertEqual(
            app.session_state["current_page"],
            seo_navigation.SEO_CONTENT_ROUTE,
        )
        self.assertEqual(app.session_state["sidebar-open-group"], "seo")

    def test_empty_legacy_component_payload_cannot_reset_a_valid_child(self):
        app = authenticated_app(seo_navigation.SEO_PAGE_KEYS[seo_navigation.SEO_BLOG_ROUTE])
        app.session_state["navigation_client_route_pending"] = ""
        app.run(timeout=30)
        self.assertEqual(app.session_state["current_page"], seo_navigation.SEO_BLOG_ROUTE)
        self.assertNotIn("navigation_client_route_pending", app.session_state)

    def test_retry_forces_the_same_child_transaction_instead_of_overview(self):
        route = seo_navigation.SEO_TECHNICAL_ROUTE
        # Streamlit rebuilds the failing page to consume the click before
        # Retry starts a fresh navigation. Only the new attempt should succeed.
        import seo_page
        import streamlit as st
        render = seo_page.render_page

        def fail_initial_attempt(*args, **kwargs):
            if not st.session_state.get("navigation_epoch"):
                raise RuntimeError("synthetic page failure")
            return render(*args, **kwargs)

        with patch.object(seo_page, "render_page", side_effect=fail_initial_attempt):
            app = authenticated_app(seo_navigation.SEO_PAGE_KEYS[route])
            before_epoch = int(app.session_state["navigation_epoch"]) if "navigation_epoch" in app.session_state else 0
            retry = app.button(key=f"navigation-retry::{route}::{before_epoch}")
            retry.click()
            app.run(timeout=30)
        self.assertFalse(app.exception)
        self.assertFalse(any((button.key or "").startswith("navigation-retry::") for button in app.button))
        self.assertEqual(app.session_state["current_page"], route)
        self.assertEqual(query_page(app), seo_navigation.SEO_PAGE_KEYS[route])
        self.assertEqual(app.session_state["navigation_epoch"], before_epoch + 1)
        self.assertEqual(app.session_state["sidebar-open-group"], "seo")


class SharedGroupedMenuRegressionTests(unittest.TestCase):
    def test_each_group_route_is_authoritative_over_a_stale_open_parent(self):
        grouped = {
            "seo": seo_navigation.SEO_ROUTES,
            "ads": ads_navigation.ADS_ROUTES,
            "analytics": analytics_navigation.ANALYTICS_ROUTES,
            "social": (
                social_media.SOCIAL_MEDIA_ROUTE,
                social_media.AI_REELS_ROUTE,
            ),
        }
        for group, routes in grouped.items():
            for route in routes:
                self.assertEqual(
                    navigation_runtime.initial_disclosure_group(
                        route,
                        stored="social",
                        social_routes=(
                            social_media.SOCIAL_MEDIA_ROUTE,
                            social_media.AI_REELS_ROUTE,
                        ),
                        seo_routes=seo_navigation.SEO_ROUTES,
                        ads_routes=ads_navigation.ADS_ROUTES,
                        analytics_routes=analytics_navigation.ANALYTICS_ROUTES,
                    ),
                    group,
                )

    def test_grouped_rows_are_full_width_native_keyboard_buttons(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        child_start = source.index("    def child_button(")
        child_end = source.index("    _sidebar_route_button", child_start)
        child_source = source[child_start:child_end]
        self.assertIn("row.button(", child_source)
        self.assertIn("use_container_width=True", child_source)
        self.assertNotIn("st.markdown(\"<a", child_source)

    def test_component_does_not_reset_sidebar_scroll_or_mutate_native_clicks(self):
        source = (
            ROOT / "components" / "sports_cave_top_bar" / "index.html"
        ).read_text(encoding="utf-8")
        self.assertNotIn("resetInitialSidebarScroll", source)
        self.assertIn("parentWindow.setTimeout(beginAcceptedSidebarNavigation, 0)", source)
        self.assertIn('event.key === "Enter"', source)
        self.assertIn("navigationButton.click()", source)
        self.assertEqual(source.count('doc.addEventListener("click"'), 1)


if __name__ == "__main__":
    unittest.main()
