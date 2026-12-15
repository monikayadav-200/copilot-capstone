from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright
from werkzeug.serving import BaseWSGIServer, make_server

from readinglog import create_app


class StatusFilterBrowserTests(unittest.TestCase):
    readiness_timeout = 5.0
    browser_timeout_ms = 5_000

    def setUp(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        database_path = Path(temporary_directory.name) / "browser-test.sqlite3"

        app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "browser-test-secret",
                "DATABASE": str(database_path),
            }
        )
        self.store = app.extensions["reading_store"]
        self.seeded_titles = {
            "reading": "Browser Reading Book",
            "paused": "Browser Paused Book",
            "finished": "Browser Finished Book",
        }

        self.server: BaseWSGIServer = make_server("127.0.0.1", 0, app)
        self.addCleanup(self.server.server_close)
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name="status-filter-test-server",
            daemon=True,
        )
        self.addCleanup(self._stop_server)
        self.server_thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self._wait_for_server()

        self.playwright: Playwright = sync_playwright().start()
        self.addCleanup(self.playwright.stop)
        self.browser: Browser = self.playwright.chromium.launch()
        self.addCleanup(self.browser.close)
        self.context: BrowserContext = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page: Page = self.context.new_page()
        self.page.set_default_timeout(self.browser_timeout_ms)

    def _wait_for_server(self) -> None:
        deadline = time.monotonic() + self.readiness_timeout
        url = f"http://127.0.0.1:{self.server.server_port}/"
        while time.monotonic() < deadline:
            if not self.server_thread.is_alive():
                self.fail("Local Werkzeug server stopped before becoming ready.")
            try:
                with urlopen(url, timeout=0.2) as response:
                    if response.status != 200:
                        self.fail(
                            f"Local Werkzeug server readiness request returned "
                            f"HTTP {response.status}."
                        )
                    return
            except (OSError, URLError):
                threading.Event().wait(0.05)
        self.fail(
            f"Local Werkzeug server did not become ready within "
            f"{self.readiness_timeout:.1f} seconds."
        )

    def seed_shelf(self) -> None:
        for status, title in self.seeded_titles.items():
            book_id = self.store.add_book(title, "")
            if status != "reading":
                self.store.set_status(book_id, status)

    def _stop_server(self) -> None:
        if self.server_thread.is_alive():
            self.server.shutdown()
            self.server_thread.join(timeout=self.readiness_timeout)
        if self.server_thread.is_alive():
            raise RuntimeError("Local Werkzeug server thread did not stop in time.")

    def open_shelf(self, path: str = "/") -> None:
        response = self.page.goto(
            f"{self.base_url}{path}", wait_until="domcontentloaded"
        )
        self.assertIsNotNone(response, "Navigation did not receive an HTTP response.")
        self.assertEqual(response.status, 200)

    def filter_link(self, label: str):
        return (
            self.page.get_by_role(
                "navigation", name="Filter books by reading status"
            ).get_by_role("link", name=label, exact=True)
        )

    def assert_active_filter(self, label: str) -> None:
        link = self.filter_link(label)
        link.wait_for(state="visible", timeout=self.browser_timeout_ms)
        self.assertEqual(link.get_attribute("aria-current"), "page")

    def assert_visible_books(self, expected_titles: set[str]) -> None:
        headings = self.page.locator("article.book h3")
        if expected_titles:
            headings.first.wait_for(state="visible", timeout=self.browser_timeout_ms)
        actual_titles = set(headings.all_text_contents())
        self.assertEqual(actual_titles, expected_titles)

    def test_select_each_status_and_return_to_all(self) -> None:
        self.seed_shelf()
        self.open_shelf()

        for status, title in self.seeded_titles.items():
            with self.subTest(status=status):
                label = status.title()
                self.filter_link(label).click()
                self.page.wait_for_url(
                    f"**?filter={status}", timeout=self.browser_timeout_ms
                )
                self.assert_active_filter(label)
                self.assert_visible_books({title})
                for other_status, other_title in self.seeded_titles.items():
                    if other_status != status:
                        self.assertFalse(
                            self.page.get_by_role(
                                "heading", name=other_title, exact=True
                            ).count(),
                            f"{other_title} should not appear in {status} results.",
                        )

        self.filter_link("All").click()
        self.page.wait_for_url(
            lambda url: urlparse(url).path == "/" and not urlparse(url).query,
            timeout=self.browser_timeout_ms,
        )
        self.assert_active_filter("All")
        self.assert_visible_books(set(self.seeded_titles.values()))

    def test_selected_filter_and_results_persist_after_reload(self) -> None:
        self.seed_shelf()
        self.open_shelf()
        self.filter_link("Paused").click()
        self.page.wait_for_url(
            f"**?filter=paused", timeout=self.browser_timeout_ms
        )

        self.page.reload(wait_until="domcontentloaded")

        self.assertTrue(self.page.url.endswith("/?filter=paused"))
        self.assert_active_filter("Paused")
        self.assert_visible_books({self.seeded_titles["paused"]})
        self.assertEqual(
            self.page.get_by_role(
                "heading", name=self.seeded_titles["reading"], exact=True
            ).count(),
            0,
        )

    def test_empty_shelf_differs_from_no_matches_and_all_link_works(self) -> None:
        self.open_shelf()
        self.page.get_by_text(
            "Your shelf is empty. Add a book you’re looking forward to reading.",
            exact=True,
        ).wait_for(state="visible", timeout=self.browser_timeout_ms)

        nonmatching_id = self.store.add_book("Browser Nonmatching Book", "")
        self.store.set_status(nonmatching_id, "paused")
        self.open_shelf("/?filter=finished")

        self.page.get_by_text(
            "No books match this status. Choose another filter or view all books.",
            exact=True,
        ).wait_for(state="visible", timeout=self.browser_timeout_ms)
        self.assertEqual(
            self.page.get_by_text(
                "Your shelf is empty. Add a book you’re looking forward to reading.",
                exact=True,
            ).count(),
            0,
        )
        self.assert_active_filter("Finished")

        self.filter_link("All").click()
        self.page.wait_for_url(
            lambda url: urlparse(url).path == "/" and not urlparse(url).query,
            timeout=self.browser_timeout_ms,
        )
        self.assert_active_filter("All")
        self.assert_visible_books({"Browser Nonmatching Book"})


if __name__ == "__main__":
    unittest.main()
