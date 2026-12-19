"""Synthetic telemetry tests. The optional C++ fixture uses ZeroMQ inproc."""
from collections import deque
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest


from ai_orchestrator.main import TrackPacket, paired_samples

BINARY = Path(os.environ.get("AEGIS_TEST_STREAM", "tracking_system/build/stream_test"))


def stream(*stamps):
    return deque(SimpleNamespace(timestamp_ns=x) for x in stamps)


class PairTests(unittest.TestCase):
    def test_partial_delivery(self):
        for first, second in [(stream(10), stream()), (stream(), stream(10))]:
            self.assertEqual(list(paired_samples(first, second)), [])
            (first if not first else second).extend(stream(10))
            self.assertEqual(len(list(paired_samples(first, second))), 1)

    def test_gaps_and_shift(self):
        a = stream(10, 20, 40, 50)
        b = stream(20, 30, 40, 60)
        self.assertEqual([(x.timestamp_ns, y.timestamp_ns) for x, y in paired_samples(a, b)],
                         [(20, 20), (40, 40)])
        self.assertEqual(len(list(paired_samples(stream(1), stream(37_000_000_001)))), 0)

    def test_truncated_packet(self):
        with self.assertRaises(ValueError):
            TrackPacket.unpack(bytes(127))


@unittest.skipUnless(BINARY.is_file(), "build stream_test for native integration tests")
class NativeTests(unittest.TestCase):
    def capture(self, seed):
        result = subprocess.run([BINARY], capture_output=True, timeout=8,
                                env=dict(os.environ, AEGIS_TRACKER_SEED=str(seed)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout), 100 * 128)
        frames = [result.stdout[i:i+128] for i in range(0, len(result.stdout), 128)]
        for frame in frames:
            sample = TrackPacket.unpack(frame)
            self.assertEqual(sample.producer_id, 2)
            self.assertEqual(sample.timestamp_ns,
                             1_700_000_000_000_000_007 + sample.packet_id * 10_000_000)
        return frames

    def test_timestamp_and_repeatability(self):
        # Compare overlapping packet IDs to ignore PUB/SUB startup loss.
        def by_id(seed):
            return {TrackPacket.unpack(f).packet_id: f for f in self.capture(seed)}
        a, b, c = by_id(11), by_id(11), by_id(12)
        common = a.keys() & b.keys() & c.keys()
        self.assertTrue(common)
        self.assertTrue(all(a[i] == b[i] for i in common))
        self.assertTrue(any(a[i] != c[i] for i in common))
