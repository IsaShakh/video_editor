"""Склейка — пользовательское окно и команды для монтажа."""
import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path

from studio import media, project
from studio.server import Server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="Открыть окно просмотра")
    serve.add_argument("--library", type=Path, default=media.BASE / "projects")
    serve.add_argument("--port", type=int, default=0)
    serve.add_argument("--no-browser", action="store_true")
    create = commands.add_parser("create")
    create.add_argument("name")
    create.add_argument("--library", type=Path, default=media.BASE / "projects")
    for name in ("import", "prepare", "inspect", "notes", "render", "frame"):
        cmd = commands.add_parser(name)
        cmd.add_argument("project", type=Path)
        if name == "import":
            cmd.add_argument("role", choices=project.ROLES)
            cmd.add_argument("files", type=Path, nargs="+")
        if name == "prepare":
            cmd.add_argument("assets", nargs="*")
        if name == "render":
            cmd.add_argument("plan", type=Path)
        if name == "frame":
            cmd.add_argument("asset")
            cmd.add_argument("number", type=int, help="Номер кадра исходника при 30 кадрах/с")
            cmd.add_argument("output", type=Path)
    args = parser.parse_args(sys.argv[1:] or ["serve"])
    if args.command == "serve":
        server = Server(args.library, args.port)
        address = f"http://127.0.0.1:{server.server_port}"
        print(address, flush=True)
        if not args.no_browser:
            threading.Timer(.2, lambda: webbrowser.open(address)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return
    if args.command == "create":
        print(project.create(args.library, args.name).resolve())
        return
    root = args.project.resolve()
    state = project.state(root)
    if args.command == "import":
        data = [project.import_file(root, f, args.role) for f in args.files]
    elif args.command == "prepare":
        data = {key: media.prepare(root, key) for key in (args.assets or [a["id"] for a in state["assets"]])}
    elif args.command == "inspect":
        for asset in state["assets"]:
            index = project.asset_dir(root, asset["id"]) / "analysis/index.json"
            if index.exists():
                asset["analysis"] = project.read(index)
        data = state
    elif args.command == "notes":
        data = state["notes"]
    elif args.command == "frame":
        asset = project.read(project.asset_dir(root, args.asset) / "asset.json")
        if not 0 <= args.number < asset["frames"]:
            raise ValueError("Кадр за границами исходника.")
        media.ff(["-ss", f"{args.number/project.FPS:.9f}", "-i", root / asset["path"], "-frames:v", "1", args.output])
        return
    else:
        data = media.publish(root, project.read(args.plan))
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(str(error))
