"""
AEGIS-LINK :: ai_orchestrator/main.py
=====================================

Diagnostic logger for the synthetic demo. Truth and estimates carry the
same event timestamp and distinct sequence counters. Only exact pairs enter
the CSV. The two bounded FIFOs allow either stream to arrive first.

The six-component score uses the residual against simulated truth and the
diagonal of P plus R. The thresholds are heuristics. The CSV lock state is
local to this logger. It does not publish commands or set any packet flags.
"""
from __future__ import annotations

import signal
import struct
import sys
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional

import numpy as np
import zmq

# ---------------------------------------------------------------------------
#  TrackPacket binary layout (mirrors shared/messages.h, 128 bytes total)
# ---------------------------------------------------------------------------
PACKET_NBYTES   = 128
SCHEMA_V        = 1

# struct format: little-endian, no padding (we pack manually to match the
# explicit layout from the C header).
#   < I I Q  6d  6d  H H 12s
_PKT_FMT = "<IIQ6d6dHH12s"
assert struct.calcsize(_PKT_FMT) == PACKET_NBYTES, struct.calcsize(_PKT_FMT)


@dataclass(frozen=True)
class TrackPacket:
    packet_id:      int
    producer_id:    int
    timestamp_ns:   int
    state:          np.ndarray   # shape (6,), float64
    cov_diag:       np.ndarray   # shape (6,), float64
    schema_version: int
    flags:          int

    @classmethod
    def unpack(cls, buf: bytes) -> "TrackPacket":
        if len(buf) != PACKET_NBYTES:
            raise ValueError(f"bad packet size {len(buf)}")
        fields = struct.unpack(_PKT_FMT, buf)
        return cls(
            packet_id      = fields[0],
            producer_id    = fields[1],
            timestamp_ns   = fields[2],
            state          = np.asarray(fields[3:9],  dtype=np.float64),
            cov_diag       = np.asarray(fields[9:15], dtype=np.float64),
            schema_version = fields[15],
            flags          = fields[16],
        )


# ---------------------------------------------------------------------------
#  Mahalanobis analyser
# ---------------------------------------------------------------------------
PRODUCER_SIM      = 1
PRODUCER_TRACKER  = 2

# Flag bits (mirror shared/messages.h::AegisFlags).
FLAG_MANEUVER = 0x0001
FLAG_LOST_TRK = 0x0002
FLAG_LOCKED   = 0x0004

# Sensor-side noise floor (matches tracker assumptions). Position 5 cm,
# velocity 20 cm/s — Pirelli-style metrology lineage.
R_DIAG = np.array([0.05**2]*3 + [0.20**2]*3, dtype=np.float64)

CHI2_99_DOF6  = 16.812
CHI2_999_DOF6 = 22.458
STREAK_FOR_ALERT = 3

# ---------------------------------------------------------------------------
#  Fire-control lock state machine
# ---------------------------------------------------------------------------
# Lock is acquired when the EKF position 1-sigma magnitude is below
# LOCK_SIGMA_M for LOCK_STREAK consecutive in-gate frames; lock is held
# through TRACKING -> LOCKED after LOCK_HOLD additional frames.
LOCK_SIGMA_M     = 5.0    # meters (1-sigma on |position|)
LOCK_STREAK      = 25     # ~250 ms at 100 Hz
LOCK_HOLD        = 50     # ~500 ms additional dwell before promotion
MAX_OUT_OF_GATE  = 5      # frames out-of-gate that drop the lock

LOCK_SEARCH   = 0
LOCK_TRACKING = 1
LOCK_LOCKED   = 2

_LOCK_NAME = {LOCK_SEARCH: "SEARCH", LOCK_TRACKING: "TRACKING", LOCK_LOCKED: "LOCKED"}


def mahalanobis_sq(delta: np.ndarray, cov_diag: np.ndarray) -> float:
    """Squared Mahalanobis distance for a *diagonal* covariance.

    delta    : residual vector (k,)
    cov_diag : variances on the diagonal (k,), strictly positive
    """
    # Numerical floor to avoid div-by-zero on a degenerate dimension.
    var = np.maximum(cov_diag, 1e-12)
    return float(np.sum((delta * delta) / var))


