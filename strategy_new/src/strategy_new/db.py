"""SQLite persistence for consultations, scan runs, history, and assessments."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("STRATEGY_DB_PATH", PROJECT_ROOT / "data" / "strategy_new.sqlite3"))
CONSULTATION_STORE = Path(os.environ.get("STRATEGY_STORE_PATH", PROJECT_ROOT / "data" / "consultations"))


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def initialize() -> None:
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS consultations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                opened_on TEXT,
                closes_on TEXT,
                status TEXT NOT NULL DEFAULT 'unknown',
                policy_area TEXT,
                consultation_type TEXT,
                institution TEXT,
                summary TEXT,
                comment_count INTEGER NOT NULL DEFAULT 0,
                documents_json TEXT NOT NULL DEFAULT '[]',
                source_text TEXT NOT NULL DEFAULT '',
                content_hash TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                source_checked_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'range',
                selected_ids TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL,
                result_count INTEGER NOT NULL DEFAULT 0,
                saved_count INTEGER NOT NULL DEFAULT 0,
                error_count INTEGER NOT NULL DEFAULT 0,
                error_summary TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                finished_at TEXT
            );

            CREATE TABLE IF NOT EXISTS change_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                consultation_id TEXT NOT NULL REFERENCES consultations(id),
                run_id INTEGER REFERENCES sync_runs(id),
                event_type TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS assessments (
                consultation_id TEXT PRIMARY KEY REFERENCES consultations(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'draft',
                content_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS consultation_comments (
                id TEXT PRIMARY KEY,
                consultation_id TEXT NOT NULL REFERENCES consultations(id) ON DELETE CASCADE,
                source_url TEXT NOT NULL,
                author_url TEXT NOT NULL DEFAULT '',
                author_label TEXT NOT NULL DEFAULT '',
                actor_context TEXT NOT NULL DEFAULT '',
                published_at TEXT,
                body TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS consultation_documents (
                id TEXT PRIMARY KEY,
                consultation_id TEXT NOT NULL REFERENCES consultations(id) ON DELETE CASCADE,
                source_url TEXT NOT NULL,
                title TEXT NOT NULL,
                version_label TEXT NOT NULL DEFAULT '',
                file_name TEXT NOT NULL,
                relative_path TEXT NOT NULL,
                mime_type TEXT NOT NULL DEFAULT '',
                sha256 TEXT NOT NULL,
                extracted_text TEXT NOT NULL DEFAULT '',
                extraction_status TEXT NOT NULL DEFAULT 'pending',
                fetched_at TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                UNIQUE(consultation_id, source_url)
            );

            CREATE TABLE IF NOT EXISTS comment_revisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                comment_id TEXT NOT NULL REFERENCES consultation_comments(id),
                body TEXT NOT NULL, content_hash TEXT NOT NULL, saved_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS analysis_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                consultation_id TEXT NOT NULL REFERENCES consultations(id) ON DELETE CASCADE,
                source_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                authorized_at TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                model_id TEXT NOT NULL DEFAULT '',
                input_chars INTEGER NOT NULL DEFAULT 0,
                result_json TEXT NOT NULL DEFAULT '{}',
                error_text TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS analysis_queue (
                consultation_id TEXT PRIMARY KEY REFERENCES consultations(id) ON DELETE CASCADE,
                status TEXT NOT NULL, marked_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS consultation_sync_status (
                consultation_id TEXT PRIMARY KEY REFERENCES consultations(id) ON DELETE CASCADE,
                checked_at TEXT NOT NULL, errors_json TEXT NOT NULL DEFAULT '[]'
            );
            CREATE TABLE IF NOT EXISTS sync_run_issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES sync_runs(id) ON DELETE CASCADE,
                consultation_id TEXT NOT NULL DEFAULT '',
                consultation_title TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sync_run_consultations (
                run_id INTEGER NOT NULL REFERENCES sync_runs(id) ON DELETE CASCADE,
                consultation_id TEXT NOT NULL, consultation_title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL, changed INTEGER NOT NULL DEFAULT 0,
                checked_at TEXT NOT NULL, PRIMARY KEY(run_id,consultation_id)
            );
            CREATE TABLE IF NOT EXISTS civic_indices (
                consultation_id TEXT PRIMARY KEY REFERENCES consultations(id) ON DELETE CASCADE,
                content_json TEXT NOT NULL, source_hash TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS significance_indices (
                consultation_id TEXT PRIMARY KEY REFERENCES consultations(id) ON DELETE CASCADE,
                score INTEGER NOT NULL, rationale TEXT NOT NULL, confidence TEXT NOT NULL,
                author TEXT NOT NULL, source_hash TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS consultation_reports (
                consultation_id TEXT PRIMARY KEY REFERENCES consultations(id) ON DELETE CASCADE,
                content_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_consultations_dates
                ON consultations(opened_on, closes_on);
            CREATE INDEX IF NOT EXISTS idx_events_consultation
                ON change_events(consultation_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_runs_started
                ON sync_runs(started_at DESC);
            CREATE INDEX IF NOT EXISTS idx_comments_consultation
                ON consultation_comments(consultation_id,published_at);
            CREATE INDEX IF NOT EXISTS idx_documents_consultation
                ON consultation_documents(consultation_id,last_seen DESC);
            CREATE INDEX IF NOT EXISTS idx_analysis_runs_consultation
                ON analysis_runs(consultation_id,id DESC);
            """
        )
        # Additive migration for databases created by earlier local versions.
        run_columns = {row[1] for row in db.execute("PRAGMA table_info(sync_runs)")}
        if "mode" not in run_columns:
            db.execute("ALTER TABLE sync_runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'range'")
        if "selected_ids" not in run_columns:
            db.execute("ALTER TABLE sync_runs ADD COLUMN selected_ids TEXT NOT NULL DEFAULT '[]'")
        comment_columns = {row[1] for row in db.execute("PRAGMA table_info(consultation_comments)")}
        if "author_url" not in comment_columns:
            db.execute("ALTER TABLE consultation_comments ADD COLUMN author_url TEXT NOT NULL DEFAULT ''")


