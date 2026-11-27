<?php
/**
 * Local-only checks for Head2Headz guest registration linking.
 * Refuses any database host other than this machine.
 */

$host = getenv('DB_HOST') ?: '127.0.0.1';
if ($host !== '127.0.0.1' && $host !== 'localhost') {
    fwrite(STDERR, "refusing database host {$host}\n");
    exit(1);
}

require_once __DIR__ . '/../auth/src/GuestManager.php';

$config = [
    'db' => [
        'host' => $host,
        'username' => getenv('DB_USER') ?: 'root',
        'password' => getenv('DB_PASS') ?: 'test',
        'database' => getenv('DB_NAME') ?: 'tilegame',
        'port' => (int) (getenv('DB_PORT') ?: 3306),
    ],
];

function fail($message) {
    fwrite(STDERR, $message . "\n");
    exit(1);
}

$conn = new mysqli(
    $config['db']['host'],
    $config['db']['username'],
    $config['db']['password'],
    $config['db']['database'],
    (int) (getenv('DB_PORT') ?: 3306)
);
if ($conn->connect_error) {
    fail('database connection failed');
}

function insertUser($conn, $name) {
    $email = $name . '@example.com';
    $hash = 'test-hash';
    $stmt = $conn->prepare(
        'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)'
    );
    $stmt->bind_param('sss', $name, $email, $hash);
    $stmt->execute();
    $id = (int) $stmt->insert_id;
    $stmt->close();
    return $id;
}

$userA = insertUser($conn, 'h2h-link-a');
$userB = insertUser($conn, 'h2h-link-b');
$userC = insertUser($conn, 'h2h-link-c');

$conn->query(
    "INSERT INTO h2h_participant (guest_code) VALUES
     ('Guest-TZ-A1111-AA'), ('Guest-TZ-A2222-BB')"
);
$originalId = (int) $conn->query(
    "SELECT participant_id FROM h2h_participant WHERE guest_code = 'Guest-TZ-A1111-AA'"
)->fetch_row()[0];
$otherId = (int) $conn->query(
    "SELECT participant_id FROM h2h_participant WHERE guest_code = 'Guest-TZ-A2222-BB'"
)->fetch_row()[0];
$participantsBefore = (int) $conn->query('SELECT COUNT(*) FROM h2h_participant')->fetch_row()[0];

$manager = new GuestManager($config);
$linked = $manager->linkGuestToUser($userA, 'Guest-TZ-A1111-AA', 'register');
if ($linked !== 'Guest-TZ-A1111-AA') {
    fail('register did not keep the guest code');
}
$participantId = $manager->linkHead2HeadParticipant($userA);
if ($participantId !== $originalId) {
    fail('participant id changed');
}

$row = $conn->query(
    "SELECT guest_code, user_id FROM h2h_participant WHERE participant_id = {$originalId}"
)->fetch_assoc();
if ($row['guest_code'] !== 'Guest-TZ-A1111-AA' || (int) $row['user_id'] !== $userA) {
    fail('original participant was not linked to the new account');
}
$again = $manager->linkHead2HeadParticipant($userA);
if ($again !== $originalId) {
    fail('second link did not keep the same participant');
}

$manager->linkGuestToUser($userA, 'Guest-TZ-A2222-BB', 'login');
$stored = $manager->getGuestCodeForUser($userA);
if ($stored !== 'Guest-TZ-A1111-AA') {
    fail('a later browser replaced the account guest code');
}
$other = $conn->query(
    "SELECT user_id FROM h2h_participant WHERE participant_id = {$otherId}"
)->fetch_assoc();
if ($other['user_id'] !== null) {
    fail('the other browser guest was linked to the account');
}
$still = $conn->query(
    "SELECT user_id FROM h2h_participant WHERE participant_id = {$originalId}"
)->fetch_assoc();
if ((int) $still['user_id'] !== $userA) {
    fail('the original participant link was overwritten');
}

$conn->query(
    "INSERT INTO h2h_participant (guest_code, user_id) VALUES ('Guest-TZ-A3333-CC', {$userB})"
);
$conn->query("UPDATE users SET guest_code = 'Guest-TZ-A3333-CC' WHERE user_id = {$userC}");
if ($manager->linkHead2HeadParticipant($userC) !== null) {
    fail('stole a participant already linked to another account');
}
$ownedByB = (int) $conn->query(
    "SELECT user_id FROM h2h_participant WHERE guest_code = 'Guest-TZ-A3333-CC'"
)->fetch_row()[0];
if ($ownedByB !== $userB) {
    fail('existing participant user id changed');
}

$conn->query("UPDATE users SET guest_code = 'Guest-TZ-A4444-DD' WHERE user_id = {$userC}");
$conn->query("INSERT INTO h2h_participant (user_id) VALUES ({$userC})");
$conn->query("INSERT INTO h2h_participant (guest_code) VALUES ('Guest-TZ-A4444-DD')");
if ($manager->linkHead2HeadParticipant($userC) !== null) {
    fail('attached a second participant to an account that already has one');
}
$unlinked = $conn->query(
    "SELECT user_id FROM h2h_participant WHERE guest_code = 'Guest-TZ-A4444-DD'"
)->fetch_assoc();
if ($unlinked['user_id'] !== null) {
    fail('guest history was moved onto the account participant');
}

$participantsAfter = (int) $conn->query('SELECT COUNT(*) FROM h2h_participant')->fetch_row()[0];
if ($participantsAfter !== $participantsBefore + 3) {
    fail('linking created or removed a participant');
}

echo "head2head guest link checks passed\n";
