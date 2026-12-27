"""离线切片与工作簿。信号仅用于数值测试，不写入产品媒体。"""
import unittest
import zipfile
from xml.etree import ElementTree as ET

import numpy as np

from backend.experimental_v3 import audio_keystroke_audit as audit
from backend.test_catalog_v3_api import CatalogCase


class SliceTests(unittest.TestCase):
    def test_separation_and_real_windows(self):
        for rate in (44100, 48000):
            samples = np.zeros(rate, dtype=np.float32)
            for i, hz in enumerate((3000, 3000, 3000, 200)):
                start = rate // 10 + i * rate // 5
                t = np.arange(rate // 25) / rate
                samples[start:start+len(t)] = np.sin(2 * np.pi * hz * t) * np.exp(-60 * t)
            result = audit.extract_keystroke_slices(samples, rate)
            self.assertEqual((result.status, len(result.small), len(result.big)), ("ok_both", 3, 1))
            self.assertLess(abs(result.big[0].start_sample / rate - .688), .001)
            result = audit.extract_keystroke_slices(samples[:rate * 3 // 5], rate)
            self.assertEqual(result.status, "missing_big_key")
            self.assertIn(result.big[0], result.small)
            self.assertEqual(result.counts, (3, 3, 0))

    def test_nearby_and_tail_peaks_never_duplicate_a_window(self):
        x = np.zeros(48000)
        x[np.array([10, 15, 23, 85, 95]) * 480] = [.3, 1, 1, 1, 1]
        result = audit.extract_keystroke_slices(x, 48000)
        self.assertEqual(result.counts, (3, 3, 0))
        self.assertEqual(len({s.start_sample for s in result.small}), 3)
        self.assertEqual(result.small[0].start_sample, 480 * 15 - 576)

    def test_version_uses_first_three_and_flags_peak_fallback(self):
        clips = [audit.Analysis(status, [], []) for status in
                 ("missing_big_key", "missing_big_key", "missing_big_key", "ok_both", "no_onset_detected")]
        self.assertEqual(audit.version_status([]), "missing_recording")
        self.assertEqual(audit.version_status(clips), "missing_big_key")
        self.assertEqual(audit.version_status(clips[1:]), "ok_both")
        self.assertEqual(audit.version_status(clips[2:]), "no_onset_detected")

    def test_no_transient_and_empty(self):
        result = audit.extract_keystroke_slices(np.linspace(0, 1, 48000), 48000)
        self.assertEqual(result.status, "no_onset_detected")
        self.assertEqual(result.counts, (0, 0, 0))
        self.assertEqual(result.big, result.small)
        self.assertEqual(result.big[0].start_sample, 48000 - 8640)
        self.assertEqual(audit.extract_keystroke_slices(np.array([]), 48000).status, "missing_recording")


class WorkbookTests(CatalogCase):
    def test_highlight_is_opt_in_and_follows_the_specified_column(self):
        rows = [["标签"] * 13, ["是"] * 13, ["否"] * 13]
        widths = [12] * 13
        plain = audit.worksheet(rows, widths)
        self.assertFalse(plain.findall('.//c[@s="2"]'))
        marked = audit.worksheet(rows, widths, highlight_col=0)
        self.assertEqual([c.get("r") for c in marked.findall('.//c[@s="2"]')], ["A2"])

    def test_xml_escapes_text_and_keeps_it_literal(self):
        label = '=A1 & <实录> "录音"'
        xml = ET.tostring(audit.worksheet([["标签"], [label]], [30]))
        parsed = ET.fromstring(xml)
        self.assertIsNone(parsed.find(".//{*}f"))
        self.assertEqual(parsed.findall(".//{*}t")[1].text, label)

    def test_only_verified_local_sources_and_all_versions(self):
        output = self.root / "review.xlsx"
        audit.generate(self.db, self.audio, output)
        with zipfile.ZipFile(output) as archive:
            self.assertIsNone(archive.testzip())
            for name in archive.namelist():
                ET.fromstring(archive.read(name))
            book = ET.fromstring(archive.read("xl/workbook.xml"))
            self.assertEqual([s.get("name") for s in book.findall(".//{*}sheet")],
                             ["汇总统计", "版本复核清单", "录音切段明细"])
            sheets = []
            for i in range(1, 4):
                sheet = ET.fromstring(archive.read(f"xl/worksheets/sheet{i}.xml"))
                self.assertEqual(sheet.find(".//{*}pane").get("state"), "frozen")
                self.assertIsNotNone(sheet.find("{*}autoFilter"))
                marked = sheet.findall('.//{*}c[@s="2"]')
                self.assertEqual(len(marked), (0, 14, 1)[i-1])
                self.assertTrue(all(cell.get("r").startswith("M") for cell in marked))
                sheets.append([["".join(c.itertext()) for c in row] for row in sheet.find("{*}sheetData")])
            _, versions, clips = sheets
            self.assertEqual((len(versions), len(clips)), (15, 2))
            self.assertEqual(versions[1][11:13], ["no_onset_detected", "是"])
            self.assertEqual(versions[2][11:13], ["missing_recording", "是"])
            self.assertEqual(clips[1][3:5], ["K01", "typing.wav"])