def create_run(
    start_date: str,
    end_date: str,
    *,
    mode: str = "range",
    selected_ids: list[str] | None = None,
) -> int:
    started = now_utc()
    with connect() as db:
        cursor = db.execute(
            """INSERT INTO sync_runs(start_date,end_date,mode,selected_ids,status,started_at)
               VALUES(?,?,?,?,?,?)""",
            (start_date, end_date, mode, json.dumps(selected_ids or []), "running", started),
        )
        return int(cursor.lastrowid)


def finish_run(
    run_id: int,
    *,
    status: str,
    result_count: int,
    saved_count: int,
    errors: list[str],
) -> None:
    with connect() as db:
        db.execute(
            """UPDATE sync_runs SET status=?, result_count=?, saved_count=?, error_count=?,
               error_summary=?, finished_at=? WHERE id=?""",
            (status, result_count, saved_count, len(errors), "\n".join(errors[:20]), now_utc(), run_id),
        )


def _snapshot_for_hash(item: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "title", "url", "opened_on", "closes_on", "status", "policy_area",
        "consultation_type", "institution", "summary", "comment_count", "documents",
    )
    snapshot = {key: item.get(key) for key in keys}
    source_text = " ".join(str(item.get("source_text", "")).split())
    snapshot["page_text_hash"] = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    return snapshot


