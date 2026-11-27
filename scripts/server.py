#!/usr/bin/env python3
"""Minimal dev server for the tile puzzle web app.

Serves:
- /data/* and /solves/* from repo root
- everything else from /web (so / maps to /web/index.html)
"""

from __future__ import annotations

import gzip
import json
import os
from datetime import date, datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
TOOLS_WEB = ROOT / "tools" / "web"
SCRIPTS = ROOT / "scripts"
# Default 8081 avoids Docker Desktop binding host port 3000 (docker-compose web service).
PORT = int(os.environ.get("PORT", "8081"))
# Proxy /auth/* to PHP auth. In Docker Compose, set AUTH_UPSTREAM=http://php-auth.
# On the host (python scripts/server.py), auth is published on AUTH_PORT (default 8090).
_AUTH_HOST_PORT = os.environ.get("AUTH_PORT", "8090")
AUTH_UPSTREAM = os.environ.get(
    "AUTH_UPSTREAM",
    f"http://127.0.0.1:{_AUTH_HOST_PORT}",
).rstrip("/")
_AUTH_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
_AUTH_FORWARD_REQUEST_HEADERS = frozenset({"content-type", "cookie", "accept"})
SUBLEVEL_LAYOUT_PATH = ROOT / "data" / "sublevel_icon_layout.json"
DISCOVERY_LAYOUT_PATH = ROOT / "data" / "discovery_record_layout.json"
MENU_LAYOUT_PATH = ROOT / "data" / "menu_layout.json"
BOTTOM_NAV_LAYOUT_PATH = ROOT / "data" / "bottom_nav_layout.json"
PREVIEW_LAYOUT_PATH = ROOT / "data" / "preview_layout.json"
PREVIEW_V2_LAYOUT_PATH = ROOT / "data" / "preview_v2_layout.json"
HINT_V2_LAYOUT_PATH = ROOT / "data" / "hint_v2_layout.json"
USER_DATA_V2_LAYOUT_PATH = ROOT / "data" / "user_data_v2_layout.json"
GAME_DATA_V2_LAYOUT_PATH = ROOT / "data" / "game_data_v2_layout.json"
INFO_DATA_V2_LAYOUT_PATH = ROOT / "data" / "info_data_v2_layout.json"
TIMER_DATA_V2_LAYOUT_PATH = ROOT / "data" / "timer_data_v2_layout.json"
STUCK_REVEAL_LAYOUT_PATH = ROOT / "data" / "stuck_reveal_layout.json"
PUZZLE_INFO_LAYOUT_PATH = ROOT / "data" / "puzzle_info_layout.json"
HINT_RULES_LAYOUT_PATH = ROOT / "data" / "hint_rules_layout.json"
CARTOGRAPHERS_JOURNAL_LAYOUT_PATH = ROOT / "data" / "cartographers_journal_layout.json"
JOURNAL_LAYOUT_PATH = ROOT / "data" / "journal_layout.json"
RECORDS_LAYOUT_PATH = ROOT / "data" / "records_layout.json"
TILEBAG_LAYOUT_PATH = ROOT / "data" / "tilebag_layout.json"
TILEBAG_V2_LAYOUT_PATH = ROOT / "data" / "tilebag_v2_layout.json"
RANDOM_POPUP_LAYOUT_PATH = ROOT / "data" / "random_popup_layout.json"
GUEST_LOGIN_REQUIRED_LAYOUT_PATH = ROOT / "data" / "guest_login_required_layout.json"
USE_HINT_LAYOUT_PATH = ROOT / "data" / "use_hint_layout.json"
USE_HINT_START_LAYOUT_PATH = ROOT / "data" / "use_hint_start_layout.json"
RESET_HINT_TILES_LAYOUT_PATH = ROOT / "data" / "reset_hint_tiles_layout.json"
WATER_RIPPLE_LAYOUT_PATH = ROOT / "data" / "water_ripple_layout.json"
REVISIT_LAYOUT_PATH = ROOT / "data" / "revisit_layout.json"
LOAD_SCREEN_LAYOUT_PATH = ROOT / "data" / "load_screen_layout.json"
AUTH_SCREEN_LAYOUT_PATH = ROOT / "data" / "auth_screen_layout.json"
AUTH_ERROR_LAYOUT_PATH = ROOT / "data" / "auth_error_layout.json"
FORGOT_PASSWORD_LAYOUT_PATH = ROOT / "data" / "forgot_password_layout.json"
RANK_AWARD_LAYOUT_PATH = ROOT / "data" / "rank_award_layout.json"
RANK_BADGE_V2_LAYOUT_PATH = ROOT / "data" / "rank_badge_v2_layout.json"
CHALLENGE_BEGIN_LAYOUT_PATH = ROOT / "data" / "challenge_begin_layout.json"
MAIN_SCREEN_V2_LAYOUT_PATH = ROOT / "data" / "main_screen_v2_layout.json"
LAYOUT_KEYS = ("h", "nudgeX", "nudgeY", "wScale")
DISCOVERY_TEXT_KEYS = ("x", "y", "nudgeX", "nudgeY", "fontScale")
DISCOVERY_BTN_KEYS = ("x", "y", "nudgeX", "nudgeY", "w", "h", "wScale", "hScale")
DISCOVERY_COPY_KEYS = ("duplicateNote", "duplicateTitle")
DISCOVERY_ITEM_KEYS = (
    "solutionTotal",
    "note",
    "puzzleId",
    "solutionFound",
    "time",
    "tokens",
    "btnContinue",
    "btnAdvance",
    "btnViewFound",
    "btnBook",
)


import sys

sys.path.insert(0, str(SCRIPTS))
from lib.adventure_path_build import (  # noqa: E402
    load_adventure_path_from_json,
    load_adventure_path_from_mysql,
)
from lib.level_catalog import lookup_level  # noqa: E402
from lib.progress_store import (  # noqa: E402
    adventure_leaderboard,
    all_time_best_daily,
    daily_challenge_for_date,
    daily_leaderboard_for_date,
    merge_progress,
    migrate_progress,
    progress_response,
    record_solve,
    start_daily_attempt,
    submit_daily_leaderboard_result,
    mark_example_route_viewed,
    example_route_status,
    level_hint_spend_count,
)
from lib.session_auth import verify_session_cookie  # noqa: E402
from lib.system_info import (  # noqa: E402
    load_system_info_from_json,
    load_system_info_from_mysql,
)


def adventure_path_api_response() -> tuple[int, dict]:
    path = load_adventure_path_from_mysql(ROOT)
    if path and path.get("flat"):
        return 200, {"ok": True, "source": "mysql", "path": path}

    path = load_adventure_path_from_json(ROOT)
    if path and path.get("flat"):
        return 200, {"ok": True, "source": "json", "path": path}

    return 200, {
        "ok": False,
        "error": "Adventure path not available",
        "hint": "Add data/adventure_path.json or configure MySQL / run import-adventure-map.py",
    }


# Adventure path is ~2MB and was rebuilt from MySQL on every request (no gzip).
# Cache encoded bodies in-process; weekly soft restart clears them.
_adventure_path_bodies: dict[str, bytes] | None = None


def clear_adventure_path_cache() -> None:
    global _adventure_path_bodies
    _adventure_path_bodies = None


def adventure_path_response_bodies() -> tuple[bytes, bytes]:
    """Return (raw_json_bytes, gzip_bytes) for GET /api/adventure/path."""
    global _adventure_path_bodies
    if _adventure_path_bodies is not None:
        return _adventure_path_bodies["raw"], _adventure_path_bodies["gzip"]

    status, payload = adventure_path_api_response()
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    gz = gzip.compress(raw, compresslevel=6) if status == 200 else raw
    _adventure_path_bodies = {"raw": raw, "gzip": gz}
    return raw, gz


