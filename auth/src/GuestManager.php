<?php
/**
 * Guest code registry + account conversion (Tilezilla).
 *
 * guest_users and users.guest_code both live in tilegame.
 */

require_once __DIR__ . '/Db.php';

class GuestManager {
    private $conn;
    private $hasGuestCodeColumn = null;
    private $hasGuestUsersTable = null;
    private $hasParticipantTable = null;

    public function __construct(array $config) {
        $this->conn = Db::connect($config);
    }

    public function __destruct() {
        if ($this->conn instanceof mysqli) {
            $this->conn->close();
        }
    }

    public static function normalizeGuestCode($raw) {
        $code = trim((string)$raw);
        if ($code === '') {
            return null;
        }
        if (!preg_match('/^Guest-TZ-A\d{4}-[A-Z]{2}$/', $code)) {
            return null;
        }
        return $code;
    }

    /**
     * Upsert guest_users row and refresh last_seen (Guest Created / session start).
     */
    public function touchGuest($guestCode) {
        $code = self::normalizeGuestCode($guestCode);
        if (!$code || !$this->ensureGuestUsersTable()) {
            return false;
        }

        $stmt = $this->conn->prepare(
            "INSERT INTO guest_users (guest_code, created_at, last_seen)
             VALUES (?, NOW(), NOW())
             ON DUPLICATE KEY UPDATE last_seen = NOW()"
        );
        if (!$stmt) {
            error_log('GuestManager touchGuest prepare failed: ' . $this->conn->error);
            return false;
        }
        $stmt->bind_param('s', $code);
        $ok = $stmt->execute();
        if (!$ok) {
            error_log('GuestManager touchGuest execute failed: ' . $stmt->error);
        }
        $stmt->close();
        return $ok;
    }

    /**
     * Link a guest code to a registered user at register/login.
     * Only sets users.guest_code when currently empty (first conversion wins).
     */
    public function linkGuestToUser($userId, $guestCode, $source = 'login') {
        $code = self::normalizeGuestCode($guestCode);
        $userId = (int)$userId;
        if (!$code || $userId <= 0) {
            return null;
        }

        $this->touchGuest($code);

        $linkedOnUser = false;
        if ($this->ensureGuestCodeColumn()) {
            $stmt = $this->conn->prepare(
                "UPDATE users SET guest_code = ?
                 WHERE user_id = ? AND (guest_code IS NULL OR guest_code = '')"
            );
            if ($stmt) {
                $stmt->bind_param('si', $code, $userId);
                $stmt->execute();
                $linkedOnUser = $stmt->affected_rows > 0;
                $stmt->close();
            }
        }

        if ($this->ensureGuestUsersTable()) {
            $stmt = $this->conn->prepare(
                "UPDATE guest_users
                 SET words_user_id = ?, converted_at = COALESCE(converted_at, NOW()), last_seen = NOW()
                 WHERE guest_code = ?"
            );
            if ($stmt) {
                $stmt->bind_param('is', $userId, $code);
                $stmt->execute();
                $stmt->close();
            }
        }

        error_log(sprintf(
            'GuestManager link (%s): user=%d guest=%s linked_on_user=%s',
            $source,
            $userId,
            $code,
            $linkedOnUser ? 'yes' : 'existing'
        ));

        $this->linkHead2HeadParticipant($userId);

        return $code;
    }

    /**
     * Point the account's stored Guest ID at its existing Head2Headz participant.
     * Uses users.guest_code, never the guest code from the current browser.
     * Does not create a participant, a Guest ID, or a user.
     * Does not replace a link already stored on a different account or participant.
     *
     * @return int|null participant_id when linked or already linked to this account
     */
    public function linkHead2HeadParticipant($userId) {
        $userId = (int)$userId;
        if ($userId <= 0 || !$this->ensureGuestCodeColumn() || !$this->ensureParticipantTable()) {
            return null;
        }

        $code = $this->getGuestCodeForUser($userId);
        if (!$code) {
            return null;
        }

        $owned = $this->participantByUserId($userId);
        if ($owned) {
            $ownedCode = self::normalizeGuestCode($owned['guest_code'] ?? '');
            if ($ownedCode === $code) {
                return (int)$owned['participant_id'];
            }
            return null;
        }

        $guestRow = $this->participantByGuestCode($code);
        if (!$guestRow) {
            return null;
        }

        $linkedUser = $guestRow['user_id'];
        if ($linkedUser !== null && (int)$linkedUser !== $userId) {
            return null;
        }
        if ($linkedUser !== null) {
            return (int)$guestRow['participant_id'];
        }

        $participantId = (int)$guestRow['participant_id'];
        $stmt = $this->conn->prepare(
            'UPDATE h2h_participant
             SET user_id = ?
             WHERE participant_id = ? AND guest_code = ? AND user_id IS NULL'
        );
        if (!$stmt) {
            error_log('GuestManager linkHead2HeadParticipant prepare failed: ' . $this->conn->error);
            return null;
        }
        $stmt->bind_param('iis', $userId, $participantId, $code);
        $ok = $stmt->execute();
        $stmt->close();
        if (!$ok) {
            error_log('GuestManager linkHead2HeadParticipant execute failed: ' . $this->conn->error);
            return null;
        }

        $updated = $this->participantByGuestCode($code);
        if (!$updated || (int)($updated['user_id'] ?? 0) !== $userId) {
            return null;
        }
        return (int)$updated['participant_id'];
    }

