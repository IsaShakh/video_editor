"""Loopback-only review UI. Writers authenticate using the page's per-launch token."""
import json
import mimetypes
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import media, project

WEB = media.BASE / "web"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, library, port=0):
        self.library = library.resolve()
        self.library.mkdir(parents=True, exist_ok=True)
        self.token = secrets.token_urlsafe(32)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.active = set()
        self.guard = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)

    def projects(self):
        return [p.parent for p in sorted(self.library.glob("*/project.json")) if not p.parent.is_symlink()]

    def locate(self, key):
        if re.fullmatch(r"[0-9a-f]{16}", key):
            direct = self.library / key
            if not direct.is_symlink() and (direct / "project.json").is_file():
                return direct
            for root in self.projects():
                if project.read(root / "project.json")["id"] == key:
                    return root
        raise FileNotFoundError("Проект не найден.")

    def prepare(self, root, key):
        pair = (root, key)
        with self.guard:
            if pair in self.active:
                return
            self.active.add(pair)
        def task():
            try:
                media.prepare(root, key)
            finally:
                with self.guard:
                    self.active.discard(pair)
        self.pool.submit(task)

    def server_close(self):
        self.pool.shutdown(wait=True)
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer(self, value, code=200):
        self.reply(code, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 24_000:
            raise ValueError("Некорректный размер запроса.")
        return json.loads(self.rfile.read(length))

    def file(self, path, download=False):
        with path.open("rb") as f:
            size = path.stat().st_size
            start, end = 0, size - 1
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                if not match or not any(match.groups()):
                    self.send_error(416)
                    return
                left, right = match.groups()
                if left:
                    start = int(left)
                    end = min(end, int(right)) if right else end
                else:
                    start = max(0, size - int(right))
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
            self.send_response(206 if requested else 200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("X-Content-Type-Options", "nosniff")
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="skleyka-{path.parent.name}.mp4"')
            self.end_headers()
            if self.command == "HEAD":
                return
            f.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = f.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def dispatch(self):
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            return self.answer({"error": "Недопустимый адрес."}, 403)
        url = urlsplit(self.path)
        parts = [unquote(s) for s in url.path.split("/") if s]
        query = parse_qs(url.query)
        if self.command == "POST":
            if not secrets.compare_digest(self.headers.get("X-Studio-Token", ""), self.server.token):
                return self.answer({"error": "Обновите страницу и повторите."}, 403)
            if parts == ["api", "projects"]:
                root = project.create(self.server.library, self.body()["name"])
                return self.answer(project.read(root / "project.json"), 201)
            if len(parts) != 4 or parts[:2] != ["api", "projects"]:
                raise FileNotFoundError()
            root = self.server.locate(parts[2])
            if parts[3] == "import":
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    raise ValueError("Файл пуст.")
                item = project.import_stream(root, self.rfile, query["name"][0], query["role"][0], length)
                self.server.prepare(root, item["id"])
                return self.answer(item, 201)
            if parts[3] == "notes":
                b = self.body()
                return self.answer(project.note(root, b["version"], b["frame"], b["text"]), 201)
            if parts[3] == "prepare":
                key = self.body()["asset"]
                project.read(project.asset_dir(root, key) / "asset.json")
                self.server.prepare(root, key)
                return self.answer({"queued": True})
            raise FileNotFoundError()
        if not parts:
            page = (WEB / "index.html").read_text("utf8").replace("__TOKEN__", self.server.token)
            return self.reply(200, page.encode(), "text/html; charset=utf-8")
        if len(parts) == 1 and parts[0] in ("app.js", "style.css", "InterVariable.woff2"):
            return self.file(WEB / parts[0])
        if parts == ["api", "projects"]:
            return self.answer(sorted([project.read(p / "project.json") for p in self.server.projects()],
                                      key=lambda p: p["created"], reverse=True))
        if len(parts) == 3 and parts[:2] == ["api", "projects"]:
            root = self.server.locate(parts[2])
            state = project.state(root)
            for a in state["assets"]:
                if a.get("preparation", {}).get("status") not in ("error", "ready"):
                    self.server.prepare(root, a["id"])
            return self.answer(state)
        if len(parts) >= 4 and parts[0] == "media":
            root = self.server.locate(parts[1])
            rel = "/".join(parts[2:])
            pattern = r"(versions/v[0-9]+/(movie\.mp4|poster\.jpg)|assets/[0-9a-f]{16}/(source\.(mp4|mov|m4v|avi|webm|mkv)|poster\.jpg|analysis/(preview\.mp4|frame-[0-9]+\.jpg)))"
            if re.fullmatch(pattern, rel):
                path = (root / rel).resolve()
                if root.resolve() in path.parents:
                    return self.file(path, download="download" in query and path.name == "movie.mp4")
        raise FileNotFoundError()

    def do_GET(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except FileNotFoundError:
            self.answer({"error": "Файл или проект не найден."}, 404)
        except (ValueError, KeyError, TypeError, OSError) as err:
            self.answer({"error": str(err)}, 400)

    do_POST = do_GET
    do_HEAD = do_GET
