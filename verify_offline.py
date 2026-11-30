"""Replay the delivered drawing and linear toolpath in a disposable directory.

This checks only the existing PoC geometry and file IO. It never sends G-code
to a controller and is not a machining, collision, or process safety approval.
"""

import hashlib
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from unittest.mock import patch


class OfflineAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).resolve().parent
        cls.inputs = ("01_part_drawing.py", "02_stepped_shaft.nc", "03_toolpath.py")
        retained = cls.inputs + ("part_drawing.png", "part_drawing.svg", "toolpath.png", "toolpath.svg")
        cls.before = {name: hashlib.sha256((cls.source / name).read_bytes()).hexdigest()
                      for name in retained}
        cls.scratch = tempfile.TemporaryDirectory(prefix="cnc-offline-")
        cls.work = Path(cls.scratch.name)
        cls.previous = Path.cwd()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.addClassCleanup(os.chdir, cls.previous)
        for name in cls.inputs:
            shutil.copy2(cls.source / name, cls.work / name)
        os.chdir(cls.work)
        cls.drawing = runpy.run_path("01_part_drawing.py")
        cls.toolpath = runpy.run_path("03_toolpath.py")

    def test_original_input_is_unchanged(self):
        for name, digest in self.before.items():
            self.assertEqual(hashlib.sha256((self.source / name).read_bytes()).hexdigest(), digest)

    def test_both_scripts_generate_png_and_svg(self):
        import xml.etree.ElementTree as ET

        for stem in ("part_drawing", "toolpath"):
            self.assertTrue((self.work / f"{stem}.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(ET.parse(self.work / f"{stem}.svg").getroot().tag,
                             "{http://www.w3.org/2000/svg}svg")

    def test_drawing_and_toolpath_share_the_delivered_profile(self):
        self.assertEqual(self.drawing["UP"], self.toolpath["UP"])
        self.assertEqual(self.drawing["Z_END"], -110.0)
        self.assertEqual(self.drawing["D4"], 45.0)
        self.assertEqual(self.drawing["CH"], 3.0)
        self.assertEqual({s["tool"] for s in self.toolpath["SEGS"]}, {101, 202, 303})
        self.assertGreater(len(self.toolpath["VIS"]), 0)

    def test_linear_modal_motion_diameter_and_dwell(self):
        fixture = self.work / "modal.nc"
        fixture.write_text("G50 X100 Z100\nT0101\nG00 X40 Z0\n"
                           "G01 Z-10\nX20\nG04 X0.5\nG50 S2000\nG00 Z2\n",
                           encoding="utf-8")
        segments = self.toolpath["parse_nc"](fixture)
        self.assertEqual([(s["z0"], s["r0"], s["z1"], s["r1"], s["rapid"])
                          for s in segments],
                         [(100, 50, 0, 20, True), (0, 20, -10, 20, False),
                          (-10, 20, -10, 10, False), (-10, 10, 2, 10, True)])

    def test_missing_input_reports_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.toolpath["parse_nc"](self.work / "missing.nc")

    def test_parser_closes_input_file(self):
        fixture = self.work / "close.nc"
        fixture.write_text("G00 X40 Z0\n", encoding="utf-8")
        original_open = open
        handles = []

        def track_open(*args, **kwargs):
            handle = original_open(*args, **kwargs)
            handles.append(handle)
            self.addCleanup(handle.close)
            return handle

        with patch("builtins.open", side_effect=track_open):
            self.toolpath["parse_nc"](fixture)
        self.assertTrue(handles)
        self.assertTrue(all(handle.closed for handle in handles))

    def test_empty_input_has_no_segments(self):
        fixture = self.work / "empty.nc"
        fixture.write_text("(comment only)\n", encoding="utf-8")
        self.assertEqual(self.toolpath["parse_nc"](fixture), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
