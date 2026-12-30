"""Private, reusable references to completed Studio takes."""

from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
import json
import unicodedata
from uuid import uuid4

from .loop_commitment import _descriptor, bake_loop_tile_v1
from .loop_storage import schema as loop_schema
from .master_files import Master, MasterStore
from .queue import QueueFull, Store
from .sfx_master import MAX_SFX_BYTES, SfxMasterStore
from .staged_zip import MAX_TRACKS


class StaleTake(ValueError):
    """The caller must reload before overwriting changed metadata."""


def searchable(value):
    return unicodedata.normalize("NFKC", value).casefold()


def clean_query(value):
    if len(value) > 160 or (value and not value.isprintable()):
        raise ValueError("Invalid search")
    return searchable(value).split()


def label(value, limit, *, optional=False):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid text")
    value = value.strip()
    if (not value and not optional) or (value and not value.isprintable()):
        raise ValueError("Invalid text")
    return value


def metadata(fields):
    values = {}
    for key, value in fields.items():
        if key == "title":
            values[key] = label(value, 120)
        elif key in {"artist", "description"}:
            values[key] = label(value, 240 if key == "description" else 120, optional=True)
        elif key == "year":
            if value is not None and (type(value) is not int or not 1 <= value <= 9999):
                raise ValueError("Invalid year")
            values[key] = value
        elif key == "tags":
            if not isinstance(value, list) or len(value) > 16:
                raise ValueError("Invalid tags")
            tags = {}
            for tag in value:
                tag = label(tag, 36)
                tags.setdefault(searchable(tag), tag)
            values[key] = list(tags.values())
        elif key in {"favorite", "archived"}:
            if type(value) is not bool:
                raise ValueError("Expected true or false")
            values[key] = value
        else:
            raise ValueError("Unknown metadata field")
    return values


DEFAULTS = {"artist": "", "description": "", "year": None, "tags": [],
            "favorite": False, "archived": False}
SELECT = """
    SELECT t.id, t.metadata, t.revision, t.recipe,
        EXISTS(SELECT 1 FROM job_pcm24 WHERE job_id=t.job_id) AS native_pcm24,
        (SELECT json_group_array(json_object('id',id,'saved_revision',saved_revision))
         FROM (SELECT id,saved_revision FROM kept_sound_versions
               WHERE take_id=t.id ORDER BY saved_revision)) AS versions
    FROM kept_takes t WHERE t.owner=?
"""


def _select(db):
    if loop_schema(db) == 1:
        return SELECT
    return SELECT.replace(
        "json_object('id',id,'saved_revision',saved_revision)",
        """json(CASE WHEN kind='edit' THEN json_object('id',id,'saved_revision',saved_revision)
             ELSE json_object('id',id,'kind',kind) END)""",
    ).replace("SELECT id,saved_revision", "SELECT id,saved_revision,kind")


def baked_version_master(db, version):
    if version is None or "kind" not in version.keys() or version["kind"] == "edit":
        return None
    desc = db.execute("""
        SELECT sha256,size,channels,sample_rate,frames FROM audio_masters WHERE sha256=?
    """, (version["baked_master_hash"],)).fetchone()
    if (version["kind"] != "loop_tile_v1" or desc is None
            or sha256(version["recipe"].encode("utf-8")).hexdigest() != version["commitment_sha256"]):
        raise ValueError("Invalid saved loop identity")
    master = Master(*desc)
    recipe = json.loads(version["recipe"])
    if (not isinstance(recipe, dict)
            or recipe.get("algorithm") != "studio-linear-loop-tile-v1"
            or recipe.get("baked") != asdict(master)
            or not 44 <= master.size <= MAX_SFX_BYTES
            or master.size != 44 + master.frames * master.channels * 2):
        raise ValueError("Invalid saved loop geometry")
    return master


def public_take(row):
    recipe = json.loads(row["recipe"])
    return dict(json.loads(row["metadata"]), id=row["id"], revision=row["revision"],
                kind=recipe["kind"], duration=recipe["duration"], model=recipe["model"],
                mode=recipe.get("mode"), versions=json.loads(row["versions"]),
                **({"native_pcm24": True} if row["native_pcm24"] else {}))


