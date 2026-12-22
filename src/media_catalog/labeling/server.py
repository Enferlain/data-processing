"""Minimal local labeling UI (bead data-processing-w7j, data-processing-efw).

A localhost server: shows one pair at a time (served from managed storage or
provider-aware remote requests when no local copy exists), queueing signals,
verdict buttons, and relation descriptions. Labels land in ``pair_labels`` with
an append-only decision history in ``pair_label_decisions``.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from media_catalog.database import CatalogDatabase
from media_catalog.labeling.media import _detect_mime
from media_catalog.labeling.remote import RemoteMediaError, fetch_remote_media
from media_catalog.labeling.state import LabelingState


def _serve_media_routes(handler: Any, parsed: Any, state: Any, media_root: Path) -> bool:
    """The read-only media routes shared by every localhost mode:
    bounded remote media (with Range support) and managed-root local files.
    ``state`` duck-types the pair-labeling and identity-review sessions
    (``connection``, ``sankaku_media``, ``_matched_root_ids``).  Returns
    True when the request was handled."""
    if parsed.path.startswith("/remote-media/"):
        parts = parsed.path.split("/")
        if (
            len(parts) != 4
            or not parts[2].isascii()
            or not parts[2].isdecimal()
            or len(parts[2]) > 18
            or parts[3] not in {"primary", "preview"}
            or parsed.query
        ):
            handler._send(b"unknown remote media", "text/plain", 404)
            return True
        try:
            with httpx.Client() as client:
                media = fetch_remote_media(
                    state.connection,
                    int(parts[2]),
                    parts[3],
                    range_header=handler.headers.get("Range"),
                    client=client,
                    sankaku_resolver=state.sankaku_media,
                )
        except RemoteMediaError as error:
            handler._send(str(error).encode(), "text/plain", error.status)
            return True
        except Exception:
            handler._send(b"Provider media request failed", "text/plain", 502)
            return True
        handler.send_response(media.status)
        handler.send_header("Content-Type", media.content_type)
        handler.send_header("Content-Length", str(len(media.body)))
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Cache-Control", "private, max-age=60")
        if media.content_range:
            handler.send_header("Content-Range", media.content_range)
        handler.end_headers()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            handler.wfile.write(media.body)
        return True
    if parsed.path.startswith("/media/"):
        relative = unquote(parsed.path[len("/media/") :])
        target = (media_root / relative).resolve()
        if not target.is_relative_to(media_root.resolve()):
            handler._send(b"forbidden", "text/plain", 403)
            return True
        if not target.is_file():
            handler._send(b"not found", "text/plain", 404)
            return True
        try:
            total_size = target.stat().st_size
        except OSError:
            handler._send(b"not found", "text/plain", 404)
            return True
        content_type = ""
        if state._matched_root_ids:
            placeholders = ",".join("?" * len(state._matched_root_ids))
            with contextlib.suppress(sqlite3.Error):
                mime_row = state.connection.execute(
                    f"""SELECT COALESCE(a.detected_mime_type, a.mime_type)
                          FROM asset_locations al
                          JOIN assets a ON a.asset_id = al.asset_id
                         WHERE al.managed_root_id IN ({placeholders})
                           AND al.relative_path = ?
                         ORDER BY al.asset_location_id DESC
                         LIMIT 1""",
                    (*state._matched_root_ids, relative),
                ).fetchone()
                if mime_row and mime_row[0]:
                    content_type = str(mime_row[0])
        if not content_type:
            content_type = _detect_mime(None, target.name) or "application/octet-stream"

        range_header = handler.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            byte_spec = range_header[6:].strip()
            if "," in byte_spec:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{total_size}")
                handler.end_headers()
                return True
            if byte_spec.startswith("-"):
                try:
                    suffix_len = int(byte_spec[1:])
                    if suffix_len <= 0 or total_size == 0:
                        handler.send_response(416)
                        handler.send_header("Content-Range", f"bytes */{total_size}")
                        handler.end_headers()
                        return True
                    start = max(0, total_size - suffix_len)
                    end = total_size - 1
                except ValueError:
                    handler.send_response(416)
                    handler.send_header("Content-Range", f"bytes */{total_size}")
                    handler.end_headers()
                    return True
            elif "-" in byte_spec:
                parts = byte_spec.split("-", 1)
                try:
                    start = int(parts[0])
                    end = int(parts[1]) if parts[1].strip() else total_size - 1
                except ValueError:
                    handler.send_response(416)
                    handler.send_header("Content-Range", f"bytes */{total_size}")
                    handler.end_headers()
                    return True
                if start >= total_size or start < 0 or start > end:
                    handler.send_response(416)
                    handler.send_header("Content-Range", f"bytes */{total_size}")
                    handler.end_headers()
                    return True
                if end >= total_size:
                    end = total_size - 1
            else:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{total_size}")
                handler.end_headers()
                return True

            length = end - start + 1
            handler.send_response(206)
            handler.send_header("Content-Type", content_type)
            handler.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
            handler.send_header("Content-Length", str(length))
            handler.send_header("Accept-Ranges", "bytes")
            handler.end_headers()
            try:
                with target.open("rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(remaining, 64 * 1024))
                        if not chunk:
                            break
                        handler.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return True

        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(total_size))
        handler.send_header("Accept-Ranges", "bytes")
        handler.end_headers()
        try:
            with target.open("rb") as f:
                while True:
                    chunk = f.read(64 * 1024)
                    if not chunk:
                        break
                    handler.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        return True
    return False


def create_handler(state: LabelingState, media_root: Path) -> type[BaseHTTPRequestHandler]:

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            del format, args

        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if _serve_media_routes(self, parsed, state, media_root):
                return
            if parsed.path in ("/", "/next"):
                if parse_qs(parsed.query).get("skip") and state.current() is not None:
                    state.cursor += 1
                page = state.page()
                assert page is not None
                self._send(page.encode(), "text/html; charset=utf-8")
            elif parsed.path == "/queue.json":
                payload = json.dumps(
                    [
                        {
                            "post_a_id": p.post_a_id,
                            "post_b_id": p.post_b_id,
                            "queue_signal": p.queue_signal,
                            "detail": p.detail,
                            "prior_note": p.prior_note,
                        }
                        for p in state.queue
                    ]
                ).encode()
                self._send(payload, "application/json")
            else:
                self._send(b"not found", "text/plain", 404)

        def do_POST(self) -> None:
            from media_catalog.persistence.support import now as _now

            if urlparse(self.path).path != "/label":
                self._send(b"not found", "text/plain", 404)
                return

            length_header = self.headers.get("Content-Length")
            if not length_header or not length_header.isdigit():
                self._send(b"missing or invalid content length", "text/plain", 400)
                return
            length = int(length_header)
            if length <= 0 or length > 65536:
                self._send(b"request body out of bounds", "text/plain", 400)
                return

            try:
                body_raw = self.rfile.read(length)
                body = json.loads(body_raw)
                if not isinstance(body, dict):
                    raise ValueError("request body must be a JSON object")

                if "pair" not in body:
                    raise ValueError("pair field is required")
                if "verdict" not in body:
                    raise ValueError("verdict field is required")
                if "post_a_id" not in body or "post_b_id" not in body or "queue_signal" not in body:
                    raise ValueError("post_a_id, post_b_id, and queue_signal are required")

                pair_index = int(body["pair"])
                verdict = str(body["verdict"])
                note = str(body["note"])[:2000] if body.get("note") else None
                post_a_id = int(body["post_a_id"])
                post_b_id = int(body["post_b_id"])
                queue_signal = str(body["queue_signal"])

                state.record(
                    pair_index,
                    verdict,
                    note,
                    _now(),
                    expected_post_a_id=post_a_id,
                    expected_post_b_id=post_b_id,
                    expected_queue_signal=queue_signal,
                )
            except (KeyError, ValueError, json.JSONDecodeError) as error:
                with contextlib.suppress(sqlite3.Error):
                    state.connection.rollback()
                self._send(str(error).encode(), "text/plain", 400)
                return
            except sqlite3.Error as error:
                with contextlib.suppress(sqlite3.Error):
                    state.connection.rollback()
                self._send(f"database error: {error}".encode(), "text/plain", 500)
                return
            except Exception as error:
                with contextlib.suppress(sqlite3.Error):
                    state.connection.rollback()
                self._send(f"unexpected server error: {error}".encode(), "text/plain", 500)
                return

            self._send(b"ok", "text/plain", 200)

    return Handler


def create_server(
    catalog: Path,
    media_root: Path,
    *,
    port: int = 8765,
    host: str = "127.0.0.1",
    revisit_unsure: bool = False,
    audit: int = 0,
    seed: int = 0,
) -> tuple[HTTPServer, CatalogDatabase, LabelingState]:
    """Create the HTTPServer, CatalogDatabase, and LabelingState instances."""
    database = CatalogDatabase(catalog)
    try:
        state = LabelingState(
            database.connection,
            media_root,
            revisit_unsure=revisit_unsure,
            audit=audit,
            seed=seed,
        )
        handler_class = create_handler(state, media_root)
        server = HTTPServer((host, port), handler_class)
    except BaseException:
        database.close()
        raise
    return server, database, state


def serve(
    catalog: Path,
    media_root: Path,
    *,
    port: int = 8765,
    revisit_unsure: bool = False,
    audit: int = 0,
    seed: int = 0,
) -> None:
    server, database, _state = create_server(
        catalog,
        media_root,
        port=port,
        revisit_unsure=revisit_unsure,
        audit=audit,
        seed=seed,
    )
    print(f"labeling UI on http://127.0.0.1:{port} ({len(_state.queue)} pairs queued)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        database.close()


def create_identity_review_handler(state: Any, media_root: Path) -> type[BaseHTTPRequestHandler]:
    """Create the HTTPRequestHandler for the artist identity review mode,
    sharing only the read-only media routes with pair labeling (its queue,
    pages, and decision routes are entirely separate)."""

    class Handler(BaseHTTPRequestHandler):
        #: A browser's speculative preconnect opens sockets without ever
        #: sending a request; without a socket timeout the single-threaded
        #: server would block forever in the request readline.  Stalled
        #: connections are dropped instead of hanging the interface.
        timeout = 30

        def log_message(self, format: str, *args: object) -> None:
            del format, args

        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if _serve_media_routes(self, parsed, state, media_root):
                return
            query = parse_qs(parsed.query)
            if parsed.path in ("/", "/next"):
                # The lane and deferred view selections ride on every page
                # request as query params (the lane chips are plain links).
                state.set_view(
                    query.get("lane", [None])[0],
                    query.get("deferred", ["0"])[0] == "1",
                )
                if parsed.path == "/next":
                    state.advance(1)
                self._send(state.page().encode(), "text/html; charset=utf-8")
            elif parsed.path == "/prev":
                state.set_view(
                    query.get("lane", [None])[0],
                    query.get("deferred", ["0"])[0] == "1",
                )
                state.advance(-1)
                self._send(state.page().encode(), "text/html; charset=utf-8")
            elif parsed.path == "/goto":
                # Jump to one artist group's related proposition.  The jump
                # is explicit intent and crosses lanes (the related links
                # name their lane), so it clears any active lane/deferred
                # view rather than snapping to the nearest visible
                # proposition in it.
                raw = query.get("i", [""])[0]
                if not raw.isdigit():
                    self._send(b"invalid index", "text/plain", 400)
                    return
                state.set_view(None, False)
                state.goto(int(raw))
                self._send(state.page().encode(), "text/html; charset=utf-8")
            elif parsed.path == "/queue.json":
                # The same projection the CLI renders — grouping, flags, and
                # ordering included, nothing re-sorted.
                self._send(json.dumps(state.queue).encode(), "application/json")
            elif parsed.path == "/dossier":
                # The subject pin keeps the operator on one artist's
                # dossier across decisions recorded from that page.
                raw_subject = query.get("subject", [""])[0]
                subject_id = int(raw_subject) if raw_subject.isdigit() else None
                page = state.dossier_page(subject_id)
                if page is None:
                    self._send(b"no current proposition", "text/plain", 404)
                    return
                self._send(page.encode(), "text/html; charset=utf-8")
            else:
                self._send(b"not found", "text/plain", 404)

        def do_POST(self) -> None:
            route = urlparse(self.path).path
            if route not in ("/decide", "/bind"):
                self._send(b"not found", "text/plain", 404)
                return
            length_header = self.headers.get("Content-Length")
            if not length_header or not length_header.isdigit():
                self._send(b"missing or invalid content length", "text/plain", 400)
                return
            length = int(length_header)
            if length <= 0 or length > 65536:
                self._send(b"request body out of bounds", "text/plain", 400)
                return
            try:
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("request body must be a JSON object")
                if route == "/bind":
                    for field in ("reference_id", "account_id"):
                        if field not in body:
                            raise ValueError(f"{field} field is required")
                    note = str(body["note"])[:2000] if body.get("note") else None
                    result = state.bind(int(body["reference_id"]), int(body["account_id"]), note)
                else:
                    for field in ("proposition", "decision", "match_refs"):
                        if field not in body:
                            raise ValueError(f"{field} field is required")
                    note = str(body["note"])[:2000] if body.get("note") else None
                    result = state.record(
                        int(body["proposition"]),
                        str(body["decision"]),
                        note,
                        expected_match_refs=[str(ref) for ref in body["match_refs"]],
                    )
            except (KeyError, ValueError, json.JSONDecodeError) as error:
                with contextlib.suppress(sqlite3.Error):
                    state.connection.rollback()
                self._send(str(error).encode(), "text/plain", 400)
                return
            except sqlite3.Error as error:
                with contextlib.suppress(sqlite3.Error):
                    state.connection.rollback()
                self._send(f"database error: {error}".encode(), "text/plain", 500)
                return
            except Exception as error:
                with contextlib.suppress(sqlite3.Error):
                    state.connection.rollback()
                self._send(f"unexpected server error: {error}".encode(), "text/plain", 500)
                return
            if route == "/bind":
                # The reviewed bind landed: the reference resolved, its
                # pending candidates retargeted, and the queue refreshed with
                # the cursor on the same proposition (now an account target).
                self._send(json.dumps(result).encode(), "application/json")
                return
            failures = [row for row in result["results"] if not row["ok"]]
            if failures:
                # Rows that succeeded are recorded (the ledger stays
                # per-row truthful); the failure is named and the
                # remaining rows were skipped.
                detail = "; ".join(f"{row['match_ref']}: {row['error']}" for row in failures)
                message = f"decision rejected — {detail} (remaining rows skipped)"
                self._send(message.encode(), "text/plain", 409)
                return
            self._send(json.dumps(result).encode(), "application/json")

    return Handler


def create_identity_review_server(
    catalog: Path,
    media_root: Path,
    *,
    port: int = 8791,
    host: str = "127.0.0.1",
) -> tuple[HTTPServer, CatalogDatabase, Any]:
    """Create the identity review HTTPServer, CatalogDatabase, and
    IdentityReviewState instances."""
    from media_catalog.labeling.identity_review import IdentityReviewState

    database = CatalogDatabase(catalog)
    try:
        state = IdentityReviewState(database, media_root)
        handler_class = create_identity_review_handler(state, media_root)
        server = HTTPServer((host, port), handler_class)
    except BaseException:
        database.close()
        raise
    return server, database, state


def serve_identity_review(catalog: Path, media_root: Path, *, port: int = 8791) -> None:
    """Serve the artist identity review interface until interrupted."""
    server, database, state = create_identity_review_server(catalog, media_root, port=port)
    propositions = state.queue["totals"]["propositions"]
    print(
        f"artist identity review UI on http://127.0.0.1:{port} ({propositions} propositions queued)"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        database.close()
