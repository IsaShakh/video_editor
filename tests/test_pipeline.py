import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from studio import media, project


class EditingCycle(unittest.TestCase):
    def test_portable_two_versions(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = project.create(base, "Мой ролик")
            camera, screen = base / "дубль.mp4", base / "экран.mp4"
            ff = media.tool("ffmpeg")
            subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=96x160:r=30",
                            "-f", "lavfi", "-i", "sine=f=440", "-t", "2", "-c:v", "libx264", "-c:a", "aac", str(camera)], check=True)
            subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=160x90:r=30",
                            "-t", "2", "-c:v", "libx264", str(screen)], check=True)
            cam = project.import_file(root, camera, "camera")
            scr = project.import_file(root, screen, "screen")
            plan = {"voice": [{"asset": cam["id"], "in": 0, "frames": 60}],
                    "screen": [{"asset": scr["id"], "in": 0, "at": 30, "frames": 25}],
                    "captions": [{"at": 4, "frames": 20, "text": "Проверка субтитра"}]}
            self.assertEqual(media.publish(root, plan)["number"], 1)
            project.note(root, 1, 26, "Показать экран раньше")
            plan["screen"][0]["at"] -= 15
            self.assertEqual(media.publish(root, plan)["number"], 2)
            saved = project.version_dir(root, 2) / "movie.mp4"
            def extract(file, args):
                return subprocess.check_output([ff, "-v", "error", "-i", str(file), *args, "pipe:1"])
            first = project.version_dir(root, 1) / "movie.mp4"
            self.assertEqual(extract(first, ["-vn", "-f", "s16le"]), extract(saved, ["-vn", "-f", "s16le"]))
            for file, dominant in [(first, 0), (saved, 2)]:
                rgb = extract(file, ["-ss", "0.7", "-vframes", "1", "-vf", "crop=16:16,scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo"])
                self.assertGreater(rgb[dominant], 180)
            plan["voice"][0]["frames"] = 2000
            with self.assertRaises(ValueError):
                media.publish(root, plan)
            moved = base / "Другой компьютер" / "копия"
            shutil.copytree(root, moved)
            state = project.state(moved)
            self.assertEqual([v["number"] for v in state["versions"]], [1, 2])
            self.assertEqual((state["notes"][0]["frame"], state["notes"][0]["version"]), (26, 1))
            self.assertTrue((moved / cam["path"]).is_file())
            self.assertEqual(media.probe(saved)["frames"], 60)
            self.assertEqual(json.loads((project.version_dir(moved, 1) / "plan.json").read_text("utf8"))["screen"][0]["at"], 30)
            folder = project.asset_dir(moved, cam["id"])
            project.write(folder / "analysis/index.json", {"preview": cam["path"], "transcript": [
                {"in": 0, "frames": 15, "text": "Привет"}, {"in": 15, "frames": 15, "text": "Пока"}]})
            auto = {"voice": [{"asset": cam["id"], "in": 0, "frames": 30}]}
            media.publish(moved, auto)
            stored = project.read(project.version_dir(moved, 3) / "plan.json")
            self.assertNotIn("captions", stored)
            stored["voice"][0].update({"in": 15, "frames": 15})
            media.publish(moved, stored)
            captions = (project.version_dir(moved, 4) / "captions.ass").read_text("utf8")
            self.assertIn("Пока", captions)
            self.assertNotIn("Привет", captions)