def save_consultation(item: dict[str, Any], run_id: int) -> tuple[str, bool]:
    checked_at = now_utc()
    snapshot = _snapshot_for_hash(item)
    serialized = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    documents = json.dumps(item.get("documents", []), ensure_ascii=False)

    with connect() as db:
        old = db.execute(
            "SELECT content_hash,first_seen FROM consultations WHERE id=?", (str(item["id"]),)
        ).fetchone()
        first_seen = old["first_seen"] if old else checked_at
        db.execute(
            """INSERT INTO consultations(
                   id,title,url,opened_on,closes_on,status,policy_area,consultation_type,
                   institution,summary,comment_count,documents_json,source_text,content_hash,
                   first_seen,last_seen,source_checked_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                   title=excluded.title,url=excluded.url,opened_on=excluded.opened_on,
                   closes_on=excluded.closes_on,status=excluded.status,
                   policy_area=excluded.policy_area,consultation_type=excluded.consultation_type,
                   institution=excluded.institution,summary=excluded.summary,
                   comment_count=excluded.comment_count,documents_json=excluded.documents_json,
                   source_text=excluded.source_text,content_hash=excluded.content_hash,
                   last_seen=excluded.last_seen,source_checked_at=excluded.source_checked_at""",
            (
                str(item["id"]), item.get("title") or f"Консултация {item['id']}",
                item["url"], item.get("opened_on"), item.get("closes_on"),
                item.get("status", "unknown"), item.get("policy_area"),
                item.get("consultation_type"), item.get("institution"),
                item.get("summary"), int(item.get("comment_count", 0)), documents,
                item.get("source_text", ""), digest, first_seen, checked_at, checked_at,
            ),
        )
        if old is None or old["content_hash"] != digest:
            db.execute(
                "INSERT INTO change_events(consultation_id,run_id,event_type,snapshot_json,created_at) VALUES(?,?,?,?,?)",
                (str(item["id"]), run_id, "discovered" if old is None else "changed", serialized, checked_at),
            )
    changed = old is None or old["content_hash"] != digest
    event_type = "discovered" if old is None else "changed" if changed else "unchanged"
    return event_type, changed


def _assessment_from_row(row: sqlite3.Row | None) -> dict[str, Any]:
    if not row:
        return {"status": "draft", "content": {}, "updated_at": None}
    return {
        "status": row["status"],
        "content": json.loads(row["content_json"] or "{}"),
        "updated_at": row["updated_at"],
    }


