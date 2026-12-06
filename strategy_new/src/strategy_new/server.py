"""Local HTTP application for Strategy.bg monitoring and impact drafts."""

from __future__ import annotations

import json
import hashlib
import mimetypes
import os
import re
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import db
from . import civic_index, settings
from .source import sync_period, sync_selected


WEB_ROOT = Path(__file__).resolve().parent / "web"
HOST = os.environ.get("STRATEGY_HOST", "127.0.0.1")
PORT = int(os.environ.get("STRATEGY_PORT", "8765"))
ASSESSMENT_FIELDS = {
    "problem",
    "affected_groups",
    "baseline",
    "alternatives",
    "expected_impacts",
    "costs_and_benefits",
    "implementation",
    "indicators",
    "uncertainties",
    "sources",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "StrategyNew/0.1"

    def _json(self, status: int, value: object) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _static(self, filename: str, content_type: str) -> None:
        path = (WEB_ROOT / filename).resolve()
        if WEB_ROOT.resolve() not in path.parents or not path.is_file():
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _local_document(self, consultation_id: str, document_id: str) -> None:
        document = db.get_stored_document(consultation_id, document_id)
        if not document:
            return self._json(404, {"error": "Локалният файл не е намерен."})
        store_root = db.CONSULTATION_STORE.resolve()
        path = (db.PROJECT_ROOT / document["relative_path"]).resolve()
        if store_root not in path.parents or not path.is_file():
            return self._json(404, {"error": "Локалният файл липсва в хранилището."})
        body = path.read_bytes()
        content_type = document.get("mime_type") or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", f"inline; filename*=UTF-8''{quote(path.name)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _analysis_file(self, consultation_id: str, run_id: int, filename: str) -> None:
        run = db.get_analysis_run(run_id)
        if not run or run["consultation_id"] != consultation_id or run["status"] != "complete":
            return self._json(404, {"error": "Файлът от анализа не е намерен."})
        if filename not in {"analysis.json", "analysis.md"}:
            return self._json(404, {"error": "Файлът от анализа не е намерен."})
        root = db.CONSULTATION_STORE.resolve()
        path = (root / consultation_id / "analyses" / str(run_id) / filename).resolve()
        if root not in path.parents or not path.is_file():
            return self._json(404, {"error": "Файлът от анализа не е намерен."})
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8" if filename.endswith(".json") else "text/markdown; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", f"attachment; filename=\"{filename}\"")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _local_settings_request(self):
        host = self.headers.get("Host", "")
        allowed = {f"{name}:{self.server.server_port}" for name in ("localhost", "127.0.0.1", "[::1]")}
        return (self.client_address[0] in ("127.0.0.1", "::1") and host in allowed
                and self.headers.get("Origin", "http://" + host) == "http://" + host
                and self.headers.get("Sec-Fetch-Site") != "cross-site")

    def do_GET(self) -> None:  # noqa: N802 - standard library handler API
        parsed = urlparse(self.path)
        if parsed.path == "/api/settings":
            if not self._local_settings_request():
                return self._json(403, {"error": "Настройките са достъпни от локалния интерфейс."})
            return self._json(200, settings.current())
        if parsed.path == "/assets/settings.js":
            return self._static("settings.js", "text/javascript; charset=utf-8")
        if parsed.path == "/":
            return self._static("index.html", "text/html; charset=utf-8")
        if parsed.path == "/assets/app.css":
            return self._static("app.css", "text/css; charset=utf-8")
        if parsed.path == "/assets/app.js":
            return self._static("app.js", "text/javascript; charset=utf-8")
        if parsed.path == "/api/summary":
            return self._json(200, db.get_summary())
        if parsed.path == "/api/analysis-queue":
            return self._json(200, db.list_analysis_queue())
        if parsed.path.startswith("/api/analysis-input/"):
            consultation_id = parsed.path.rsplit("/", 1)[-1]
            if not any(row["consultation_id"] == consultation_id for row in db.list_analysis_queue()):
                return self._json(403, {"error": "Консултацията няма активен маркер за оценка."})
            source = db.get_analysis_input(consultation_id)
            serialized = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            return self._json(200, {"source": source, "source_hash": hashlib.sha256(serialized.encode("utf-8")).hexdigest()})
        parts = parsed.path.split("/")
        if (len(parts) == 8 and parts[1:3] == ["api", "consultations"]
                and parts[4] == "analyses" and parts[6] == "file"):
            consultation_id, run_text, filename = parts[3], parts[5], parts[7]
            if not consultation_id.isdigit() or not run_text.isdigit():
                return self._json(400, {"error": "Невалиден файл от анализа."})
            return self._analysis_file(consultation_id, int(run_text), filename)
        if (len(parts) == 7 and parts[1:3] == ["api", "consultations"]
                and parts[4] == "documents" and parts[6] == "file"):
            consultation_id, document_id = parts[3], parts[5]
            if not consultation_id.isdigit() or not re.fullmatch(r"[a-f0-9]{64}", document_id):
                return self._json(400, {"error": "Невалиден локален файл."})
            return self._local_document(consultation_id, document_id)
        if parsed.path == "/api/consultations":
            query = parse_qs(parsed.query)
            return self._json(
                200,
                db.list_consultations(
                    search=(query.get("q") or [""])[0],
                    status=(query.get("status") or ["all"])[0],
                    assessment=(query.get("assessment") or ["all"])[0],
                ),
            )
        if parsed.path.startswith("/api/consultations/"):
            consultation_id = unquote(parsed.path.rsplit("/", 1)[-1])
            item = db.get_consultation(consultation_id)
            return self._json(200, item) if item else self._json(404, {"error": "Консултацията не е намерена."})
        if parsed.path == "/api/runs":
            consultation_id = (parse_qs(parsed.query).get("consultation_id") or [""])[0]
            if consultation_id and not consultation_id.isdigit():
                return self._json(400, {"error": "Невалиден номер на консултация."})
            return self._json(200, db.get_runs(consultation_id))
        if parsed.path.startswith("/api/runs/"):
            try:
                run_id = int(parsed.path.rsplit("/", 1)[-1])
            except ValueError:
                return self._json(400, {"error": "Невалиден номер на синхронизация."})
            run = db.get_run(run_id)
            return self._json(200, run) if run else self._json(404, {"error": "Синхронизацията не е намерена."})
        if parsed.path.startswith("/api/analysis-runs/"):
            try:
                run_id = int(parsed.path.rsplit("/", 1)[-1])
            except ValueError:
                return self._json(400, {"error": "Невалиден номер на AI анализ."})
            run = db.get_analysis_run(run_id)
            return self._json(200, run) if run else self._json(404, {"error": "AI анализът не е намерен."})
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802 - standard library handler API
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 250_000:
                return self._json(400, {"error": "Невалидна големина на заявката."})
            body = json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"error": "Заявката трябва да съдържа валиден JSON."})

        parsed = urlparse(self.path)
        if parsed.path == "/api/settings":
            if not self._local_settings_request() or self.headers.get_content_type() != "application/json":
                return self._json(403, {"error": "Използвай локалния екран за настройки."})
            try:
                return self._json(200, settings.save(body))
            except ValueError as error:
                return self._json(400, {"error": str(error)})
        if parsed.path.startswith("/api/consultations/") and parsed.path.endswith("/queue"):
            consultation_id = parsed.path.split("/")[3]
            if not consultation_id.isdigit() or not db.get_consultation(consultation_id):
                return self._json(404, {"error": "Консултацията не е намерена."})
            if not isinstance(body.get("marked"), bool):
                return self._json(400, {"error": "Невалиден маркер."})
            db.set_analysis_queue(consultation_id, body["marked"])
            return self._json(200, {"marked": body["marked"]})
        if parsed.path.startswith("/api/consultations/") and parsed.path.endswith("/manual-analysis"):
            consultation_id = parsed.path.split("/")[3]
            result = body.get("result")
            if not consultation_id.isdigit() or not isinstance(result, dict) or not isinstance(body.get("source_hash"), str):
                return self._json(400, {"error": "Невалидна оценка."})
            try:
                run_id = db.save_manual_analysis(consultation_id, body["source_hash"], result)
            except ValueError as error:
                return self._json(409, {"error": str(error)})
            folder = db.CONSULTATION_STORE / consultation_id / "analyses" / str(run_id)
            folder.mkdir(parents=True, exist_ok=True)
            rendered = json.dumps(result, ensure_ascii=False, indent=2)
            (folder / "analysis.json").write_text(rendered, encoding="utf-8")
            (folder / "analysis.md").write_text("# Оценка от чат\n\n```json\n" + rendered + "\n```\n", encoding="utf-8")
            return self._json(201, {"run_id": run_id})
        if parsed.path == "/api/sync":
            if body.get("mode") == "single":
                raw_ids = body.get("ids", [])
                if isinstance(raw_ids, str):
                    raw_ids = re.split(r"[\s,;]+", raw_ids.strip())
                if not isinstance(raw_ids, list):
                    return self._json(400, {"error": "Въведи ID или линкове към консултации."})
                ids: list[str] = []
                invalid: list[str] = []
                for raw in raw_ids:
                    value = str(raw).strip()
                    if not value:
                        continue
                    match = re.fullmatch(r"\d+", value) or re.search(
                        r"/bg/public-consultations/(\d+)(?:[/?#].*)?$", value
                    )
                    consultation_id = match.group(0) if re.fullmatch(r"\d+", value) else (match.group(1) if match else "")
                    if not consultation_id:
                        invalid.append(value)
                    elif consultation_id not in ids:
                        ids.append(consultation_id)
                if invalid:
                    return self._json(400, {"error": f"Невалиден ID или линк: {invalid[0]}"})
                if not ids:
                    return self._json(400, {"error": "Добави поне едно ID или линк към консултация."})
                if len(ids) > 50:
                    return self._json(400, {"error": "Едно стартиране може да следи до 50 консултации."})
                run_id = db.create_run("", "", mode="single", selected_ids=ids)
                thread = threading.Thread(target=sync_selected, args=(run_id, ids), daemon=True)
                thread.start()
                return self._json(202, {"run_id": run_id})
            try:
                start = date.fromisoformat(str(body.get("start_date", "")))
                end = date.fromisoformat(str(body.get("end_date", "")))
            except ValueError:
                return self._json(400, {"error": "Въведи начална и крайна дата във формат YYYY-MM-DD."})
            if start > end:
                return self._json(400, {"error": "Началната дата трябва да е преди или равна на крайната."})
            if (end - start).days > 730:
                return self._json(400, {"error": "Един период не може да надвишава две години."})
            run_id = db.create_run(start.isoformat(), end.isoformat())
            thread = threading.Thread(target=sync_period, args=(run_id, start, end), daemon=True)
            thread.start()
            return self._json(202, {"run_id": run_id})

        prefix = "/api/consultations/"
        if parsed.path.startswith(prefix) and parsed.path.endswith("/significance-index"):
            consultation_id = unquote(parsed.path[len(prefix):-len("/significance-index")].strip("/"))
            if not consultation_id.isdigit() or not db.get_consultation(consultation_id):
                return self._json(404, {"error": "Консултацията не е намерена."})
            score, rationale = body.get("score"), body.get("rationale")
            confidence, author = body.get("confidence"), body.get("author", "manual")
            if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
                return self._json(400, {"error": "Индексът трябва да е цяло число от 0 до 100."})
            if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 2000 or confidence not in {"low", "medium", "high"} or author not in {"manual", "ai-chat"}:
                return self._json(400, {"error": "Посочи обосновка и валидна увереност."})
            return self._json(200, db.save_significance_index(consultation_id, score, rationale.strip(), confidence, author))
        if parsed.path.startswith(prefix) and parsed.path.endswith("/report"):
            consultation_id = unquote(parsed.path[len(prefix):-len("/report")].strip("/"))
            if not consultation_id.isdigit() or not db.get_consultation(consultation_id):
                return self._json(404, {"error": "Консултацията не е намерена."})
            content = body.get("content")
            if not isinstance(content, dict):
                return self._json(400, {"error": "Съдържанието на прегледа трябва да е обект."})
            keys = ("summary", "objectives", "stakeholders", "preliminary_quality", "financial_quality", "groups_at_risk", "comments_summary", "clusters", "overall", "recommend_admin", "recommend_comments", "preserve")
            cleaned = {key: str(content.get(key, ""))[:20000] for key in keys}
            return self._json(200, db.save_consultation_report(consultation_id, cleaned))
        if parsed.path.startswith(prefix) and parsed.path.endswith("/civic-index"):
            consultation_id = unquote(parsed.path[len(prefix):-len("/civic-index")].strip("/"))
            if not consultation_id.isdigit() or not db.get_consultation(consultation_id):
                return self._json(404, {"error": "Консултацията не е намерена."})
            try:
                result = civic_index.calculate(body)
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            return self._json(200, db.save_civic_index(consultation_id, result))
        suffix = "/assessment"
        if parsed.path.startswith(prefix) and parsed.path.endswith(suffix):
            consultation_id = unquote(parsed.path[len(prefix) : -len(suffix)].strip("/"))
            if not db.get_consultation(consultation_id):
                return self._json(404, {"error": "Консултацията не е намерена."})
            status = body.get("status", "draft")
            if status not in {"draft", "complete"}:
                return self._json(400, {"error": "Невалиден статус на оценката."})
            content = body.get("content", {})
            if not isinstance(content, dict):
                return self._json(400, {"error": "Съдържанието на оценката трябва да е обект."})
            cleaned = {key: str(content.get(key, ""))[:20_000] for key in ASSESSMENT_FIELDS}
            return self._json(200, db.save_assessment(consultation_id, status, cleaned))

        self.send_error(404)

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")


def main() -> None:
    db.initialize()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Strategy New is running at http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Strategy New.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
