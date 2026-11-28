"""Build the offline Mac and Windows distributions without installing tools on Windows."""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_SHA = "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"


def copy_zip_parts(archive, target, select):
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if not item.is_dir() and select(item.filename):
                dest = target / Path(item.filename).name
                with z.open(item) as source, dest.open("wb") as out:
                    shutil.copyfileobj(source, out)


def windows(root, args):
    python = root / "runtime/python"
    tools = root / "runtime/bin"
    python.mkdir(parents=True)
    tools.mkdir()
    copy_zip_parts(args.python_zip, python, lambda _: True)
    pth = next(python.glob("python*._pth"))
    pth.write_text(pth.read_text() + "\n../..\n", encoding="utf8")
    copy_zip_parts(args.ffmpeg_zip, tools, lambda p: Path(p).name in {"ffmpeg.exe", "ffprobe.exe"})
    copy_zip_parts(args.whisper_zip, tools, lambda p: p.endswith(".dll") or p.endswith("/whisper-cli.exe"))
    for dll in ("msvcp140", "vcruntime140", "vcruntime140_1", "vcomp140", "vcruntime140_threads"):
        source = args.crt_dir / (dll + ".dll_amd64")
        shutil.copy2(source, tools / (dll + ".dll"))
    for exe in (tools / "ffmpeg.exe", tools / "ffprobe.exe", tools / "whisper-cli.exe", python / "python.exe"):
        if not exe.is_file():
            raise ValueError(f"В исходном комплекте отсутствует {exe.name}")
    shutil.copytree(ROOT / "web", root / "web")
    shutil.copytree(ROOT / "studio", root / "studio", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "editor.py", root)
    # cmd.exe handles ASCII batch contents in all system code pages.
    launcher = (ROOT / "Склейка.cmd").read_text("utf8")
    (root / "Склейка.cmd").write_bytes(launcher.replace("\n", "\r\n").encode("ascii"))
    copy_zip_parts(args.ffmpeg_zip, root / "licenses", lambda p: Path(p).name.upper().startswith("LICENSE"))


def macos(root, build):
    if sys.platform != "darwin":
        raise ValueError("Mac-сборка выполняется на macOS.")
    brew = Path(subprocess.check_output(["brew", "--prefix"], text=True).strip())
    binaries = [brew / "opt/ffmpeg-full/bin" / n for n in ("ffmpeg", "ffprobe")]
    binaries += [brew / "opt/whisper.cpp/bin/whisper-cli", *(brew / "opt/ggml/libexec").glob("*.so")]
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--name", "skleyka",
           "--distpath", str(build / "dist"), "--workpath", str(build / "work"), "--specpath", str(build),
           "--add-data", str(ROOT / "web") + ":web"]
    for binary in binaries:
        cmd += ["--add-binary", str(binary) + ":runtime/bin"]
    subprocess.run([*cmd, str(ROOT / "editor.py")], check=True)
    shutil.move(str(build / "dist/skleyka"), root / "engine")
    shutil.copy2(ROOT / "Склейка.command", root)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--demo", type=Path)
    sub = cli.add_subparsers(dest="platform", required=True)
    sub.add_parser("macos")
    win = sub.add_parser("windows")
    for arg in ["python-zip", "whisper-zip", "ffmpeg-zip", "crt-dir"]:
        win.add_argument("--" + arg, type=Path, required=True)
    args = cli.parse_args()
    model = ROOT / "runtime/models/ggml-small.bin"
    checksum = hashlib.sha256()
    with model.open("rb") as f:
        for block in iter(lambda: f.read(4*1024*1024), b""):
            checksum.update(block)
    if checksum.hexdigest() != MODEL_SHA:
        raise ValueError("Проверьте ggml-small.bin.")
    folder = ROOT / "dist"
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="skleyka-build-") as name:
        work = Path(name)
        root = work / ("Skleyka-Windows-x64" if args.platform == "windows" else "Skleyka-macOS-arm64")
        (root / "licenses").mkdir(parents=True)
        if args.platform == "macos":
            macos(root, work)
        else:
            windows(root, args)
        modeldir = root / "runtime/models"
        modeldir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(model, modeldir)
        shutil.copy2(ROOT / "README.md", root)
        shutil.copy2(ROOT / "web/Inter-LICENSE.txt", root / "licenses")
        for file in (ROOT / "packaging/licenses").iterdir():
            shutil.copy2(file, root / "licenses")
        (root / "projects").mkdir()
        if args.demo:
            shutil.copytree(args.demo, root / "projects" / args.demo.name)
        result = folder / (root.name + ".zip")
        archive = work / result.name
        if args.platform == "macos":
            # Retain the Python framework's symlinks and executable modes.
            subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(root), str(archive)], check=True)
        else:
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
                for p in sorted(root.rglob("*")):
                    z.write(p, p.relative_to(work))
        shutil.move(str(archive), result)
        print(result)


if __name__ == "__main__":
    main()
