import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from studio.server import Server


class BrowserAPI(unittest.TestCase):
    def test_library_and_range(self):
        with tempfile.TemporaryDirectory() as temp:
            srv = Server(Path(temp))
            worker = threading.Thread(target=srv.serve_forever, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{srv.server_port}"
            try:
                def post(token):
                    return Request(base + "/api/projects", data=b'{"name":"demo"}',
                                   headers={"X-Studio-Token": token, "Content-Type": "application/json"})
                with self.assertRaises(HTTPError) as denied:
                    urlopen(post("wrong"))
                self.assertEqual(denied.exception.code, 403)
                key = json.load(urlopen(post(srv.token)))["id"]
                root = Path(temp) / key
                (root / "versions/v0001").mkdir()
                (root / "versions/v0001/movie.mp4").write_bytes(b"123456")
                req = Request(base + f"/media/{key}/versions/v0001/movie.mp4", headers={"Range": "bytes=2-4"})
                with urlopen(req) as response:
                    self.assertEqual((response.status, response.read()), (206, b"345"))
                self.assertEqual(json.load(urlopen(base + "/api/projects"))[0]["id"], key)
            finally:
                srv.shutdown()
                srv.server_close()
                worker.join()
