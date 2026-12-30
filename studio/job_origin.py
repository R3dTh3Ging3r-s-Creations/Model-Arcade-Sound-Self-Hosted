"""Independent durable dedicated job-origin evidence; read-only SQL helpers."""
_PREFIX = "studio:v1:owner-range:"


def _table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def has_browser_origin(db, job_id):
    return (_table(db,"stable_open_owner_range_receipts") and db.execute(
        "SELECT 1 FROM stable_open_owner_range_receipts WHERE job_id=?",(job_id,)).fetchone() is not None)


def has_dedicated_origin(db, job_id):
    """Any independent origin trace is enough to hold ordinary handling."""
    row=db.execute("SELECT request_key FROM jobs WHERE id=?",(job_id,)).fetchone()
    if row is not None and row[0].startswith(_PREFIX):
        return True
    if _table(db,"stable_open_owner_mcp_receipts") and db.execute(
            "SELECT 1 FROM stable_open_owner_mcp_receipts WHERE job_id=?",(job_id,)).fetchone():
        return True
    return (_table(db,"studio_api_create_v1") and db.execute(
        "SELECT 1 FROM studio_api_create_v1 WHERE job_id=? AND namespace GLOB 'studio:v1:owner-range:*'",
        (job_id,)).fetchone() is not None)


def ordinary_job_predicate(db, alias):
    """Fixed internal SQL alias, excluding any dedicated provenance."""
    if alias not in ("jobs","j"):
        raise ValueError("Invalid internal job alias")
    checks=[f"{alias}.request_key NOT GLOB 'studio:v1:owner-range:*'"]
    if _table(db,"stable_open_owner_mcp_receipts"):
        checks.append(f"NOT EXISTS(SELECT 1 FROM stable_open_owner_mcp_receipts r WHERE r.job_id={alias}.id)")
    if _table(db,"studio_api_create_v1"):
        checks.append(f"NOT EXISTS(SELECT 1 FROM studio_api_create_v1 a WHERE a.job_id={alias}.id AND a.namespace GLOB 'studio:v1:owner-range:*')")
    return " AND ".join(checks)