class Library(Store):
    """A kept original owns its audio reference independently of the job."""

    def search(self, owner, query, favorites, archived, collection=None, *, kind=None):
        terms = clean_query(query)
        with closing(self._connect()) as db:
            if collection is None:
                rows = db.execute(_select(db) + " ORDER BY t.position DESC", (owner,)).fetchall()
            else:
                if db.execute("SELECT 1 FROM collections WHERE owner=? AND id=?",
                              (owner, collection)).fetchone() is None:
                    return None
                rows = db.execute(_select(db) + """
                    AND EXISTS(SELECT 1 FROM collection_members
                               WHERE collection_id=? AND take_id=t.id)
                    ORDER BY t.position DESC
                """, (owner, collection)).fetchall()
        takes = []
        for row in rows:
            take = public_take(row)
            if kind is not None and take["kind"] != kind:
                continue
            if take["archived"] != archived or favorites and not take["favorite"]:
                continue
            search = searchable(" ".join([take["title"], take["artist"], take["description"],
                                          *take["tags"], json.loads(row["recipe"]).get("prompt","")]))
            if all(term in search for term in terms):
                takes.append(take)
        return takes

    def collections(self, owner):
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id,name FROM collections WHERE owner=? ORDER BY name_key", (owner,))]

    def create_collection(self, owner, name):
        name = label(name,80)
        key = searchable(name)
        with self._write() as db:
            existing = db.execute("SELECT id,name FROM collections WHERE owner=? AND name_key=?",
                                  (owner,key)).fetchone()
            if existing:
                return False, dict(existing)
            if db.execute("SELECT count(*) FROM collections WHERE owner=?", (owner,)).fetchone()[0] >= 32:
                raise QueueFull("This library has reached its private collection limit.")
            item = {"id":uuid4().hex,"name":name}
            db.execute("INSERT INTO collections(id,owner,name,name_key) VALUES (?,?,?,?)",
                       (item["id"],owner,name,key))
            return True, item

    def set_membership(self, owner, collection_id, take_id, included):
        with self._write() as db:
            owns_both = db.execute("""
                SELECT 1 FROM collections c JOIN kept_takes t ON t.owner=c.owner
                WHERE c.owner=? AND c.id=? AND t.id=?
            """, (owner, collection_id, take_id)).fetchone()
            if owns_both is None:
                return False
            if included:
                db.execute("INSERT INTO collection_members VALUES (?,?) ON CONFLICT DO NOTHING",
                           (collection_id,take_id))
            else:
                db.execute("DELETE FROM collection_members WHERE collection_id=? AND take_id=?",
                           (collection_id,take_id))
            return True

    def keep(self, owner, job_id, fields):
        data = DEFAULTS | metadata(fields)
        with self._write() as db:
            existing = db.execute(_select(db) + " AND t.job_id=?", (owner,job_id)).fetchone()
            if existing:
                return False, public_take(existing)
            if not self._keep_original(db,owner,job_id,uuid4().hex,data):
                return None
            return True, public_take(db.execute(_select(db) + " AND t.job_id=?", (owner,job_id)).fetchone())

    def _keep_original(self, db, owner, job_id, take_id, data):
        if db.execute("SELECT 1 FROM visible_jobs WHERE owner=? AND id=? AND status='ready'",
                      (owner,job_id)).fetchone() is None:
            return False
        if db.execute("SELECT count(*) FROM kept_takes WHERE owner=?", (owner,)).fetchone()[0] >= self.stored_limit:
            raise QueueFull("This library has reached its private take limit.")
        return db.execute("""
            INSERT INTO kept_takes (id,job_id,owner,recipe,metadata,audio,master_hash)
            SELECT ?,id,owner,json_remove(recipe,'$.lyrics'),?,audio,master_hash FROM visible_jobs
            WHERE owner=? AND id=? AND status='ready'
        """, (take_id,json.dumps(data),owner,job_id)).rowcount == 1

    def update(self, owner, take_id, revision, fields):
        data = metadata(fields)
        with self._write() as db:
            row = db.execute(_select(db) + " AND t.id=?", (owner, take_id)).fetchone()
            if row is None:
                return None
            if row["revision"] != revision:
                raise StaleTake("This take changed. Reload the library before editing.")
            previous = json.loads(row["metadata"])
            updated = previous | data
            if updated == previous:
                return public_take(row)
            db.execute("UPDATE kept_takes SET metadata=?, revision=revision+1 WHERE id=?",
                       (json.dumps(updated), take_id))
            return public_take(db.execute(_select(db) + " AND t.id=?", (owner, take_id)).fetchone())

    def keep_edit(self, owner, job_id, revision):
        """Pin exactly one saved recipe, with retry semantics after editor changes."""
        with self._write() as db:
            row = db.execute("""
                SELECT s.revision, s.recipe FROM visible_jobs j LEFT JOIN sound_edits s ON s.job_id=j.id
                WHERE j.owner=? AND j.id=? AND j.status='ready' AND json_extract(j.recipe,'$.kind')='sfx'
            """, (owner, job_id)).fetchone()
            if row is None:
                return None
            take = db.execute("SELECT id FROM kept_takes WHERE owner=? AND job_id=?", (owner,job_id)).fetchone()
            take_id = take["id"] if take else None
            existing = db.execute("""
                SELECT id FROM kept_sound_versions WHERE take_id=? AND saved_revision=?
            """, (take_id, revision)).fetchone()
            if existing:
                return False, self._version_result(take_id, existing["id"], revision)
            if row["revision"] != revision:
                raise StaleTake("Save or reload the edit before keeping this version.")
            if take_id is None:
                take_id = uuid4().hex
                data = DEFAULTS | {"title": "Sound effect " + job_id[:8]}
                self._keep_original(db,owner,job_id,take_id,data)
            if db.execute("SELECT count(*) FROM kept_sound_versions WHERE take_id=?",
                          (take_id,)).fetchone()[0] >= 16:
                raise QueueFull("This take has reached its private version limit.")
            version_id = uuid4().hex
            if loop_schema(db) == 2:
                db.execute("""INSERT INTO kept_sound_versions(id,take_id,kind,saved_revision,recipe)
                              VALUES (?,?,'edit',?,?)""",
                           (version_id, take_id, revision, row["recipe"]))
            else:
                db.execute("INSERT INTO kept_sound_versions(id,take_id,saved_revision,recipe) VALUES (?,?,?,?)",
                           (version_id, take_id, revision, row["recipe"]))
            return True, self._version_result(take_id, version_id, revision)

    @staticmethod
    def _loop_source_row(db, owner, job_id):
        return db.execute("""
            SELECT j.attempt,j.audio,j.master_hash,m.sha256,m.size,m.channels,m.sample_rate,m.frames
            FROM jobs j LEFT JOIN audio_masters m ON m.sha256=j.master_hash
            WHERE j.owner=? AND j.id=? AND j.status='ready' AND json_extract(j.recipe,'$.kind')='sfx'
        """, (owner, job_id)).fetchone()

    def keep_loop(self, owner, job_id, positions, *, authorize_commit, cancelled=lambda: False):
        """Internal writer. Caller supplies media admission and a linearized auth fence."""
        with closing(self._connect()) as db:
            if loop_schema(db) != 2:
                raise ValueError("Baked loops require an explicitly migrated catalog")
            snapshot = self._loop_source_row(db, owner, job_id)
        if snapshot is None:
            return None
        names = ("sha256","size","channels","sample_rate","frames")
        store = MasterStore(self.master_root)
        source = snapshot["audio"]
        if source is None:
            origin = Master(*(snapshot[name] for name in names))
            _, blocks = SfxMasterStore(store).ranged(origin)
            source = b"".join(blocks)
        else:
            if len(source) > self.MAX_WAV_BYTES:
                raise ValueError("SFX source exceeds the inline byte limit")
            origin = _descriptor(source)
        commitment, tile = bake_loop_tile_v1(source, origin, **positions)
        if cancelled():
            raise StaleTake("Loop keep was cancelled.")
        published = store.publish(BytesIO(tile), byte_limit=MAX_SFX_BYTES, cancelled=cancelled)
        if published != commitment.baked:
            raise ValueError("Saved loop differs from its commitment")
        canonical = commitment.canonical_bytes()
        digest = commitment.digest()

        # The authorization context must coordinate revocation and remain held
        # until _write exits and commits; an ordinary callback is not a fence.
        with authorize_commit(owner) as require_current, self._write() as db:
            if cancelled() or self._loop_source_row(db, owner, job_id) != snapshot:
                raise StaleTake("Loop source changed before it could be kept.")
            existing = db.execute("SELECT id FROM kept_takes WHERE owner=? AND job_id=?",
                                  (owner, job_id)).fetchone()
            take_id = existing["id"] if existing else uuid4().hex
            row = db.execute("""
                SELECT * FROM kept_sound_versions WHERE take_id=? AND commitment_sha256=?
            """, (take_id, digest)).fetchone()
            if row:
                if baked_version_master(db, row) != published or row["recipe"].encode() != canonical:
                    raise ValueError("Saved loop commitment collision")
                if require_current is not None:
                    require_current()
                return False, {"take_id": take_id, "version": {"id": row["id"], "kind": "loop_tile_v1"}}
            if db.execute("SELECT count(*) FROM kept_sound_versions WHERE take_id=?",
                          (take_id,)).fetchone()[0] >= 16:
                raise QueueFull("This take has reached its private version limit.")
            if not existing:
                self._keep_original(db, owner, job_id, take_id,
                                    DEFAULTS | {"title": "Sound effect " + job_id[:8]})
            self._register_master(db, published)
            version = uuid4().hex
            db.execute("""INSERT INTO kept_sound_versions
                        (id,take_id,kind,recipe,commitment_sha256,baked_master_hash)
                        VALUES (?,?,'loop_tile_v1',?,?,?)""",
                       (version,take_id,canonical.decode("ascii"),digest,published.sha256))
            if require_current is not None:
                require_current()
            return True, {"take_id": take_id, "version": {"id": version, "kind": "loop_tile_v1"}}

    @staticmethod
    def _version_result(take_id, version_id, revision):
        return {"take_id": take_id, "version": {"id": version_id, "saved_revision": revision}}

    @staticmethod
    def _current_project(db, owner):
        row = db.execute("""
            SELECT p.take_id,p.version_id,
                   json_extract(t.metadata,'$.title') AS title,
                   (t.id IS NOT NULL AND COALESCE(json_extract(t.metadata,'$.archived'),0)=0
                    AND (p.version_id IS NULL OR v.id IS NOT NULL)) AS available
            FROM current_project_audio p
            LEFT JOIN kept_takes t ON t.id=p.take_id AND t.owner=p.owner
            LEFT JOIN kept_sound_versions v ON v.id=p.version_id AND v.take_id=t.id
            WHERE p.owner=?
        """, (owner,)).fetchone()
        if row is None:
            return {"audio": None}
        active = bool(row["available"])
        return {"audio": {"take_id": row["take_id"], "version_id": row["version_id"],
                          "title": row["title"], "available": active,
                          "audio_url": "/api/current-project/audio" if active else None,
                          "download_url": "/api/current-project/export.wav" if active else None}}

    def current_project(self, owner):
        with closing(self._connect()) as db:
            return self._current_project(db,owner)

    @staticmethod
    def _active_project_reference(db, owner, take_id, version_id):
        return db.execute("""
            SELECT 1 FROM kept_takes t
            LEFT JOIN kept_sound_versions v ON v.id=? AND v.take_id=t.id
            WHERE t.id=? AND t.owner=? AND COALESCE(json_extract(t.metadata,'$.archived'),0)=0
            AND (? IS NULL OR v.id IS NOT NULL)
        """, (version_id,take_id,owner,version_id)).fetchone() is not None

    @staticmethod
    def _project_items(db, owner):
        version_kind = "NULL" if loop_schema(db) == 1 else "v.kind"
        rows = db.execute(f"""
            SELECT p.take_id,p.version_id,json_extract(t.metadata,'$.title') AS title,
                   {version_kind} AS version_kind,
                   (t.id IS NOT NULL AND COALESCE(json_extract(t.metadata,'$.archived'),0)=0
                    AND (p.version_id IS NULL OR v.id IS NOT NULL)) AS available
            FROM current_project_items p
            LEFT JOIN kept_takes t ON t.id=p.take_id AND t.owner=p.owner
            LEFT JOIN kept_sound_versions v ON v.id=p.version_id AND v.take_id=t.id
            WHERE p.owner=? ORDER BY p.position
        """, (owner,)).fetchall()
        items = []
        for row in rows:
            item = dict(row, available=bool(row["available"]))
            if item["version_kind"] != "loop_tile_v1":
                del item["version_kind"]
            items.append(item)
        return {"items": items}

    def project_items(self, owner):
        with closing(self._connect()) as db:
            return self._project_items(db,owner)

    def change_project_item(self, owner, action, take_id, version_id):
        with self._write() as db:
            if action == "remove":
                db.execute("""
                    DELETE FROM current_project_items WHERE owner=? AND take_id=? AND version_id IS ?
                """, (owner,take_id,version_id))
            elif action == "add":
                if not self._active_project_reference(db,owner,take_id,version_id):
                    return None
                known = db.execute("""
                    SELECT 1 FROM current_project_items WHERE owner=? AND take_id=? AND version_id IS ?
                """,(owner,take_id,version_id)).fetchone()
                if not known:
                    if db.execute("SELECT COUNT(*) FROM current_project_items WHERE owner=?",
                                  (owner,)).fetchone()[0] >= MAX_TRACKS:
                        raise QueueFull("Current Project has reached its export item limit.")
                    db.execute("""
                        INSERT INTO current_project_items (owner,take_id,version_id) VALUES (?,?,?)
                    """,(owner,take_id,version_id))
            else:
                raise ValueError("Invalid project action")
            return self._project_items(db,owner)

    def set_current_project(self, owner, take_id, version_id):
        """Set one private reference; never copy audio or alter Library metadata."""
        with self._write() as db:
            if take_id is None:
                db.execute("DELETE FROM current_project_audio WHERE owner=?", (owner,))
                return {"audio": None}
            if not self._active_project_reference(db,owner,take_id,version_id):
                return None
            db.execute("""
                INSERT INTO current_project_audio (owner,take_id,version_id) VALUES (?,?,?)
                ON CONFLICT(owner) DO UPDATE SET take_id=excluded.take_id,version_id=excluded.version_id
                WHERE take_id IS NOT excluded.take_id OR version_id IS NOT excluded.version_id
            """, (owner,take_id,version_id))
            return self._current_project(db,owner)

    def current_project_matches(self, owner, take_id, version_id):
        audio = self.current_project(owner)["audio"]
        return bool(audio and audio["available"] and
                    (audio["take_id"],audio["version_id"]) == (take_id,version_id))

    def version_source(self, owner, take_id, version_id):
        source = self.export_source(owner, take_id, version_id)
        return (source[0], source[2]) if source is not None else None

    def export_source(self, owner, take_id, version_id=None):
        """Snapshot the owned audio, optional edit and display metadata together."""
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT t.audio,t.metadata,v.recipe AS edit,
                    m.sha256,m.size,m.channels,m.sample_rate,m.frames
                FROM kept_takes t LEFT JOIN audio_masters m ON m.sha256=t.master_hash
                LEFT JOIN kept_sound_versions v ON v.take_id=t.id AND v.id=?
                WHERE t.owner=? AND t.id=? AND (? IS NULL OR v.id IS NOT NULL)
            """, (version_id,owner,take_id,version_id)).fetchone()
            if row is None:
                return None
            saved = (db.execute("SELECT * FROM kept_sound_versions WHERE id=? AND take_id=?",
                                (version_id,take_id)).fetchone() if version_id is not None else None)
            baked = baked_version_master(db, saved)
        if baked is not None:
            with MasterStore(self.master_root).open(baked) as stream:
                payload = stream.read(baked.size + 1)
            if _descriptor(payload) != baked:
                raise ValueError("Saved loop WAV failed integrity verification")
            return payload, json.loads(row["metadata"]), None
        audio = row["audio"]
        if audio is None:
            master = Master(*(row[key] for key in ("sha256","size","channels","sample_rate","frames")))
            store = MasterStore(self.master_root)
            if row["edit"] is not None:
                # A saved version can only refer to a bounded SFX master.
                _, blocks = SfxMasterStore(store).ranged(master)
                audio = b"".join(blocks)
                if sha256(audio).hexdigest() != master.sha256:
                    raise ValueError("Sound master identity changed")
            else:
                with store.open(master) as stream:
                    audio = stream.read(master.size)
                    if len(audio) != master.size:
                        raise OSError("Incomplete retained master")
        return audio,json.loads(row["metadata"]),json.loads(row["edit"]) if row["edit"] else None

    def export_pcm24(self, owner, take_id):
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT m.sha256,m.size,m.channels,m.sample_rate,m.frames,t.metadata
                FROM kept_takes t JOIN job_pcm24 p ON p.job_id=t.job_id
                JOIN audio_masters m ON m.sha256=p.master_hash
                WHERE t.owner=? AND t.id=?
            """, (owner, take_id)).fetchone()
        if row is None:
            return None
        descriptor = Master(*tuple(row)[:5])
        with MasterStore(self.master_root).open(descriptor) as stream:
            audio = stream.read(descriptor.size)
        if sha256(audio).hexdigest() != descriptor.sha256:
            raise ValueError("24-bit master integrity changed")
        return audio,json.loads(row["metadata"]),None

    def take_audio(self, owner, id):
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT t.audio FROM kept_takes t WHERE t.id=? AND t.owner=?
            """, (id, owner)).fetchone()
            return row["audio"] if row is not None else None


    def take_master(self, owner, take_id, *, version_id=None):
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT m.sha256,m.size,m.channels,m.sample_rate,m.frames
                FROM kept_takes t JOIN audio_masters m ON m.sha256=t.master_hash
                WHERE t.owner=? AND t.id=? AND (? IS NULL OR EXISTS (
                    SELECT 1 FROM kept_sound_versions v WHERE v.take_id=t.id AND v.id=?
                ))
            """, (owner,take_id,version_id,version_id)).fetchone()
            return Master(*row) if row else None
