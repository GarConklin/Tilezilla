"""Head2Headz participant identity. One row per guest code or registered user.

Does not create guest codes, user accounts, matches, or results.
Does not copy a guest participant onto a user id. That link is a later step.
"""

from __future__ import annotations

import os
import re
from typing import Any, Optional

GUEST_CODE_RE = re.compile(r"^Guest-TZ-A\d{4}-[A-Z]{2}$")


def normalize_guest_code(raw: Any) -> Optional[str]:
    code = str(raw or "").strip()
    if not GUEST_CODE_RE.fullmatch(code):
        return None
    return code


def _mysql_connect():
    import pymysql  # type: ignore

    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ.get("MYSQL_USER", "tilegame"),
        password=os.environ.get("MYSQL_PASSWORD", "tilegame_dev"),
        database=os.environ.get("MYSQL_DATABASE", "tilegame"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


def _public(row: dict) -> dict[str, Any]:
    user_id = row.get("user_id")
    return {
        "participantId": int(row["participant_id"]),
        "guestCode": row.get("guest_code"),
        "userId": int(user_id) if user_id is not None else None,
    }


def _select_guest(cur, guest_code: str) -> Optional[dict]:
    cur.execute(
        """
        SELECT participant_id, guest_code, user_id
        FROM h2h_participant
        WHERE guest_code = %s
        LIMIT 1
        """,
        (guest_code,),
    )
    return cur.fetchone()


def _select_user(cur, user_id: int) -> Optional[dict]:
    cur.execute(
        """
        SELECT participant_id, guest_code, user_id
        FROM h2h_participant
        WHERE user_id = %s
        LIMIT 1
        """,
        (user_id,),
    )
    return cur.fetchone()


def _invalid_user() -> dict[str, Any]:
    return {"ok": False, "error": "invalid-user"}


def _parse_user_id(user_id: Any) -> Optional[int]:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    if uid <= 0:
        return None
    return uid


def get_guest_participant(guest_code: Any) -> dict[str, Any]:
    code = normalize_guest_code(guest_code)
    if not code:
        return {"ok": False, "error": "invalid-guest-code"}
    try:
        conn = _mysql_connect()
    except Exception:
        return {"ok": False, "error": "db-unavailable"}
    try:
        with conn.cursor() as cur:
            row = _select_guest(cur, code)
        conn.rollback()
        if not row:
            return {"ok": False, "error": "not-found"}
        return {"ok": True, "created": False, **_public(row)}
    except Exception:
        conn.rollback()
        return {"ok": False, "error": "db-unavailable"}
    finally:
        conn.close()


def get_registered_participant(user_id: Any) -> dict[str, Any]:
    uid = _parse_user_id(user_id)
    if uid is None:
        return _invalid_user()
    try:
        conn = _mysql_connect()
    except Exception:
        return {"ok": False, "error": "db-unavailable"}
    try:
        with conn.cursor() as cur:
            row = _select_user(cur, uid)
        conn.rollback()
        if not row:
            return {"ok": False, "error": "not-found"}
        return {"ok": True, "created": False, **_public(row)}
    except Exception:
        conn.rollback()
        return {"ok": False, "error": "db-unavailable"}
    finally:
        conn.close()


def ensure_guest_participant(guest_code: Any) -> dict[str, Any]:
    """Return the participant for this existing guest code, creating the row once."""
    code = normalize_guest_code(guest_code)
    if not code:
        return {"ok": False, "error": "invalid-guest-code"}
    try:
        conn = _mysql_connect()
    except Exception:
        return {"ok": False, "error": "db-unavailable"}
    try:
        with conn.cursor() as cur:
            row = _select_guest(cur, code)
            if row:
                conn.rollback()
                return {"ok": True, "created": False, **_public(row)}
            cur.execute(
                "INSERT INTO h2h_participant (guest_code) VALUES (%s)",
                (code,),
            )
            participant_id = int(cur.lastrowid)
        conn.commit()
        return {
            "ok": True,
            "created": True,
            "participantId": participant_id,
            "guestCode": code,
            "userId": None,
        }
    except Exception as exc:
        conn.rollback()
        if getattr(exc, "args", None) and exc.args[0] == 1062:
            try:
                with conn.cursor() as cur:
                    row = _select_guest(cur, code)
                conn.rollback()
                if row:
                    return {"ok": True, "created": False, **_public(row)}
            except Exception:
                conn.rollback()
        return {"ok": False, "error": "db-unavailable"}
    finally:
        conn.close()


def ensure_registered_participant(user_id: Any) -> dict[str, Any]:
    """Return the participant for this user id. guest_code stays empty."""
    uid = _parse_user_id(user_id)
    if uid is None:
        return _invalid_user()
    try:
        conn = _mysql_connect()
    except Exception:
        return {"ok": False, "error": "db-unavailable"}
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM users WHERE user_id = %s LIMIT 1", (uid,))
            if not cur.fetchone():
                conn.rollback()
                return {"ok": False, "error": "user-not-found"}
            row = _select_user(cur, uid)
            if row:
                conn.rollback()
                return {"ok": True, "created": False, **_public(row)}
            cur.execute(
                "INSERT INTO h2h_participant (user_id) VALUES (%s)",
                (uid,),
            )
            participant_id = int(cur.lastrowid)
        conn.commit()
        return {
            "ok": True,
            "created": True,
            "participantId": participant_id,
            "guestCode": None,
            "userId": uid,
        }
    except Exception as exc:
        conn.rollback()
        if getattr(exc, "args", None) and exc.args[0] == 1062:
            try:
                with conn.cursor() as cur:
                    row = _select_user(cur, uid)
                conn.rollback()
                if row:
                    return {"ok": True, "created": False, **_public(row)}
            except Exception:
                conn.rollback()
        return {"ok": False, "error": "db-unavailable"}
    finally:
        conn.close()
