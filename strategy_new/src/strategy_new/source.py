"""Polite Strategy.bg list and consultation-page collector."""

from __future__ import annotations

import re
import csv
import hashlib
import io
import json
import mimetypes
import os
import shutil
import subprocess
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

from . import db


BASE_URL = "https://www.strategy.bg"
LIST_URL = f"{BASE_URL}/bg/public-consultations"
USER_AGENT = "StrategyNew/0.1 (local public-consultation monitor)"
PAGE_SIZE = 50


def _get(url: str, attempts: int = 3) -> bytes:
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "bg-BG,bg;q=0.9"})
            with urlopen(request, timeout=40) as response:
                payload = response.read(12_000_001)
                if len(payload) > 12_000_000:
                    raise ValueError("Response exceeded 12 MB")
                return payload
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"Request failed: {last_error}") from last_error


class ConsultationListParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, str]] = []
        self.current: dict[str, str] | None = None
        self.depth = 0
        self.capture_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.total_results: int | None = None
        self._outside_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if self.current is None and tag == "div" and "single-consultation" in (values.get("class") or "").split():
            self.current = {"id": "", "url": "", "title": "", "opened_on": "", "closes_on": ""}
            self.depth = 1
            self.text_parts = []
            self.title_parts = []
            return
        if self.current is None:
            return
        if tag == "div":
            self.depth += 1
        elif tag == "h3":
            self.capture_title = True
        elif tag == "a":
            href = values.get("href") or ""
            match = re.search(r"/bg/public-consultations/(\d+)(?:$|[?#])", href)
            if match and not self.current["id"]:
                self.current["id"] = match.group(1)
                self.current["url"] = href if href.startswith("http") else BASE_URL + href

    def handle_endtag(self, tag: str) -> None:
        if self.current is None:
            return
        if tag == "h3":
            self.capture_title = False
        elif tag == "div":
            self.depth -= 1
            if self.depth <= 0:
                self._finish_card()

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            clean = " ".join(data.split())
            if clean:
                self.text_parts.append(clean)
                if self.capture_title:
                    self.title_parts.append(clean)
        elif data.strip():
            self._outside_text.append(" ".join(data.split()))
            joined = " ".join(self._outside_text[-8:])
            match = re.search(r"Общо\s+([\d\s.,]+)\s+резултат", joined, re.IGNORECASE)
            if match:
                try:
                    self.total_results = int(re.sub(r"\D", "", match.group(1)))
                except ValueError:
                    pass

    def _finish_card(self) -> None:
        assert self.current is not None
        text = " ".join(self.text_parts)
        dates = re.search(r"(\d{2}[./-]\d{2}[./-]\d{4})\s*[-–—]\s*(\d{2}[./-]\d{2}[./-]\d{4}|Не е указан срок)", text, re.IGNORECASE)
        if dates:
            self.current["opened_on"] = _date_to_iso(dates.group(1)) or ""
            self.current["closes_on"] = _date_to_iso(dates.group(2)) or ""
        self.current["title"] = " ".join(self.title_parts).strip()
        if self.current["id"] and self.current["title"]:
            self.cards.append(self.current)
        self.current = None
        self.depth = 0


