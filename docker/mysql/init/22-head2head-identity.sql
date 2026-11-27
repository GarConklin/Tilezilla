-- Head2Headz foundation. A match is one shared puzzle and may have any number of players.
-- contact_email is unused by Daily and Adventure. It stays NULL until a later invite flow sets it.

USE tilegame;

DROP PROCEDURE IF EXISTS tilegame_add_guest_contact_email;

DELIMITER //
CREATE PROCEDURE tilegame_add_guest_contact_email()
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'guest_users'
          AND COLUMN_NAME = 'contact_email'
    ) THEN
        ALTER TABLE guest_users
            ADD COLUMN contact_email VARCHAR(255) NULL;
    END IF;
END //
DELIMITER ;

CALL tilegame_add_guest_contact_email();
DROP PROCEDURE IF EXISTS tilegame_add_guest_contact_email;

CREATE TABLE IF NOT EXISTS h2h_participant (
    participant_id BIGINT NOT NULL AUTO_INCREMENT,
    guest_code VARCHAR(32) NULL,
    user_id BIGINT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (participant_id),
    UNIQUE KEY uq_h2h_participant_guest (guest_code),
    UNIQUE KEY uq_h2h_participant_user (user_id),
    CONSTRAINT fk_h2h_participant_user
        FOREIGN KEY (user_id) REFERENCES users (user_id),
    CONSTRAINT chk_h2h_participant_identity
        CHECK (guest_code IS NOT NULL OR user_id IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS h2h_match (
    match_id BIGINT NOT NULL AUTO_INCREMENT,
    level_id VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci NOT NULL,
    expires_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (match_id),
    KEY idx_h2h_match_level (level_id),
    CONSTRAINT fk_h2h_match_level
        FOREIGN KEY (level_id) REFERENCES levels (level_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS h2h_result (
    result_id BIGINT NOT NULL AUTO_INCREMENT,
    match_id BIGINT NOT NULL,
    participant_id BIGINT NOT NULL,
    started_at DATETIME NULL,
    completed_at DATETIME NULL,
    resigned_at DATETIME NULL,
    completion_time_seconds INT NULL,
    move_count INT NULL,
    placements_json JSON NULL,
    PRIMARY KEY (result_id),
    UNIQUE KEY uq_h2h_result_match_participant (match_id, participant_id),
    KEY idx_h2h_result_participant (participant_id),
    CONSTRAINT fk_h2h_result_match
        FOREIGN KEY (match_id) REFERENCES h2h_match (match_id) ON DELETE CASCADE,
    CONSTRAINT fk_h2h_result_participant
        FOREIGN KEY (participant_id) REFERENCES h2h_participant (participant_id),
    CONSTRAINT chk_h2h_result_one_finish
        CHECK (completed_at IS NULL OR resigned_at IS NULL),
    CONSTRAINT chk_h2h_result_complete_payload
        CHECK (
            (
                completed_at IS NULL
                AND completion_time_seconds IS NULL
                AND move_count IS NULL
                AND placements_json IS NULL
            )
            OR (
                completed_at IS NOT NULL
                AND completion_time_seconds IS NOT NULL
                AND move_count IS NOT NULL
                AND placements_json IS NOT NULL
            )
        )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
