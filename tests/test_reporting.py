from pathlib import Path
import tempfile
import unittest

from tools.reporting import HEADERS, records, summarize, ir_counts


def point(ns, i):
    return f"{ns},{i},1,0,0,1,0,0,0,3,4,0"


class Reports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"run.csv"

    def read(self, lines):
        self.path.write_text("\n".join([HEADERS[self.path.name], *lines])+"\n")
        return records(self.path)

    def test_short_capture_has_no_verdict(self):
        rows = self.read([point(1_000_000_000+i*10_000_000, i+1) for i in range(508)])
        a = summarize(rows)
        self.assertEqual(a["span_s"], 5.07)
        self.assertEqual(a["post_warmup"], 0)
        self.assertIsNone(a["rmse_m"])
        self.assertAlmostEqual(a["sample_hz"], 100)

    def test_exact_ns_boundary(self):
        start = 1_700_000_000_000_000_001
        rows = self.read([point(start, 1), point(start+10**10, 2), point(start+10**10+1, 4)])
        a = summarize(rows)
        self.assertEqual(a["post_warmup"], 1)
        self.assertEqual(a["rmse_m"], 5)
        self.assertEqual(a["missing_ids"], 1)

    def test_malformed_capture(self):
        for lines in ([], ["bad"], [point(1,1)+",junk"], [point(1,1)[:-1]+"nan"],
                      [point(1,1)[:-1]+"inf"], [point(2,1),point(1,2)],
                      [point(1,1),point(1,2)], [point(1,1), point(2,1)]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                self.read(lines)

    def test_no_detections_is_different_from_no_input(self):
        self.path = self.path.with_name("ir_sensor.csv")
        rows = self.read([])
        good = "[irst] done.  rx=5  detected=0  missed=5  false_alarms=0"
        self.assertEqual(ir_counts(good, rows)["missed"], 5)
        for log in ["", good.replace("5", "0"), good.replace("rx=5", "rx=2")]:
            with self.assertRaises(ValueError):
                ir_counts(log, rows)

    def test_clutter_counts(self):
        self.path = self.path.with_name("ir_sensor.csv")
        rows = self.read(["1,0," + "0,"*11+"1", "1,1," + "0,"*11+"0"])
        log = "[irst] done.  rx=1  detected=1  missed=0  false_alarms=1"
        self.assertEqual(ir_counts(log, rows)["false_alarms"], 1)
        with self.assertRaises(ValueError):
            ir_counts(log, rows[:1])
