"""Owner-scoped WAV ZIP plans for an explicit selection or all active originals."""
from contextlib import closing, contextmanager
from functools import partial
import json
import re

from .exports import EmptyExport, open_inline, version_track
from .master_files import Master, MasterStore
from .staged_zip import MAX_BYTES, MAX_TRACKS, ExportCancelled, ExportTooLarge, StagedTrack, stage_wav_zip

_ID = re.compile("[0-9a-f]{32}")
_SELECT = """
    SELECT t.id,t.metadata,json_extract(t.recipe,'$.kind') AS kind,
           COALESCE(a.size,length(t.audio)) AS size,
           a.sha256,a.channels,a.sample_rate,a.frames
    FROM kept_takes t LEFT JOIN audio_masters a ON a.sha256=t.master_hash
    WHERE t.owner=? AND json_extract(t.metadata,'$.archived')=0
"""


def _id(value):
    if not isinstance(value,str) or _ID.fullmatch(value) is None:
        raise ValueError("Invalid library selection ID")
    return value


def _selection(items):
    if not isinstance(items,list) or not items:
        raise ValueError("Select at least one library item")
    if len(items)>MAX_TRACKS:
        raise ExportTooLarge("Selection exceeds the staged ZIP track limit")
    pairs = []
    seen = set()
    for row in items:
        if not isinstance(row,dict) or row.keys()-{"take_id","version_id"}:
            raise ValueError("Invalid library selection row")
        version = row.get("version_id")
        pair = (_id(row.get("take_id")), _id(version) if version is not None else None)
        if pair in seen:
            raise ValueError("Duplicate library selection")
        seen.add(pair)
        pairs.append(pair)
    return pairs


def _track(library, db, owner, row, version):
    take_id = row["id"]
    tags = json.loads(row["metadata"])
    meta = dict(take_id=take_id,kind=row["kind"],title=tags["title"],artist=tags["artist"],
                year=tags["year"],tags=tuple(tags["tags"]))
    if version is None:
        if row["sha256"]:
            master = Master(*(row[field] for field in ("sha256","size","channels","sample_rate","frames")))
            source = partial(MasterStore(library.master_root).open, master)
        else:
            source = partial(open_inline,library,owner,take_id)
        return StagedTrack(row["size"],source,**meta)
    saved = db.execute("""
        SELECT * FROM kept_sound_versions WHERE take_id=? AND id=?
    """, (take_id,version)).fetchone()
    if saved is None:
        return None
    return version_track(library,db,owner,row,saved,meta)


def snapshot_selection(library, owner, items=None, *, project=False):
    """Return a stable ZIP plan, or None if any selected original/version is unavailable.

    Omit items to capture all active originals. Versions are included only when
    explicitly selected, and a selection is all-or-nothing in the supplied order.
    No model runs, retained masters, or archive files are created here.
    """
    if project and items is not None:
        raise ValueError("Project export does not accept a caller selection")
    selected = None if items is None else _selection(items)
    with closing(library._connect()) as db:
        db.execute("BEGIN")
        if project:
            selected = db.execute("""
                SELECT take_id,version_id FROM current_project_items
                WHERE owner=? ORDER BY position LIMIT ?
            """, (owner,MAX_TRACKS+1)).fetchall()
            if not selected:
                raise EmptyExport("Add a Library take or saved version to Current Project first.")
            if len(selected)>MAX_TRACKS:
                raise ExportTooLarge("Current Project exceeds the staged ZIP track limit")
        if selected is None:
            rows = db.execute(_SELECT+" ORDER BY t.position LIMIT ?",(owner,MAX_TRACKS+1)).fetchall()
            if not rows:
                raise EmptyExport("This library has no active takes to export")
            if len(rows)>MAX_TRACKS:
                raise ExportTooLarge("Library exceeds the staged ZIP track limit; select a smaller batch")
            tracks = [_track(library, db, owner, row, None) for row in rows]
            return "Library", tuple(tracks)
        tracks = []
        for take_id, version in selected:
            row = db.execute(_SELECT+" AND t.id=?",(owner,take_id)).fetchone()
            if row is None:
                if project:
                    raise EmptyExport("Current Project has unavailable audio. Restore or remove it before exporting.")
                return None
            track = _track(library, db, owner, row, version)
            if track is None:
                if project:
                    raise EmptyExport("Current Project has unavailable audio. Restore or remove it before exporting.")
                return None
            tracks.append(track)
        return ("Current Project" if project else "Selected takes"), tuple(tracks)


@contextmanager
def selection_zip(library, owner, items=None, *, cancelled=lambda:False, project=False):
    """Stage a private archive using the standard streaming format and byte cap."""
    if cancelled():
        raise ExportCancelled("Export cancelled")
    selection = snapshot_selection(library, owner, items, project=project)
    if selection is None:
        yield None
        return
    with stage_wav_zip(library.path.parent,*selection,max_bytes=MAX_BYTES,
                       named_tracks=project,cancelled=cancelled) as staged:
        yield staged
