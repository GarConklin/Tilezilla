"""Local-only checks for Head2Headz participant identity.

Refuses any database host other than this machine. Does not create guest
codes or user accounts except the one fixture user inserted for the test.
"""

from __future__ import annotations

import os
import sys

HOST = os.environ.get("MYSQL_HOST", "127.0.0.1")
if HOST not in ("127.0.0.1", "localhost"):
    raise SystemExit(f"refusing database host {HOST}")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.head2head_participants import (  # noqa: E402
    ensure_guest_participant,
    ensure_registered_participant,
    get_guest_participant,
    get_registered_participant,
    normalize_guest_code,
)


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def main() -> None:
    import pymysql

    conn = pymysql.connect(
        host=HOST,
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ.get("MYSQL_USER", "tilegame"),
        password=os.environ.get("MYSQL_PASSWORD", "tilegame_dev"),
        database=os.environ.get("MYSQL_DATABASE", "tilegame"),
        autocommit=True,
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (username, email, password_hash)
            VALUES ('h2h-part', 'h2h-part@example.com', 'test-hash')
            """
        )
        cur.execute("SELECT user_id FROM users WHERE username = 'h2h-part'")
        user_id = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM users")
        users_before = int(cur.fetchone()[0])
    conn.close()

    expect(normalize_guest_code("Guest-TZ-A1234-AB") == "Guest-TZ-A1234-AB", "valid code")
    expect(normalize_guest_code("guest-tz-a1234-ab") is None, "lowercase rejected")
    expect(normalize_guest_code("new-guest") is None, "invented code rejected")

    missing = ensure_guest_participant("not-a-guest")
    expect(missing.get("ok") is False and missing.get("error") == "invalid-guest-code", "bad guest")

    first = ensure_guest_participant("Guest-TZ-A1234-AB")
    expect(first.get("ok") and first.get("created") is True, f"create guest {first}")
    expect(first.get("guestCode") == "Guest-TZ-A1234-AB", "stored guest code")
    expect(first.get("userId") is None, "guest has no user id")

    again = ensure_guest_participant("Guest-TZ-A1234-AB")
    expect(again.get("created") is False, "second guest call does not create")
    expect(again.get("participantId") == first.get("participantId"), "same participant id")

    other = ensure_guest_participant("Guest-TZ-A9999-ZZ")
    expect(other.get("created") is True, "second guest creates")
    expect(other.get("participantId") != first.get("participantId"), "distinct guests")

    looked = get_guest_participant("Guest-TZ-A1234-AB")
    expect(looked.get("participantId") == first.get("participantId"), "get guest")

    unknown = ensure_registered_participant(user_id + 100000)
    expect(unknown.get("error") == "user-not-found", f"missing user {unknown}")

    registered = ensure_registered_participant(user_id)
    expect(registered.get("ok") and registered.get("created") is True, f"create user {registered}")
    expect(registered.get("userId") == user_id, "stored user id")
    expect(registered.get("guestCode") is None, "registered guest code stays empty")
    expect(registered.get("participantId") != first.get("participantId"), "not the guest row")

    registered_again = ensure_registered_participant(user_id)
    expect(registered_again.get("created") is False, "second user call does not create")
    expect(
        registered_again.get("participantId") == registered.get("participantId"),
        "same registered participant",
    )
    expect(get_registered_participant(user_id).get("participantId") == registered.get("participantId"), "get user")
    expect(get_registered_participant(user_id + 100000).get("error") == "not-found", "get missing user")

    conn = pymysql.connect(
        host=HOST,
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ.get("MYSQL_USER", "tilegame"),
        password=os.environ.get("MYSQL_PASSWORD", "tilegame_dev"),
        database=os.environ.get("MYSQL_DATABASE", "tilegame"),
        autocommit=True,
    )
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM users")
        users_after = int(cur.fetchone()[0])
        cur.execute(
            "SELECT guest_code, user_id FROM h2h_participant WHERE participant_id = %s",
            (first["participantId"],),
        )
        guest_row = cur.fetchone()
    conn.close()
    expect(users_after == users_before, "guest path did not create a user")
    expect(guest_row[0] == "Guest-TZ-A1234-AB" and guest_row[1] is None, "guest row unchanged")
    print("head2head participant checks passed")


if __name__ == "__main__":
    main()
