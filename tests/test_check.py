import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from kebap import CheckFailed, KebapError, check, fetch


def _jpeg_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 120, 40)).save(buffer, format="JPEG")
    return buffer.getvalue()


class CheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, name: str, data: bytes) -> Path:
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_magic_accepts_jpeg(self):
        self.assertEqual(check.check_magic(self._write("a.jpg", _jpeg_bytes())), "JPEG")

    def test_magic_rejects_executable_named_jpg(self):
        path = self._write("evil.jpg", b"MZ\x90\x00" + b"\x00" * 64)
        with self.assertRaises(CheckFailed):
            check.check_magic(path)

    def test_magic_rejects_script(self):
        with self.assertRaises(CheckFailed):
            check.check_magic(self._write("evil.png", b"#!/bin/sh\nrm -rf ~\n"))

    def test_reencode_drops_appended_payload(self):
        payload = b"PAYLOAD-" * 64
        source = self._write("poly.jpg", _jpeg_bytes() + payload)
        out = check.reencode(source, self.dir / "clean.jpg")
        self.assertNotIn(b"PAYLOAD-", out.read_bytes())
        with Image.open(out) as image:
            self.assertEqual(image.size, (64, 48))

    def test_reencode_rejects_truncated_image(self):
        source = self._write("cut.jpg", _jpeg_bytes()[:200])
        with self.assertRaises(CheckFailed):
            check.reencode(source, self.dir / "clean.jpg")

    def test_reencode_rejects_other_formats(self):
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buffer, format="GIF")
        with self.assertRaises(CheckFailed):
            check.reencode(self._write("a.gif", buffer.getvalue()), self.dir / "clean.jpg")


class HostAllowlistTests(unittest.TestCase):
    def test_allows_wikimedia_https(self):
        fetch._require_allowed("https://upload.wikimedia.org/wikipedia/commons/a/ab/Kebab.jpg")

    def test_rejects_other_hosts_and_plain_http(self):
        for url in (
            "https://example.com/kebab.jpg",
            "http://upload.wikimedia.org/kebab.jpg",
            "https://upload.wikimedia.org.example.com/kebab.jpg",
            "file:///etc/passwd",
        ):
            with self.assertRaises(KebapError):
                fetch._require_allowed(url)


if __name__ == "__main__":
    unittest.main()
