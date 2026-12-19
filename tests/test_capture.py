"""Launcher tests with deterministic short-lived child processes and no network."""
from pathlib import Path
import json
import sys
import tempfile
import unittest

from tools.demo import capture, record, seeds, terminal
from tools.reporting import HEADERS, read_run


def child(body):
    return [sys.executable, "-c", body]


IDLE = """import signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
"""


def fake(folder, values):
    ir_header = HEADERS["ir_sensor.csv"] + "\n"
    orch = HEADERS["run.csv"] + "\n1,1,0,0,0,1,0,0,0,0,0,0\n500000001,2,0,0,0,1,0,0,0,0,0,0"
    engine = HEADERS["engagement.csv"] + "\n1,MISS," + ",".join(["0"]*11)
    return {
        "irst": child(IDLE + f"open({str(folder/'ir_sensor.csv')!r},'w').write({ir_header!r})\n"
                      "print('[irst] done.  rx=3  detected=0  missed=3  false_alarms=0',"
                      " file=sys.stderr, flush=True)\ntime.sleep(10)"),
        "engage": child(f"import sys\nprint({engine!r})\n"
                        "print('[engage] outcome=MISS', file=sys.stderr)\nsys.exit(1)"),
        "trk": child(IDLE+"time.sleep(10)"),
        "sim": child(IDLE+"time.sleep(10)"),
        "orch": child(IDLE+f"print({orch!r}, flush=True)\ntime.sleep(10)"),
    }


def run_fake(folder, seconds, values):
    return record(folder, seconds, values, startup=3, factory=fake)


class Capture(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def test_early_terminal_event_does_not_cancel_capture(self):
        capture(self.root, 1, .3, 10, False, runner=run_fake)
        data, meta = read_run(self.root)
        self.assertEqual(meta["outcome"], "MISS")
        self.assertEqual(len(data["run.csv"]), 2)
        with (self.root/"run.csv").open("a") as out:
            out.write("700000001,3,0,0,0,1,0,0,0,0,0,0\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            read_run(self.root)

    def test_failed_attempt_cannot_reuse_old_output(self):
        capture(self.root, 1, .3, 10, False, runner=run_fake)
        def broken(folder, seconds, values):
            def bad(folder, values):
                return {**fake(folder,values), "trk": child("raise SystemExit(2)")}
            record(folder, seconds, values, startup=2, factory=bad)
        with self.assertRaisesRegex(RuntimeError, "trk"):
            capture(self.root, 1, .3, 10, False, runner=broken)
        with self.assertRaisesRegex(ValueError, "failed"):
            read_run(self.root)

    def test_empty_header_timeout(self):
        def empty(folder, values):
            return {**fake(folder,values), "orch": child(IDLE+"print('header', flush=True)\ntime.sleep(10)")}
        with self.assertRaisesRegex(RuntimeError, "no paired"):
            record(self.root, .1, seeds(1,0), startup=.25, factory=empty)

    def test_ground_exit(self):
        def ground(folder, values):
            return {**fake(folder,values), "sim": child("import time,sys\ntime.sleep(.25)\n"
                                                       "print('Ground impact at t=1',file=sys.stderr)")}
        result = record(self.root, 5, seeds(1,0), startup=2, factory=ground)
        self.assertEqual(result["end"], "ground")

    def test_seed_schedule(self):
        values = [x for i in range(100) for x in seeds(25,i).values()]
        self.assertEqual(len(set(values)),300)
        with self.assertRaises(ValueError):
            seeds(2**32-1,0)

    def test_batch_publication(self):
        capture(self.root, 2, .3, 10, True, runner=run_fake)
        with (self.root/"mc_results.csv").open() as src:
            import csv
            rows = list(csv.DictReader(src))
        self.assertEqual([r["sim_seed"] for r in rows], ["10","13"])
        self.assertEqual([r["rmse_m"] for r in rows], ["",""])
        self.assertTrue(all(r["outcome"] == "MISS" for r in rows))

    def test_incomplete_batch(self):
        with self.assertRaises(RuntimeError):
            capture(self.root, 2, 1, 1, True, runner=lambda *_: {"outcome": "INCOMPLETE"})
        self.assertEqual(json.loads((self.root/"mc_status.json").read_text())["status"],"failed")
        self.assertFalse((self.root/"mc_results.csv").exists())

    def test_invalid_exit_codes(self):
        for log, code in [("", 1), ("[engage] outcome=MISS",0), ("[engage] outcome=KILL", -9)]:
            with self.assertRaises(ValueError):
                terminal(log,code)
