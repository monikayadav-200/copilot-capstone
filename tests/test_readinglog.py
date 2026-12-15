import tempfile
import unittest
from datetime import date
from pathlib import Path

from readinglog import create_app
from readinglog.progress import calculate_progress
from readinglog.storage import ProgressData, ReadingEntry


class ReadingProgressTests(unittest.TestCase):
    def test_sums_today_and_week_but_excludes_older_entries(self):
        today = date(2026, 12, 18)
        data = ProgressData(
            (
                ReadingEntry(1, today, 18),
                ReadingEntry(2, today, 12),
                ReadingEntry(1, date(2026, 12, 15), 25),
                ReadingEntry(1, date(2026, 12, 6), 90),
            )
        )

        progress = calculate_progress(data, today)

        self.assertEqual(progress.daily_pages, 30)
        self.assertEqual(progress.weekly_pages, 55)
        self.assertEqual(progress.week_start, date(2026, 12, 14))


class ReadingAppTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key",
                "DATABASE": str(Path(self.temp_dir.name) / "test.sqlite3"),
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    @property
    def store(self):
        return self.app.extensions["reading_store"]

    def add_book(self, title, status="reading", total_pages=""):
        book_id = self.store.add_book(title, total_pages)
        if status != "reading":
            self.store.set_status(book_id, status)
        return book_id

    def test_home_page_shows_the_reading_shelf(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"PageTurn", response.data)
        self.assertIn(b"Your shelf is empty", response.data)
        self.assertIn(b'aria-label="Filter books by reading status"', response.data)
        self.assertIn(b'href="/" aria-current="page">All</a>', response.data)

    def test_book_lifecycle_and_daily_log(self):
        response = self.client.post(
            "/books", data={"title": "  The Long Way Home  ", "total_pages": "200"}
        )
        self.assertEqual(response.status_code, 302)
        store = self.app.extensions["reading_store"]
        book_id = store.list_books()[0].id

        self.client.post(f"/books/{book_id}/pages", data={"pages": "24"})
        book = store.list_books()[0]
        self.assertEqual(book.pages_read, 24)
        self.assertEqual(book.percent_read, 12)

        self.client.post(f"/books/{book_id}/rename", data={"title": "A New Title"})
        self.client.post(f"/books/{book_id}/status", data={"status": "paused"})
        book = store.list_books()[0]
        self.assertEqual(book.title, "A New Title")
        self.assertEqual(book.status, "paused")

        self.client.post(f"/books/{book_id}/delete")
        self.assertEqual(store.list_books(), ())

    def test_finished_book_rejects_new_reading_entries(self):
        self.client.post("/books", data={"title": "Finished", "total_pages": ""})
        store = self.app.extensions["reading_store"]
        book_id = store.list_books()[0].id
        store.set_status(book_id, "finished")

        response = self.client.post(
            f"/books/{book_id}/pages",
            data={"pages": "5"},
            follow_redirects=True,
        )

        self.assertIn(b"finished book cannot receive", response.data)
        self.assertEqual(store.list_books()[0].pages_read, 0)

    def test_paused_book_must_be_resumed_before_logging(self):
        self.client.post("/books", data={"title": "On hold", "total_pages": ""})
        store = self.app.extensions["reading_store"]
        book_id = store.list_books()[0].id
        store.set_status(book_id, "paused")

        response = self.client.post(
            f"/books/{book_id}/pages",
            data={"pages": "5"},
            follow_redirects=True,
        )

        self.assertIn(b"Resume a paused book", response.data)
        self.assertEqual(store.list_books()[0].pages_read, 0)

    def test_invalid_page_count_is_reported(self):
        self.client.post("/books", data={"title": "Book", "total_pages": ""})
        book_id = self.app.extensions["reading_store"].list_books()[0].id

        response = self.client.post(
            f"/books/{book_id}/pages", data={"pages": "0"}, follow_redirects=True
        )

        self.assertIn(b"greater than zero", response.data)
        self.assertEqual(
            self.app.extensions["reading_store"].list_books()[0].pages_read, 0
        )

    def test_unknown_book_returns_not_found(self):
        response = self.client.post("/books/999/pages", data={"pages": "4"})

        self.assertEqual(response.status_code, 404)

    def test_each_filter_shows_only_its_status_and_preserves_order(self):
        reading_first = self.add_book("Reading first")
        self.add_book("Paused", "paused")
        self.add_book("Finished", "finished")
        reading_last = self.add_book("Reading last")

        cases = (
            ("all", {"Reading first", "Paused", "Finished", "Reading last"}),
            ("reading", {"Reading first", "Reading last"}),
            ("paused", {"Paused"}),
            ("finished", {"Finished"}),
        )
        for filter_value, titles in cases:
            with self.subTest(filter=filter_value):
                path = "/" if filter_value == "all" else f"/?filter={filter_value}"
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                rendered = response.get_data(as_text=True)
                for title in {"Reading first", "Paused", "Finished", "Reading last"}:
                    self.assertEqual(f"<h3>{title}</h3>" in rendered, title in titles)
                selected = f'href="{path}" aria-current="page">'
                self.assertIn(selected, rendered)

        reading = self.client.get("/?filter=reading").get_data(as_text=True)
        self.assertLess(reading.index("Reading last"), reading.index("Reading first"))
        self.assertEqual(self.store.list_books()[0].id, reading_last)
        self.assertNotEqual(reading_first, reading_last)

    def test_valid_filtered_link_survives_refresh_and_default_is_all(self):
        self.add_book("Reading")
        self.add_book("Paused", "paused")

        self.assertIn(b"aria-current=\"page\">All</a>", self.client.get("/").data)
        for _ in range(2):
            response = self.client.get("/?filter=paused")
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Paused", response.data)
            self.assertNotIn(b"<h3>Reading</h3>", response.data)
            self.assertIn(
                b'href="/?filter=paused" aria-current="page">Paused</a>',
                response.data,
            )

    def test_invalid_get_filters_fall_back_to_all_with_notice(self):
        self.add_book("Reading")
        paths = ("/?filter=", "/?filter=unknown", "/?filter=reading&filter=paused")
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path, follow_redirects=True)
                self.assertEqual(response.request.path, "/")
                self.assertIn(b"Invalid shelf filter", response.data)
                self.assertIn(b"Reading", response.data)
                self.assertIn(b'href="/" aria-current="page">All</a>', response.data)

    def test_empty_shelf_and_no_matches_have_distinct_messages(self):
        empty = self.client.get("/?filter=finished")
        self.assertIn(b"Your shelf is empty", empty.data)
        self.assertNotIn(b"No books match this status", empty.data)

        self.add_book("Reading")
        no_match = self.client.get("/?filter=finished")
        self.assertIn(b"No books match this status", no_match.data)
        self.assertNotIn(b"Your shelf is empty", no_match.data)
        self.assertIn(b'href="/">All</a>', no_match.data)
        self.assertIn(b'href="/?filter=finished" aria-current="page"', no_match.data)

    def test_every_action_form_includes_the_active_filter(self):
        self.add_book("Reading")
        response = self.client.get("/?filter=reading")
        self.assertEqual(response.data.count(b'name="shelf_filter" value="reading"'), 5)

    def test_successful_actions_retain_filter_and_changed_books_disappear(self):
        added = self.client.post(
            "/books",
            data={"title": "New book", "total_pages": "", "shelf_filter": "paused"},
        )
        self.assertEqual(added.headers["Location"], "/?filter=paused")
        added_page = self.client.get(added.headers["Location"])
        self.assertIn(b"No books match this status", added_page.data)
        new_id = self.store.list_books()[0].id

        self.store.set_status(new_id, "reading")
        renamed = self.client.post(
            f"/books/{new_id}/rename",
            data={"title": "Renamed", "shelf_filter": "reading"},
        )
        self.assertEqual(renamed.headers["Location"], "/?filter=reading")
        logged = self.client.post(
            f"/books/{new_id}/pages",
            data={"pages": "12", "shelf_filter": "reading"},
        )
        self.assertEqual(logged.headers["Location"], "/?filter=reading")
        changed = self.client.post(
            f"/books/{new_id}/status",
            data={"status": "paused", "shelf_filter": "reading"},
        )
        self.assertEqual(changed.headers["Location"], "/?filter=reading")
        changed_page = self.client.get(changed.headers["Location"])
        self.assertIn(b"No books match this status", changed_page.data)

        deleted = self.client.post(
            f"/books/{new_id}/delete", data={"shelf_filter": "paused"}
        )
        self.assertEqual(deleted.headers["Location"], "/?filter=paused")
        deleted_page = self.client.get(deleted.headers["Location"])
        self.assertIn(b"Your shelf is empty", deleted_page.data)

    def test_validation_errors_return_to_all_and_preserve_filter_notice(self):
        book_id = self.add_book("Reading")
        cases = (
            ("/books", {"title": "", "shelf_filter": "paused"}, b"Enter a book title."),
            (
                f"/books/{book_id}/rename",
                {"title": "", "shelf_filter": "paused"},
                b"Enter a book title.",
            ),
            (
                f"/books/{book_id}/pages",
                {"pages": "0", "shelf_filter": "paused"},
                b"greater than zero",
            ),
            (
                f"/books/{book_id}/status",
                {"status": "invalid", "shelf_filter": "paused"},
                b"Choose a valid book status.",
            ),
        )
        for path, data, message in cases:
            with self.subTest(path=path):
                response = self.client.post(path, data=data)
                self.assertEqual(response.headers["Location"], "/")
                page = self.client.get(response.headers["Location"])
                self.assertEqual(page.status_code, 200)
                followed = self.client.post(path, data=data, follow_redirects=True)
                self.assertIn(message, followed.data)
                self.assertIn(b"aria-current=\"page\">All</a>", followed.data)

        both_errors = self.client.post(
            f"/books/{book_id}/pages",
            data={"pages": "0", "shelf_filter": "not-a-filter"},
            follow_redirects=True,
        )
        self.assertIn(b"Invalid shelf filter", both_errors.data)
        self.assertIn(b"greater than zero", both_errors.data)

    def test_missing_post_filter_defaults_to_all_and_invalid_context_is_safe(self):
        self.client.post("/books", data={"title": "No filter context"})
        book_id = self.store.list_books()[0].id

        legacy = self.client.post(
            f"/books/{book_id}/rename", data={"title": "Legacy client"}
        )
        self.assertEqual(legacy.headers["Location"], "/")

        invalid = self.client.post(
            f"/books/{book_id}/rename",
            data={"title": "Updated", "shelf_filter": "unknown"},
            follow_redirects=True,
        )
        self.assertIn(b"Invalid shelf filter", invalid.data)
        self.assertIn(b"Updated", invalid.data)
        self.assertIn(b'aria-current="page">All</a>', invalid.data)

        repeated = self.client.post(
            "/books",
            data={"title": "Repeated", "shelf_filter": ["reading", "paused"]},
            follow_redirects=True,
        )
        self.assertIn(b"Invalid shelf filter", repeated.data)
        self.assertIn(b"Repeated", repeated.data)
        self.assertIn(b'aria-current="page">All</a>', repeated.data)

    def test_missing_books_still_return_404_for_each_book_action(self):
        responses = (
            self.client.post("/books/999/rename", data={"title": "Valid"}),
            self.client.post("/books/999/pages", data={"pages": "2"}),
            self.client.post("/books/999/status", data={"status": "paused"}),
            self.client.post("/books/999/delete"),
        )
        self.assertEqual([response.status_code for response in responses], [404] * 4)

    def test_filtering_does_not_change_books_or_global_progress_totals(self):
        reading_id = self.add_book("Reading")
        paused_id = self.add_book("Paused")
        self.store.log_pages(reading_id, "7", date.today())
        self.store.log_pages(paused_id, "11", date.today())
        self.store.set_status(paused_id, "paused")
        books_before = self.store.list_books()
        entries_before = self.store.progress_data().entries

        all_page = self.client.get("/")
        filtered_page = self.client.get("/?filter=reading")
        self.assertIn(b"Pages today", filtered_page.data)
        self.assertIn(b">18</strong>", filtered_page.data)
        self.assertIn(b">18</strong>", all_page.data)
        self.assertEqual(self.store.list_books(), books_before)
        self.assertEqual(self.store.progress_data().entries, entries_before)

    def test_removing_last_matching_book_keeps_no_matches_state(self):
        reading_id = self.add_book("Only reading book")
        self.add_book("Paused", "paused")

        changed = self.client.post(
            f"/books/{reading_id}/status",
            data={"status": "paused", "shelf_filter": "reading"},
            follow_redirects=True,
        )
        self.assertIn(b"No books match this status", changed.data)
        self.assertIn(b"Paused", changed.data)
        self.assertNotIn(b"<h3>Only reading book</h3>", changed.data)

        self.store.set_status(reading_id, "reading")
        deleted = self.client.post(
            f"/books/{reading_id}/delete",
            data={"shelf_filter": "reading"},
            follow_redirects=True,
        )
        self.assertIn(b"No books match this status", deleted.data)
        self.assertNotIn(b"Your shelf is empty", deleted.data)

    def test_filter_navigation_has_native_keyboard_links_labels_and_focus_style(self):
        response = self.client.get("/")
        page = response.get_data(as_text=True)
        self.assertIn(
            '<nav class="shelf-filters" aria-label="Filter books by reading status">',
            page,
        )
        for label in ("All", "Reading", "Paused", "Finished"):
            self.assertIn(f">{label}</a>", page)
        self.assertIn("a:focus-visible", page)
        self.assertIn("outline: 3px solid", page)


if __name__ == "__main__":
    unittest.main()
