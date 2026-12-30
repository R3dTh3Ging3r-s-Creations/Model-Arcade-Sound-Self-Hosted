"""Snapshot a library collection and stage a bounded WAV ZIP."""
from contextlib import closing, contextmanager
from functools import partial
from hashlib import file_digest
from io import BytesIO
import json
import wave

from .library import Library, baked_version_master
from .master_files import Master, MasterStore
from .sfx_edits import Edit, render_edit
from .sfx_master import SfxMasterStore
from .staged_zip import MAX_BYTES, MAX_TRACKS, ExportTooLarge, StagedTrack, stage_wav_zip


class EmptyExport(ValueError):
    """A private collection exists but has no active takes."""


@contextmanager
def open_inline(library, owner, take_id, edit=None):
    # The payload is immutable and at most the legacy 2 MiB per source.
    with closing(library._connect()) as db:
        row = db.execute("SELECT audio FROM kept_takes WHERE owner=? AND id=?",
                         (owner,take_id)).fetchone()
    if row is None or not isinstance(row["audio"],bytes) or len(row["audio"]) > library.MAX_WAV_BYTES:
        raise ValueError("Missing or invalid inline master")
    with BytesIO(render_edit(row["audio"],edit) if edit is not None else row["audio"]) as audio:
        yield audio


@contextmanager
def open_master_edit(store, master, recipe):
    with BytesIO(store.edit(master, recipe)) as audio:
        yield audio


@contextmanager
def open_baked_master(store, master):
    # Check the same open file used by ZIP, not a path we later reopen.
    # This happens only after staging has accepted the entire archive budget.
    with store.open(master) as wav:
        if file_digest(wav, "sha256").hexdigest() != master.sha256:
            raise ValueError("Saved loop WAV failed integrity verification")
        wav.seek(0)
        yield wav


def version_track(library, db, owner, row, saved, common):
    """Plan the exact rendered length; capture recipe/descriptor before staging."""
    take_id = row["id"]
    if row["kind"] != "sfx":
        raise ValueError("Saved version must belong to SFX")
    baked = baked_version_master(db, saved)
    if baked is not None:
        store = MasterStore(library.master_root)
        return StagedTrack(baked.size, partial(open_baked_master,store,baked),
                           version_id=saved["id"], version_kind="loop_tile_v1", **common)
    recipe = json.loads(saved["recipe"])
    if row["sha256"]:
        master = Master(*(row[key] for key in ("sha256","size","channels","sample_rate","frames")))
        store = SfxMasterStore(MasterStore(library.master_root))
        store.ranged(master)  # Check the bounded profile without reading the file.
        frames, channels = master.frames, master.channels
        source = partial(open_master_edit, store, master, recipe)
    else:
        if type(row["size"]) is not int or not 0 < row["size"] <= library.MAX_WAV_BYTES:
            raise ValueError("Saved version has no bounded editable master")
        raw = db.execute("SELECT audio FROM kept_takes WHERE owner=? AND id=?",
                         (owner,take_id)).fetchone()["audio"]
        with wave.open(BytesIO(raw),"rb") as audio:
            frames, channels = audio.getnframes(), audio.getnchannels()
        source = partial(open_inline,library,owner,take_id,recipe)
    edit = Edit.parse(recipe, frames)
    size = 44 + (edit.end_frame-edit.start_frame)*channels*2
    return StagedTrack(size,source,version_id=saved["id"],
                       saved_revision=saved["saved_revision"],**common)


def snapshot(library: Library, owner, collection):
    """Capture authorized membership, immutable audio references, and display tags."""
    with closing(library._connect()) as db:
        db.execute("BEGIN")
        group = db.execute("SELECT name FROM collections WHERE id=? AND owner=?",
                           (collection,owner)).fetchone()
        if group is None:
            return None
        rows = db.execute("""
            SELECT t.id,t.metadata,json_extract(t.recipe,'$.kind') AS kind,
                   COALESCE(a.size,length(t.audio)) AS size,
                   a.sha256,a.channels,a.sample_rate,a.frames
            FROM collection_members m
            JOIN kept_takes t ON t.id=m.take_id
            LEFT JOIN audio_masters a ON a.sha256=t.master_hash
            WHERE t.owner=? AND m.collection_id=? AND json_extract(t.metadata,'$.archived')=0
            ORDER BY t.position
            LIMIT ?
        """, (owner,collection,MAX_TRACKS+1)).fetchall()
        if not rows:
            raise EmptyExport("This collection has no active takes to export.")
        if len(rows) > MAX_TRACKS:
            raise ExportTooLarge("Collection exceeds the staged ZIP track limit.")
        tracks = []
        for row in rows:
            take_id = row["id"]
            data = json.loads(row["metadata"])
            common = dict(take_id=take_id,kind=row["kind"],title=data["title"],
                          artist=data["artist"],year=data["year"],tags=tuple(data["tags"]))
            if row["sha256"]:
                master = Master(*(row[k] for k in ("sha256","size","channels","sample_rate","frames")))
                source = partial(MasterStore(library.master_root).open,master)
            else:
                source = partial(open_inline,library,owner,take_id)
            if len(tracks) == MAX_TRACKS:
                raise ExportTooLarge("Collection exceeds the staged ZIP track limit.")
            tracks.append(StagedTrack(row["size"],source,**common))
            versions = db.execute("""
                SELECT * FROM kept_sound_versions WHERE take_id=?
                ORDER BY saved_revision LIMIT ?
            """, (take_id,MAX_TRACKS+1-len(tracks))).fetchall()
            if len(tracks)+len(versions)>MAX_TRACKS:
                raise ExportTooLarge("Collection exceeds the staged ZIP track limit.")
            tracks.extend(version_track(library,db,owner,row,version,common) for version in versions)
        return group["name"], tracks


@contextmanager
def collection_zip(library, owner, collection, *, cancelled=lambda: False):
    selection = snapshot(library,owner,collection)
    if selection is None:
        yield None
        return
    name,tracks = selection
    with stage_wav_zip(library.path.parent,name,tracks,max_bytes=MAX_BYTES,cancelled=cancelled) as staged:
        yield staged
