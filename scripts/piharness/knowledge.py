"""Workspace-local full-text retrieval. Only explicitly added files are read."""
from contextlib import closing, contextmanager
import hashlib
import os
from .documents import office, ocr
from io import BytesIO
from pathlib import Path
import re
import sqlite3
import unicodedata

from .config import pi_data_dir

EXTENSIONS = {".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".md", ".txt", ".pdf", ".csv", ".json", ".py", ".js", ".ts", ".html",
              ".xml", ".rst", ".log", ".yaml", ".yml", ".toml", ".sql", ".ps1"}
HAN = r"[\u3400-\u9fff\uf900-\ufaff]"
WORDS = re.compile(HAN + r"+|(?:(?!" + HAN + r")[^\W_])+")
MAX_BYTES = 32 * 1024 * 1024


def terms(text: str, *, query=False):
    for match in WORDS.finditer(unicodedata.normalize("NFKC", text).casefold()):
        word = match.group()
        if re.match(HAN, word):
            if not query or len(word) == 1:
                yield from word
            for i in range(len(word) - 1):
                yield word[i:i + 2]
        else:
            yield word[:80]


def pages(path: Path, raw: bytes):
    suffix = path.suffix.lower()
    if suffix in {".docx", ".xlsx"}:
        yield from office(raw, suffix)
    elif suffix in {".png", ".jpg", ".jpeg"}:
        yield 1, ocr(raw)
    elif suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValueError("PDF 需要 pypdf，请运行 py -3.11 -m pip install pypdf") from exc
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF 已加密")
        for page, item in enumerate(reader.pages, 1):
            body = item.extract_text() or ""
            if not body.strip() and os.getenv("PIHARNESS_OCR") == "1":
                body = ocr(raw, page - 1)
            yield page, body
    else:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
        if "\x00" in text:
            raise ValueError("无法索引二进制文件")
        yield 0, text


def chunks(text: str):
    start, line = 0, 1
    while start < len(text):
        end = min(start + 850, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + 450, end)
            if boundary > start:
                end = boundary + 1
        body = text[start:end]
        if body.strip():
            yield line, body
        if end == len(text):
            break
        following = end - 110
        line += text.count("\n", start, following)
        start = following


