from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, request, url_for

from readinglog.progress import calculate_progress
from readinglog.storage import ReadingStore

SHELF_FILTERS = {"all", "reading", "paused", "finished"}


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.urandom(32),
        DATABASE=str(Path(app.instance_path) / "reading.sqlite3"),
    )
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    store = ReadingStore(app.config["DATABASE"])
    store.initialize()
    app.extensions["reading_store"] = store

    def shelf_filter_redirect(shelf_filter: str) -> str:
        if shelf_filter == "all":
            return url_for("home")
        return url_for("home", filter=shelf_filter)

    def post_shelf_filter() -> tuple[str, bool]:
        values = request.form.getlist("shelf_filter")
        if not values:
            return "all", True
        if len(values) == 1 and values[0] in SHELF_FILTERS:
            return values[0], True
        flash("Invalid shelf filter; showing all books.", "notice")
        return "all", False

    @app.get("/")
    def home():
        filters = request.args.getlist("filter")
        if filters and (len(filters) != 1 or filters[0] not in SHELF_FILTERS):
            flash("Invalid shelf filter; showing all books.", "notice")
            return redirect(url_for("home"))
        active_filter = filters[0] if filters else "all"

        today = date.today()
        all_books = store.list_books()
        books = (
            all_books
            if active_filter == "all"
            else tuple(book for book in all_books if book.status == active_filter)
        )
        progress = calculate_progress(store.progress_data(), today)
        return render_template(
            "index.html",
            books=books,
            shelf_has_books=bool(all_books),
            active_filter=active_filter,
            filter_options=(
                ("all", "All", shelf_filter_redirect("all")),
                ("reading", "Reading", shelf_filter_redirect("reading")),
                ("paused", "Paused", shelf_filter_redirect("paused")),
                ("finished", "Finished", shelf_filter_redirect("finished")),
            ),
            daily=progress.daily_pages,
            weekly=progress.weekly_pages,
            week_start=progress.week_start,
            today=today,
        )

    @app.post("/books")
    def add_book():
        active_filter, valid_filter = post_shelf_filter()
        try:
            store.add_book(
                request.form.get("title", ""),
                request.form.get("total_pages", ""),
            )
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("home"))
        else:
            flash("Book added to your shelf.", "success")
        return redirect(shelf_filter_redirect(active_filter if valid_filter else "all"))

    @app.post("/books/<int:book_id>/rename")
    def rename_book(book_id: int):
        active_filter, valid_filter = post_shelf_filter()
        try:
            found = store.rename_book(book_id, request.form.get("title", ""))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("home"))
        else:
            if not found:
                abort(404)
            flash("Book title updated.", "success")
        return redirect(shelf_filter_redirect(active_filter if valid_filter else "all"))

    @app.post("/books/<int:book_id>/pages")
    def log_pages(book_id: int):
        active_filter, valid_filter = post_shelf_filter()
        try:
            found = store.log_pages(book_id, request.form.get("pages", ""), date.today())
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("home"))
        else:
            if not found:
                abort(404)
            flash("Reading session saved.", "success")
        return redirect(shelf_filter_redirect(active_filter if valid_filter else "all"))

    @app.post("/books/<int:book_id>/status")
    def set_book_status(book_id: int):
        active_filter, valid_filter = post_shelf_filter()
        status = request.form.get("status", "")
        if status not in {"reading", "paused", "finished"}:
            flash("Choose a valid book status.", "error")
            return redirect(url_for("home"))
        if not store.set_status(book_id, status):
            abort(404)
        flash("Book status updated.", "success")
        return redirect(shelf_filter_redirect(active_filter if valid_filter else "all"))

    @app.post("/books/<int:book_id>/delete")
    def delete_book(book_id: int):
        active_filter, valid_filter = post_shelf_filter()
        if not store.delete_book(book_id):
            abort(404)
        flash("Book and its reading log deleted.", "success")
        return redirect(shelf_filter_redirect(active_filter if valid_filter else "all"))

    return app
