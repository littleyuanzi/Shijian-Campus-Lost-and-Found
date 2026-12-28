from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "lost_found.sqlite3"


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()


def initialize() -> None:
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                direction TEXT NOT NULL CHECK(direction IN ('lost', 'found')),
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '',
                distinctive TEXT NOT NULL DEFAULT '',
                happened_at TEXT NOT NULL,
                campus TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                contact TEXT NOT NULL DEFAULT '',
                image_path TEXT,
                owner_id TEXT NOT NULL DEFAULT '',
                record_origin TEXT NOT NULL DEFAULT 'user',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                candidate_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                verdict TEXT NOT NULL CHECK(verdict IN ('match', 'not_match')),
                created_at TEXT NOT NULL,
                UNIQUE(source_id, candidate_id)
            );
            CREATE TABLE IF NOT EXISTS embeddings (
                record_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                model_key TEXT NOT NULL,
                vector BLOB NOT NULL,
                content_hash TEXT NOT NULL,
                PRIMARY KEY(record_id, model_key)
            );
            CREATE TABLE IF NOT EXISTS visual_attributes (
                record_id INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
                image_digest TEXT NOT NULL,
                model_tag TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                suggestions_json TEXT NOT NULL,
                confirmed_fields_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS visual_attribute_drafts (
                extraction_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                image_digest TEXT NOT NULL,
                model_tag TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                suggestions_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS visual_attribute_drafts_expiry
                ON visual_attribute_drafts(expires_at);
            CREATE TABLE IF NOT EXISTS vlm_reviews (
                review_key TEXT PRIMARY KEY,
                lost_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                found_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                input_digest TEXT NOT NULL,
                model_tag TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                preprocess_version TEXT NOT NULL,
                status TEXT NOT NULL,
                grade TEXT,
                bonus_points INTEGER,
                agreements_json TEXT NOT NULL DEFAULT '[]',
                conflicts_json TEXT NOT NULL DEFAULT '[]',
                unknowns_json TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS vlm_reviews_queue
                ON vlm_reviews(status, updated_at);
            CREATE TABLE IF NOT EXISTS review_batches (
                batch_id TEXT PRIMARY KEY,
                source_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                owner_id TEXT NOT NULL,
                signature TEXT NOT NULL,
                results_json TEXT NOT NULL,
                selected_review_keys_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(source_id, signature)
            );
            CREATE INDEX IF NOT EXISTS review_batches_source
                ON review_batches(source_id, created_at);
            CREATE TABLE IF NOT EXISTS publish_requests (
                owner_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                record_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY(owner_id, request_id)
            );
            """
        )
        record_columns = {row["name"] for row in connection.execute("PRAGMA table_info(records)")}
        if "record_origin" not in record_columns:
            connection.execute(
                "ALTER TABLE records ADD COLUMN record_origin TEXT NOT NULL DEFAULT 'user'"
            )
        if "owner_id" not in record_columns:
            connection.execute(
                "ALTER TABLE records ADD COLUMN owner_id TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            """UPDATE records SET record_origin = 'demo'
               WHERE replace(image_path, char(92), '/') LIKE 'data/demo/%'"""
        )


def save_image(data: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        suffix = ".jpg"
    digest = hashlib.sha256(data).hexdigest()
    target = UPLOAD_DIR / f"{digest}{suffix}"
    if not target.exists():
        target.write_bytes(data)
    return str(target.relative_to(ROOT))


def create_record(values: dict[str, Any]) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    columns = (
        "direction", "category", "title", "description", "color", "distinctive",
        "happened_at", "campus", "location", "contact", "image_path", "owner_id", "record_origin", "status", "created_at",
    )
    normalized = {key: values.get(key, "") for key in columns}
    normalized["status"] = normalized["status"] or "open"
    normalized["record_origin"] = normalized["record_origin"] or "user"
    normalized["created_at"] = now
    placeholders = ", ".join("?" for _ in columns)
    with connect() as connection:
        owner_id = str(normalized["owner_id"] or "")
        request_id = str(values.get("request_id") or "")
        if owner_id and request_id:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT record_id FROM publish_requests WHERE owner_id = ? AND request_id = ?",
                (owner_id, request_id),
            ).fetchone()
            if existing is not None:
                return int(existing["record_id"])
        cursor = connection.execute(
            f"INSERT INTO records ({', '.join(columns)}) VALUES ({placeholders})",
            tuple(normalized[column] for column in columns),
        )
        record_id = int(cursor.lastrowid)
        visual_attributes = values.get("visual_attributes")
        if visual_attributes and normalized["image_path"]:
            connection.execute(
                """INSERT INTO visual_attributes
                   (record_id, image_digest, model_tag, prompt_version,
                    suggestions_json, confirmed_fields_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    record_id,
                    visual_attributes["image_digest"],
                    visual_attributes["model_tag"],
                    visual_attributes["prompt_version"],
                    json.dumps(visual_attributes["suggestions"], ensure_ascii=False),
                    json.dumps(visual_attributes["confirmed_fields"], ensure_ascii=False),
                    now,
                ),
            )
        if owner_id and request_id:
            connection.execute(
                """INSERT INTO publish_requests (owner_id, request_id, record_id, created_at)
                   VALUES (?, ?, ?, ?)""",
                (owner_id, request_id, record_id, now),
            )
        return record_id


def get_visual_attributes(record_id: int) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM visual_attributes WHERE record_id = ?", (record_id,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["suggestions"] = json.loads(result.pop("suggestions_json"))
    result["confirmed_fields"] = json.loads(result.pop("confirmed_fields_json"))
    return result


def save_visual_attribute_draft(
    extraction_id: str,
    owner_id: str,
    image_digest: str,
    model_tag: str,
    prompt_version: str,
    suggestions: dict[str, Any],
    lifetime_minutes: int = 30,
) -> None:
    now = datetime.now()
    with connect() as connection:
        connection.execute(
            """DELETE FROM visual_attribute_drafts WHERE expires_at < ?""",
            (now.isoformat(timespec="seconds"),),
        )
        connection.execute(
            """INSERT INTO visual_attribute_drafts
               (extraction_id, owner_id, image_digest, model_tag, prompt_version,
                suggestions_json, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                extraction_id,
                owner_id,
                image_digest,
                model_tag,
                prompt_version,
                json.dumps(suggestions, ensure_ascii=False),
                now.isoformat(timespec="seconds"),
                (now + timedelta(minutes=lifetime_minutes)).isoformat(timespec="seconds"),
            ),
        )


def get_visual_attribute_draft(extraction_id: str, owner_id: str) -> dict[str, Any] | None:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        row = connection.execute(
            """SELECT * FROM visual_attribute_drafts
               WHERE extraction_id = ? AND owner_id = ? AND expires_at >= ?""",
            (extraction_id, owner_id, now),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["suggestions"] = json.loads(result.pop("suggestions_json"))
    return result


def consume_visual_attribute_draft(extraction_id: str, owner_id: str) -> None:
    with connect() as connection:
        connection.execute(
            "DELETE FROM visual_attribute_drafts WHERE extraction_id = ? AND owner_id = ?",
            (extraction_id, owner_id),
        )


def get_review_batch(source_id: int, signature: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            """SELECT * FROM review_batches
               WHERE source_id = ? AND signature = ?""",
            (source_id, signature),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["results"] = json.loads(result.pop("results_json"))
    result["selected_review_keys"] = json.loads(result.pop("selected_review_keys_json"))
    return result


def save_review_batch(
    batch_id: str,
    source_id: int,
    owner_id: str,
    signature: str,
    results: list[dict[str, Any]],
    selected_review_keys: list[str],
    status: str,
) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        connection.execute(
            """INSERT INTO review_batches
               (batch_id, source_id, owner_id, signature, results_json,
                selected_review_keys_json, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(source_id, signature) DO NOTHING""",
            (
                batch_id,
                source_id,
                owner_id,
                signature,
                json.dumps(results, ensure_ascii=False),
                json.dumps(selected_review_keys),
                status,
                now,
                now,
            ),
        )


def create_review_batch(
    batch_id: str,
    source_id: int,
    owner_id: str,
    signature: str,
    results: list[dict[str, Any]],
    selected_jobs: list[dict[str, Any]],
) -> str:
    now = datetime.now().isoformat(timespec="seconds")
    state = "pending" if selected_jobs else "empty"
    with connect() as connection:
        inserted = connection.execute(
            """INSERT INTO review_batches
               (batch_id, source_id, owner_id, signature, results_json,
                selected_review_keys_json, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(source_id, signature) DO NOTHING""",
            (
                batch_id, source_id, owner_id, signature,
                json.dumps(results, ensure_ascii=False),
                json.dumps([job["review_key"] for job in selected_jobs]),
                state, now, now,
            ),
        ).rowcount > 0
        saved = connection.execute(
            """SELECT batch_id, selected_review_keys_json FROM review_batches
               WHERE source_id = ? AND signature = ?""",
            (source_id, signature),
        ).fetchone()
        selected_keys = json.loads(saved["selected_review_keys_json"])
        for job in selected_jobs:
            if job["review_key"] not in selected_keys:
                continue
            connection.execute(
                """INSERT INTO vlm_reviews
                   (review_key, lost_id, found_id, input_digest, model_tag, prompt_version,
                    preprocess_version, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                   ON CONFLICT(review_key) DO NOTHING""",
                (
                    job["review_key"], job["lost_id"], job["found_id"], job["input_digest"],
                    job["model_tag"], job["prompt_version"], job["preprocess_version"], now, now,
                ),
            )
            if inserted:
                connection.execute(
                    """UPDATE vlm_reviews SET status = 'pending', error = '', updated_at = ?
                       WHERE review_key = ? AND status = 'failed'""",
                    (now, job["review_key"]),
                )
        return saved["batch_id"]


def get_review_batch_by_id(batch_id: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM review_batches WHERE batch_id = ?", (batch_id,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["results"] = json.loads(result.pop("results_json"))
    result["selected_review_keys"] = json.loads(result.pop("selected_review_keys_json"))
    return result


def update_review_batch_status(batch_id: str, status: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        connection.execute(
            """UPDATE review_batches SET status = ?, updated_at = ?
               WHERE batch_id = ?""",
            (status, now, batch_id),
        )


def save_vlm_review(review: dict[str, Any]) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        connection.execute(
            """INSERT INTO vlm_reviews
               (review_key, lost_id, found_id, input_digest, model_tag, prompt_version,
                preprocess_version, status, grade, bonus_points, agreements_json,
                conflicts_json, unknowns_json, summary, error, attempts, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(review_key) DO UPDATE SET
                status = excluded.status, grade = excluded.grade,
                bonus_points = excluded.bonus_points,
                agreements_json = excluded.agreements_json,
                conflicts_json = excluded.conflicts_json,
                unknowns_json = excluded.unknowns_json,
                summary = excluded.summary, error = excluded.error,
                attempts = excluded.attempts, updated_at = excluded.updated_at""",
            (
                review["review_key"],
                review["lost_id"],
                review["found_id"],
                review["input_digest"],
                review["model_tag"],
                review["prompt_version"],
                review["preprocess_version"],
                review["status"],
                review.get("grade"),
                review.get("bonus_points"),
                json.dumps(review.get("agreements", []), ensure_ascii=False),
                json.dumps(review.get("conflicts", []), ensure_ascii=False),
                json.dumps(review.get("unknowns", []), ensure_ascii=False),
                review.get("summary", ""),
                review.get("error", "")[:500],
                review.get("attempts", 0),
                review.get("created_at", now),
                now,
            ),
        )


def get_vlm_review(review_key: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM vlm_reviews WHERE review_key = ?", (review_key,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    for column, field in (
        ("agreements_json", "agreements"),
        ("conflicts_json", "conflicts"),
        ("unknowns_json", "unknowns"),
    ):
        result[field] = json.loads(result.pop(column))
    return result


def claim_next_vlm_review() -> dict[str, Any] | None:
    now = datetime.now()
    stale_before = (now - timedelta(minutes=3)).isoformat(timespec="seconds")
    with connect() as connection:
        connection.execute(
            """UPDATE vlm_reviews SET status = 'pending', updated_at = ?
               WHERE status = 'running' AND updated_at < ?""",
            (now.isoformat(timespec="seconds"), stale_before),
        )
        row = connection.execute(
            """SELECT * FROM vlm_reviews WHERE status = 'pending'
               ORDER BY created_at, review_key LIMIT 1"""
        ).fetchone()
        if row is None:
            return None
        changed = connection.execute(
            """UPDATE vlm_reviews SET status = 'running', attempts = attempts + 1, updated_at = ?
               WHERE review_key = ? AND status = 'pending'""",
            (now.isoformat(timespec="seconds"), row["review_key"]),
        ).rowcount
        if not changed:
            return None
        result = dict(row)
        for column, field in (
            ("agreements_json", "agreements"),
            ("conflicts_json", "conflicts"),
            ("unknowns_json", "unknowns"),
        ):
            result[field] = json.loads(result.pop(column))
        result["attempts"] += 1
        result["status"] = "running"
        return result


def enqueue_abandoned_review_batches() -> int:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        batches = connection.execute(
            """SELECT batch_id, selected_review_keys_json FROM review_batches
               WHERE status IN ('pending', 'partial', 'failed')"""
        ).fetchall()
        count = 0
        for batch in batches:
            keys = json.loads(batch["selected_review_keys_json"])
            if not keys:
                continue
            placeholders = ",".join("?" for _ in keys)
            changed = connection.execute(
                f"""UPDATE vlm_reviews SET status = 'pending', error = '', updated_at = ?
                    WHERE review_key IN ({placeholders}) AND status IN ('running', 'failed')""",
                [now, *keys],
            ).rowcount
            if changed:
                connection.execute(
                    "UPDATE review_batches SET status = 'pending', updated_at = ? WHERE batch_id = ?",
                    (now, batch["batch_id"]),
                )
                count += changed
        return count


def get_vlm_reviews(review_keys: list[str]) -> dict[str, dict[str, Any]]:
    if not review_keys:
        return {}
    placeholders = ",".join("?" for _ in review_keys)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT * FROM vlm_reviews WHERE review_key IN ({placeholders})",
            review_keys,
        ).fetchall()
    reviews: dict[str, dict[str, Any]] = {}
    for row in rows:
        review = dict(row)
        for column, field in (
            ("agreements_json", "agreements"),
            ("conflicts_json", "conflicts"),
            ("unknowns_json", "unknowns"),
        ):
            review[field] = json.loads(review.pop(column))
        reviews[review["review_key"]] = review
    return reviews


def retry_failed_vlm_reviews(batch_id: str) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        batch = connection.execute(
            "SELECT selected_review_keys_json FROM review_batches WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()
        if batch is None:
            return 0
        keys = json.loads(batch["selected_review_keys_json"])
        if not keys:
            return 0
        placeholders = ",".join("?" for _ in keys)
        changed = connection.execute(
            f"""UPDATE vlm_reviews SET status = 'pending', error = '', updated_at = ?
                WHERE review_key IN ({placeholders}) AND status = 'failed'""",
            [now, *keys],
        ).rowcount
        connection.execute(
            "UPDATE review_batches SET status = 'pending', updated_at = ? WHERE batch_id = ?",
            (now, batch_id),
        )
        return changed


def fail_pending_vlm_reviews(review_keys: list[str], error: str) -> int:
    if not review_keys:
        return 0
    now = datetime.now().isoformat(timespec="seconds")
    placeholders = ",".join("?" for _ in review_keys)
    with connect() as connection:
        return connection.execute(
            f"""UPDATE vlm_reviews SET status = 'failed', error = ?, updated_at = ?
                WHERE review_key IN ({placeholders}) AND status = 'pending'""",
            [error[:400], now, *review_keys],
        ).rowcount


def list_records(direction: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM records"
    clauses: list[str] = []
    params: list[str] = []
    if direction:
        clauses.append("direction = ?")
        params.append(direction)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY created_at DESC, id DESC"
    with connect() as connection:
        return [dict(row) for row in connection.execute(query, params).fetchall()]


def get_record(record_id: int) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
        return dict(row) if row else None


def set_record_status(record_id: int, status: str) -> None:
    with connect() as connection:
        connection.execute("UPDATE records SET status = ? WHERE id = ?", (status, record_id))


def save_feedback(source_id: int, candidate_id: int, verdict: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as connection:
        connection.execute(
            """INSERT INTO feedback (source_id, candidate_id, verdict, created_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(source_id, candidate_id) DO UPDATE SET
               verdict = excluded.verdict, created_at = excluded.created_at""",
            (source_id, candidate_id, verdict, now),
        )


def feedback_for_pair(source_id: int, candidate_id: int) -> str | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT verdict FROM feedback WHERE source_id = ? AND candidate_id = ?",
            (source_id, candidate_id),
        ).fetchone()
    return row["verdict"] if row else None


def pair_has_verdict(first_id: int, second_id: int, verdict: str) -> bool:
    with connect() as connection:
        row = connection.execute(
            """SELECT 1 FROM feedback
               WHERE verdict = ? AND ((source_id = ? AND candidate_id = ?)
               OR (source_id = ? AND candidate_id = ?)) LIMIT 1""",
            (verdict, first_id, second_id, second_id, first_id),
        ).fetchone()
    return row is not None


def pair_is_confirmed(first_id: int, second_id: int) -> bool:
    with connect() as connection:
        rows = connection.execute(
            """SELECT source_id, candidate_id, verdict FROM feedback
               WHERE (source_id = ? AND candidate_id = ?) OR (source_id = ? AND candidate_id = ?)""",
            (first_id, second_id, second_id, first_id),
        ).fetchall()
    confirmations = {(row["source_id"], row["candidate_id"]): row["verdict"] for row in rows}
    return (
        confirmations.get((first_id, second_id)) == "match"
        and confirmations.get((second_id, first_id)) == "match"
    )


def cache_embedding(record_id: int, model_key: str, vector: bytes, content_hash: str) -> None:
    with connect() as connection:
        connection.execute(
            """INSERT INTO embeddings (record_id, model_key, vector, content_hash)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(record_id, model_key) DO UPDATE SET
               vector = excluded.vector, content_hash = excluded.content_hash""",
            (record_id, model_key, vector, content_hash),
        )


def get_cached_embedding(record_id: int, model_key: str, content_hash: str) -> bytes | None:
    with connect() as connection:
        row = connection.execute(
            """SELECT vector FROM embeddings
               WHERE record_id = ? AND model_key = ? AND content_hash = ?""",
            (record_id, model_key, content_hash),
        ).fetchone()
    return bytes(row["vector"]) if row else None


def feedback_counts() -> tuple[int, int]:
    with connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total, SUM(verdict = 'match') AS matches FROM feedback"
        ).fetchone()
    return int(row["total"] or 0), int(row["matches"] or 0)
