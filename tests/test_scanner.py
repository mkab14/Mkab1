from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from iphone_spyware_bot.iocs import load_iocs, parse_stix2
from iphone_spyware_bot.scanner import scan_backup


class ScannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "make_fixture.py")])

    def test_parse_sample_stix(self) -> None:
        path = ROOT / "data" / "iocs" / "sample_test.stix2"
        inds = parse_stix2(path)
        self.assertEqual(len(inds), 2)
        kinds = {i.kind for i in inds}
        self.assertIn("domain-name", kinds)
        self.assertIn("file", kinds)

    def test_scan_detects_planted_domain_and_file(self) -> None:
        backup = ROOT / "fixtures" / "sample_backup"
        iocs = load_iocs([ROOT / "data" / "iocs" / "sample_test.stix2"])
        heuristics = json.loads(
            (ROOT / "data" / "heuristics.json").read_text(encoding="utf-8")
        )
        report = scan_backup(backup, iocs, heuristics=heuristics)
        titles = " ".join(f.title for f in report.findings)
        self.assertIn("evil-spyware-test.example", titles)
        self.assertIn("roleaccountd.plist", titles)
        self.assertTrue(report.has_detections)
        self.assertTrue(
            any("MDM" in f.title or "mdm" in f.detail.lower() for f in report.findings)
        )

    def test_cli_scan_exit_code(self) -> None:
        backup = ROOT / "fixtures" / "sample_backup"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "iphone_spyware_bot",
                "scan",
                str(backup),
                "--iocs",
                str(ROOT / "data" / "iocs"),
                "-o",
                str(ROOT / "reports"),
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("evil-spyware-test.example", result.stdout)


if __name__ == "__main__":
    unittest.main()