def list_consultations(search: str = "", status: str = "all", assessment: str = "all") -> list[dict[str, Any]]:
    today = datetime.now(ZoneInfo("Europe/Sofia")).date().isoformat()
    clauses: list[str] = []
    params: list[Any] = []
    if search.strip():
        clauses.append("(c.title LIKE ? OR c.id LIKE ? OR c.institution LIKE ? OR c.policy_area LIKE ?)")
        pattern = f"%{search.strip()}%"
        params.extend([pattern] * 4)
    if status == "active":
        clauses.append("(c.closes_on >= ? AND (c.opened_on IS NULL OR c.opened_on <= ?))")
        params.extend([today, today])
    elif status == "closed":
        clauses.append("c.closes_on < ?")
        params.append(today)
    elif status == "unknown":
        clauses.append("(c.closes_on IS NULL OR c.closes_on = '' OR (c.closes_on >= ? AND c.opened_on > ?))")
        params.extend([today, today])
    has_assessment = "(a.consultation_id IS NOT NULL OR EXISTS (SELECT 1 FROM analysis_runs ar WHERE ar.consultation_id=c.id AND ar.status='complete'))"
    if assessment == "evaluated":
        clauses.append(has_assessment)
    elif assessment == "none":
        clauses.append(f"NOT {has_assessment}")
    elif assessment == "pending":
        clauses.append("EXISTS (SELECT 1 FROM analysis_queue aq WHERE aq.consultation_id=c.id AND aq.status='pending')")
    elif assessment == "official":
        clauses.append("EXISTS (SELECT 1 FROM consultation_documents d WHERE d.consultation_id=c.id AND (lower(d.title) LIKE ? OR lower(d.file_name) LIKE ?))")
        params.extend(["%ценка на въздейств%", "%ocenka na viezdeistvie%"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with connect() as db:
        rows = db.execute(
            f"""SELECT c.id,c.title,c.url,c.opened_on,c.closes_on,c.status,c.policy_area,
                       c.institution,c.comment_count,c.first_seen,c.last_seen,c.summary,
                       si.score AS significance_score,si.rationale AS significance_rationale,
                       si.confidence AS significance_confidence,si.author AS significance_author,
                       si.source_hash AS significance_source_hash,si.updated_at AS significance_updated_at,
                       EXISTS (SELECT 1 FROM consultation_documents d WHERE d.consultation_id=c.id AND
                               (d.title LIKE '%ценка на въздейств%' OR d.file_name LIKE '%ocenka na viezdeistvie%')) AS has_impact_file,
                       CAST(julianday(c.closes_on)-julianday(?) AS INTEGER) AS days_remaining,
                       ci.content_json AS civic_content,
                       EXISTS (SELECT 1 FROM analysis_queue aq WHERE aq.consultation_id=c.id AND aq.status='pending') AS analysis_pending,
                       COALESCE(a.status, CASE WHEN EXISTS (SELECT 1 FROM analysis_runs ar WHERE ar.consultation_id=c.id AND ar.status='complete') THEN 'draft' END) AS assessment_status
                FROM consultations c LEFT JOIN assessments a ON a.consultation_id=c.id
                LEFT JOIN significance_indices si ON si.consultation_id=c.id
                LEFT JOIN civic_indices ci ON ci.consultation_id=c.id
                {where} ORDER BY COALESCE(c.opened_on,'') DESC,c.id DESC""",
            [today, *params],
        ).fetchall()
    items = [dict(row) for row in rows]
    for item in items:
        item["significance_stale"] = bool(item["significance_source_hash"] and item["significance_source_hash"] != significance_source_hash(item["title"], item["summary"]))
        item["civic_score"] = json.loads(item.pop("civic_content") or "{}").get("overall")
        item["status"] = ("unknown" if not item["closes_on"] else "closed" if item["closes_on"] < today
                          else "unknown" if item["opened_on"] and item["opened_on"] > today else "active")
    return items


def significance_source_hash(title: str, summary: str | None) -> str:
    raw = json.dumps([title, summary or ""], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def save_significance_index(consultation_id: str, score: int, rationale: str, confidence: str, author: str) -> dict[str, Any]:
    with connect() as db:
        row = db.execute("SELECT title,summary FROM consultations WHERE id=?", (consultation_id,)).fetchone()
        if not row:
            raise ValueError("Консултацията не е намерена.")
        source_hash = significance_source_hash(row["title"], row["summary"])
        updated = now_utc()
        db.execute("""INSERT INTO significance_indices VALUES(?,?,?,?,?,?,?)
                      ON CONFLICT(consultation_id) DO UPDATE SET score=excluded.score,
                      rationale=excluded.rationale,confidence=excluded.confidence,author=excluded.author,
                      source_hash=excluded.source_hash,updated_at=excluded.updated_at""",
                   (consultation_id, score, rationale, confidence, author, source_hash, updated))
    return {"score": score, "rationale": rationale, "confidence": confidence, "author": author, "updated_at": updated, "stale": False}


def get_consultation(consultation_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM consultations WHERE id=?", (consultation_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        sig = db.execute("SELECT * FROM significance_indices WHERE consultation_id=?", (consultation_id,)).fetchone()
        result["significance_index"] = dict(sig) if sig else None
        if sig:
            result["significance_index"]["stale"] = sig["source_hash"] != significance_source_hash(row["title"], row["summary"])
        today = datetime.now(ZoneInfo("Europe/Sofia")).date().isoformat()
        result["status"] = ("unknown" if not result["closes_on"] else "closed" if result["closes_on"] < today
                            else "unknown" if result["opened_on"] and result["opened_on"] > today else "active")
        result["documents"] = json.loads(result.pop("documents_json") or "[]")
        assessment = db.execute(
            "SELECT status,content_json,updated_at FROM assessments WHERE consultation_id=?",
            (consultation_id,),
        ).fetchone()
        result["assessment"] = _assessment_from_row(assessment)
        events = db.execute(
            "SELECT event_type,created_at FROM change_events WHERE consultation_id=? ORDER BY created_at DESC LIMIT 20",
            (consultation_id,),
        ).fetchall()
        result["history"] = [dict(event) for event in events]
        result["comments"] = [dict(comment) for comment in db.execute(
            """SELECT id,source_url,author_url,author_label,actor_context,published_at,body,first_seen,last_seen
               FROM consultation_comments WHERE consultation_id=?
               ORDER BY COALESCE(published_at,'') DESC,id""",
            (consultation_id,),
        ).fetchall()]
        result["stored_documents"] = [dict(document) for document in db.execute(
            """SELECT id,source_url,title,version_label,file_name,relative_path,mime_type,
                      sha256,extraction_status,fetched_at,first_seen,last_seen
               FROM consultation_documents WHERE consultation_id=?
               ORDER BY first_seen,title""",
            (consultation_id,),
        ).fetchall()]
        analysis = db.execute(
            """SELECT id,status,authorized_at,started_at,finished_at,model_id,input_chars,source_hash,
                      result_json,error_text FROM analysis_runs
               WHERE consultation_id=? ORDER BY id DESC LIMIT 1""",
            (consultation_id,),
        ).fetchone()
        result["latest_analysis"] = dict(analysis) if analysis else None
        if result["latest_analysis"]:
            result["latest_analysis"]["result"] = json.loads(result["latest_analysis"].pop("result_json") or "{}")
            source = get_analysis_input(consultation_id)
            serialized = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            result["latest_analysis"]["stale"] = hashlib.sha256(serialized.encode("utf-8")).hexdigest() != result["latest_analysis"]["source_hash"]
        queued = db.execute("SELECT status,marked_at,updated_at FROM analysis_queue WHERE consultation_id=?", (consultation_id,)).fetchone()
        result["analysis_queue"] = dict(queued) if queued else None
        sync = db.execute("SELECT checked_at,errors_json FROM consultation_sync_status WHERE consultation_id=?", (consultation_id,)).fetchone()
        result["sync_status"] = {"checked_at": sync["checked_at"], "errors": json.loads(sync["errors_json"])} if sync else None
        index = db.execute("SELECT content_json,source_hash,updated_at FROM civic_indices WHERE consultation_id=?", (consultation_id,)).fetchone()
        result["civic_index"] = None
        if index:
            source = get_analysis_input(consultation_id)
            serialized = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            result["civic_index"] = {"content": json.loads(index["content_json"]), "updated_at": index["updated_at"],
                                     "stale": hashlib.sha256(serialized.encode("utf-8")).hexdigest() != index["source_hash"]}
        report = db.execute("SELECT content_json,updated_at FROM consultation_reports WHERE consultation_id=?", (consultation_id,)).fetchone()
        result["report"] = {"content": json.loads(report["content_json"]), "updated_at": report["updated_at"]} if report else None
        return result


def save_consultation_report(consultation_id: str, content: dict[str, str]) -> dict[str, Any]:
    updated = now_utc()
    with connect() as db:
        db.execute("""INSERT INTO consultation_reports(consultation_id,content_json,updated_at) VALUES(?,?,?)
                   ON CONFLICT(consultation_id) DO UPDATE SET content_json=excluded.content_json,updated_at=excluded.updated_at""",
                   (consultation_id, json.dumps(content, ensure_ascii=False), updated))
    return {"content": content, "updated_at": updated}


def save_civic_index(consultation_id: str, content: dict[str, Any]) -> dict[str, Any]:
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        source = get_analysis_input(consultation_id)
        serialized = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        source_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        updated = now_utc()
        db.execute("""INSERT INTO civic_indices(consultation_id,content_json,source_hash,updated_at) VALUES(?,?,?,?)
                   ON CONFLICT(consultation_id) DO UPDATE SET content_json=excluded.content_json,
                   source_hash=excluded.source_hash,updated_at=excluded.updated_at""",
                   (consultation_id, json.dumps(content, ensure_ascii=False), source_hash, updated))
    return {"content": content, "updated_at": updated, "stale": False}


def save_consultation_sync_status(consultation_id: str, errors: list[str]) -> None:
    with connect() as db:
        db.execute("""INSERT INTO consultation_sync_status(consultation_id,checked_at,errors_json) VALUES(?,?,?)
                   ON CONFLICT(consultation_id) DO UPDATE SET checked_at=excluded.checked_at,errors_json=excluded.errors_json""",
                   (consultation_id, now_utc(), json.dumps(errors, ensure_ascii=False)))


def set_analysis_queue(consultation_id: str, marked: bool) -> None:
    with connect() as db:
        if marked:
            now = now_utc()
            db.execute("""INSERT INTO analysis_queue VALUES(?,?,?,?) ON CONFLICT(consultation_id)
                       DO UPDATE SET status=excluded.status,marked_at=excluded.marked_at,updated_at=excluded.updated_at""",
                       (consultation_id, "pending", now, now))
        else:
            db.execute("DELETE FROM analysis_queue WHERE consultation_id=?", (consultation_id,))


def list_analysis_queue() -> list[dict[str, Any]]:
    with connect() as db:
        return [dict(row) for row in db.execute("""SELECT q.*,c.title,c.comment_count FROM analysis_queue q
                 JOIN consultations c ON c.id=q.consultation_id WHERE q.status='pending' ORDER BY q.marked_at""")]


def save_manual_analysis(consultation_id: str, source_hash: str, result: dict[str, Any]) -> int:
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        source = get_analysis_input(consultation_id)
        serialized = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(serialized.encode("utf-8")).hexdigest() != source_hash:
            raise ValueError("Данните са променени. Извлечи отново локалния пакет преди да запишеш оценка.")
        queued = db.execute("SELECT marked_at FROM analysis_queue WHERE consultation_id=? AND status='pending'", (consultation_id,)).fetchone()
        if not queued:
            raise ValueError("Консултацията няма активен маркер за оценка.")
        now = now_utc()
        cursor = db.execute("""INSERT INTO analysis_runs(consultation_id,source_hash,status,authorized_at,started_at,finished_at,model_id,input_chars,result_json)
                     VALUES(?,?,?,?,?,?,?,?,?)""", (consultation_id, source_hash, "complete", queued["marked_at"], now, now, "manual-chat", len(serialized), json.dumps(result, ensure_ascii=False)))
        db.execute("UPDATE analysis_queue SET status='complete',updated_at=? WHERE consultation_id=?", (now, consultation_id))
        return int(cursor.lastrowid)


def get_analysis_input(consultation_id: str) -> dict[str, Any] | None:
    with connect() as db:
        consultation = db.execute(
            "SELECT id,title,url,opened_on,closes_on,policy_area,institution,comment_count,source_text FROM consultations WHERE id=?",
            (consultation_id,),
        ).fetchone()
        if not consultation:
            return None
        comments = [dict(row) for row in db.execute(
            """SELECT id,author_label,actor_context,published_at,body,source_url
               FROM consultation_comments WHERE consultation_id=? ORDER BY COALESCE(published_at,''),id""",
            (consultation_id,),
        ).fetchall()]
        documents = [dict(row) for row in db.execute(
            """SELECT id,title,version_label,mime_type,sha256,extracted_text,extraction_status,source_url
               FROM consultation_documents WHERE consultation_id=? ORDER BY title,first_seen""",
            (consultation_id,),
        ).fetchall()]
    return {"consultation": dict(consultation), "comments": comments, "documents": documents}


def create_analysis_run(consultation_id: str, source: dict[str, Any]) -> int:
    started = now_utc()
    serialized = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    source_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    input_chars = len(serialized)
    if input_chars > 500_000:
        raise ValueError("Локалният пакет надвишава 500 000 знака. Намали или обнови материалите преди анализа.")
    with connect() as db:
        cursor = db.execute(
            """INSERT INTO analysis_runs(consultation_id,source_hash,status,authorized_at,started_at,input_chars)
               VALUES(?,?,?,?,?,?)""",
            (consultation_id, source_hash, "running", started, started, input_chars),
        )
        return int(cursor.lastrowid)


def has_running_analysis(consultation_id: str) -> bool:
    with connect() as db:
        row = db.execute(
            "SELECT 1 FROM analysis_runs WHERE consultation_id=? AND status='running' LIMIT 1",
            (consultation_id,),
        ).fetchone()
    return row is not None


def finish_analysis_run(
    run_id: int,
    *,
    status: str,
    model_id: str = "",
    result: dict[str, Any] | None = None,
    error: str = "",
) -> None:
    with connect() as db:
        db.execute(
            """UPDATE analysis_runs SET status=?,model_id=?,result_json=?,error_text=?,finished_at=?
               WHERE id=?""",
            (status, model_id, json.dumps(result or {}, ensure_ascii=False), error[:12000], now_utc(), run_id),
        )


def get_analysis_run(run_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM analysis_runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["result"] = json.loads(result.pop("result_json") or "{}")
        return result


def known_document_urls(consultation_id: str) -> set[str]:
    with connect() as db:
        return {row[0] for row in db.execute(
            "SELECT source_url FROM consultation_documents WHERE consultation_id=?",
            (consultation_id,),
        ).fetchall()}


def touch_documents(consultation_id: str, documents: list[dict[str, str]]) -> None:
    checked_at = now_utc()
    with connect() as db:
        for document in documents:
            db.execute(
                """UPDATE consultation_documents SET title=?,version_label=?,last_seen=?
                   WHERE consultation_id=? AND source_url=?""",
                (document.get("title") or "Файл", document.get("version_label", ""),
                 checked_at, consultation_id, document["url"]),
            )


def get_stored_document(consultation_id: str, document_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            "SELECT * FROM consultation_documents WHERE consultation_id=? AND id=?",
            (consultation_id, document_id),
        ).fetchone()
        return dict(row) if row else None


def save_document(consultation_id: str, document: dict[str, Any]) -> None:
    seen = now_utc()
    with connect() as db:
        db.execute(
            """INSERT INTO consultation_documents(
                   id,consultation_id,source_url,title,version_label,file_name,relative_path,
                   mime_type,sha256,extracted_text,extraction_status,fetched_at,first_seen,last_seen
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(consultation_id,source_url) DO UPDATE SET last_seen=excluded.last_seen""",
            (document["id"], consultation_id, document["source_url"], document["title"],
             document.get("version_label", ""), document["file_name"], document["relative_path"],
             document.get("mime_type", ""), document["sha256"], document.get("extracted_text", ""),
             document.get("extraction_status", "pending"), seen, seen, seen),
        )


def save_comments(consultation_id: str, comments: list[dict[str, str]]) -> tuple[int, list[str]]:
    seen = now_utc()
    added = 0
    errors: list[str] = []
    keys: dict[tuple[str, str], int] = {}
    for comment in comments:
        key = (comment.get("author_url", ""), comment.get("published_at", ""))
        keys[key] = keys.get(key, 0) + 1
    with connect() as db:
        for comment in comments:
            key = (comment.get("author_url", ""), comment.get("published_at", ""))
            matches = db.execute("""SELECT id,body,content_hash FROM consultation_comments
                                  WHERE consultation_id=? AND author_url=? AND published_at=?""",
                                 (consultation_id, *key)).fetchall() if all(key) else []
            if len(matches) > 1 or (matches and keys[key] > 1):
                errors.append(f"Нееднозначен коментар за {comment.get('author_label', '')} ({key[1]}): необходим е ръчен преглед.")
                continue
            if len(matches) == 1:
                old = matches[0]
                if old["content_hash"] != comment["content_hash"]:
                    db.execute("INSERT INTO comment_revisions(comment_id,body,content_hash,saved_at) VALUES(?,?,?,?)",
                               (old["id"], old["body"], old["content_hash"], seen))
                db.execute("""UPDATE consultation_comments SET body=?,content_hash=?,author_label=?,
                              actor_context=?,source_url=?,last_seen=? WHERE id=?""",
                           (comment["body"], comment["content_hash"], comment["author_label"],
                            comment["actor_context"], comment["source_url"], seen, old["id"]))
                continue
            if all(key) and keys[key] > 1:
                errors.append(f"Няколко коментара със същия автор и час ({key[1]}): необходим е ръчен преглед.")
                continue
            cursor = db.execute(
                """INSERT OR IGNORE INTO consultation_comments(
                       id,consultation_id,source_url,author_url,author_label,actor_context,published_at,
                       body,content_hash,first_seen,last_seen
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (comment["id"], consultation_id, comment["source_url"], comment.get("author_url", ""),
                 comment.get("author_label", ""), comment.get("actor_context", ""),
                 comment.get("published_at"), comment["body"], comment["content_hash"], seen, seen),
            )
            added += max(cursor.rowcount, 0)
            if not cursor.rowcount:
                db.execute("UPDATE consultation_comments SET last_seen=? WHERE id=?", (seen, comment["id"]))
    return added, errors


def save_assessment(consultation_id: str, status: str, content: dict[str, Any]) -> dict[str, Any]:
    updated = now_utc()
    with connect() as db:
        db.execute(
            """INSERT INTO assessments(consultation_id,status,content_json,updated_at) VALUES(?,?,?,?)
               ON CONFLICT(consultation_id) DO UPDATE SET status=excluded.status,
                 content_json=excluded.content_json,updated_at=excluded.updated_at""",
            (consultation_id, status, json.dumps(content, ensure_ascii=False), updated),
        )
    return {"status": status, "content": content, "updated_at": updated}


def get_summary() -> dict[str, int]:
    today = datetime.now(ZoneInfo("Europe/Sofia")).date().isoformat()
    with connect() as db:
        total = db.execute("SELECT COUNT(*) FROM consultations").fetchone()[0]
        active = db.execute(
            "SELECT COUNT(*) FROM consultations WHERE closes_on>=? AND (opened_on IS NULL OR opened_on<=?)", (today, today)
        ).fetchone()[0]
        closed = db.execute("SELECT COUNT(*) FROM consultations WHERE closes_on<? AND closes_on!=''", (today,)).fetchone()[0]
        queued = db.execute("SELECT COUNT(*) FROM analysis_queue WHERE status='pending'").fetchone()[0]
        reviewed = db.execute("SELECT COUNT(DISTINCT consultation_id) FROM analysis_runs WHERE status='complete'").fetchone()[0]
        unknown = total - active - closed
        assessed = db.execute("SELECT COUNT(*) FROM assessments WHERE status='complete'").fetchone()[0]
        due = db.execute(
            "SELECT COUNT(*) FROM consultations WHERE closes_on>=? AND closes_on<=date(?,'+7 day') AND (opened_on IS NULL OR opened_on<=?)",
            (today, today, today),
        ).fetchone()[0]
    return {"queued": queued, "reviewed": reviewed, "total": total, "active": active, "closed": closed, "unknown": unknown, "assessed": assessed, "closing_soon": due}


def get_run(run_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM sync_runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["issues"] = [dict(issue) for issue in db.execute(
            "SELECT consultation_id,consultation_title,message,created_at FROM sync_run_issues WHERE run_id=? ORDER BY id", (run_id,)
        ).fetchall()]
        result["consultations"] = [dict(item) for item in db.execute(
            "SELECT consultation_id,consultation_title,status,changed,checked_at FROM sync_run_consultations WHERE run_id=? ORDER BY consultation_id", (run_id,)
        ).fetchall()]
        return result


def get_runs(consultation_id: str = "") -> list[dict[str, Any]]:
    with connect() as db:
        where = "WHERE (EXISTS (SELECT 1 FROM sync_run_consultations i WHERE i.run_id=sync_runs.id AND i.consultation_id=?) OR (mode='single' AND EXISTS (SELECT 1 FROM json_each(sync_runs.selected_ids) WHERE value=?)))" if consultation_id else ""
        return [dict(row) for row in db.execute(f"""SELECT id,mode,start_date,end_date,selected_ids,status,
                  result_count,saved_count,error_count,started_at,finished_at FROM sync_runs {where} ORDER BY id DESC LIMIT 100""",
                  (consultation_id, consultation_id) if consultation_id else ()).fetchall()]


def record_run_issues(run_id: int, consultation_id: str, title: str, errors: list[str]) -> None:
    if not errors:
        return
    with connect() as db:
        db.executemany("INSERT INTO sync_run_issues(run_id,consultation_id,consultation_title,message,created_at) VALUES(?,?,?,?,?)",
                       [(run_id, consultation_id, title, error, now_utc()) for error in errors])


def record_run_consultation(run_id: int, consultation_id: str, title: str, status: str, changed: bool) -> None:
    with connect() as db:
        db.execute("""INSERT OR REPLACE INTO sync_run_consultations(run_id,consultation_id,consultation_title,status,changed,checked_at)
                      VALUES(?,?,?,?,?,?)""", (run_id, consultation_id, title, status, int(changed), now_utc()))