    private function participantByUserId($userId) {
        $stmt = $this->conn->prepare(
            'SELECT participant_id, guest_code, user_id
             FROM h2h_participant WHERE user_id = ? LIMIT 1'
        );
        if (!$stmt) {
            return null;
        }
        $stmt->bind_param('i', $userId);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        return $row ?: null;
    }

    private function participantByGuestCode($guestCode) {
        $stmt = $this->conn->prepare(
            'SELECT participant_id, guest_code, user_id
             FROM h2h_participant WHERE guest_code = ? LIMIT 1'
        );
        if (!$stmt) {
            return null;
        }
        $stmt->bind_param('s', $guestCode);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        return $row ?: null;
    }

    public function getGuestCodeForUser($userId) {
        $userId = (int)$userId;
        if ($userId <= 0 || !$this->ensureGuestCodeColumn()) {
            return null;
        }
        $stmt = $this->conn->prepare('SELECT guest_code FROM users WHERE user_id = ? LIMIT 1');
        if (!$stmt) {
            return null;
        }
        $stmt->bind_param('i', $userId);
        $stmt->execute();
        $result = $stmt->get_result();
        $row = $result ? $result->fetch_assoc() : null;
        $stmt->close();
        $code = self::normalizeGuestCode($row['guest_code'] ?? '');
        return $code ?: null;
    }

    private function ensureGuestCodeColumn() {
        if ($this->hasGuestCodeColumn !== null) {
            return $this->hasGuestCodeColumn;
        }
        $db = $this->conn->real_escape_string($this->conn->query('SELECT DATABASE()')->fetch_row()[0] ?? '');
        $res = $this->conn->query(
            "SELECT COUNT(*) AS c FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA = '{$db}' AND TABLE_NAME = 'users' AND COLUMN_NAME = 'guest_code'"
        );
        $row = $res ? $res->fetch_assoc() : null;
        $this->hasGuestCodeColumn = ((int)($row['c'] ?? 0)) > 0;
        return $this->hasGuestCodeColumn;
    }

    private function ensureGuestUsersTable() {
        if ($this->hasGuestUsersTable !== null) {
            return $this->hasGuestUsersTable;
        }
        $db = $this->conn->real_escape_string($this->conn->query('SELECT DATABASE()')->fetch_row()[0] ?? '');
        $res = $this->conn->query(
            "SELECT COUNT(*) AS c FROM information_schema.TABLES
             WHERE TABLE_SCHEMA = '{$db}' AND TABLE_NAME = 'guest_users'"
        );
        $row = $res ? $res->fetch_assoc() : null;
        $this->hasGuestUsersTable = ((int)($row['c'] ?? 0)) > 0;
        return $this->hasGuestUsersTable;
    }

    private function ensureParticipantTable() {
        if ($this->hasParticipantTable !== null) {
            return $this->hasParticipantTable;
        }
        $db = $this->conn->real_escape_string($this->conn->query('SELECT DATABASE()')->fetch_row()[0] ?? '');
        $res = $this->conn->query(
            "SELECT COUNT(*) AS c FROM information_schema.TABLES
             WHERE TABLE_SCHEMA = '{$db}' AND TABLE_NAME = 'h2h_participant'"
        );
        $row = $res ? $res->fetch_assoc() : null;
        $this->hasParticipantTable = ((int)($row['c'] ?? 0)) > 0;
        return $this->hasParticipantTable;
    }
}
