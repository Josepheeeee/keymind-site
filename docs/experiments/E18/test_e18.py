import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from evaluate import CASES, latest, last_voice, recognize, report, samples, score
from record import save


class E18(unittest.TestCase):
    def test_references(self):
        self.assertEqual(len(CASES), 20)
        for case in CASES.values():
            self.assertEqual(score(case, case["text"])["missed"], [], case["id"])
        self.assertEqual(score(CASES["A01"], "５００ 元以内！")["edits"], 0)

    def test_misheard(self):
        for code, old, new in [
            ("A01", "五百", "1500"),
            ("B04", "不要", "要"),
            ("A03", "配列", "排列"),
            ("B06", "静音轴", "金银轴"),
            ("D02", "不要", ""),
        ]:
            case = CASES[code]
            self.assertTrue(score(case, case["text"].replace(old, new))["missed"])

    def test_stream(self):
        model = Mock()
        stream = model.open.return_value
        stream.events.return_value = iter(
            [("五", False), ("五百", True), ("以内", True)]
        )
        row = recognize(model, bytes(16000), False)
        self.assertEqual(row["text"], "五百以内")
        self.assertEqual(stream.send.call_count, 5)
        self.assertEqual(row["audio_ms"], 500)
        stream.close.assert_called_once()

    def test_unfinished(self):
        model = Mock()
        model.open.return_value.events.return_value = iter(
            [("好", True), ("不", False)]
        )
        with self.assertRaises(RuntimeError):
            recognize(model, bytes(16000), False)
        model.open.return_value.close.assert_called_once()

    def test_storage(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for code, pcm in [
                ("../A01", bytes(16000)),
                ("A01", bytes(16001)),
                ("A01", b""),
            ]:
                with self.assertRaises(ValueError):
                    save(root, code, pcm, None)
            for n in (16000, 32000):
                save(root, "A01", bytes(n), None)
            self.assertIn("1/20", (root / "quick.md").read_text(encoding="utf8"))
            self.assertEqual(len(list(root.glob("*.wav"))), 2)
            self.assertEqual(samples(latest(root)["A01"]), bytes(32000))

    def test_report(self):
        self.assertIsNone(last_voice(bytes(32000)))
        self.assertEqual(last_voice(b"\x00\x01" * 1600 + bytes(3200)), 100)
        row = dict(
            id="A01", first_ms=120, tail_ms=340, **score(CASES["A01"], "500元以内")
        )
        text = report("mock", [row, dict(id="B01", error="Timeout")])
        self.assertIn("关键词全中 1/2", text)
        self.assertIn("340 / 340", text)
        self.assertIn("Timeout", text)