class DetailParser(HTMLParser):
    BLOCKS = {"br", "div", "p", "li", "h1", "h2", "h3", "h4", "section", "tr", "td", "dt", "dd"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.description = ""
        self.text_parts: list[str] = []
        self.documents: list[dict[str, str]] = []
        self._in_title = False
        self._skip = 0
        self._current_document: dict[str, str] | None = None
        self._current_document_tag: str | None = None
        self._current_comment: dict[str, object] | None = None
        self._in_comment_author = False
        self.comments: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag in {"script", "style", "svg", "noscript"}:
            self._skip += 1
            return
        if tag in self.BLOCKS:
            self.text_parts.append("\n")
        if tag == "title":
            self._in_title = True
        if tag == "meta" and values.get("name", "").lower() == "description":
            self.description = values.get("content") or ""
        if self._current_document is None and tag == "a":
            document_url = _document_url_from_attrs(attrs)
            if document_url:
                self._current_document = {
                    "url": urljoin(BASE_URL, document_url),
                    "title": "",
                    "title_hint": (values.get("data-file-name") or values.get("data-title")
                                   or values.get("aria-label") or values.get("title") or ""),
                    "version_label": "",
                }
                self._current_document_tag = tag
        if tag == "a":
            href = values.get("href") or ""
            if re.search(r"/bg/user-profile/public-consultations/\d+", href):
                self._finish_comment()
                self._current_comment = {
                    "source_url": urljoin(BASE_URL, href),
                    "author_parts": [],
                    "raw_parts": [],
                }
                self._in_comment_author = True
        if self._current_comment is not None and tag in self.BLOCKS:
            raw_parts = self._current_comment["raw_parts"]
            assert isinstance(raw_parts, list)
            raw_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "svg", "noscript"} and self._skip:
            self._skip -= 1
            return
        if tag == "title":
            self._in_title = False
        if tag == "a" and self._in_comment_author:
            self._in_comment_author = False
        if self._current_document is not None and tag == self._current_document_tag:
            self._finish_document()
        if tag in self.BLOCKS:
            self.text_parts.append("\n")
            if self._current_comment is not None:
                raw_parts = self._current_comment["raw_parts"]
                assert isinstance(raw_parts, list)
                raw_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        value = " ".join(data.split())
        if not value:
            return
        self.text_parts.append(value)
        if self._in_title:
            self.title_parts.append(value)
        if self._current_document is not None:
            self._current_document["_label"] = self._current_document.get("_label", "") + " " + value
        if self._current_comment is not None:
            if value.casefold() == "история":
                self._finish_comment()
            elif self._in_comment_author:
                author_parts = self._current_comment["author_parts"]
                assert isinstance(author_parts, list)
                author_parts.append(value)
            else:
                raw_parts = self._current_comment["raw_parts"]
                assert isinstance(raw_parts, list)
                raw_parts.append(value)

    def close(self) -> None:
        super().close()
        if self._current_document is not None:
            self._finish_document()
        self._finish_comment()

    def _finish_document(self) -> None:
        assert self._current_document is not None
        document = self._current_document
        document["title"] = (
            " ".join(document.pop("_label", "").split())
            or document.get("title_hint")
            or unquote(urlparse(document["url"]).path.rsplit("/", 1)[-1])
        )
        version = re.search(
            r"(?:вер\.?\s*)\d+(?:\.\d+)*(?:\s*\|\s*\d{2}\.\d{2}\.\d{4})?",
            document["title"], re.IGNORECASE,
        )
        if version:
            document["version_label"] = version.group(0)
        document.pop("title_hint", None)
        if document["url"] not in {saved["url"] for saved in self.documents}:
            self.documents.append(document)
        self._current_document = None
        self._current_document_tag = None

    def _finish_comment(self) -> None:
        if self._current_comment is None:
            return
        comment = self._current_comment
        self._current_comment = None
        author_parts = comment.get("author_parts", [])
        raw_parts = comment.get("raw_parts", [])
        author = " ".join(" ".join(str(part).split()) for part in author_parts).strip()
        raw = " ".join(" ".join(str(part).split()) for part in raw_parts)
        raw = re.split(r"\s+История\s+", raw, maxsplit=1, flags=re.IGNORECASE)[0]
        timestamp = re.search(r"(\d{2}[./-]\d{2}[./-]\d{4})\s+(\d{1,2}:\d{2})", raw)
        published_at = ""
        if timestamp:
            parsed = _date_to_iso(timestamp.group(1))
            published_at = f"{parsed}T{timestamp.group(2)}:00" if parsed else ""
            raw = raw[:timestamp.start()] + " " + raw[timestamp.end():]
        context = ""
        acting_for = re.search(r"Защитава позиция от името на\s*\(([^)]*)\)", raw, re.IGNORECASE)
        acting_as = re.search(r"Действа от свое име", raw, re.IGNORECASE)
        if acting_for:
            context = acting_for.group(1).strip()
            raw = raw[:acting_for.start()] + " " + raw[acting_for.end():]
        elif acting_as:
            context = "Действа от свое име"
            raw = raw[:acting_as.start()] + " " + raw[acting_as.end():]
        body = " ".join(raw.split()).strip(" |\n")
        if not body:
            return
        digest = hashlib.sha256(
            f"{author}\x1f{published_at}\x1f{body}".encode("utf-8")
        ).hexdigest()
        self.comments.append({
            "id": digest,
            "author_url": str(comment.get("source_url", "")),
            "source_url": "",
            "author_label": author,
            "actor_context": context,
            "published_at": published_at,
            "body": body,
            "content_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        })


def _document_url_from_attrs(attrs: list[tuple[str, str | None]]) -> str | None:
    values = dict(attrs)
    identifier = values.get("data-file") or ""
    if "preview-file-modal" in (values.get("class") or "").split() and re.fullmatch(r"\d+", identifier):
        return f"/download/{identifier}"
    for key, value in attrs:
        if not value:
            continue
        if key in {"href", "data-url", "data-href", "data-file-url", "data-download-url", "data-document-url"}:
            if "/download/" in value or "/files/" in value:
                absolute = re.search(r"https?://[^\s'\"<>]+", value)
                if absolute:
                    return absolute.group(0).rstrip(")],;')")
                path = re.search(r"/(?:download|files)/[^\s'\"<>),;]+", value)
                if path:
                    return path.group(0).rstrip(")],;')")
    return None


class CommentParser(HTMLParser):
    """Capture only the visible body inside each distinct obj-comment block."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.comments: list[dict[str, str]] = []
        self.depth = 0
        self.body_depth = 0
        self.badge_depth = 0
        self.in_author = False
        self.author_url = ""
        self.author: list[str] = []
        self.metadata: list[str] = []
        self.body: list[str] = []
        self.full_body: list[str] = []
        self.capture_full = False
        self.badge: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = set((values.get("class") or "").split())
        if tag == "div":
            if not self.depth and "obj-comment" in classes:
                self.depth = 1
                self.author_url, self.author, self.metadata, self.body, self.full_body, self.badge = "", [], [], [], [], []
                return
            if self.depth:
                self.depth += 1
                if not self.body_depth and "comment" in classes:
                    self.body_depth = self.depth
                    self.capture_full = "full-length" in classes
                if not self.badge_depth and "form-info-badge" in classes:
                    self.badge_depth = self.depth
        if not self.depth:
            return
        if tag in {"script", "style", "noscript"}:
            self.skip_depth += 1
        if tag == "a" and not self.body_depth and re.search(r"/bg/user-profile/public-consultations/\d+", values.get("href") or ""):
            self.in_author = True
            self.author_url = urljoin(BASE_URL, values.get("href") or "")
        if self.body_depth and tag in DetailParser.BLOCKS:
            (self.full_body if self.capture_full else self.body).append("\n")

    def handle_endtag(self, tag: str) -> None:
        if not self.depth:
            return
        if tag in {"script", "style", "noscript"} and self.skip_depth:
            self.skip_depth -= 1
        if tag == "a":
            self.in_author = False
        if self.body_depth and tag in DetailParser.BLOCKS:
            (self.full_body if self.capture_full else self.body).append("\n")
        if tag == "div":
            if self.body_depth == self.depth:
                self.body_depth = 0
                self.capture_full = False
            if self.badge_depth == self.depth:
                self.badge_depth = 0
            self.depth -= 1
            if self.depth == 0:
                self._finish()

    def handle_data(self, data: str) -> None:
        if not self.depth or self.skip_depth or not data.strip():
            return
        if self.in_author:
            self.author.append(data)
        elif self.body_depth:
            (self.full_body if self.capture_full else self.body).append(data)
        elif self.badge_depth:
            self.badge.append(data)
        else:
            self.metadata.append(data)

    def _finish(self) -> None:
        author = " ".join(" ".join(self.author).split())
        metadata = " ".join(" ".join(self.metadata).split())
        timestamp = re.search(r"(\d{2}[./-]\d{2}[./-]\d{4})\s+(\d{1,2}:\d{2})", metadata)
        parsed_date = _date_to_iso(timestamp.group(1)) if timestamp else None
        published = f"{parsed_date}T{timestamp.group(2)}:00" if parsed_date and timestamp else ""
        text = re.sub(r"\n[ \t]*\n+", "\n\n", "".join(self.full_body or self.body)).strip()
        text = "\n".join(" ".join(line.split()) for line in text.splitlines()).strip()
        badge = " ".join(" ".join(self.badge).split())
        match = re.search(r"Защитава позиция от името на\s*\((.*?)\)", badge, re.IGNORECASE)
        context = match.group(1).strip() if match else ("Действа от свое име" if "Действа от свое име" in badge else badge)
        if not author or not text:
            return
        fingerprint = hashlib.sha256(f"{self.author_url}\x1f{published}\x1f{text}".encode()).hexdigest()
        self.comments.append({"id": fingerprint, "author_url": self.author_url, "source_url": "", "author_label": author,
                              "actor_context": context, "published_at": published, "body": text,
                              "content_hash": hashlib.sha256(text.encode()).hexdigest()})


def _date_to_iso(value: str) -> str | None:
    cleaned = value.strip()
    if cleaned.lower() == "не е указан срок":
        return None
    for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _value_after(lines: list[str], label: str) -> str | None:
    target = label.casefold().rstrip(":")
    for index, line in enumerate(lines):
        if line.casefold().rstrip(":") == target:
            for candidate in lines[index + 1 : index + 5]:
                if candidate and candidate.casefold().rstrip(":") not in {
                    "информация", "експорт", "документи", "коментари", "вносител",
                    "тип вносител", "тип консултация", "област на политика",
                    "отговорна институция", "контактна информация",
                }:
                    return candidate
    return None


def _date_after_labels(lines: list[str], labels: tuple[str, ...]) -> str | None:
    pattern = re.compile(r"\d{2}[./-]\d{2}[./-]\d{4}")
    for index, line in enumerate(lines):
        lowered = line.casefold()
        if any(label in lowered for label in labels):
            for candidate in [line, *lines[index + 1 : index + 4]]:
                match = pattern.search(candidate)
                if match:
                    return _date_to_iso(match.group(0))
    return None


def _extract_document_text(path: Path, mime_type: str) -> tuple[str, str]:
    extension = path.suffix.casefold()
    if extension == ".pdf" or mime_type == "application/pdf":
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            result = subprocess.run(
                [pdftotext, "-layout", str(path), "-"], capture_output=True, timeout=120, check=False
            )
            text = result.stdout.decode("utf-8", errors="replace").strip()
            return text, "extracted" if text else "empty_or_scanned"
        swift = shutil.which("swift")
        helper = Path(__file__).with_name("pdf_text.swift")
        if swift and helper.is_file():
            result = subprocess.run(
                [swift, str(helper), str(path)], capture_output=True, timeout=180, check=False
            )
            text = result.stdout.decode("utf-8", errors="replace").strip()
            return text, "extracted" if result.returncode == 0 and text else "empty_or_scanned"
        return "", "pdf_extractor_unavailable"

    if extension == ".csv" or "text/csv" in mime_type:
        raw = path.read_bytes()
        decoded = ""
        for encoding in ("utf-8-sig", "cp1251", "utf-8"):
            try:
                decoded = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if not decoded:
            decoded = raw.decode("utf-8", errors="replace")
        rows = csv.reader(io.StringIO(decoded))
        return "\n".join("\t".join(cell.strip() for cell in row) for row in rows), "extracted"

    if extension in {".docx", ".pptx", ".xlsx", ".odt"}:
        try:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                if extension == ".docx":
                    selected = [name for name in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml") if name in names]
                    return "\n".join(_xml_text(archive.read(name)) for name in selected), "extracted"
                if extension == ".pptx":
                    selected = sorted(
                        (name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                        key=lambda name: int(re.search(r"slide(\d+)", name).group(1)),
                    )
                    return "\n\n".join(_xml_text(archive.read(name)) for name in selected), "extracted"
                if extension == ".odt" and "content.xml" in names:
                    return _xml_text(archive.read("content.xml")), "extracted"
                if extension == ".xlsx":
                    shared: list[str] = []
                    if "xl/sharedStrings.xml" in names:
                        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                        shared = ["".join(node.itertext()) for node in root]
                    sheets = sorted(name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name))
                    output: list[str] = []
                    for sheet in sheets:
                        root = ET.fromstring(archive.read(sheet))
                        for row in root.findall(".//{*}row"):
                            cells: list[str] = []
                            for cell in row.findall("{*}c"):
                                value = cell.find("{*}v")
                                cell_text = value.text if value is not None and value.text else ""
                                if cell.get("t") == "s" and cell_text.isdigit():
                                    index = int(cell_text)
                                    cell_text = shared[index] if index < len(shared) else cell_text
                                elif cell.get("t") == "inlineStr":
                                    inline = cell.find("{*}is")
                                    cell_text = "".join(inline.itertext()) if inline is not None else ""
                                cells.append(cell_text)
                            output.append("\t".join(cells))
                    return "\n".join(output), "extracted"
        except (OSError, zipfile.BadZipFile, ET.ParseError, IndexError):
            return "", "office_parse_error"

    if extension in {".txt", ".md", ".json", ".xml", ".html", ".htm"} or mime_type.startswith("text/"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if extension in {".html", ".htm"}:
            parser = DetailParser()
            parser.feed(text)
            parser.close()
            return "\n".join(parser.text_parts).strip(), "extracted"
        return text, "extracted"
    return "", "unsupported_type"


def _xml_text(payload: bytes) -> str:
    root = ET.fromstring(payload)
    return "\n".join(
        "".join(node.itertext()).strip()
        for node in root.iter()
        if node.tag.endswith("}p") or node.tag.endswith("}si")
    )


def _safe_file_name(document: dict[str, str], headers: dict[str, str], mime_type: str) -> str:
    disposition = Message()
    disposition["content-disposition"] = headers.get("content-disposition", "")
    candidate = disposition.get_filename() or ""
    if not candidate:
        candidate = unquote(urlparse(document["url"]).path.rsplit("/", 1)[-1])
    if not candidate or candidate.lower() in {"download", "изтегли"} or candidate.isdigit():
        candidate = document.get("title", "")
    candidate = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", candidate).strip(" ._")
    if not candidate:
        candidate = f"document-{hashlib.sha256(document['url'].encode()).hexdigest()[:10]}"
    extension = Path(candidate).suffix
    if not extension:
        inferred = mimetypes.guess_extension(mime_type.split(";", 1)[0].strip()) or ""
        candidate += inferred
    return candidate[:180]


def _download_resource(url: str, max_bytes: int = 100_000_000) -> tuple[bytes, dict[str, str]]:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "bg-BG,bg;q=0.9"})
            with urlopen(request, timeout=90) as response:
                payload = response.read(max_bytes + 1)
                if len(payload) > max_bytes:
                    raise ValueError(f"Document exceeded {max_bytes} bytes")
                headers = {key.lower(): value for key, value in response.headers.items()}
                return payload, headers
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"Document request failed: {last_error}") from last_error


def _sync_documents(consultation_id: str, documents: list[dict[str, str]]) -> list[str]:
    unique: dict[str, dict[str, str]] = {}
    for document in documents:
        if document.get("url"):
            unique.setdefault(document["url"], document)
    known = db.known_document_urls(consultation_id)
    db.touch_documents(consultation_id, list(unique.values()))
    errors: list[str] = []
    folder = db.CONSULTATION_STORE / consultation_id / "files"
    new_documents = [(url, document) for url, document in unique.items() if url not in known]
    for index, (url, document) in enumerate(new_documents):
        try:
            payload, headers = _download_resource(url)
            mime_type = headers.get("content-type", "").split(";", 1)[0].strip()
            if not mime_type:
                mime_type = mimetypes.guess_type(urlparse(url).path)[0] or "application/octet-stream"
            title = document.get("title", "").strip() or Path(urlparse(url).path).name
            file_name = _safe_file_name({**document, "title": title}, headers, mime_type)
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / file_name
            if target.exists():
                suffix = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
                target = target.with_name(f"{target.stem}-{suffix}{target.suffix}")
            temporary = target.with_suffix(target.suffix + ".part")
            temporary.write_bytes(payload)
            temporary.replace(target)
            extracted_text, extraction_status = _extract_document_text(target, mime_type)
            relative_path = Path(os.path.relpath(target, db.PROJECT_ROOT)).as_posix()
            document_id = hashlib.sha256(f"{consultation_id}\x1f{url}".encode("utf-8")).hexdigest()
            db.save_document(consultation_id, {
                "id": document_id,
                "source_url": url,
                "title": title if title.casefold() != "изтегли" else file_name,
                "version_label": document.get("version_label", ""),
                "file_name": target.name,
                "relative_path": relative_path,
                "mime_type": mime_type,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "extracted_text": extracted_text,
                "extraction_status": extraction_status,
            })
        except Exception as exc:
            errors.append(f"Документ {url}: {type(exc).__name__}: {exc}")
        if index + 1 < len(new_documents):
            time.sleep(0.35)

    with db.connect() as connection:
        rows = connection.execute(
            """SELECT source_url,title,version_label,file_name,relative_path,mime_type,sha256,
                      extraction_status,fetched_at FROM consultation_documents
               WHERE consultation_id=? ORDER BY first_seen,title""",
            (consultation_id,),
        ).fetchall()
    consultation_folder = db.CONSULTATION_STORE / consultation_id
    consultation_folder.mkdir(parents=True, exist_ok=True)
    manifest = {
        "consultation_id": consultation_id,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files": [dict(row) for row in rows],
    }
    (consultation_folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return errors


def _parse_detail(card: dict[str, str], payload: bytes) -> dict[str, object]:
    parser = DetailParser()
    parser.feed(payload.decode("utf-8", errors="replace"))
    parser.close()
    comment_parser = CommentParser()
    comment_parser.feed(payload.decode("utf-8", errors="replace"))
    comment_parser.close()
    parser.comments = comment_parser.comments
    lines = [line.strip() for line in "\n".join(parser.text_parts).splitlines() if line.strip()]
    title = " ".join(parser.title_parts).strip() or card["title"]
    title = re.sub(r"^\[Срок:\s*[^]]+\]\s*", "", title)
    comments = re.search(r"Общо\s+(\d+)\s+коментар", " ".join(lines), re.IGNORECASE)
    for comment in parser.comments:
        comment["id"] = hashlib.sha256(
            f"{card['id']}\x1f{comment['id']}".encode("utf-8")
        ).hexdigest()
        comment["source_url"] = card["url"]
    page_text = " ".join(lines)
    opened_date = card.get("opened_on") or ""
    close_date = card.get("closes_on") or ""
    if not opened_date or not close_date:
        opened_date = opened_date or _date_after_labels(
            lines, ("начална дата", "дата на откриване", "откриване на консултация", "от дата")
        ) or ""
        close_date = close_date or _date_after_labels(
            lines, ("крайна дата", "дата на приключване", "краен срок", "приключване на консултация", "до дата")
        ) or ""
        dates = re.search(
            r"(\d{2}[./-]\d{2}[./-]\d{4})\s*(?:г\.)?\s*[-–—]\s*"
            r"(\d{2}[./-]\d{2}[./-]\d{4}|Не е указан срок)",
            page_text,
            re.IGNORECASE,
        )
        if dates:
            opened_date = opened_date or _date_to_iso(dates.group(1)) or ""
            close_date = close_date or _date_to_iso(dates.group(2)) or ""
    status = "active" if not close_date or close_date >= date.today().isoformat() else "closed"
    summary = parser.description.strip() or None
    return {
        "id": card["id"],
        "title": title,
        "url": card["url"],
        "opened_on": opened_date or None,
        "closes_on": close_date or None,
        "status": status,
        "policy_area": _value_after(lines, "Област на политика"),
        "consultation_type": _value_after(lines, "Тип консултация"),
        "institution": _value_after(lines, "Вносител") or _value_after(lines, "Отговорна институция"),
        "summary": summary,
        "comment_count": int(comments.group(1)) if comments else 0,
        "documents": parser.documents,
        "comments": parser.comments,
        "source_text": "\n".join(lines)[:40_000],
    }


def _list_page_url(start_date: date, end_date: date, page: int) -> str:
    query = urlencode(
        {
            "openFrom": start_date.strftime("%d.%m.%Y"),
            "openTo": end_date.strftime("%d.%m.%Y"),
            "paginate": str(PAGE_SIZE),
            "page": str(page),
        }
    )
    return f"{LIST_URL}?{query}"


def _collect_cards(start_date: date, end_date: date) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []
    seen: set[str] = set()
    for page in range(1, 1001):
        payload = _get(_list_page_url(start_date, end_date, page))
        parser = ConsultationListParser()
        parser.feed(payload.decode("utf-8", errors="replace"))
        new_cards = [card for card in parser.cards if card["id"] not in seen]
        cards.extend(new_cards)
        seen.update(card["id"] for card in new_cards)
        if len(parser.cards) < PAGE_SIZE or not new_cards:
            break
        time.sleep(0.25)
    return cards


def _save_consultation_package(item: dict[str, object], run_id: int) -> tuple[bool, list[str]]:
    consultation_id = str(item["id"])
    _, changed = db.save_consultation(item, run_id)  # type: ignore[arg-type]
    comments = item.get("comments", [])
    errors: list[str] = []
    if isinstance(comments, list):
        expected = int(item.get("comment_count", 0) or 0)
        _, comment_errors = db.save_comments(consultation_id, comments)  # type: ignore[arg-type]
        errors.extend(comment_errors)
        if expected != len(comments):
            errors.append(f"Коментари: намерени {len(comments)} от обявени {expected}. Намерените еднозначни записи са запазени; провери останалите становища и файлове.")
    documents = item.get("documents", [])
    errors.extend(_sync_documents(consultation_id, documents if isinstance(documents, list) else []))  # type: ignore[arg-type]
    db.save_consultation_sync_status(consultation_id, errors)
    return changed, errors


def sync_period(run_id: int, start_date: date, end_date: date) -> None:
    cards: list[dict[str, str]] = []
    saved = 0
    errors: list[str] = []
    try:
        cards = _collect_cards(start_date, end_date)
        for index, card in enumerate(cards, start=1):
            try:
                item = _parse_detail(card, _get(card["url"]))
                changed, document_errors = _save_consultation_package(item, run_id)
                saved += int(changed)
                errors.extend(document_errors)
                db.record_run_issues(run_id, card["id"], str(item.get("title") or card.get("title") or ""), document_errors)
                db.record_run_consultation(run_id, card["id"], str(item.get("title") or card.get("title") or ""), "partial" if document_errors else "complete", changed)
            except Exception as exc:
                message = f"{card['id']}: {type(exc).__name__}: {exc}"
                errors.append(message)
                db.record_run_issues(run_id, card["id"], card.get("title", ""), [message])
                db.record_run_consultation(run_id, card["id"], card.get("title", ""), "failed", False)
                if db.get_consultation(card['id']):
                    db.save_consultation_sync_status(card['id'], [message])
            if index < len(cards):
                time.sleep(0.35)
        status = "failed" if not cards and errors else "partial" if errors else "complete"
    except Exception as exc:
        errors.append(f"List scan: {type(exc).__name__}: {exc}")
        db.record_run_issues(run_id, "", "", [errors[-1]])
        status = "failed"
    db.finish_run(
        run_id,
        status=status,
        result_count=len(cards),
        saved_count=saved,
        errors=errors,
    )


def sync_selected(run_id: int, consultation_ids: list[str]) -> None:
    saved = 0
    errors: list[str] = []
    completed = 0
    for index, consultation_id in enumerate(consultation_ids):
        card = {
            "id": consultation_id,
            "url": f"{BASE_URL}/bg/public-consultations/{consultation_id}",
            "title": "",
            "opened_on": "",
            "closes_on": "",
        }
        try:
            item = _parse_detail(card, _get(card["url"]))
            changed, document_errors = _save_consultation_package(item, run_id)
            saved += int(changed)
            completed += 1
            errors.extend(document_errors)
            db.record_run_issues(run_id, consultation_id, str(item.get("title") or ""), document_errors)
            db.record_run_consultation(run_id, consultation_id, str(item.get("title") or ""), "partial" if document_errors else "complete", changed)
        except Exception as exc:
            message = f"{consultation_id}: {type(exc).__name__}: {exc}"
            errors.append(message)
            db.record_run_issues(run_id, consultation_id, "", [message])
            db.record_run_consultation(run_id, consultation_id, "", "failed", False)
            if db.get_consultation(consultation_id):
                db.save_consultation_sync_status(consultation_id, [message])
        if index + 1 < len(consultation_ids):
            time.sleep(0.35)
    status = "failed" if not completed else "partial" if errors else "complete"
    db.finish_run(
        run_id,
        status=status,
        result_count=len(consultation_ids),
        saved_count=saved,
        errors=errors,
    )