def system_info_api_response() -> tuple[int, dict]:
    info = load_system_info_from_mysql(ROOT)
    if info:
        try:
            from lib.system_stats import refresh_system_stats

            stats = (info.get("stats") or {}) if isinstance(info, dict) else {}
            # Force recompute when player counters are empty (old cache never wrote them).
            force = (
                int(stats.get("totalPlaySeconds") or 0) <= 0
                or int(stats.get("registeredUsers") or 0) <= 0
            )
            refreshed = refresh_system_stats(force=force, max_age_seconds=3600)
            if refreshed:
                info = load_system_info_from_mysql(ROOT) or info
        except Exception:
            pass
        return 200, {"ok": True, "source": "mysql", "info": info}

    info = load_system_info_from_json(ROOT)
    if info:
        return 200, {"ok": True, "source": "json", "info": info}

    return 200, {
        "ok": False,
        "error": "System info not available",
        "hint": "Add data/system_info.json or seed the system_info MySQL table",
    }


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        req = unquote(parsed.path)

        # Production entry — guest welcome (legacy sandbox at /sandbox.html)
        if req in ("", "/"):
            target = WEB / "index.html"
        # Repo-root data consumed by app fetch() calls
        elif req.startswith("/data/") or req.startswith("/solves/"):
            target = ROOT / req.lstrip("/")
        # Shared artwork + tile PNGs live in /img at repo root
        elif req.startswith("/img/"):
            rel = req[len("/img/") :]
            target = ROOT / "img" / rel
            if not target.exists():
                target = ROOT / "img" / "Stuff" / rel
            if not target.exists():
                target = WEB / "img" / rel
        elif req.startswith("/audio/"):
            target = ROOT / "audio" / req[len("/audio/") :]
        elif req.startswith("/tools/"):
            target = TOOLS_WEB / req[len("/tools/") :]
        # Frontend assets as if /web were web root
        else:
            rel = req.lstrip("/")
            target = WEB / rel
            # Dev tuners moved to tools/web/ (Phase 4) — keep legacy URLs working
            if not target.exists() and rel and (TOOLS_WEB / rel).exists():
                target = TOOLS_WEB / rel

        # Fall back to web index for unknown app paths only (never for assets or APIs).
        if (
            not target.exists()
            and not req.startswith("/data/")
            and not req.startswith("/solves/")
            and not req.startswith("/img/")
            and not req.startswith("/audio/")
            and not req.startswith("/tools/")
            and not req.startswith("/api/")
        ):
            target = WEB / "index.html"

        return str(target)

    def end_headers(self) -> None:
        # Avoid stale JSON/assets while editing.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _proxy_auth_request(self, method: str) -> bool:
        parsed = urlparse(self.path)
        req_path = unquote(parsed.path)
        if not req_path.startswith("/auth/"):
            return False
        if not AUTH_UPSTREAM:
            self.send_error(503, "Auth proxy disabled (AUTH_UPSTREAM not set)")
            return True

        upstream_path = req_path[len("/auth") :] or "/"
        if parsed.query:
            upstream_path += "?" + parsed.query
        url = AUTH_UPSTREAM + upstream_path

        length = int(self.headers.get("Content-Length", "0") or "0")
        body = (
            self.rfile.read(length)
            if length > 0 and method in ("POST", "PUT", "PATCH")
            else None
        )

        headers = {
            key: val
            for key, val in self.headers.items()
            if key.lower() in _AUTH_FORWARD_REQUEST_HEADERS
        }

        req = Request(url, data=body, headers=headers, method=method)
        try:
            with urlopen(req, timeout=30) as resp:
                self.send_response(resp.status)
                for key in resp.headers:
                    if key.lower() in _AUTH_HOP_BY_HOP:
                        continue
                    self.send_header(key, resp.headers[key])
                self.end_headers()
                self.wfile.write(resp.read())
        except HTTPError as exc:
            self.send_response(exc.code)
            for key in exc.headers:
                if key.lower() in _AUTH_HOP_BY_HOP:
                    continue
                self.send_header(key, exc.headers[key])
            self.end_headers()
            err_body = exc.read()
            if err_body:
                self.wfile.write(err_body)
        except URLError as exc:
            self.send_error(
                502,
                f"Auth service unavailable ({exc.reason}). "
                f"Start auth: docker compose up -d mysql php-auth "
                f"(then ensure {AUTH_UPSTREAM} responds).",
            )
        return True

    def _send_gzip_file(self, file_path: Path) -> bool:
        if not file_path.is_file():
            return False
        accept = self.headers.get("Accept-Encoding", "")
        if "gzip" not in accept.lower():
            return False
        try:
            raw = file_path.read_bytes()
        except OSError:
            return False
        if len(raw) < 2048:
            return False
        body = gzip.compress(raw, compresslevel=6)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        self.wfile.write(body)
        return True

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict | None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            self._send_json(400, {"ok": False, "error": "Empty body"})
            return None
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"ok": False, "error": "Invalid JSON"})
            return None
        if not isinstance(payload, dict):
            self._send_json(400, {"ok": False, "error": "Body must be a JSON object"})
            return None
        return payload

    def _require_auth_user(self) -> dict | None:
        user = verify_session_cookie(self.headers.get("Cookie", ""))
        if not user or user.get("id") is None:
            self._send_json(401, {"ok": False, "error": "Authentication required"})
            return None
        return user

    def _handle_head2head_participant(self, *, create: bool) -> None:
        from lib.head2head_participants import (
            ensure_guest_participant,
            ensure_registered_participant,
            get_guest_participant,
            get_registered_participant,
        )

        user = verify_session_cookie(self.headers.get("Cookie", ""))
        if user and user.get("id") is not None:
            result = (
                ensure_registered_participant(user["id"])
                if create
                else get_registered_participant(user["id"])
            )
        else:
            if create:
                payload = self._read_json_body()
                if payload is None:
                    return
                guest_code = payload.get("guestCode") or payload.get("guest_code")
            else:
                guest_code = (parse_qs(urlparse(self.path).query or "").get("guestCode") or [""])[0]
                if not guest_code:
                    guest_code = (parse_qs(urlparse(self.path).query or "").get("guest_code") or [""])[0]
            result = (
                ensure_guest_participant(guest_code)
                if create
                else get_guest_participant(guest_code)
            )
        if result.get("ok"):
            status = 200
        elif result.get("error") == "not-found":
            status = 404
        elif result.get("error") == "db-unavailable":
            status = 503
        else:
            status = 400
        self._send_json(status, result)

    def _handle_get_progress(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        self._send_json(200, progress_response(ROOT, user["id"]))

    def _handle_post_example_route(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        payload = self._read_json_body()
        if payload is None:
            return
        level_id = str(payload.get("levelId") or "").strip()
        placements = payload.get("placements")
        if placements is not None and not isinstance(placements, list):
            self._send_json(400, {"ok": False, "error": "placements must be an array"})
            return
        result = mark_example_route_viewed(
            ROOT,
            user["id"],
            level_id,
            placements if isinstance(placements, list) else None,
        )
        status = 200 if result.get("ok") else 400
        self._send_json(status, result)

    def _handle_post_progress_solve(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        payload = self._read_json_body()
        if payload is None:
            return
        level_id = str(payload.get("levelId") or "").strip()
        placements = payload.get("placements")
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        check = payload.get("check") if isinstance(payload.get("check"), dict) else {}
        if check:
            meta = {**meta, "check": check}
        if not isinstance(placements, list):
            self._send_json(400, {"ok": False, "error": "placements must be an array"})
            return
        result = record_solve(ROOT, user["id"], level_id, placements, meta)
        status = 200 if result.get("ok") else 400
        self._send_json(status, result)

    def _handle_post_daily_attempt_start(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        payload = self._read_json_body()
        if payload is None:
            return
        challenge_date = str(payload.get("challengeDate") or "").strip()
        level_id = str(payload.get("levelId") or "").strip()
        result = start_daily_attempt(user["id"], challenge_date, level_id)
        status = 200 if result.get("ok") else 400
        self._send_json(status, result)

    def _handle_post_daily_leaderboard_submit(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        payload = self._read_json_body()
        if payload is None:
            return
        challenge_date = str(payload.get("challengeDate") or "").strip()
        level_id = str(payload.get("levelId") or "").strip()
        try:
            completion_time_seconds = int(
                payload.get("completionTimeSeconds")
                or payload.get("elapsedSec")
                or 0
            )
        except (TypeError, ValueError):
            completion_time_seconds = 0
        try:
            hints_used_count = int(payload.get("hintsUsedCount") or 0)
        except (TypeError, ValueError):
            hints_used_count = 0
        try:
            move_count = int(payload.get("moveCount") or payload.get("moves") or 0)
        except (TypeError, ValueError):
            move_count = 0
        solution_id = payload.get("solutionId")
        solution_index = payload.get("solutionIndex")
        result = submit_daily_leaderboard_result(
            user["id"],
            challenge_date=challenge_date,
            level_id=level_id,
            completion_time_seconds=completion_time_seconds,
            hints_used_count=hints_used_count,
            move_count=move_count,
            solution_id=solution_id if solution_id is not None else None,
            solution_index=solution_index if solution_index is not None else None,
        )
        status = 200 if result.get("ok") else 400
        self._send_json(status, result)

    def _handle_post_progress_migrate(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        payload = self._read_json_body()
        if payload is None:
            return
        data = payload.get("data")
        if data is None:
            data = payload
        result = migrate_progress(ROOT, user["id"], data)
        status = 200 if result.get("ok") else 409 if result.get("skipped") else 400
        self._send_json(status, result)

    def _handle_post_progress_merge(self) -> None:
        user = self._require_auth_user()
        if not user:
            return
        payload = self._read_json_body()
        if payload is None:
            return
        data = payload.get("data")
        if data is None:
            data = payload
        if not isinstance(data, dict):
            self._send_json(400, {"ok": False, "error": "data must be an object"})
            return
        result = merge_progress(ROOT, user["id"], data)
        status = 200 if result.get("ok") else 400
        self._send_json(status, result)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        req_path = unquote(parsed.path)
        if req_path.startswith("/auth/"):
            if self._proxy_auth_request("GET"):
                return
        if req_path.startswith(("/data/", "/solves/")) and req_path.endswith(".json"):
            if self._send_gzip_file(Path(self.translate_path(req_path))):
                return
        if parsed.path == "/api/adventure/path":
            raw, gz = adventure_path_response_bodies()
            accept = self.headers.get("Accept-Encoding", "")
            use_gzip = "gzip" in accept.lower() and len(gz) < len(raw)
            body = gz if use_gzip else raw
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            if use_gzip:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            # Path changes only on map import — allow short browser/CDN reuse.
            self.send_header("Cache-Control", "public, max-age=300")
            # Bypass Handler.end_headers no-store for this payload.
            SimpleHTTPRequestHandler.end_headers(self)
            self.wfile.write(body)
            return
        if req_path.startswith("/api/level/"):
            level_id = req_path[len("/api/level/") :].strip("/")
            level = lookup_level(ROOT, level_id) if level_id else None
            if not level:
                self._send_json(404, {"ok": False, "error": "Level not found"})
                return
            self._send_json(200, {"ok": True, "level": level})
            return
        if parsed.path == "/api/system-info":
            status, payload = system_info_api_response()
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/progress/hint-use":
            qs = parse_qs(parsed.query or "")
            level_id = str((qs.get("levelId") or [""])[0] or "").strip()
            user = self._require_auth_user()
            if not user:
                return
            spent = level_hint_spend_count(user["id"], level_id)
            self._send_json(200, {
                "ok": True,
                "levelId": level_id,
                "hintsUsedCount": spent,
                "hintsUsed": spent > 0,
            })
            return
        if parsed.path == "/api/progress/example-route":
            qs = parse_qs(parsed.query or "")
            level_id = str((qs.get("levelId") or [""])[0] or "").strip()
            user = self._require_auth_user()
            if not user:
                return
            self._send_json(200, example_route_status(user["id"], level_id))
            return
        if parsed.path == "/api/head2head/participant":
            self._handle_head2head_participant(create=False)
            return
        if parsed.path == "/api/progress":
            self._handle_get_progress()
            return
        if parsed.path == "/api/daily-challenge":
            qs = parse_qs(parsed.query or "")
            date_raw = (qs.get("date") or [""])[0].strip()
            if not date_raw:
                # Prefer client-local date; UTC midnight can disagree with the player.
                date_raw = date.today().isoformat()
            self._send_json(200, daily_challenge_for_date(date_raw))
            return
        if parsed.path == "/api/daily-leaderboard/best":
            self._send_json(200, all_time_best_daily(ROOT))
            return
        if parsed.path == "/api/daily-leaderboard":
            qs = parse_qs(parsed.query or "")
            date_raw = (qs.get("date") or [""])[0].strip()
            if not date_raw:
                date_raw = date.today().isoformat()
            self._send_json(200, daily_leaderboard_for_date(ROOT, date_raw))
            return
        if parsed.path == "/api/adventure-leaderboard":
            self._send_json(200, adventure_leaderboard(ROOT))
            return
        if parsed.path == "/api/dev/save-sublevel-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/sublevel_icon_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-discovery-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/discovery_record_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-menu-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/menu_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-bottom-nav-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/bottom_nav_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-preview-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/preview_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-preview-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/preview_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-hint-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/hint_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-user-data-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/user_data_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-game-data-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/game_data_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-info-data-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/info_data_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-timer-data-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/timer_data_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-stuck-reveal-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/stuck_reveal_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-puzzle-info-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/puzzle_info_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-hint-rules-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/hint_rules_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-cartographers-journal-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/cartographers_journal_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-journal-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/journal_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-records-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/records_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-tilebag-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/tilebag_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-tilebag-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/tilebag_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-random-popup-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/random_popup_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-guest-login-required-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/guest_login_required_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-use-hint-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/use_hint_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-use-hint-start-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/use_hint_start_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-reset-hint-tiles-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/reset_hint_tiles_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-water-ripple-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/water_ripple_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-revisit-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/revisit_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-load-screen-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/load_screen_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-auth-screen-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/auth_screen_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-auth-error-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/auth_error_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-forgot-password-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/forgot_password_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-rank-award-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/rank_award_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-rank-badge-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/rank_badge_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-challenge-begin-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/challenge_begin_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/dev/save-main-screen-v2-layout":
            body = json.dumps(
                {"ok": True, "writable": True, "path": "data/main_screen_v2_layout.json"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/auth/"):
            if self._proxy_auth_request("POST"):
                return
        if parsed.path == "/api/guest/event":
            self._log_guest_event(parsed)
            return
        if parsed.path == "/api/progress/example-route":
            self._handle_post_example_route()
            return
        if parsed.path == "/api/head2head/participant":
            self._handle_head2head_participant(create=True)
            return
        if parsed.path == "/api/progress/solve":
            self._handle_post_progress_solve()
            return
        if parsed.path == "/api/daily-attempt/start":
            self._handle_post_daily_attempt_start()
            return
        if parsed.path == "/api/daily-leaderboard/submit":
            self._handle_post_daily_leaderboard_submit()
            return
        if parsed.path == "/api/progress/migrate":
            self._handle_post_progress_migrate()
            return
        if parsed.path == "/api/progress/merge":
            self._handle_post_progress_merge()
            return
        if parsed.path == "/api/dev/save-sublevel-layout":
            self._save_json_layout(parsed, SUBLEVEL_LAYOUT_PATH, validate_sublevel_layout)
            return
        if parsed.path == "/api/dev/save-discovery-layout":
            self._save_json_layout(parsed, DISCOVERY_LAYOUT_PATH, validate_discovery_layout)
            return
        if parsed.path == "/api/dev/save-menu-layout":
            self._save_json_layout(parsed, MENU_LAYOUT_PATH, validate_menu_layout)
            return
        if parsed.path == "/api/dev/save-bottom-nav-layout":
            self._save_json_layout(parsed, BOTTOM_NAV_LAYOUT_PATH, validate_bottom_nav_layout)
            return
        if parsed.path == "/api/dev/save-preview-layout":
            self._save_json_layout(parsed, PREVIEW_LAYOUT_PATH, validate_preview_layout)
            return
        if parsed.path == "/api/dev/save-preview-v2-layout":
            self._save_json_layout(parsed, PREVIEW_V2_LAYOUT_PATH, validate_preview_v2_layout)
            return
        if parsed.path == "/api/dev/save-hint-v2-layout":
            self._save_json_layout(parsed, HINT_V2_LAYOUT_PATH, validate_hint_v2_layout)
            return
        if parsed.path == "/api/dev/save-user-data-v2-layout":
            self._save_json_layout(parsed, USER_DATA_V2_LAYOUT_PATH, validate_preview_v2_data_sublayout)
            return
        if parsed.path == "/api/dev/save-game-data-v2-layout":
            self._save_json_layout(parsed, GAME_DATA_V2_LAYOUT_PATH, validate_preview_v2_data_sublayout)
            return
        if parsed.path == "/api/dev/save-info-data-v2-layout":
            self._save_json_layout(parsed, INFO_DATA_V2_LAYOUT_PATH, validate_preview_v2_data_sublayout)
            return
        if parsed.path == "/api/dev/save-timer-data-v2-layout":
            self._save_json_layout(parsed, TIMER_DATA_V2_LAYOUT_PATH, validate_preview_v2_data_sublayout)
            return
        if parsed.path == "/api/dev/save-stuck-reveal-layout":
            self._save_json_layout(parsed, STUCK_REVEAL_LAYOUT_PATH, validate_stuck_reveal_layout)
            return
        if parsed.path == "/api/dev/save-puzzle-info-layout":
            self._save_json_layout(parsed, PUZZLE_INFO_LAYOUT_PATH, validate_puzzle_info_layout)
            return
        if parsed.path == "/api/dev/save-hint-rules-layout":
            self._save_json_layout(parsed, HINT_RULES_LAYOUT_PATH, validate_hint_rules_layout)
            return
        if parsed.path == "/api/dev/save-cartographers-journal-layout":
            self._save_json_layout(parsed, CARTOGRAPHERS_JOURNAL_LAYOUT_PATH, validate_cartographers_journal_layout)
            return
        if parsed.path == "/api/dev/save-journal-layout":
            self._save_json_layout(parsed, JOURNAL_LAYOUT_PATH, validate_journal_layout)
            return
        if parsed.path == "/api/dev/save-records-layout":
            self._save_json_layout(parsed, RECORDS_LAYOUT_PATH, validate_records_layout)
            return
        if parsed.path == "/api/dev/save-tilebag-layout":
            self._save_json_layout(parsed, TILEBAG_LAYOUT_PATH, validate_tilebag_layout)
            return
        if parsed.path == "/api/dev/save-tilebag-v2-layout":
            self._save_json_layout(parsed, TILEBAG_V2_LAYOUT_PATH, validate_tilebag_v2_layout)
            return
        if parsed.path == "/api/dev/save-random-popup-layout":
            self._save_json_layout(parsed, RANDOM_POPUP_LAYOUT_PATH, validate_random_popup_layout)
            return
        if parsed.path == "/api/dev/save-guest-login-required-layout":
            self._save_json_layout(
                parsed, GUEST_LOGIN_REQUIRED_LAYOUT_PATH, validate_guest_login_required_layout
            )
            return
        if parsed.path == "/api/dev/save-use-hint-layout":
            self._save_json_layout(parsed, USE_HINT_LAYOUT_PATH, validate_use_hint_layout)
            return
        if parsed.path == "/api/dev/save-use-hint-start-layout":
            self._save_json_layout(
                parsed, USE_HINT_START_LAYOUT_PATH, validate_use_hint_start_layout
            )
            return
        if parsed.path == "/api/dev/save-reset-hint-tiles-layout":
            self._save_json_layout(
                parsed, RESET_HINT_TILES_LAYOUT_PATH, validate_reset_hint_tiles_layout
            )
            return
        if parsed.path == "/api/dev/save-water-ripple-layout":
            self._save_json_layout(parsed, WATER_RIPPLE_LAYOUT_PATH, validate_water_ripple_layout)
            return
        if parsed.path == "/api/dev/save-revisit-layout":
            self._save_json_layout(parsed, REVISIT_LAYOUT_PATH, validate_revisit_layout)
            return
        if parsed.path == "/api/dev/save-load-screen-layout":
            self._save_json_layout(parsed, LOAD_SCREEN_LAYOUT_PATH, validate_load_screen_layout)
            return
        if parsed.path == "/api/dev/save-auth-screen-layout":
            self._save_json_layout(parsed, AUTH_SCREEN_LAYOUT_PATH, validate_auth_screen_layout)
            return
        if parsed.path == "/api/dev/save-auth-error-layout":
            self._save_json_layout(parsed, AUTH_ERROR_LAYOUT_PATH, validate_auth_error_layout)
            return
        if parsed.path == "/api/dev/save-forgot-password-layout":
            self._save_json_layout(parsed, FORGOT_PASSWORD_LAYOUT_PATH, validate_forgot_password_layout)
            return
        if parsed.path == "/api/dev/save-rank-award-layout":
            self._save_json_layout(parsed, RANK_AWARD_LAYOUT_PATH, validate_rank_award_layout)
            return
        if parsed.path == "/api/dev/save-rank-badge-v2-layout":
            self._save_json_layout(parsed, RANK_BADGE_V2_LAYOUT_PATH, validate_rank_badge_v2_layout)
            return
        if parsed.path == "/api/dev/save-challenge-begin-layout":
            self._save_json_layout(parsed, CHALLENGE_BEGIN_LAYOUT_PATH, validate_challenge_begin_layout)
            return
        if parsed.path == "/api/dev/save-main-screen-v2-layout":
            self._save_json_layout(parsed, MAIN_SCREEN_V2_LAYOUT_PATH, validate_main_screen_v2_layout)
            return
        self.send_error(404, "Not found")

    def _save_json_layout(self, parsed, path: Path, validator) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            self.send_error(400, "Empty body")
            return

        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_error(400, "Invalid JSON")
            return

        err = validator(payload)
        if err:
            body = json.dumps({"ok": False, "error": err}).encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            body = json.dumps({"ok": False, "error": f"Write failed: {exc}"}).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        rel = path.relative_to(ROOT).as_posix()
        body = json.dumps({"ok": True, "path": rel}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        print(f"Wrote {path.relative_to(ROOT)}")

    def _log_guest_event(self, parsed) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            self.send_error(400, "Empty body")
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_error(400, "Invalid JSON")
            return

        log_path = ROOT / "data" / "guest_events.jsonl"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except OSError as exc:
            self.send_error(500, f"Write failed: {exc}")
            return

        body = json.dumps({"ok": True}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def validate_sublevel_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    if "defaults" not in payload or not isinstance(payload["defaults"], dict):
        return "Missing defaults object"
    for key in LAYOUT_KEYS:
        if key not in payload["defaults"]:
            return f"defaults.{key} is required"

    levels = payload.get("levels")
    if levels is not None and not isinstance(levels, dict):
        return "levels must be an object"
    if isinstance(levels, dict):
        for cat, cat_levels in levels.items():
            if cat not in ("gld", "slvr"):
                return f"Unknown level category: {cat}"
            if not isinstance(cat_levels, dict):
                return f"levels.{cat} must be an object"
            for lvl_key, overrides in cat_levels.items():
                if not str(lvl_key).isdigit() or not (1 <= int(lvl_key) <= 15):
                    return f"Invalid sublevel key: {lvl_key}"
                if not isinstance(overrides, dict):
                    return f"levels.{cat}.{lvl_key} must be an object"
                for key in overrides:
                    if key not in LAYOUT_KEYS:
                        return f"Unknown layout key: {key}"
    return None


def validate_bottom_nav_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("plaque", "hits", "items"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    return None


def validate_preview_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
    return None


def validate_preview_v2_layout(payload: object) -> str | None:
    err = validate_preview_layout(payload)
    if err:
        return err
    frame = payload.get("frame")
    if frame is not None:
        if not isinstance(frame, dict):
            return "frame must be an object"
        for dim in ("w", "h"):
            if dim in frame and not isinstance(frame[dim], (int, float)):
                return f"frame.{dim} must be a number"
    art = payload.get("art")
    if art is not None and not isinstance(art, dict):
        return "art must be an object"
    if isinstance(art, dict) and "rendererStageWidthScale" in art:
        if not isinstance(art["rendererStageWidthScale"], (int, float)):
            return "art.rendererStageWidthScale must be a number"
    tile_in_slot = payload.get("tileInSlot")
    if tile_in_slot is not None:
        if not isinstance(tile_in_slot, dict):
            return "tileInSlot must be an object"
        for key in (
            "rot0ScaleW", "rot0ScaleH", "rot90ScaleW", "rot90ScaleH",
            "offsetX", "offsetY", "boardScale", "fitInsetX", "fitInsetY", "clampToSlot",
        ):
            if key in tile_in_slot and not isinstance(tile_in_slot[key], (int, float)):
                return f"tileInSlot.{key} must be a number"
    return None


def validate_hint_v2_layout(payload: object) -> str | None:
    err = validate_preview_layout(payload)
    if err:
        return err
    frame = payload.get("frame")
    if frame is not None:
        if not isinstance(frame, dict):
            return "frame must be an object"
        for dim in ("w", "h"):
            if dim in frame and not isinstance(frame[dim], (int, float)):
                return f"frame.{dim} must be a number"
    art = payload.get("art")
    if art is not None and not isinstance(art, dict):
        return "art must be an object"
    token_font = payload.get("tokenCountFont")
    if token_font is not None and not isinstance(token_font, str):
        return "tokenCountFont must be a string"
    return None


def validate_preview_v2_data_sublayout(payload: object) -> str | None:
    err = validate_preview_layout(payload)
    if err:
        return err
    frame = payload.get("frame")
    if frame is not None:
        if not isinstance(frame, dict):
            return "frame must be an object"
        for dim in ("w", "h"):
            if dim in frame and not isinstance(frame[dim], (int, float)):
                return f"frame.{dim} must be a number"
    return None


def validate_stuck_reveal_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("previewWidthRatio", "artW", "artH"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h", "widthScale", "heightScale", "boardScale"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "centerX" in box and not isinstance(box["centerX"], bool):
                return f"items.{key}.centerX must be a boolean"
    return None


RANDOM_POPUP_ITEM_KEYS = ("remain", "venture", "close")


def validate_random_popup_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "maxDesignWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in RANDOM_POPUP_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "hidden" in box and not isinstance(box["hidden"], bool):
                return f"items.{key}.hidden must be a boolean"
    return None


RECORDS_ITEM_KEYS = (
    "tabLeaderboard", "tabAdventure", "tabPersonalBest",
    "fieldDailyPuzzleId", "fieldDailyDate", "fieldDailyTime", "fieldMovesHeader",
    "paneTop", "paneBl", "paneBr",
    "listTop", "scrollerTop", "listBl", "scrollerBl", "listBr", "scrollerBr",
    "listRow", "listRowTop", "listRowBl", "listRowBr",
    "colRank", "colUser", "colTime",
    "colAdvRank", "colAdvUser", "colPaths", "colRankName", "colSubLevel", "colAdvTime",
    "colSize", "colPuzzle",
    "personalPane", "listPersonal", "scrollerPersonal",
    "btnBack", "btnClose",
)
RECORDS_TAB_KEYS = ("leaderboard", "adventure", "personalBest")
RECORDS_MODE_KEYS = ("leaderboard", "adventure", "personal")
RECORDS_MODE_ITEM_KEYS = (
    "paneTop", "paneBl", "paneBr",
    "listTop", "listBl", "listBr",
    "scrollerTop", "scrollerBl", "scrollerBr",
    "listRowTop", "listRowBl", "listRowBr",
)


def _validate_records_item_box(key: str, box: object, prefix: str) -> str | None:
    if not isinstance(box, dict):
        return f"{prefix} must be an object"
    for dim in ("x", "y", "w", "h", "nudgeX", "nudgeY", "fontScale", "padX", "padY", "gap", "trackScale", "pinScale"):
        if dim in box and not isinstance(box[dim], (int, float)):
            return f"{prefix}.{dim} must be a number"
    if "hidden" in box and not isinstance(box["hidden"], bool):
        return f"{prefix}.hidden must be a boolean"
    return None


def validate_records_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "maxDesignWidth", "topNudge"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    typography = payload.get("typography")
    if typography is not None and not isinstance(typography, dict):
        return "typography must be an object"
    tabs = payload.get("tabs")
    if tabs is not None and not isinstance(tabs, dict):
        return "tabs must be an object"
    if isinstance(tabs, dict):
        for key in tabs:
            if key not in RECORDS_TAB_KEYS:
                return f"Unknown tab key: {key}"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in RECORDS_ITEM_KEYS:
                return f"Unknown item key: {key}"
            err = _validate_records_item_box(key, box, f"items.{key}")
            if err:
                return err
    by_mode = payload.get("byMode")
    if by_mode is not None and not isinstance(by_mode, dict):
        return "byMode must be an object"
    if isinstance(by_mode, dict):
        for mode, mode_items in by_mode.items():
            if mode not in RECORDS_MODE_KEYS:
                return f"Unknown byMode key: {mode}"
            if not isinstance(mode_items, dict):
                return f"byMode.{mode} must be an object"
            for key, box in mode_items.items():
                if key not in RECORDS_MODE_ITEM_KEYS:
                    return f"Unknown byMode.{mode} item key: {key}"
                err = _validate_records_item_box(key, box, f"byMode.{mode}.{key}")
                if err:
                    return err
    return None


GUEST_LOGIN_REQUIRED_ITEM_KEYS = ("message", "create", "login", "cancel", "close")


def validate_guest_login_required_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "maxDesignWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
        if "baseSrc" in dialog and not isinstance(dialog["baseSrc"], str):
            return "dialog.baseSrc must be a string"
    buttons = payload.get("buttons")
    if buttons is not None and not isinstance(buttons, dict):
        return "buttons must be an object"
    if isinstance(buttons, dict):
        for key in ("create", "login", "cancel"):
            if key in buttons and not isinstance(buttons[key], str):
                return f"buttons.{key} must be a string"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in GUEST_LOGIN_REQUIRED_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h", "fontScale"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "hidden" in box and not isinstance(box["hidden"], bool):
                return f"items.{key}.hidden must be a boolean"
    return None


def validate_water_ripple_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("durationA", "durationB", "amplitudePx", "amplitudeAPx", "amplitudeBPx"):
        if key in payload and not isinstance(payload[key], (int, float)):
            return f"{key} must be a number"
    return None


USE_HINT_ITEM_KEYS = ("close", "confirm", "cost", "warn")
USE_HINT_START_ITEM_KEYS = (
    "close",
    "available",
    "random",
    "start",
    "end",
    "cancel",
    "confirm",
)


def validate_use_hint_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "maxDesignWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
        if "baseSrc" in dialog and not isinstance(dialog["baseSrc"], str):
            return "dialog.baseSrc must be a string"
    buttons = payload.get("buttons")
    if buttons is not None and not isinstance(buttons, dict):
        return "buttons must be an object"
    if isinstance(buttons, dict):
        for key in ("close", "confirm"):
            if key in buttons and not isinstance(buttons[key], str):
                return f"buttons.{key} must be a string"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in USE_HINT_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h", "fontScale"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "hidden" in box and not isinstance(box["hidden"], bool):
                return f"items.{key}.hidden must be a boolean"
    return None


def validate_use_hint_start_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayW"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
        if "baseSrc" in dialog and not isinstance(dialog["baseSrc"], str):
            return "dialog.baseSrc must be a string"
    buttons = payload.get("buttons")
    if buttons is not None and not isinstance(buttons, dict):
        return "buttons must be an object"
    if isinstance(buttons, dict):
        for key in ("close", "random", "start", "end", "cancel", "confirm"):
            if key in buttons and not isinstance(buttons[key], str):
                return f"buttons.{key} must be a string"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in USE_HINT_START_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in (
                "x", "y", "w", "h", "nudgeX", "nudgeY", "scale", "opacity",
                "padX", "fontScale",
            ):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
    return None


REVISIT_ITEM_KEYS = ("puzzleId", "solutions", "solved", "cancel", "revisit")


def validate_revisit_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
        if "fieldFontSize" in dialog and not isinstance(dialog["fieldFontSize"], str):
            return "dialog.fieldFontSize must be a string"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in REVISIT_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "fontSize" in box and not isinstance(box["fontSize"], str):
                return f"items.{key}.fontSize must be a string"
    return None


LOAD_SCREEN_ITEM_KEYS = (
    "preview",
    "guest",
    "login",
    "carouselPrev",
    "carouselNext",
    "carouselPlay",
    "carouselSlide",
)

MAIN_SCREEN_V2_ITEM_KEYS = (
    "topBar",
    "menu",
    "title",
    "infoTip",
    "board",
    "infoBar",
    "preview",
    "tilebag",
    "bottomMenuTab",
    "bottomMenuCloseTab",
    "bottomMenuPanel",
)


def validate_main_screen_v2_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    if "background" in payload and not isinstance(payload["background"], str):
        return "background must be a string"
    for key in ("backgroundWaterA", "backgroundWaterB"):
        if key in payload and not isinstance(payload[key], str):
            return f"{key} must be a string"
    art = payload.get("art")
    if art is not None:
        if not isinstance(art, dict):
            return "art must be an object"
        if "src" in art and not isinstance(art["src"], str):
            return "art.src must be a string"
        for key in ("objectFit", "objectPosition"):
            if key in art and not isinstance(art[key], str):
                return f"art.{key} must be a string"
    items = payload.get("items")
    if items is None:
        return "items is required"
    if not isinstance(items, dict):
        return "items must be an object"
    for key, box in items.items():
        if key not in MAIN_SCREEN_V2_ITEM_KEYS:
            return f"Unknown item key: {key}"
        if not isinstance(box, dict):
            return f"items.{key} must be an object"
        for dim in ("x", "y", "w", "h"):
            if dim in box and not isinstance(box[dim], (int, float)):
                return f"items.{key}.{dim} must be a number"
        if key == "bottomMenuCloseTab":
            if "opacity" in box and not isinstance(box["opacity"], (int, float)):
                return "items.bottomMenuCloseTab.opacity must be a number"
            if "bg" in box and not isinstance(box["bg"], str):
                return "items.bottomMenuCloseTab.bg must be a string"
        if key in ("infoTip", "infoBar") and "fontSize" in box and not isinstance(box["fontSize"], str):
            return f"items.{key}.fontSize must be a string"
        px = box.get("px")
        if px is not None:
            if not isinstance(px, dict):
                return f"items.{key}.px must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in px and not isinstance(px[dim], (int, float)):
                    return f"items.{key}.px.{dim} must be a number"
    return None


def validate_load_screen_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    art = payload.get("art")
    if art is not None and not isinstance(art, dict):
        return "art must be an object"
    if isinstance(art, dict) and "rendererStageWidthScale" in art:
        if not isinstance(art["rendererStageWidthScale"], (int, float)):
            return "art.rendererStageWidthScale must be a number"
    if isinstance(art, dict):
        if "src" in art and not isinstance(art["src"], str):
            return "art.src must be a string"
        if "objectFit" in art and not isinstance(art["objectFit"], str):
            return "art.objectFit must be a string"
        if "objectPosition" in art and not isinstance(art["objectPosition"], str):
            return "art.objectPosition must be a string"
        if "frame" in art and not isinstance(art["frame"], str):
            return "art.frame must be a string"
        if "maxHeightPercent" in art and not isinstance(art["maxHeightPercent"], (int, float)):
            return "art.maxHeightPercent must be a number"
        for dim in ("x", "y", "w", "h"):
            if dim in art and not isinstance(art[dim], (int, float)):
                return f"art.{dim} must be a number"
    items = payload.get("items")
    if items is None:
        return "items is required"
    if not isinstance(items, dict):
        return "items must be an object"
    for key, box in items.items():
        if key not in LOAD_SCREEN_ITEM_KEYS:
            return f"Unknown item key: {key}"
        if not isinstance(box, dict):
            return f"items.{key} must be an object"
        for dim in ("x", "y", "w", "h"):
            if dim in box and not isinstance(box[dim], (int, float)):
                return f"items.{key}.{dim} must be a number"
        if "hidden" in box and not isinstance(box["hidden"], bool):
            return f"items.{key}.hidden must be a boolean"
    return None


AUTH_SCREEN_KEYS = ("login", "create", "profile")
AUTH_SCREEN_ITEM_KEYS = {
    "login": ("user", "pass", "passReveal", "submit", "forgotPassword", "secondary", "navDaily", "navLogout", "explorersRegistered", "totalAdventurePuzzles", "totalKnownRoutes", "largestSolution", "todaysChallenge", "recentPuzzleSolved", "recentDailyCompleted", "mostSolvedPuzzle", "latestDiscovery", "totalPlayTime"),
    "create": ("name", "email", "pass", "passReveal", "pass2", "pass2Reveal", "submit", "secondary", "navDaily", "navLogout", "totalAdventurePuzzles", "ranksToEarn", "challengeGates", "totalKnownRoutes"),
    "profile": (
        "profileName",
        "guestNote",
        "rankBadge",
        "sublevelIcon",
        "adventureProgress",
        "routesDiscovered",
        "hintTokens",
        "memberSince",
        "passportId",
        "explorersRegistered",
        "totalAdventurePuzzles",
        "totalKnownRoutes",
        "largestSolution",
        "todaysChallenge",
        "recentPuzzleSolved",
        "recentDailyCompleted",
        "mostSolvedPuzzle",
        "latestDiscovery",
        "totalPlayTime",
        "navDaily",
        "navAdventure",
        "navRandom",
        "navLogout",
        "back",
        "closeX",
    ),
}


def validate_auth_screen_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for screen_key in payload:
        if screen_key not in AUTH_SCREEN_KEYS:
            return f"Unknown screen key: {screen_key}"
    for screen_key in AUTH_SCREEN_KEYS:
        screen = payload.get(screen_key)
        if screen is None:
            continue
        if not isinstance(screen, dict):
            return f"{screen_key} must be an object"
        dialog = screen.get("dialog")
        if dialog is not None and not isinstance(dialog, dict):
            return f"{screen_key}.dialog must be an object"
        if isinstance(dialog, dict):
            for key in ("artW", "artH", "maxWidth"):
                if key in dialog and not isinstance(dialog[key], (int, float)):
                    return f"{screen_key}.dialog.{key} must be a number"
        items = screen.get("items")
        if items is not None and not isinstance(items, dict):
            return f"{screen_key}.items must be an object"
        if isinstance(items, dict):
            for key, box in items.items():
                if key not in AUTH_SCREEN_ITEM_KEYS[screen_key]:
                    return f"Unknown item key: {screen_key}.{key}"
                if not isinstance(box, dict):
                    return f"{screen_key}.items.{key} must be an object"
                for dim in ("x", "y", "w", "h", "fontScale"):
                    if dim in box and not isinstance(box[dim], (int, float)):
                        return f"{screen_key}.items.{key}.{dim} must be a number"
                if "hidden" in box and not isinstance(box["hidden"], bool):
                    return f"{screen_key}.items.{key}.hidden must be a boolean"
    return None


AUTH_ERROR_ITEM_KEYS = ("message", "ok", "close")


def validate_auth_error_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "maxWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in AUTH_ERROR_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h", "fontScale"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
    return None


FORGOT_PASSWORD_ITEM_KEYS = ("email", "send", "cancel", "feedback")


def validate_forgot_password_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "maxWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in FORGOT_PASSWORD_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h", "fontScale"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "hidden" in box and not isinstance(box["hidden"], bool):
                return f"items.{key}.hidden must be a boolean"
    return None


RESET_HINT_TILES_ITEM_KEYS = ("close", "remove", "keep")


def validate_reset_hint_tiles_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "maxDesignWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
        if "baseSrc" in dialog and not isinstance(dialog["baseSrc"], str):
            return "dialog.baseSrc must be a string"
    buttons = payload.get("buttons")
    if buttons is not None and not isinstance(buttons, dict):
        return "buttons must be an object"
    if isinstance(buttons, dict):
        if "close" in buttons and not isinstance(buttons["close"], str):
            return "buttons.close must be a string"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in RESET_HINT_TILES_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "hidden" in box and not isinstance(box["hidden"], bool):
                return f"items.{key}.hidden must be a boolean"
    return None


RANK_AWARD_ITEM_KEYS = ("continue",)
RANK_BADGE_V2_NUMERAL_KEYS = ("h", "nudgeX", "nudgeY", "wScale")
RANK_BADGE_V2_TILE_KEYS = ("scale", "nudgeX", "nudgeY")
RANK_BADGE_V2_SHIFT_KEYS = ("nudgeX", "nudgeY")
RANK_BADGE_V2_BAND_KEYS = ("1-10", "11-20", "21-30", "31-40", "41-50", "51-55")


def validate_rank_badge_v2_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    defaults = payload.get("defaults")
    if defaults is not None:
        if not isinstance(defaults, dict):
            return "defaults must be an object"
        for key, val in defaults.items():
            if key not in RANK_BADGE_V2_NUMERAL_KEYS:
                return f"Unknown defaults key: {key}"
            if not isinstance(val, (int, float)):
                return f"defaults.{key} must be a number"
    tile = payload.get("tile")
    if tile is not None:
        if not isinstance(tile, dict):
            return "tile must be an object"
        for key, val in tile.items():
            if key not in RANK_BADGE_V2_TILE_KEYS:
                return f"Unknown tile key: {key}"
            if not isinstance(val, (int, float)):
                return f"tile.{key} must be a number"
    art = payload.get("art")
    if art is not None:
        if not isinstance(art, dict):
            return "art must be an object"
        for key in ("bgW", "bgH"):
            if key in art and not isinstance(art[key], (int, float)):
                return f"art.{key} must be a number"
    numerals = payload.get("numerals")
    if numerals is not None:
        if not isinstance(numerals, dict):
            return "numerals must be an object"
        for lvl_key, overrides in numerals.items():
            if not str(lvl_key).isdigit() or not (1 <= int(lvl_key) <= 15):
                return f"Invalid numeral key: {lvl_key}"
            if not isinstance(overrides, dict):
                return f"numerals.{lvl_key} must be an object"
            for key, val in overrides.items():
                if key not in RANK_BADGE_V2_NUMERAL_KEYS:
                    return f"Unknown numerals.{lvl_key} key: {key}"
                if not isinstance(val, (int, float)):
                    return f"numerals.{lvl_key}.{key} must be a number"
    bands = payload.get("bands")
    if bands is not None:
        if not isinstance(bands, dict):
            return "bands must be an object"
        for band_key, entry in bands.items():
            if band_key not in RANK_BADGE_V2_BAND_KEYS:
                return f"Unknown band key: {band_key}"
            if not isinstance(entry, dict):
                return f"bands.{band_key} must be an object"
            band_tile = entry.get("tile")
            if band_tile is not None:
                if not isinstance(band_tile, dict):
                    return f"bands.{band_key}.tile must be an object"
                for key, val in band_tile.items():
                    if key not in RANK_BADGE_V2_TILE_KEYS:
                        return f"Unknown bands.{band_key}.tile key: {key}"
                    if not isinstance(val, (int, float)):
                        return f"bands.{band_key}.tile.{key} must be a number"
            shift = entry.get("numeralShift")
            if shift is not None:
                if not isinstance(shift, dict):
                    return f"bands.{band_key}.numeralShift must be an object"
                for key, val in shift.items():
                    if key not in RANK_BADGE_V2_SHIFT_KEYS:
                        return f"Unknown bands.{band_key}.numeralShift key: {key}"
                    if not isinstance(val, (int, float)):
                        return f"bands.{band_key}.numeralShift.{key} must be a number"
            for extra in entry:
                if extra not in ("tile", "numeralShift"):
                    return f"Unknown bands.{band_key} key: {extra}"
    surfaces = payload.get("surfaces")
    if surfaces is not None:
        if not isinstance(surfaces, dict):
            return "surfaces must be an object"
        allowed_surfaces = ("preview", "passport", "rankPanel")
        allowed_fit = ("contain", "width", "height")
        surface_keys = ("fit", "scale", "nudgeX", "nudgeY", "bgScale", "bgNudgeX", "bgNudgeY")
        for surf_key, entry in surfaces.items():
            if surf_key not in allowed_surfaces:
                return f"Unknown surfaces key: {surf_key}"
            if not isinstance(entry, dict):
                return f"surfaces.{surf_key} must be an object"
            for key, val in entry.items():
                if key not in surface_keys:
                    return f"Unknown surfaces.{surf_key} key: {key}"
                if key == "fit":
                    if val not in allowed_fit:
                        return f"surfaces.{surf_key}.fit must be contain|width|height"
                elif not isinstance(val, (int, float)):
                    return f"surfaces.{surf_key}.{key} must be a number"
    return None


def validate_rank_award_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "maxWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in RANK_AWARD_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
            if "hidden" in box and not isinstance(box["hidden"], bool):
                return f"items.{key}.hidden must be a boolean"
    return None


CHALLENGE_BEGIN_ITEM_KEYS = ("begin", "continue")


def validate_challenge_begin_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    dialog = payload.get("dialog")
    if dialog is not None and not isinstance(dialog, dict):
        return "dialog must be an object"
    if isinstance(dialog, dict):
        for key in ("artW", "artH", "displayPad", "maxDesignWidth", "widthScale"):
            if key in dialog and not isinstance(dialog[key], (int, float)):
                return f"dialog.{key} must be a number"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in CHALLENGE_BEGIN_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
            for dim in ("x", "y", "w", "h"):
                if dim in box and not isinstance(box[dim], (int, float)):
                    return f"items.{key}.{dim} must be a number"
    return None


PINFO_ITEM_KEYS = (
    "rank",
    "id",
    "size",
    "type",
    "bar",
    "found",
    "hints",
    "best",
    "solved",
    "closeJournal",
    "closeX",
)


def validate_puzzle_info_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("dialog", "typography", "defaults", "items"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    items = payload.get("items")
    if isinstance(items, dict):
        for key, box in items.items():
            if key not in PINFO_ITEM_KEYS and key != "close":
                return f"Unknown item key: {key}"
            if not isinstance(box, dict):
                return f"items.{key} must be an object"
    return None


def validate_hint_rules_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("window", "exit", "scroller"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    return None


def validate_cartographers_journal_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("window", "exit", "scroller", "version"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    return None


JOURNAL_ITEM_KEYS = tuple(
    k for k in (
        "paneTop", "paneBottomLeft", "paneBottomRight",
        "listTitleBar", "titleFoundSolutions", "titleRecordedPuzzles",
        "listScroller", "listContent", "listRow",
        "listRowMain", "listRowDetail", "listRowSub",
        "fieldPuzzleId", "fieldPuzzleType", "fieldBoardSize",
        "fieldTotalKnown", "fieldSolutionsFound", "fieldFirstSolved", "fieldLastPlayed",
        "progressBar", "solutionPreview", "btnBeginSearch",
        "selectorBoardSize", "selectorPuzzleType", "selectorStatus",
        "tabPuzzle", "tabStats", "tabFilter", "tabRecords",
        "btnFilter", "btnStats", "btnPrev", "btnNext", "btnExit", "btnLibraryBack",
    )
)


JOURNAL_OVERLAY_KEYS = (
    "shellBlank", "recordTop", "libraryTop", "statsScreen", "recordsScreen", "bottomBar",
)

JOURNAL_TAB_KEYS = ("puzzle", "stats", "filter", "records")


def validate_journal_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("dialog", "typography", "items", "overlays", "tabs"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    items = payload.get("items")
    if isinstance(items, dict):
        for key in items:
            if key not in JOURNAL_ITEM_KEYS:
                return f"Unknown item key: {key}"
    overlays = payload.get("overlays")
    if isinstance(overlays, dict):
        for key in overlays:
            if key not in JOURNAL_OVERLAY_KEYS:
                return f"Unknown overlay key: {key}"
    tabs = payload.get("tabs")
    if isinstance(tabs, dict):
        for key in tabs:
            if key not in JOURNAL_TAB_KEYS:
                return f"Unknown tab key: {key}"
    return None


def validate_tilebag_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("container", "collapsed", "expanded", "handle", "tiles", "glow", "expandedLayout"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    return None


def validate_tilebag_v2_layout(payload: object) -> str | None:
    err = validate_tilebag_layout(payload)
    if err:
        return err
    art = payload.get("art")
    if art is not None:
        if not isinstance(art, dict):
            return "art must be an object"
        for key in ("collapsed", "expanded", "handlebar"):
            if key in art and not isinstance(art[key], str):
                return f"art.{key} must be a string"
        for key in ("w", "collapsedH", "expandedH"):
            if key in art and not isinstance(art[key], (int, float)):
                return f"art.{key} must be a number"
    return None


def validate_menu_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    for key in ("plaque", "hits", "close", "standard", "dev"):
        val = payload.get(key)
        if val is not None and not isinstance(val, dict):
            return f"{key} must be an object"
    return None


def validate_discovery_layout(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return "Root must be a JSON object"
    plaque = payload.get("plaque")
    if plaque is not None and not isinstance(plaque, dict):
        return "plaque must be an object"
    defaults = payload.get("defaults")
    if defaults is not None and not isinstance(defaults, dict):
        return "defaults must be an object"
    items = payload.get("items")
    if items is not None and not isinstance(items, dict):
        return "items must be an object"
    texts = payload.get("texts")
    if texts is not None and not isinstance(texts, dict):
        return "texts must be an object"
    variants = payload.get("variants")
    if variants is not None and not isinstance(variants, dict):
        return "variants must be an object"
    if isinstance(texts, dict):
        for key, val in texts.items():
            if key not in DISCOVERY_COPY_KEYS:
                return f"Unknown texts key: {key}"
            if not isinstance(val, str):
                return f"texts.{key} must be a string"
    if isinstance(items, dict):
        for key, val in items.items():
            if key not in DISCOVERY_ITEM_KEYS:
                return f"Unknown item key: {key}"
            if not isinstance(val, dict):
                return f"items.{key} must be an object"
            is_btn = key.startswith("btn")
            allowed = DISCOVERY_BTN_KEYS if is_btn else DISCOVERY_TEXT_KEYS
            for prop in val:
                if prop not in allowed:
                    return f"Unknown property items.{key}.{prop}"
    return None


class DevHTTPServer(ThreadingHTTPServer):
    # One listener per port — avoids stale servers sharing 8080 on Windows.
    allow_reuse_address = False


def _probe_auth_upstream() -> None:
    if not AUTH_UPSTREAM:
        return
    try:
        urlopen(Request(f"{AUTH_UPSTREAM}/api/check-session.php", method="GET"), timeout=2)
    except Exception as exc:
        print(f"WARNING: Auth not reachable at {AUTH_UPSTREAM} ({exc})")
        print("  Registration/login will return 502 until auth is running.")
        print("  Start: docker compose up -d mysql php-auth")
        print(f"  Or:   .\\scripts\\start-local-auth.ps1")


def main() -> None:
    try:
        server = DevHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError as exc:
        print(f"Port {PORT} is already in use ({exc}).")
        print("Stop other dev servers, then run: python scripts/server.py")
        raise SystemExit(1) from exc

    print(f"Serving on http://127.0.0.1:{PORT}")
    print(f"Game: http://127.0.0.1:{PORT}/tilezilla-v2.html")
    print(f"Auth proxy: /auth/* -> {AUTH_UPSTREAM}")
    _probe_auth_upstream()
    if PORT == 3000:
        print("(Port 3000 may conflict with Docker — use PORT=8081 python scripts/server.py if you see ERR_EMPTY_RESPONSE)")
    print("Adventure path API: GET /api/adventure/path")
    print("System info API: GET /api/system-info")
    print("Head2Headz participant API: GET/POST /api/head2head/participant")
    print("Player progress API: GET /api/progress")
    print("Daily challenge API: GET /api/daily-challenge?date=YYYY-MM-DD")
    print("Daily leaderboard API: GET /api/daily-leaderboard?date=YYYY-MM-DD")
    print("Daily leaderboard API: GET /api/daily-leaderboard/best")
    print("Adventure leaderboard API: GET /api/adventure-leaderboard")
    print("Player progress API: POST /api/progress/solve")
    print("Player progress API: POST /api/progress/migrate")
    print("Player progress API: POST /api/progress/merge")
    print("Sublevel tuner save API: POST /api/dev/save-sublevel-layout")
    print("Discovery tuner save API: POST /api/dev/save-discovery-layout")
    print("Menu tuner save API: POST /api/dev/save-menu-layout")
    print("Bottom nav tuner save API: POST /api/dev/save-bottom-nav-layout")
    print("Preview tuner save API: POST /api/dev/save-preview-layout")
    print("Preview v2 tuner save API: POST /api/dev/save-preview-v2-layout")
    print("Hint v2 tuner save API: POST /api/dev/save-hint-v2-layout")
    print("User data v2 tuner save API: POST /api/dev/save-user-data-v2-layout")
    print("Game data v2 tuner save API: POST /api/dev/save-game-data-v2-layout")
    print("Info data v2 tuner save API: POST /api/dev/save-info-data-v2-layout")
    print("Timer data v2 tuner save API: POST /api/dev/save-timer-data-v2-layout")
    print("Stuck reveal tuner save API: POST /api/dev/save-stuck-reveal-layout")
    print("Puzzle info tuner save API: POST /api/dev/save-puzzle-info-layout")
    print("Hint Rules tuner save API: POST /api/dev/save-hint-rules-layout")
    print("Cartographer's Journal tuner save API: POST /api/dev/save-cartographers-journal-layout")
    print("Journal tuner save API: POST /api/dev/save-journal-layout")
    print("Records tuner save API: POST /api/dev/save-records-layout")
    print("Tile bag tuner save API: POST /api/dev/save-tilebag-layout")
    print("Tile bag v2 tuner save API: POST /api/dev/save-tilebag-v2-layout")
    print("Random popup tuner save API: POST /api/dev/save-random-popup-layout")
    print("Guest login required tuner save API: POST /api/dev/save-guest-login-required-layout")
    print("Use random hint popup tuner save API: POST /api/dev/save-use-hint-layout")
    print("Use Hint start menu tuner save API: POST /api/dev/save-use-hint-start-layout")
    print("Reset hint tiles popup tuner save API: POST /api/dev/save-reset-hint-tiles-layout")
    print("Water ripple tuner save API: POST /api/dev/save-water-ripple-layout")
    print("Revisit popup tuner save API: POST /api/dev/save-revisit-layout")
    print("Load screen tuner save API: POST /api/dev/save-load-screen-layout")
    print("Auth screen tuner save API: POST /api/dev/save-auth-screen-layout")
    print("Auth error tuner save API: POST /api/dev/save-auth-error-layout")
    print("Forgot password tuner save API: POST /api/dev/save-forgot-password-layout")
    print("Rank award popup tuner save API: POST /api/dev/save-rank-award-layout")
    print("Rank badge v2 tuner save API: POST /api/dev/save-rank-badge-v2-layout")
    print("Challenge begin tuner save API: POST /api/dev/save-challenge-begin-layout")
    server.serve_forever()


if __name__ == "__main__":
    main()