def excerpts(query, hits, width=650):
    """Keep the densest window of query terms and adjust line citations."""
    words = set(terms(query, query=True))
    for hit in hits:
        body = hit["text"]
        positions = [m.start() for word in words for m in re.finditer(re.escape(word), body, re.I)]
        starts = {0, max(0, len(body) - width)}
        starts.update(max(0, min(len(body) - width, pos - width // 2)) for pos in positions)
        start = max(starts, key=lambda n: (sum(n <= p < n + width for p in positions), -n))
        yield dict(hit, text=body[start:start + width], line=hit["line"] + body.count("\n", 0, start))


def folder_files(folder):
    root = folder.resolve(strict=True)
    for parent, dirs, files in os.walk(root):
        base = Path(parent)
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"node_modules", "__pycache__"}
                   and (base / d).resolve() == base / d]
        for name in files:
            path = base / name
            if not name.startswith(".") and path.suffix.lower() in EXTENSIONS and not path.is_symlink():
                yield path


class Library:
    def __init__(self, directory: Path | None = None, name="default"):
        if not re.fullmatch(r"[\w-]{1,48}", name):
            raise ValueError("Use letters, numbers, underscores and hyphens only")
        self.name = name
        folder = directory or pi_data_dir()
        if name != "default":
            folder = folder / "libraries" / ("kb-" + name)
        self.path = folder / "knowledge.sqlite3"

    def import_files(self, files, cancelled=lambda: False, progress=lambda n: None):
        results = []
        for path in files:
            if cancelled():
                break
            try:
                results.append(dict(path=str(path), **self.add(Path(path))))
            except Exception as exc:
                results.append({"path": str(path), "error": str(exc)})
            progress(len(results))
        return results

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, digest TEXT NOT NULL,
                    size INTEGER NOT NULL, updated TEXT DEFAULT CURRENT_TIMESTAMP, parts INTEGER DEFAULT 0
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
                    title, terms, doc UNINDEXED, page UNINDEXED, line UNINDEXED, body UNINDEXED
                );
            """)
            with db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version > 1:
                    raise ValueError("Unsupported knowledge library version")
                if version == 0:
                    db.execute("BEGIN IMMEDIATE")
                    if not db.execute("PRAGMA user_version").fetchone()[0]:
                        db.execute("ALTER TABLE documents ADD COLUMN mtime INTEGER")
                        db.execute("CREATE TABLE parts(doc INTEGER, part INTEGER PRIMARY KEY)")
                        db.execute("CREATE INDEX part_owner ON parts(doc)")
                        db.execute("INSERT INTO parts SELECT doc,rowid FROM passages")
                        db.execute("CREATE INDEX content_hash ON documents(digest)")
                        db.execute("PRAGMA user_version=1")
                    db.commit()
                yield db

    @staticmethod
    def clear(db, doc):
        db.execute("DELETE FROM passages WHERE rowid IN (SELECT part FROM parts WHERE doc=?)", (doc,))
        db.execute("DELETE FROM parts WHERE doc=?", (doc,))

    def duplicates(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT id,path,digest FROM documents WHERE digest IN
                (SELECT digest FROM documents GROUP BY digest HAVING count(*)>1) ORDER BY digest,path
            """)]

    def documents(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT id,path,size,updated,parts,mtime FROM documents ORDER BY path")]

    def add(self, source: Path):
        path = source.expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            raise ValueError("不支持的文档格式")
        info = path.stat()
        if info.st_size > MAX_BYTES:
            raise ValueError("单个文件不能超过 32 MiB")
        raw = path.read_bytes()
        if path.stat().st_mtime_ns != info.st_mtime_ns or len(raw) != info.st_size:
            raise ValueError("Document changed during import")
        digest = hashlib.sha256(raw).hexdigest()
        key = str(path)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM documents WHERE path=?", (key,)).fetchone()
            if old and old["digest"] == digest:
                db.execute("UPDATE documents SET mtime=? WHERE id=?", (info.st_mtime_ns, old["id"]))
                return {"id": old["id"], "parts": old["parts"], "status": "unchanged"}
            if old:
                doc = old["id"]
                self.clear(db, doc)
            else:
                doc = db.execute("INSERT INTO documents(path,digest,size) VALUES (?,?,?)",
                                 (key, digest, len(raw))).lastrowid
            count = 0
            title = " ".join(terms(path.stem))
            for page, text in pages(path, raw):
                for line, body in chunks(text):
                    index = " ".join(terms(body))
                    if not index:
                        continue
                    part = db.execute("INSERT INTO passages VALUES (?,?,?,?,?,?)",
                               (title, index, doc, page, line, body)).lastrowid
                    db.execute("INSERT INTO parts VALUES (?,?)", (doc, part))
                    count += 1
            if not count:
                raise ValueError("没有可检索的文本，扫描件需要先做 OCR")
            db.execute("UPDATE documents SET digest=?,size=?,mtime=?,updated=CURRENT_TIMESTAMP,parts=? WHERE id=?",
                       (digest, len(raw), info.st_mtime_ns, count, doc))
        return {"id": doc, "parts": count, "status": "updated" if old else "added"}

    def remove(self, doc: int):
        with self.connect() as db:
            self.clear(db, doc)
            return db.execute("DELETE FROM documents WHERE id=?", (doc,)).rowcount == 1

    def refresh(self, *, verify=False, cancelled=lambda: False):
        results = []
        for item in self.documents():
            if cancelled():
                break
            try:
                stat = Path(item["path"]).stat()
                if not verify and (item["size"], item["mtime"]) == (stat.st_size, stat.st_mtime_ns):
                    results.append(dict(item, status="unchanged"))
                    continue
                results.append({"path": item["path"], **self.add(Path(item["path"]))})
            except Exception as error:
                results.append({"path": item["path"], "error": str(error)})
        return results

    def search(self, query: str, limit: int = 5):
        words = list(dict.fromkeys(terms(query[:500], query=True)))[:32]
        if not words:
            return []
        # Quote each term so FTS syntax is never interpreted as a user command.
        quoted = ['"' + word + '"' for word in words]
        sql = """
            SELECT d.id,d.path,p.page,p.line,p.body AS text
            FROM (
                SELECT rowid,rank FROM passages
                WHERE passages MATCH ? AND rank MATCH 'bm25(1.8, 1)'
                ORDER BY rank LIMIT ?
            ) AS hits
            JOIN passages p ON p.rowid=hits.rowid
            JOIN documents d ON d.id=p.doc
            ORDER BY hits.rank, hits.rowid
        """
        with self.connect() as db:
            size = max(1, min(20, limit))
            rows = db.execute(sql, (" AND ".join(quoted), size)).fetchall()
            if not rows and len(words) > 1:
                rows = db.execute(sql, (" OR ".join(quoted), size)).fetchall()
            result = [dict(row) for row in rows]
            vectors = os.getenv("PIHARNESS_VECTORS")
            if vectors and len(result) < size:
                from .vectors import nearest
                neighbors = nearest(Path(vectors), words)
                if neighbors:
                    expression = " OR ".join(f'"{term}"' for term in neighbors)
                    candidates = db.execute(sql, (expression, size * 3))
                    def score(hit):
                        return max((neighbors.get(w, 0) for w in terms(hit["text"])), default=0)
                    extra = sorted((dict(r) for r in candidates), key=score, reverse=True)
                    for item in extra:
                        if item not in result:
                            result.append(item)
            return result[:size]
