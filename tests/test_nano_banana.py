"""Run with: python3 -m unittest discover tests"""
import base64
import contextlib
import importlib.util
import io
import pathlib
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).parents[1] / "skills/nano-banana/scripts/nano_banana.py"
spec = importlib.util.spec_from_file_location("nano_banana", SCRIPT)
nb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nb)

JPEG = b"\xff\xd8\xff" + b"final"


def image(data):
    return {"type": "image", "data": base64.b64encode(data).decode()}


REPLY = {"status": "completed", "steps": [
    {"type": "thought", "summary": [image(b"draft")]},
    {"type": "model_output", "content": [{"type": "text", "text": "Here"}, image(JPEG)]}]}


class NanoBananaTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = pathlib.Path(folder.name)

    def run_cli(self, *args, reply=REPLY):
        out = io.StringIO()
        with mock.patch.object(nb, "read_key", return_value="SECRET"), \
                mock.patch.object(nb, "send", return_value=reply) as send, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = nb.main([str(arg) for arg in args])
        self.assertNotIn("SECRET", out.getvalue())
        return code, out.getvalue(), send

    def test_edit_sends_image_then_text_and_saves_prompt(self):
        ref = self.dir / "in.jpg"
        ref.write_bytes(JPEG)
        code, _, send = self.run_cli("make", "--prompt", "Make it dusk", "--image", ref,
                                     "--out", self.dir / "out.png")
        self.assertEqual(code, 0)
        body = send.call_args.args[0]
        self.assertEqual([part["type"] for part in body["input"]], ["image", "text"])
        self.assertIs(body["store"], False)
        self.assertEqual((self.dir / "out.jpg").read_bytes(), JPEG)
        self.assertIn("Make it dusk", (self.dir / "out.prompt.md").read_text())

    def test_never_overwrites(self):
        self.run_cli("make", "--prompt", "x", "--out", self.dir / "a", "--count", 2)
        self.assertTrue((self.dir / "a.jpg").exists())
        self.assertTrue((self.dir / "a-2.jpg").exists())

    def test_large_or_many_needs_approval(self):
        for extra in (["--size", "4K"], ["--count", 4]):
            code, out, send = self.run_cli("make", "--prompt", "x", "--out", self.dir / "b", *extra)
            self.assertEqual(code, 1)
            self.assertIn("$", out)
            send.assert_not_called()
        code, _, send = self.run_cli("make", "--prompt", "x", "--out", self.dir / "b",
                                     "--size", "4K", "--cost-approved")
        self.assertEqual(code, 0)
        send.assert_called_once()

    def test_no_image_reports_what_google_said(self):
        reply = {"status": "completed", "steps": [
            {"type": "model_output", "content": [{"type": "text", "text": "I can't do that"}]}]}
        code, out, _ = self.run_cli("make", "--prompt", "x", "--out", self.dir / "c", reply=reply)
        self.assertEqual(code, 1)
        self.assertIn("I can't do that", out)

    def test_page_includes_escaped_prompt(self):
        self.run_cli("make", "--prompt", "<b>hi</b>", "--out", self.dir / "d")
        code, _, _ = self.run_cli("page", "--title", "T", "--out", self.dir / "p", self.dir / "d.jpg")
        self.assertEqual(code, 0)
        page = (self.dir / "p/index.html").read_text()
        self.assertIn("&lt;b&gt;hi", page)
        self.assertTrue((self.dir / "p/image-1.jpg").exists())


if __name__ == "__main__":
    unittest.main()
