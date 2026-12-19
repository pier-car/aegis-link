"""Replay synthetic input through the real Python subscribers, entirely in memory."""
import contextlib
import io
from pathlib import Path
import signal
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

import zmq

from ai_orchestrator import main as logger
from ir_sensor import main as infrared
from tools.reporting import ir_counts, records


def payload(n, producer):
    return struct.pack("<IIQ12dHH12x", n, producer, 1_700_000_000_000_000_001 + n*10_000_000,
                       n, 0, 100, 0, 0, 0, *([1.0]*6), 1, 0)


class SubscriberTests(unittest.TestCase):
    def exercise(self, sensor):
        with tempfile.TemporaryDirectory() as work, contextlib.ExitStack() as stack:
            ctx = zmq.Context.instance()
            endpoints = ["inproc://" + uuid.uuid4().hex for _ in range(2)]
            publishers = []
            for address in endpoints[:1 if sensor else 2]:
                pub = stack.enter_context(ctx.socket(zmq.XPUB))
                pub.linger = 0
                pub.bind(address)
                publishers.append(pub)
            path = Path(work)/("ir_sensor.csv" if sensor else "run.csv")
            pending = []
            started = threading.Event()
            output = io.StringIO()
            errors = io.StringIO()

            def handle(sig, callback):
                if sig == signal.SIGTERM:
                    pending.append(callback)
                    started.set()

            def worker():
                with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(output):
                    if sensor:
                        infrared.run(*endpoints, csv_path=str(path), rng_seed=42)
                    else:
                        logger.run(*endpoints)

            with patch.object(signal, "signal", handle):
                thread = threading.Thread(target=worker, daemon=True)
                thread.start()
                self.assertTrue(started.wait(3))
                try:
                    for pub in publishers:
                        self.assertTrue(pub.poll(3000))
                        self.assertEqual(pub.recv(), b"\x01")
                    for i in range(1,41):
                        if not sensor:
                            publishers[1].send(payload(i, 2))
                        publishers[0].send(payload(i, 1))
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        content = path.read_text() if sensor else output.getvalue()
                        if content.count("\n") >= 41:
                            break
                        time.sleep(.01)
                finally:
                    pending[0](signal.SIGTERM, None)
                    thread.join(3)
                    self.assertFalse(thread.is_alive())
            if not sensor:
                path.write_text(output.getvalue())
            rows = records(path)
            self.assertEqual(len(rows), 40)
            if sensor:
                self.assertEqual(ir_counts(errors.getvalue(),rows)["detections"], 40)
            else:
                self.assertIn("unpaired_truth=0 unpaired_est=0",errors.getvalue())
                self.assertTrue(all(row["d2"] == 0 for row in rows))

    def test_ir_csv_matches_log(self):
        self.exercise(True)

    def test_diagnostic_log(self):
        self.exercise(False)