# ---------------------------------------------------------------------------
#  Main loop
# ---------------------------------------------------------------------------
def run(sim_addr: str = "tcp://127.0.0.1:5555",
        trk_addr: str = "tcp://127.0.0.1:5556") -> None:

    ctx = zmq.Context.instance()

    sub_truth = ctx.socket(zmq.SUB)
    sub_truth.setsockopt(zmq.SUBSCRIBE, b"")
    sub_truth.setsockopt(zmq.RCVHWM, 64)
    sub_truth.connect(sim_addr)

    sub_est = ctx.socket(zmq.SUB)
    sub_est.setsockopt(zmq.SUBSCRIBE, b"")
    sub_est.setsockopt(zmq.RCVHWM, 64)
    sub_est.connect(trk_addr)

    poller = zmq.Poller()
    poller.register(sub_truth, zmq.POLLIN)
    poller.register(sub_est,   zmq.POLLIN)

    truth_buf: Deque[TrackPacket] = deque(maxlen=512)
    estimates: Deque[TrackPacket] = deque(maxlen=512)
    n_truth = n_est = 0
    streak = 0
    n_total = n_alert = 0

    # Lock FSM state.
    lock_state    = LOCK_SEARCH
    in_gate_run   = 0  # consecutive in-gate frames with sigma_p < LOCK_SIGMA_M
    out_of_gate   = 0  # consecutive out-of-gate frames (for lock drop)
    last_est_ns: Optional[int] = None

    print("ts_ns,packet_id,d2,maneuver,lock_state,sigma_p,"
          "px,py,pz,ex,ey,ez", flush=True)

    running = True
    def _stop(signum, frame):
        nonlocal running
        running = False
    signal.signal(signal.SIGINT,  _stop)
    signal.signal(signal.SIGTERM, _stop)

    while running:
        events = dict(poller.poll(timeout=200))

        if sub_truth in events:
            try:
                pkt = TrackPacket.unpack(sub_truth.recv(zmq.NOBLOCK))
                if pkt.schema_version == SCHEMA_V and pkt.producer_id == PRODUCER_SIM:
                    truth_buf.append(pkt)
                    n_truth += 1
            except (zmq.Again, ValueError):
                pass

        if sub_est in events:
            try:
                pkt = TrackPacket.unpack(sub_est.recv(zmq.NOBLOCK))
                if pkt.schema_version == SCHEMA_V and pkt.producer_id == PRODUCER_TRACKER:
                    estimates.append(pkt)
                    n_est += 1
            except (zmq.Again, ValueError):
                pass

        for truth, est in paired_samples(truth_buf, estimates):
            # Drop lock on a long gap in incoming estimates (>200 ms).
            if last_est_ns is not None and \
               (int(est.timestamp_ns) - last_est_ns) > 200_000_000:
                if lock_state != LOCK_SEARCH:
                    print(f"[orch] lock DROPPED (estimate gap > 200ms)",
                          file=sys.stderr, flush=True)
                lock_state  = LOCK_SEARCH
                in_gate_run = 0
                out_of_gate = 0
            last_est_ns = int(est.timestamp_ns)

            # Descriptive residual score, not a sensor innovation statistic.
            S_diag = est.cov_diag + R_DIAG
            delta  = truth.state - est.state
            d2     = mahalanobis_sq(delta, S_diag)

            n_total += 1
            is_alert = d2 > CHI2_99_DOF6
            streak   = streak + 1 if is_alert else 0
            confirmed = streak >= STREAK_FOR_ALERT
            if confirmed:
                n_alert += 1

            # --- Lock FSM update -----------------------------------------
            sigma_p = float(np.sqrt(max(np.sum(est.cov_diag[0:3]), 0.0)))
            lock_ok = (not is_alert) and (sigma_p < LOCK_SIGMA_M)
            if lock_ok:
                in_gate_run += 1
                out_of_gate  = 0
                if lock_state == LOCK_SEARCH and in_gate_run >= LOCK_STREAK:
                    lock_state = LOCK_TRACKING
                    print(f"[orch] lock state -> TRACKING (sigma_p={sigma_p:.2f} m)",
                          file=sys.stderr, flush=True)
                elif lock_state == LOCK_TRACKING and \
                        in_gate_run >= (LOCK_STREAK + LOCK_HOLD):
                    lock_state = LOCK_LOCKED
                    print(f"[orch] lock state -> LOCKED  (sigma_p={sigma_p:.2f} m)",
                          file=sys.stderr, flush=True)
            else:
                out_of_gate += 1
                if out_of_gate >= MAX_OUT_OF_GATE and lock_state != LOCK_SEARCH:
                    print(f"[orch] lock DROPPED -> SEARCH "
                          f"(out_of_gate={out_of_gate}, sigma_p={sigma_p:.2f})",
                          file=sys.stderr, flush=True)
                    lock_state  = LOCK_SEARCH
                    in_gate_run = 0
                # Hard drop if sigma exploded.
                if sigma_p > 2.0 * LOCK_SIGMA_M:
                    in_gate_run = 0

            print(f"{est.timestamp_ns},{est.packet_id},{d2:.4f},"
                  f"{int(confirmed)},{lock_state},{sigma_p:.4f},"
                  f"{truth.state[0]:.3f},{truth.state[1]:.3f},{truth.state[2]:.3f},"
                  f"{est.state[0]:.3f},{est.state[1]:.3f},{est.state[2]:.3f}",
                  flush=True)

            if confirmed and d2 > CHI2_999_DOF6:
                # Strong manoeuvre — emit a human-readable warning to stderr.
                print(f"[orch] !! MANEUVER  d^2={d2:7.2f}  "
                      f"streak={streak}  pkt={est.packet_id}",
                      file=sys.stderr, flush=True)

    print(f"[orch] done. samples={n_total} alerts={n_alert} "
          f"unpaired_truth={n_truth - n_total} unpaired_est={n_est - n_total} "
          f"final_lock={_LOCK_NAME[lock_state]}", file=sys.stderr)


def paired_samples(truth, estimates):
    """Merge two ordered streams in place. Keep unmatched tails for the next poll."""
    while truth and estimates:
        a, b = truth[0].timestamp_ns, estimates[0].timestamp_ns
        if a < b:
            truth.popleft()
        elif a > b:
            estimates.popleft()
        else:
            yield truth.popleft(), estimates.popleft()


if __name__ == "__main__":
    run()
