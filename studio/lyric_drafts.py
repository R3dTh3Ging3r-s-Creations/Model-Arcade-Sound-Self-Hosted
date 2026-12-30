"""Owner-private lyric drafts with immutable, explicitly selectable revisions."""
from contextlib import closing
from uuid import uuid4

from .queue import QueueFull, Store

MAX_LYRICS_LENGTH = 4_000
MAX_DRAFTS = 24
MAX_DRAFT_REVISIONS = 128


class StaleDraft(ValueError):
    """Reload before saving, or submit an existing revision explicitly."""


class DraftLimit(QueueFull):
    """The local lyric draft or revision limit was reached."""


def _clean_lyrics(lyrics):
    if not isinstance(lyrics, str) or len(lyrics) > MAX_LYRICS_LENGTH:
        raise ValueError(f"Lyrics must be text up to {MAX_LYRICS_LENGTH} characters")
    lyrics = lyrics.replace("\r\n", "\n").replace("\r", "\n")
    if any(not char.isprintable() and char not in "\n\t" for char in lyrics):
        raise ValueError("Unsupported lyric characters")
    return lyrics


def _check_revision(revision):
    if type(revision) is not int or not 1 <= revision <= MAX_DRAFT_REVISIONS:
        raise ValueError("Invalid lyric draft revision")


_LATEST = """
    SELECT d.id, r.revision, r.lyrics
    FROM lyric_drafts d JOIN lyric_draft_revisions r ON r.draft_id=d.id
    WHERE d.owner=? AND r.revision=(
        SELECT MAX(prior.revision) FROM lyric_draft_revisions prior WHERE prior.draft_id=d.id
    )
"""


class LyricDrafts(Store):
    def __init__(self, path):
        super().__init__(path)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS lyric_drafts (
                    id TEXT PRIMARY KEY NOT NULL,
                    owner TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS lyric_drafts_by_owner ON lyric_drafts(owner);
                CREATE TABLE IF NOT EXISTS lyric_draft_revisions (
                    position INTEGER PRIMARY KEY,
                    draft_id TEXT NOT NULL REFERENCES lyric_drafts(id) ON DELETE RESTRICT,
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    lyrics TEXT NOT NULL,
                    UNIQUE(draft_id, revision)
                );
            """)

    def list(self, owner):
        """Return the latest saved state of each owned draft, most recently changed first."""
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(_LATEST + " ORDER BY r.position DESC", (owner,))]

    def get(self, owner, draft_id):
        with closing(self._connect()) as db:
            row = db.execute(_LATEST + " AND d.id=?", (owner, draft_id)).fetchone()
            return dict(row) if row is not None else None

    def create(self, owner, lyrics=""):
        if not isinstance(owner, str) or not owner:
            raise ValueError("Lyric draft owner is required")
        lyrics = _clean_lyrics(lyrics)
        with self._write() as db:
            count = db.execute("SELECT COUNT(*) FROM lyric_drafts WHERE owner=?", (owner,)).fetchone()[0]
            if count >= MAX_DRAFTS:
                raise DraftLimit(f"Draft limit reached ({MAX_DRAFTS} per account)")
            draft_id = uuid4().hex
            db.execute("INSERT INTO lyric_drafts (id,owner) VALUES (?,?)", (draft_id,owner))
            db.execute("INSERT INTO lyric_draft_revisions (draft_id,revision,lyrics) VALUES (?,1,?)",
                       (draft_id,lyrics))
            return dict(id=draft_id, revision=1, lyrics=lyrics)

    def save(self, owner, draft_id, revision, lyrics):
        """Only the latest revision may be written; identical autosaves don't consume history."""
        _check_revision(revision)
        lyrics = _clean_lyrics(lyrics)
        with self._write() as db:
            row = db.execute(_LATEST + " AND d.id=?", (owner,draft_id)).fetchone()
            if row is None:
                return None
            if row["revision"] != revision:
                raise StaleDraft("Draft changed. Reload it before saving.")
            if row["lyrics"] == lyrics:
                return dict(row)
            if revision >= MAX_DRAFT_REVISIONS:
                raise DraftLimit(f"Revision limit reached ({MAX_DRAFT_REVISIONS}). Create a new draft to keep editing.")
            revision += 1
            db.execute("INSERT INTO lyric_draft_revisions (draft_id,revision,lyrics) VALUES (?,?,?)",
                       (draft_id,revision,lyrics))
            return dict(id=draft_id, revision=revision, lyrics=lyrics)

    def snapshot(self, owner, draft_id, revision, recipe):
        """Copy exact saved lyrics into a new recipe; caller validates and serializes it."""
        _check_revision(revision)
        if (not isinstance(recipe, dict) or recipe.get("kind") != "music"
                or recipe.get("mode") != "lyrics" or recipe.get("lyrics") is not None):
            raise ValueError("Select music lyrics mode and submit a draft or inline lyrics, not both")
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT r.lyrics FROM lyric_drafts d LEFT JOIN lyric_draft_revisions r
                  ON r.draft_id=d.id AND r.revision=?
                WHERE d.owner=? AND d.id=?
            """, (revision,owner,draft_id)).fetchone()
        if row is None:
            return None
        lyrics = row["lyrics"]
        if lyrics is None:
            raise StaleDraft("That saved lyric revision does not exist")
        if not lyrics.strip():
            raise ValueError("Save some lyrics before submitting this draft")
        return dict(recipe, lyrics=lyrics)
