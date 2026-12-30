"""Explicit migration for an isolated, backed-up Studio loop catalog."""

LEGACY_COLUMNS = ("id", "take_id", "saved_revision", "recipe")
PROJECT_CHILDREN = {"current_project_audio", "current_project_items"}
VERSION_TABLE = "kept_sound_versions"
CREATE_REPLACEMENT = """
    CREATE TABLE kept_sound_versions_rebuild (
      id TEXT PRIMARY KEY NOT NULL,
      take_id TEXT NOT NULL REFERENCES kept_takes(id) ON DELETE RESTRICT,
      kind TEXT NOT NULL CHECK(kind IN ('edit','loop_tile_v1')),
      saved_revision INTEGER,
      recipe TEXT NOT NULL,
      commitment_sha256 TEXT,
      baked_master_hash TEXT REFERENCES audio_masters(sha256) ON DELETE RESTRICT,
      CHECK(
        (kind='edit' AND typeof(saved_revision)='integer' AND saved_revision>0
          AND commitment_sha256 IS NULL AND baked_master_hash IS NULL) OR
        (kind='loop_tile_v1' AND saved_revision IS NULL
          AND typeof(commitment_sha256)='text' AND length(commitment_sha256)=64
          AND commitment_sha256 NOT GLOB '*[^0-9a-f]*'
          AND typeof(baked_master_hash)='text' AND length(baked_master_hash)=64
          AND baked_master_hash NOT GLOB '*[^0-9a-f]*'))
    )
"""


def legacy_versions(db):
    return db.execute("""
        SELECT id,take_id,saved_revision,CAST(recipe AS BLOB)
        FROM kept_sound_versions ORDER BY id
    """).fetchall()


def project_links(db):
    return tuple(db.execute(f"SELECT owner,take_id,version_id FROM {table}").fetchall()
                 for table in sorted(PROJECT_CHILDREN))


def observe(db):
    return (legacy_versions(db), project_links(db), db.execute("""
        SELECT name,sql FROM sqlite_schema ORDER BY name
    """).fetchall())


def schema(db):
    columns = tuple(row[1] for row in db.execute("PRAGMA table_info(kept_sound_versions)"))
    marker = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='loop_storage_revision'").fetchone()
    typed = ("id", "take_id", "kind", "saved_revision", "recipe",
             "commitment_sha256", "baked_master_hash")
    if marker is None and columns == LEGACY_COLUMNS:
        return 1
    if marker is not None and columns == typed:
        versions = [row[0] for row in db.execute("SELECT version FROM loop_storage_revision")]
        if versions == [2]:
            return 2
    raise ValueError("Unknown loop storage schema")


def migrate_clone(db, *, after_rename=lambda: None):
    """Migrate an offline clone on an exclusive connection; never called by startup."""
    if db.in_transaction or db.row_factory is not None:
        raise ValueError("Migration requires a dedicated offline clone connection")
    db.execute("PRAGMA foreign_keys=ON")
    if schema(db) != 1 or tuple(row[1] for row in db.execute("PRAGMA table_info(kept_sound_versions)")) != LEGACY_COLUMNS:
        raise ValueError("Loop catalog is not in the expected legacy schema")
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.execute("BEGIN EXCLUSIVE")
        tables = db.execute("""
            SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'
        """).fetchall()
        inbound = {name for name, in tables
                   if any(row[2] == VERSION_TABLE for row in
                          db.execute("SELECT * FROM pragma_foreign_key_list(?)", (name,)))}
        if (inbound != PROJECT_CHILDREN or db.execute("""
            SELECT 1 FROM sqlite_schema
            WHERE tbl_name=? AND type IN ('index','trigger') AND sql IS NOT NULL
        """, (VERSION_TABLE,)).fetchone()):
            raise ValueError("Loop catalog has an unreviewed dependency")
        before = observe(db)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Loop catalog starts with incomplete references")
        db.execute(CREATE_REPLACEMENT)
        db.execute("""
            INSERT INTO kept_sound_versions_rebuild(id,take_id,kind,saved_revision,recipe)
            SELECT id,take_id,'edit',saved_revision,recipe FROM kept_sound_versions
        """)
        db.execute("DROP TABLE kept_sound_versions")
        db.execute("ALTER TABLE kept_sound_versions_rebuild RENAME TO kept_sound_versions")
        db.execute("""
            CREATE UNIQUE INDEX kept_sound_edit_revision ON kept_sound_versions(take_id,saved_revision)
            WHERE kind='edit'
        """)
        db.execute("""
            CREATE UNIQUE INDEX kept_sound_tile_commitment ON kept_sound_versions(take_id,commitment_sha256)
            WHERE kind='loop_tile_v1'
        """)
        db.execute("CREATE TABLE loop_storage_revision(version INTEGER PRIMARY KEY CHECK(version=2))")
        db.execute("INSERT INTO loop_storage_revision VALUES (2)")
        after_rename()
        if ((legacy_versions(db), project_links(db)) != before[:2]
                or db.execute("PRAGMA foreign_key_check").fetchone()
                or db.execute("PRAGMA quick_check").fetchall() != [("ok",)]):
            raise ValueError("Rebuild changed loop catalog identity or integrity")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys=ON")
