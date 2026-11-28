import tempfile
import unittest
from pathlib import Path

from studio import media, project


class AnalysisTests(unittest.TestCase):
    def test_cached_status_recovers(self):
        with tempfile.TemporaryDirectory() as lib:
            root = project.create(Path(lib), "Анализ")
            key = project.identifier()
            folder = project.asset_dir(root, key)
            project.write(folder / "asset.json", {"id": key})
            project.write(folder / "analysis/index.json", {"preview": "assets/ok.mp4"})
            project.write(folder / "preparation.json", {"status": "working"})
            media.prepare(root, key)
            self.assertEqual(project.read(folder / "preparation.json"), {"status": "ready", "preview": "assets/ok.mp4"})

    def test_cut_inside_phrase_retains_only_spoken_words(self):
        with tempfile.TemporaryDirectory() as lib:
            root = project.create(Path(lib), "Текст")
            key = project.identifier()
            folder = project.asset_dir(root, key)
            project.write(folder / "asset.json", {"id":key,"hasAudio":True,"role":"camera"})
            part = {"text":"Раз два", "in":0,"frames":30,"words":[{"text":"Раз","in":0,"frames":15},
                                                                  {"text":"два","in":15,"frames":15}]}
            project.write(folder / "analysis/index.json", {"preview":"", "transcript":[part]})
            caps = media.captions_for(root,[{"asset":key,"in":15,"frames":15}])
            self.assertEqual(caps,[{"at":0,"frames":15,"text":"два"}])
