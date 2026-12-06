"""Append-only SQLite migrations; each version is applied transactionally."""

import sqlite3

MIGRATIONS = (
    (
        """CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL,
           created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE turns (
           id INTEGER PRIMARY KEY,
           session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
           prompt TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '', provider TEXT NOT NULL,
           model TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
           status TEXT NOT NULL CHECK(status IN ('completed','cancelled','interrupted','failed'))
           )""",
        "CREATE INDEX turns_by_session ON turns(session_id, id)",
    ),
    (
        """CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL,
           created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        """CREATE TABLE chronicle (id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL,
           detail TEXT NOT NULL, source TEXT NOT NULL, event_key TEXT UNIQUE)""",
        """CREATE TABLE records (id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN
           ('system_inventory','project','decision','task','environment_change')),
           title TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL,
           source TEXT NOT NULL)""",
        """INSERT INTO chronicle(at,kind,detail,source,event_key) VALUES (
           '2026-12-05', 'first_contact',
           'First real inference with GPT-6 Luna: “Hello, Genesis!”; GPT-6.2 Sol also succeeded.',
           'Imported: project owner report, December 5, 2026', 'first_contact_import')""",
    ),
    (
        "ALTER TABLE turns ADD COLUMN generation_id TEXT",
        "UPDATE turns SET generation_id = lower(hex(randomblob(16)))",
        "CREATE UNIQUE INDEX turns_by_generation ON turns(generation_id)",
        """CREATE TRIGGER turns_require_generation BEFORE INSERT ON turns
           WHEN NEW.generation_id IS NULL OR length(NEW.generation_id) <> 32
           BEGIN SELECT RAISE(ABORT, 'Missing generation identity'); END""",
        """CREATE TRIGGER turns_keep_identity BEFORE UPDATE OF generation_id, session_id ON turns
           WHEN NEW.generation_id IS NOT OLD.generation_id OR NEW.session_id IS NOT OLD.session_id
           BEGIN SELECT RAISE(ABORT, 'Generation identity is immutable'); END""",
    ),
    (
        """CREATE TABLE tool_calls (
           id INTEGER PRIMARY KEY, generation_id TEXT NOT NULL
             REFERENCES turns(generation_id) ON DELETE CASCADE,
           call_id TEXT NOT NULL, name TEXT NOT NULL, arguments TEXT NOT NULL,
           status TEXT NOT NULL, result TEXT NOT NULL, duration_ms INTEGER NOT NULL,
           recorded_at TEXT NOT NULL, UNIQUE(generation_id, call_id))""",
    ),
    (
        "ALTER TABLE tool_calls ADD COLUMN proposed_at TEXT",
        "ALTER TABLE tool_calls ADD COLUMN confirmation_ms INTEGER",
        "ALTER TABLE tool_calls ADD COLUMN execution_ms INTEGER",
    ),
    (
        """CREATE TABLE workshop_changes (
           id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, path TEXT NOT NULL,
           action TEXT NOT NULL, generation_id TEXT, status TEXT NOT NULL,
           proposed_at TEXT NOT NULL,
           approved_at TEXT, finished_at TEXT, previous TEXT, after_fingerprint TEXT)""",
    ),
    ("ALTER TABLE workshop_changes ADD COLUMN execution_ms INTEGER",),
    (
        """CREATE TABLE forge_runs (
           id TEXT PRIMARY KEY, generation_id TEXT NOT NULL, operation TEXT NOT NULL,
           entry TEXT NOT NULL, manifest TEXT NOT NULL, preview TEXT NOT NULL,
           runtime TEXT NOT NULL, proposed_at TEXT NOT NULL, approved_at TEXT,
           launched_at TEXT, finished_at TEXT, status TEXT NOT NULL
           CHECK(status IN ('proposed','approved','denied','launched','interrupted','uncertain',
                            'finished')),
           result TEXT)""",
    ),
)


def migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise sqlite3.DatabaseError("Genesis memory schema is newer than this application.")
    for next_version, statements in enumerate(MIGRATIONS[version:], version + 1):
        for statement in statements:
            db.execute(statement)
        db.execute(f"PRAGMA user_version = {next_version}")
