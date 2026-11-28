"""Portable project storage. Only finished assets and versions appear in the UI."""
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROLES = ("camera", "screen", "reference")
MOVIES = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
FPS = 30


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def identifier():
    return uuid.uuid4().hex[:16]


def create(library, name):
    name = str(name).strip()
    if not 1 <= len(name) <= 120:
        raise ValueError("Введите название проекта длиной от 1 до 120 символов.")
    key = identifier()
    root = library / key
    for folder in ("assets", "versions", "notes"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    write(root / "project.json", {"format": 1, "id": key, "name": name, "created": now(), "fps": FPS})
    return root


def asset_dir(root, key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16}", key):
        raise ValueError("Некорректный идентификатор исходника.")
    return root / "assets" / key


def version_dir(root, number):
    return root / "versions" / f"v{int(number):04d}"


def version_entries(root):
    return sorted((read(p) for p in (root / "versions").glob("v*/version.json")), key=lambda x: x["number"])


def state(root):
    result = read(root / "project.json")
    if result.get("format") != 1:
        raise ValueError("Эта версия формата проекта пока не поддерживается.")
    assets = []
    for file in (root / "assets").glob("*/asset.json"):
        if file.parent.name.startswith("."):
            continue
        entry = read(file)
        status = file.with_name("preparation.json")
        if status.exists():
            entry["preparation"] = read(status)
        assets.append(entry)
    return {**result, "assets": sorted(assets, key=lambda a: a["created"]),
            "versions": version_entries(root),
            "notes": sorted((read(p) for p in (root / "notes").glob("*.json")), key=lambda n: n["created"])}


def import_stream(root, stream, name, role, size=None):
    from . import media
    extension = Path(name).suffix.lower()
    if role not in ROLES or extension not in MOVIES:
        raise ValueError("Выберите видео MP4, MOV, MKV, M4V, AVI или WebM и его назначение.")
    key = identifier()
    dest = asset_dir(root, key)
    tmp = Path(tempfile.mkdtemp(prefix=".import-", dir=dest.parent))
    try:
        source = tmp / ("source" + extension)
        with source.open("wb") as output:
            if size is None:
                shutil.copyfileobj(stream, output, 1024 * 1024)
            else:
                remaining = size
                while remaining > 0:
                    block = stream.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ValueError("Передача файла прервалась.")
                    output.write(block)
                    remaining -= len(block)
        info = media.probe(source)
        media.poster(source, tmp / "poster.jpg")
        entry = {"id": key, "name": name, "role": role, "created": now(),
                 "path": (dest.relative_to(root) / source.name).as_posix(), **info}
        write(tmp / "asset.json", entry)
        tmp.rename(dest)
        return entry
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)


def import_file(root, path, role):
    with path.open("rb") as stream:
        return import_stream(root, stream, path.name, role)


def note(root, number, frame, body):
    version = read(version_dir(root, number) / "version.json")
    text = str(body).strip()
    if not text or len(text) > 4000:
        raise ValueError("Введите замечание длиной до 4000 символов.")
    if type(frame) is not int or not 0 <= frame < version["frames"]:
        raise ValueError("Кадр находится за границами версии.")
    entry = {"id": identifier(), "version": number, "frame": frame, "text": text, "created": now()}
    write(root / "notes" / (entry["id"] + ".json"), entry)
    return entry
