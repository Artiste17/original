import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CAPTURE = Path(__file__).resolve().parent / "node" / "capture.sh"


@unittest.skipUnless(sys.platform.startswith("linux"), "capture requires Linux and GNU tools")
class CaptureChecksums(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.node = root / "node"
        self.output = root / "capture"
        (self.node / "datadir").mkdir(parents=True)
        (self.node / "runs").mkdir()
        (self.node / "debug.log").write_text("fixture log\n", encoding="utf-8")

        scripts = root / "scripts"
        scripts.mkdir()
        self.capture = shutil.copyfile(CAPTURE, scripts / CAPTURE.name)
        # Supply a binding record and skip the screenshot without using a running node.
        (scripts / "binding.py").write_text(
            "from pathlib import Path\n"
            "import sys\n"
            "Path(sys.argv[3]).write_text('{}\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        fake_import = scripts / "import"
        fake_import.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        fake_import.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{scripts}{os.pathsep}{os.environ.get('PATH', os.defpath)}"}

    def assert_capture_records(self, relative):
        source = self.node / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"fixture contents\n")

        result = subprocess.run(
            ["bash", self.capture, self.node, self.output],
            env=self.env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.assertEqual((self.output / relative).read_bytes(), source.read_bytes())
        expected = subprocess.check_output(["sha256sum", "--", relative], cwd=self.node, timeout=15)
        self.assertIn(expected, (self.output / "SHA256SUMS").read_bytes().splitlines(keepends=True))

    def test_records_filenames_with_newlines(self):
        self.assert_capture_records("runs/first\nsecond.log")

    def test_records_nested_checksum_files(self):
        self.assert_capture_records("runs/previous/SHA256SUMS")


if __name__ == "__main__":
    unittest.main()
