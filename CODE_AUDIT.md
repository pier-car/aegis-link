# AEGIS-LINK — Code Audit

Branch: `claude/aegis-link-audit-phase-1-c2c8b3`
Status: **Phase 1 complete.** Phase 2 has not started and is waiting for your go-ahead.
Source files: none modified. This file is the only change.

---

## Phase 1 — Repository Map & Binary Wire Contract

### 1.1 Repository map

Total: 24 tracked files (excluding `.git`).

```
.
├── .gitignore
├── LICENSE
├── README.md                      # architecture, wire contract, clock rules
├── linkedin_about.txt             # plain-text blurb (not code)
├── install_all.sh                 # WSL2/Ubuntu provisioning (apt, cppzmq, pip, Julia pkgs)
├── run_demo.sh                    # one-click run: sim + tracker + orchestrator + engagement + IR
├── mc_demo.sh                     # Monte-Carlo driver (N engagements -> mc_results.csv)
├── viz_live.py                    # live 3-D "tactical radar" viewer (subscribes 5555–5558)
├── analysis.ipynb                 # analysis notebook (embedded outputs, Italian comments)
├── shared/
│   └── messages.h                 # THE wire contract (128-byte TrackPacket / EngagementPacket)
├── simulation_engine/
│   ├── main.jl                    # SDE truth source, ZMQ PUB :5555
│   └── Project.toml               # Julia deps (NO Manifest.toml -> versions not pinned)
├── tracking_system/
│   ├── main.cpp                   # C++20 EKF (9-D CA model), SUB :5555 -> PUB :5556
│   └── CMakeLists.txt             # build file for aegis_tracker
├── ai_orchestrator/
│   └── main.py                    # SUB :5555 + :5556, Mahalanobis/χ² gate, lock FSM, CSV (no wire output)
├── engagement_engine/
│   ├── main.py                    # PN interceptor, SUB :5555 + :5556, PUB :5557
│   └── config.yaml                # interceptor / guidance / engagement / network params
├── ir_sensor/
│   └── main.py                    # passive MWIR IRST model, SUB :5555, PUB :5558
├── tools/
│   └── make_assets.py             # asset generator (reads CSVs, writes images/data)
├── webapp/
│   ├── app.py                     # standalone batch/Streamlit demo, no ZMQ
│   ├── requirements.txt           # streamlit/numpy/plotly/pandas (lower bounds only)
│   └── README.md
└── docs/img/                      # demo.gif, hero.png
```

**Build and dependency files**

| File | Purpose | Notes |
|---|---|---|
| `tracking_system/CMakeLists.txt` | builds `aegis_tracker` | C++20; Eigen ≥3.4 (fallback to `/usr/include/eigen3`); libzmq via pkg-config; cppzmq header. Warnings `-Wall -Wextra -Wpedantic -Wshadow -Wconversion`. Release uses `-O3 -march=native`, so binaries are host-specific. |
| `simulation_engine/Project.toml` | Julia env | DifferentialEquations, StaticArrays, StochasticDiffEq, ZMQ, Random. **No `Manifest.toml`**, so transitive versions are not reproducible. |
| `webapp/requirements.txt` | Python env for the web demo | Lower bounds only. |
| `install_all.sh` | provisioning | Pip installs `pyzmq>=25`, `numpy>=1.26`, `pyyaml>=6.0`. Fetches cppzmq from GitHub at tag `v4.10.0`. `ai_orchestrator/` and `ir_sensor/` have no own requirements file. |

**Entry points**

| Process | Entry | Default endpoints |
|---|---|---|
| Truth simulator | `simulation_engine/main.jl:139` (guarded `run_simulation()`) | PUB `tcp://*:5555` |
| EKF tracker | `tracking_system/main.cpp:206` `main(argc, argv)` | SUB `tcp://127.0.0.1:5555`, PUB `tcp://*:5556` (`main.cpp:211–212`) |
| Orchestrator | `ai_orchestrator/main.py:301` `__main__` | SUB 5555 and 5556 (`run()` defaults, main.py:155) |
| Engagement engine | `engagement_engine/main.py:762` → `main(argv)`, `--config` | SUB 5555/5556, PUB `tcp://*:5557` |
| IRST sensor | `ir_sensor/main.py:636` argparse (`--sub`, `--pub`) | SUB 5555, PUB `tcp://*:5558` |
| Live viewer | `viz_live.py:556` → `main()` | SUB 5555, 5556, 5557, 5558 |
| Batch/Streamlit demo | `webapp/app.py:1171` → `main()` | none (no ZMQ) |
| Asset tool | `tools/make_assets.py:461` → `main()` | none |

**Scripts**

- `install_all.sh`: idempotent WSL2/Ubuntu installer.
- `run_demo.sh [SECONDS=30]`: requires `tracking_system/build/aegis_tracker` and `.venv`. Launches the sim, tracker, orchestrator, engagement engine (`--config engagement_engine/config.yaml`, CSV to `engagement.csv`), and IR sensor.
- `mc_demo.sh [N=10] [ENGAGE_T_S=45]`: restarts the simulator for each run so the SDE reseeds, then appends one row per run to `mc_results.csv`.

**Config**

- `engagement_engine/config.yaml`: interceptor mass/thrust/drag, PN gain `nav_ratio_N: 4.0`, `lethal_radius_m: 5.0`, `loop_hz: 100`, and endpoints (`truth_endpoint`, `estimate_endpoint`, `publish_endpoint`).
- Endpoints are hard-coded in six places (`ai_orchestrator/main.py`, `engagement_engine/main.py` defaults and YAML, `viz_live.py:100–103`, `ir_sensor/main.py:483`, `tracking_system/main.cpp:211–212`, `simulation_engine/main.jl:130`). There is no single source for the port map.

**Notebook**

- `analysis.ipynb`: post-run analysis with stored PNG/GIF outputs. It reads CSVs, not the wire. Not reviewed beyond its existence in Phase 1.

**Port and producer map (verified against code)**

| Port | Producer (PUB, bind) | `producer_id` | Consumers |
|---|---|---|---|
| 5555 | Julia simulator | 1 | tracker, orchestrator, engagement, IR sensor, viz |
| 5556 | C++ tracker | 2 | orchestrator, engagement, viz |
| 5557 | engagement engine | 4 | viz |
| 5558 | IR sensor | 5 | viz |

The tracker consumes **truth** (5555) plus synthetic Gaussian noise (`tracking_system/main.cpp:229–232`, "we simulate the sensor"). It does not consume the IR stream (5558). The orchestrator publishes nothing on the wire, so `producer_id = 3` is reserved and unused.

---

### 1.2 Wire contract: `shared/messages.h` vs producers and consumers

#### Layout and packing (checked)

| Check | Result |
|---|---|
| `sizeof(TrackPacket)` (g++ 17 compile of the header) | **128** ✔ |
| `alignof(TrackPacket)` | 64 (from `alignas(64)`) ✔ |
| Offsets: pkt 0, prod 4, ts 8, state 16, cov 64, sv 112, flags 114, pad 116 | match header comments and `static_assert`s ✔ |
| Python `struct` `"<IIQ6d6dHH12s"` (used by all 4 Python processes) | `calcsize` = **128**, offsets equal the C layout ✔ |
| `ctypes` packed mirror of the same fields | **128** ✔ |
| Julia `pack_track_packet!` (`main.jl:69–87`) | byte offsets 0/4/8/16/64/112/114 match ✔ |
| C++ tracker `publish_estimate` + `memcpy` (`main.cpp:186–201`) | sizes checked on receive (`main.cpp:248`) ✔ |
| Padding zeroed | Julia `fill!`, C++ `TrackPacket out{}`, Python `b"\x00"*12` in both packers ✔ |
| Host byte order | little-endian here; Python pins `<`; Julia and C++ use native order (see F7) |

#### `schema_version` and `producer_id`

- `schema_version`: all producers write `1`. All consumers that check it accept only `1` (orchestrator, engagement, IR sensor, tracker). `viz_live.py` does not check it (see F6). ✔
- `producer_id`: values agree with the enum at `shared/messages.h:84–88`. Sim=1, tracker=2, interceptor=4, IR=5 ✔. The orchestrator (3) is never used on the wire.

#### Flag bitmasks

Every Python flag constant was compared with the header:

| Flag | Header | ai_orch | engagement | viz_live | IR sensor |
|---|---|---|---|---|---|
| MANEUVER | 0x0001 | ✔ | ✔ | ✔ | — |
| LOST_TRK | 0x0002 | ✔ | ✔ | — | — |
| LOCKED | 0x0004 | ✔ | ✔ | ✔ | — |
| ENGAGED | 0x0008 | — | ✔ | ✔ | — |
| KILL | 0x0010 | — | ✔ | ✔ | — |
| MISS | 0x0020 | — | ✔ | ✔ | — |
| TEST | 0x8000 | — | — | ✔ | ✔ |

Values all agree. The problem is who sets them (see F3).

#### Semantics of `state[]` and `cov_diag[]` by producer

| Producer | `state[0:3]` | `state[3:6]` | `cov_diag[0:3]` | `cov_diag[3]` | `cov_diag[4]` | `cov_diag[5]` |
|---|---|---|---|---|---|---|
| Julia truth (`main.jl:31`) | position [m], ENU | velocity [m/s] | constant `1e-6` m² (nominal, not computed) | `1e-4` m²/s² (const) | `1e-4` (const) | `1e-4` (const) |
| C++ tracker (`main.cpp:197`) | EKF pos estimate | EKF vel estimate | `P(i,i)` m² | `P(3,3)` | `P(4,4)` | `P(5,5)` |
| IR sensor (`ir_sensor/main.py:429–439`) | absolute ENU, from `sensor_pos + range·LOS` (`:384`) | finite-difference | σ²_x, σ²_y, σ²_z [m²] | σ²_vel (one value for 3 axes) | **SNR (not a covariance)** | **τ (not a covariance)** |
| Engagement (`engagement_engine/main.py:163–171`) | interceptor pos | interceptor vel | **time-to-go [s]** | **predicted miss [m]** | **LOS range [m]** | **closing speed [m/s]** |
| — | | | | | **fuel fraction [0,1]** | **\|a_cmd\| [m/s²]** |

- `state[]` means the same thing in every producer: absolute ENU, m and m/s. **Consistent.**
- `cov_diag[]` is a covariance diagonal only in the truth and tracker streams. It is partly a covariance in the IR stream and not a covariance at all in the engagement stream. **Inconsistent** (see F2).

---

### 1.3 Findings

Severity: **High** = can silently corrupt results on a supported platform; **Medium** = contract or dead-code problem with current impact; **Low** = hygiene or documentation; **Info** = verified, no action needed.

#### F1 — High: clock domains disagree across producers; truth matching fails silently

**Evidence**

- Header (`messages.h:18–19`, README §Clock "one single … time base: `CLOCK_TAI`") says all timestamps are CLOCK_TAI.
- Tracker stamps `now_tai_ns()` (`tracking_system/main.cpp:171–182`, call at `:191`). On Linux `CLOCK_TAI` is always defined, so the `CLOCK_REALTIME + 37 s` fallback described in the README is **never reached**. The kernel's TAI offset decides the value.
- Julia stamps `time() + 37 s` (`simulation_engine/main.jl:192`, `:199`), a hard-coded constant.
- Engagement engine stamps `time.time_ns()` with **no offset** (`engagement_engine/main.py:696`).
- Measured here with a C program: `CLOCK_TAI − CLOCK_REALTIME = 0 s` on this container. NTP/chrony normally set this to 37 s, and the README says WSL2 without chrony falls back to realtime.

**Consequences**

- **Orchestrator** (`ai_orchestrator/main.py:121`, `_match` at `:283–297`): matches each tracker estimate to the nearest truth packet within **50 ms**. With a 37 s offset, `_match` returns `None`, and the loop hits `continue` at `:224–228`. Every estimate is skipped, `n_total` stays 0, and nothing reports an error. Read by inspection; not run end-to-end.
- **Engagement** (`engagement_engine/main.py:628`, `_nearest_truth` `:724–735`): no tolerance. The function returns the nearest truth packet even if it is 37 s away. `cpa = min(cpa, truth_cpa)` (`:633`) can only lower CPA, so a wrong-instant truth match can flip MISS to KILL. Inferred from code, not reproduced.
- **Engagement's own packets** are 37 s behind Julia's on any host where the kernel offset is 37 s. The viewer normalises each stream to its own first packet (`viz_live.py:164–166`), so the display hides this, but any cross-stream time comparison would be wrong.

**Recommended fix (not applied)**: one clock source for every producer (`clock_gettime(CLOCK_TAI)` in C++, and the same call in Python via `ctypes` or `time.clock_gettime` where available). Remove the hard-coded `+37 s`. Add a startup check that refuses to run if TAI is unavailable or disagrees with realtime by more than a second.

#### F2 — Medium: `cov_diag` and `state` semantics overloaded under the same `schema_version = 1`

**Evidence**

- Header invariant (`messages.h:31`, `:113`): `cov_diag[6]` = "sigma^2 of the 6 state comps".
- IR stream (`ir_sensor/main.py:75–82`, `:430–432`): `cov_diag[4]` = SNR, `[5]` = τ. The viewer reads them as such (`viz_live.py:509–510`).
- Engagement stream (`messages.h:46–53`, `engagement_engine/main.py:163–171`): all six `cov_diag` slots are non-covariance telemetry.
- Both reuse `schema_version = 1` and the same struct. The only discriminator is `producer_id`, and the header itself says subscribers can "sniff either stream with the same struct unpack format" (`messages.h:41–44`).

**Impact**: any generic decoder that reads `cov_diag[0:3]` as variances (for example `sqrt(sum(cov_diag[0:3]))`, as the engagement engine does at `:528–529` for the tracker stream) produces wrong numbers if it is ever pointed at port 5557 or 5558. Current consumers are correct per stream, so this is a latent hazard, not a live error.

**Recommended**: bump `schema_version` to 2 for the engagement and IR payloads, or add an explicit `payload_kind` field in the 12-byte padding. Update the header invariant to say "covariance diagonal for producer 1, 2, 5 (position/velocity part only)".

#### F3 — Medium: `LOCKED` and `LOST_TRK` are never set on the tracker stream; the documented lock path is dead

**Evidence**

- Tracker sets only `AEGIS_FLAG_MANEUVER` or `AEGIS_FLAG_NONE` (`tracking_system/main.cpp:282–284`). It never sets `LOCKED` or `LOST_TRK`.
- `AEGIS_FLAG_LOST_TRK` is defined (`messages.h:95`) and never set by any producer.
- Engagement reads `last_est.flags & FLAG_LOCKED` (`engagement_engine/main.py:530`). Its docstring says the IDLE→ARMED transition fires on "EKF flag AEGIS_FLAG_LOCKED rises" (`:24`). That cannot happen with the current tracker. The IDLE→ARMED gate still works through the `sigma_p < LOCK_SIGMA_M` alternative.
- The viewer's LOCKED fallback (`viz_live.py:465`) is likewise unreachable from the tracker stream.

**Impact**: the lock-signal half of the engagement FSM is dead code, and the docs describe behavior that does not exist. Engagement's own `LOCKED` on port 5557 (`engagement_engine/main.py:679–685`) is real and is what the viewer uses.

**Recommended**: either have the tracker or the orchestrator set `LOCKED` on 5556 (the orchestrator already has the lock FSM), or delete the `lock_signal` branch and correct the docstring. Remove `LOST_TRK` or implement it.

#### F4 — Low: header claims C ABI compatibility that does not hold; some comments are stale

**Evidence**

- `messages.h:9–11` says Julia uses `Base.unsafe_load` on a `Ptr{TrackPacket}` and Python uses `ctypes.Structure` / `numpy.dtype`. Actual code: Julia uses `unsafe_store!` at byte offsets (`main.jl:76–84`), Python uses `struct` (all four processes). The README (`README.md:463–465`) describes the real method correctly.
- `messages.h:9` and `:64–66`: "C ABI compatible". Compiling the header as C11 fails (`gcc -std=c11`: `error: expected '{' before '_Alignas'` at `messages.h:74`) because `_Alignas` is not allowed in a struct tag position. No C consumer exists today, so this is latent.

**Recommended**: correct the comments. If C consumers are planned, use `typedef struct TrackPacket { … } __attribute__((aligned(64)))` or put `_Alignas` before `struct`, and add a C compile test to CI.

#### F5 — Low: `-Wcomment` warnings in the header

`messages.h:41`, `:88`, `:144` contain `/*` inside a `/* … */` comment (in `tcp://*:5557` / `tcp://*:5558`). gcc 12+ warns (`-Wcomment`). The build does not use `-Werror` yet, so it passes. Replace `tcp://*:` with `tcp://\*:` or `"tcp://*:…"` in those comments.

#### F6 — Low: consumers do not validate the full identity of a packet

- Tracker checks `schema_version` (`tracking_system/main.cpp:255–256`) but **not** `producer_id`. If someone points its SUB at 5558 (IR), it fuses IR detections as truth without error.
- `viz_live.py:161` checks only the length (`== 128`). It checks neither `schema_version` nor `producer_id`.
- Orchestrator and engagement check both (`ai_orchestrator/main.py:200,210`; `engagement_engine/main.py:509–520`). IR sensor checks both on truth (`ir_sensor/main.py:575`).

**Recommended**: one shared validation helper per language, used by every subscriber.

#### F7 — Low: little-endian is mandated but not enforced for Julia and C++

`messages.h:12–15` mandates little-endian. Python pins it with `<`. Julia's `unsafe_store!` and C++'s `memcpy` use host order. The result is correct on the x86_64 and aarch64 targets, but a big-endian host would fail silently (Python would not match). Add a `static` check (for example `ENDIAN` in Julia, `std::endian` in C++20) that aborts at startup.

#### F8 — Low: PUB/SUB has no envelope, checksum, or topic

All streams use empty-topic PUB/SUB. A mis-configured endpoint delivers a valid-looking 128-byte record. Combined with F6, a wrong port is only caught by value plausibility. Acceptable for a prototype; note it for the production path.

#### F9 — Info: truth-stream `cov_diag` is a constant, not a computed covariance

`simulation_engine/main.jl:31` sends fixed `cov_truth` values. They describe "truth-side" uncertainty by convention, not a computed estimate. No current consumer relies on them, since the tracker injects its own noise (`main.cpp:229–232`).

#### F10 — Info: flags, schema and layout checks that passed

- `sizeof`/offset checks pass on g++ 17 (see 1.2).
- Python `struct` and `ctypes` mirrors are 128 bytes and align with C offsets.
- All `schema_version` and `producer_id` values agree with the header.
- All Python flag constants agree with the header.
- `packet_id` is monotonic per publisher in all four producers (Julia `pkt_id += UInt32(1)` at `main.jl:201`, tracker `++out_seq` at `main.cpp:284`, IR `pkt_id += 1` at `ir_sensor/main.py:584`, engagement `pkt_id_out += 1` at `engagement_engine/main.py:622`). Monotonicity is not checked by any consumer.

#### F11 — Info: build and dependency reproducibility

- Julia has no `Manifest.toml` (see 1.1), so Julia deps are not pinned.
- `webapp/requirements.txt` gives lower bounds only.
- CMake Release uses `-march=native`. Binaries built on one machine may not run on another.
- Build setup and CI are outside this phase's scope and were not read further.

---

### 1.4 What Phase 1 did and did not cover

**Done**

- Full file inventory.
- Layout verified by compile (g++ 17, C11 failure noted) and by Python `struct` and `ctypes`.
- Wire-field producers and consumers read for every process: Julia publish path, C++ publish and receive, all four Python packers and unpackers, `viz_live` decode.
- Timestamp and clock behaviour checked, including a live measurement of the kernel TAI offset.

**Read only as far as the wire needed** (for timestamps, flags and packing):

- `tracking_system/main.cpp` lines 171–285 (clock, publish, receive)
- `engagement_engine/main.py` lines 1–30, 100–185, 508–535, 620–735 (packing, FSM gate, truth matching, publish)
- `ai_orchestrator/main.py` lines 60–125, 150–300 (unpack, flags, matching)
- `ir_sensor/main.py` lines 1–125, 170–240, 336–474, 480–600
- `simulation_engine/main.jl` lines 1–210

**Not read (Phase 2 candidates)**

- EKF math and covariance propagation (`tracking_system/main.cpp` beyond the wire path)
- Orchestrator χ² / lock FSM logic beyond the wire path
- Engagement guidance law, RK4 dynamics, CPA computation
- IR radiometric / Cramér–Rao model
- `webapp/app.py`, `tools/make_assets.py`, `viz_live.py` beyond decode, `analysis.ipynb`
- Test coverage (no test directory exists in the repo)

**Open questions for you**

1. Is 37 s the intended TAI offset on your target machines, and does your WSL2 image run chrony? F1 is the highest-impact item and depends on the answer.
2. Should `schema_version` be bumped for the engagement/IR streams (F2), or should the team keep schema 1 and document the overload?

---

*Phase 2 is on hold until you say so.*

---

## Phase 2A — `simulation_engine/main.jl` and `tracking_system/main.cpp`

Scope: SDE solver setup, step size, wall-clock pacing, ground termination, ZMQ PUB sockets (Julia and C++), and the 9-D constant-acceleration EKF (F, Q, Joseph-form update, `GATE_CHI2_99` gating, `seed()`, missing status flags). Source files were not modified.

### 2A.0 How it was verified

| Item | Method | Result |
|---|---|---|
| F(dt), Q(dt) | Independent reference in numpy: exact `Φ(s)=I+As+A²s²/2` (A is nilpotent), Q by Simpson integration of `∫Φ B q Bᵀ Φᵀ ds`. Compared with the closed forms in `make_F` / `make_Q`. | Agree to ~1e-13 for dt = 0.01, 0.05, 0.2 ✔ |
| EKF code | Lines 51–169 of `main.cpp` extracted unmodified into a scratch harness, compiled with g++ 13.3, `-std=c++20 -Wall -Wextra -Wconversion`, Eigen 3.4 (apt). | Compiles clean (no warnings from the core). |
| Gate behaviour | Harness, 100 Hz, same noise levels as the tracker (`R_POS_STD`, `R_VEL_STD`). | See results in 2A.4. |
| `chi²_{6,0.99}` | Standard table value. | 16.812; code uses 16.81 (difference negligible) ✔ |
| Julia SDE | **Not run.** Julia is not installed in this container, and the test was not set up. | Assessed by reading only; see 2A.2 |

Scratch harnesses (not committed): `…/scratchpad/ekf_test.cpp`, `…/scratchpad/gate_test.cpp`, `…/scratchpad/fq_check.py`, all under `/tmp/claude-0/-home-user-aegis-link/069a126a-1da4-5845-820a-82357c931329/scratchpad/`.

### 2A.1 Findings (ranked)

Severity: **High** = wrong state or silent failure in the nominal pipeline; **Medium** = wrong telemetry or a tuning/logic issue with real impact; **Low** = hygiene; **Info** = verified, no action needed.

| ID | Sev | Where | Finding |
|---|---|---|---|
| **A1** | **High** | `tracking_system/main.cpp:133–136` (gate), `:280–284` (flag) | **The gate has no recovery path.** A measurement with d² > 16.81 is discarded every time, and the prediction is left to drift. After a real manoeuvre the innovations stay outside the gate, so the filter diverges and only recovers by chance. Measured: a 2 s, 30 m/s² lateral kick gave 1,538 of ~1,800 post-kick rejections and a position error of about −811 m at t = 25 s (see 2A.4). |
| **A2** | **High** | `tracking_system/main.cpp:272–277` with `simulation_engine/main.jl:199` | **`dt` comes from wall-clock stamps, not simulated time.** The simulator advances the SDE by exactly 0.01 s per packet (`main.jl:180`), but the stamp is `time()`. When pacing falls behind, there is no sleep and packets arrive in a burst, so the tracker's `dt` drops well below 0.01 s. `predict()` with a tiny dt gives `F≈I`, `Q≈0`, so the EKF stops modelling motion while the truth keeps moving, and the innovations grow. The clamp at line 277 only catches `dt ≤ 0` or `dt > 1 s`, so small dt values pass. *Inferred from the code; the burst case was not reproduced.* |
| **A3** | **Medium** | `tracking_system/main.cpp:191,199` (`publish_estimate` uses `now_tai_ns()`) | **Estimates are stamped with publish time, not the epoch of the measurement.** The header says the stamp identifies the estimate. The orchestrator matches estimates to truth within 50 ms (`ai_orchestrator/main.py:121`). Under receive backlog (see A6) the stamp drifts away from the truth stamp, and matches fail even with perfect clocks. Fix: publish `in.timestamp_ns` (the epoch of the measurement the estimate is valid at). |
| **A4** | **Medium** | `tracking_system/main.cpp:282–284` | **Status flags are incomplete and overloaded.** Only `MANEUVER` (set on *any* gate rejection, see A1) and `NONE` are ever published. There is no LOCKED or LOST_TRK (also Phase 1 F3), no "seeded, not converged" state (the first packet publishes `NONE` with P at its seed values), no flag for a dt-clamp event, and no flag for numerical failure. Silence on the input is not signalled either. |
| **A5** | **Medium** | `simulation_engine/main.jl:161–162` | **Solver tolerances are not set.** `init(prob, SOSRI(); dt=1e-3, adaptive=true, …)` leaves `abstol`/`reltol` at the package defaults. Those are not verified here (Julia not installed). Per StochasticDiffEq docs as I recall them, the SDE defaults are loose (≈1e-2), which is far too coarse for metre-scale trajectories. `dtmax` is also unset, so `dt_publish` is the only cap. Set `abstol`/`reltol` explicitly and check the integration error against a reference run. |
| **A6** | **Medium** | `tracking_system/main.cpp:215–222` | **The receive queue keeps the oldest data, not the freshest.** `rcvhwm=16` with `conflate=0`, and the comment says "keep order, but small HWM ⇒ fresh". Under load, ZeroMQ drops the *new* messages once the HWM is reached, so the tracker processes a stale backlog, and the estimates that come out (A3) are late. Use `conflate=1` (single-part messages, so it applies) to keep the newest packet. |
| **A7** | **Medium** | `tracking_system/main.cpp:55` (`Q_JERK_PSD = 4.0`) vs `simulation_engine/main.jl:152–155` (`θ=0.5, σ_w=2.5`) | **Process-noise tuning is not derived from the truth model.** The truth wind is an OU process with diffusion σ_w² = 6.25 (m/s²)²/s. Its short-horizon acceleration diffusion is about 6.25, but the filter uses 4.0, roughly 36% low. This is a tuning choice rather than a bug, but it should be checked with an NEES/consistency test before the filter is trusted. |
| **A8** | **Low** | `simulation_engine/main.jl:140` | Comment says "Drop oldest if subscriber is slow". ZeroMQ PUB drops *new* messages for a subscriber that has reached its HWM. The comment is wrong, and the behaviour should be documented accordingly. |
| **A9** | **Low** | `simulation_engine/main.jl:194,199,192` | Timestamps are computed as `UInt64(round(time()*1e9))`. A `Float64` cannot hold 1.7e18 exactly (ulp ≈ 256 ns), so the stamp has ~256 ns quantisation. Use `clock_gettime` (or `Libc`'s `CLOCK_TAI`) for exact nanoseconds. |
| **A10** | **Low** | `simulation_engine/main.jl:194–195` | The ground-impact packet is sent with `z` **already below zero** (up to one step of overshoot, ≈ 250 m/s × 0.01 s ≈ 2.5 m at the impact speed) and the loop then exits without a sentinel. Downstream stages get no end-of-track signal. Clamp or interpolate the impact state to z = 0, and send an explicit end flag. |
| **A11** | **Low** | `simulation_engine/main.jl:220–221` | `finally` closes the socket and context immediately after the last send. Under ZeroMQ's linger rules this should flush, but this was not verified. Set `LINGER` explicitly and sleep briefly before closing, or accept the loss. |
| **A12** | **Low** | `tracking_system/main.cpp:148–149` | `set_initialised()` is never called (dead code). `initialised_` is set only in `seed()`. Remove it or use it. |
| **A13** | **Low** | `tracking_system/main.cpp:128–131` | `S.llt()` is never checked (`info() == Success`). If S ever loses positive-definiteness, `solve()` returns garbage silently, and NaNs can enter `x_`/`P_`. Check `info()` and set a flag (see A4). |
| **A14** | **Low** | `tracking_system/main.cpp:282–284`, `:300–305` | `pub.send(..., dontwait)` return value is discarded with `(void)`. Drops on a full HWM are invisible. Count and report them. |
| **A15** | **Info** | `tracking_system/main.cpp:104` | Constructor sets `P_ = 1e3·I`, but `seed()` replaces it before any use. Harmless. |
| **A16** | **Info** | `tracking_system/main.cpp:58` | `GATE_CHI2_99 = 16.81` vs exact 16.812. Negligible. |

### 2A.2 Julia simulator — per item

- **SDE solver setup** (`main.jl:161–162`). `SOSRI` is an SRI-family method for additive-noise SDEs, and the diffusion here is additive (`diffusion!` depends only on `p.sigma_w`, `main.jl:116–125`), so the method choice fits. Tolerances are unset (A5). The integrator is not checked against a reference run here.
- **Step size** (`main.jl:161`, `:180`). Initial `dt=1e-3`, adaptive, with no `dtmax`. `step!(integ, dt_publish, true)` lands exactly on each 10 ms publish boundary, so the publish cadence is exact in simulated time. The solver's internal steps can still be larger than the publish interval (A5).
- **Dynamics** (`main.jl:101–113`). Drift is right: `dr/dt=v`, `dv/dt=a_cmd+W−g ẑ`, `dW/dt=−θW`. Diffusion acts only on W. The OU parameters give τ = 1/θ = 2 s and stationary σ_W = σ_w/√(2θ) = 2.5 m/s².
- **Wall-clock pacing** (`main.jl:176,210–215`). Sleep-based pacing against `t_wall0 + integ.t` is reasonable. There is no cap on catch-up, so a stall causes a burst at full speed (this is the mechanism in A2). Timestamps are wall-clock, not simulated (A2).
- **Ground termination** (`main.jl:188–196`). The test `u[3] <= 0` is correct, but the impact state is published with z < 0 and there is no end-of-track signal (A10).
- **ZMQ PUB** (`main.jl:137–142`, `:194`, `:203`). Bind, HWM=16, `send` without retry. Non-blocking-by-design is right for a real-time source. The comment about dropping the oldest is wrong (A8). Slow-joiner risk: anything connecting after t = 0 misses the first packets. The demo starts the sim first (`run_demo.sh`), so this is a known gap, not a bug.
- **Reproducibility.** `Random.seed!` (`main.jl:135`) makes the run deterministic if StochasticDiffEq uses the global RNG; not verified.

### 2A.3 C++ tracker — per item

- **F(dt)** (`main.cpp:71–79`) and **Q(dt)** (`main.cpp:82–97`). Both correct, verified to ~1e-13 against an independent reference (2A.0).
- **predict()** (`main.cpp:112–120`). `P = F P Fᵀ + Q` followed by symmetrisation. Correct.
- **update()** (`main.cpp:123–144`). `y = z − Hx`, `S = HPHᵀ + R`, `K = P Hᵀ S⁻¹` (computed as `S⁻¹(HP)` transposed, correct because S is symmetric), `d² = yᵀS⁻¹y`. The Joseph form `(I−KH)P(I−KH)ᵀ + KRKᵀ` (line 141) is correct and symmetrised. Gate and llt issues are A1 and A13.
- **Gate** (`main.cpp:58`, `:133–136`). The threshold is correct for 6 DOF at 99%. The behaviour on rejection is wrong (A1). The gate is applied to every measurement without any consecutive-rejection logic.
- **seed()** (`main.cpp:152–161`). Position and velocity variances match the measurement noise, and acceleration is 0 with variance 25 (m/s²)². The seed is valid. Seeding with `a=0` under gravity causes a transient; with a ballistic truth the acceleration estimate reached −9.39 m/s² after 40 s (truth −9.81 m/s²), so the gravity bias is absorbed but slowly.
- **dt handling** (`main.cpp:272–277`). The clamp catches `dt ≤ 0` or `dt > 1` but not tiny dt values (A2).
- **Receive / publish** (`main.cpp:215–222`, `:186–201`, `:248–256`). Size and schema checks are present (`:248`, `:255–256`). HWM policy is wrong for real-time use (A6). Publish stamp is publish time (A3).
- **Noise injection** (`main.cpp:229–232`, `:260–263`). Measurements are truth plus Gaussian noise matching R. This is correct for a simulated sensor, but the tracker consumes truth rather than the IR sensor stream (Phase 1 note).

### 2A.4 Measured gate and filter behaviour (harness, 100 Hz, Phase 1 noise levels)

| Scenario | Steps | Gate rejects | Result |
|---|---|---|---|
| Zero-acceleration truth (nominal) | 4000 | 46 (1.15%) | Consistent with the 1% false-rejection rate of a 99% gate. Each rejection publishes `MANEUVER`, so the flag fires about 1% of the time with no manoeuvre. |
| Ballistic truth (−g), seed a = 0 | 4000 | 33 (0.8%) | Position error ≈ 0.01 m at the end. Acceleration estimate −9.39 m/s² after 40 s (truth −9.81). |
| Ballistic truth, **30 m/s² lateral kick for 2 s at t = 10 s** | 3000 | **1753** (≈1538 of ~1800 steps after the kick) | Innovation d² reached 370 at t = 15 s. Position error ≈ −237 m (t = 15 s), −527 m (t = 20 s), −811 m (t = 25 s). Recovered to 0.01 m only near t = 30 s. |

Interpretation: A1 is real and large. A 3-g lateral kick is well within what a launched drone can do, and the filter needs about 18 s to recover while publishing `MANEUVER` on most packets.

### 2A.5 Open items (Phase 2A)

1. Run the Julia simulator under a reference integrator to quantify A5 (solver error with defaults vs tight tolerances). Julia is not installed here.
2. Measure A2 directly: run the tracker with artificially throttled sleep in the simulator and log `dt` values from the tracker.
3. Decide on the gate policy (A1): options are a consecutive-rejection counter that triggers re-seed or inflates P, an adaptive-Q bump on rejection, or an IMM with a manoeuvre model. The current behaviour is not usable for manoeuvring targets.
4. Confirm A3 and A6 with a backlog test: throttle the tracker and compare estimate stamps with truth stamps.

*Phase 2A complete. Phase 2B (remaining modules) is on hold until you say so.*

---

## Phase 3 — Dataflow, Timing, Fixes, and Frontend Specification

**Scope note.** This phase covers the truth source, tracker, orchestrator, IR sensor, and visualization. It does not cover the engagement engine's guidance, interceptor dynamics, or KILL/MISS logic, so items 2 and 3 are limited accordingly. The engagement engine's config keys are also excluded from the dead-key review. Those parts are not specified below.

### 3.1 End-to-end dataflow and timing

```
                 ┌──────────────────────── tcp://*:5555 (PUB, producer_id=1) ───────┐
                 │                                                                  │
 simulation_engine/main.jl ─────┐                                                   │
   SDE truth @100 Hz            │                                                   │
                                ▼                                                   ▼
            tracking_system/main.cpp              ir_sensor/main.py           ai_orchestrator/main.py
            (truth + Gaussian noise → EKF)        (truth → IRST model)        (SUB 5555 + 5556)
                 │ tcp://*:5556 (PUB, pid=2)         │ tcp://*:5558 (PUB, pid=5)   │ (CSV only, no wire)
                 ▼                                   ▼                              
            ai_orchestrator, viz_live        viz_live
                 │
                 ▼
            engagement_engine/main.py  ──►  tcp://*:5557 (PUB, pid=4)  ──►  viz_live
```

Ports and producers (verified in Phase 1):

| Port | Producer | `producer_id` | Rate | Consumers |
|---|---|---|---|---|
| 5555 | `simulation_engine/main.jl` | 1 | 100 Hz wall-clock paced | tracker, IR sensor, orchestrator, viz |
| 5556 | `tracking_system/main.cpp` | 2 | per truth packet (≤100 Hz) | orchestrator, viz |
| 5557 | engagement engine | 4 | — | viz only (format and endpoint only; logic not reviewed in this phase) |
| 5558 | `ir_sensor/main.py` | 5 | per detection (gaps on missed detections) | viz |

Timing and clock facts that matter across the pipeline:

- **Sim pacing** (`main.jl:210–215`): sleep-based against wall clock, no catch-up cap. A stall produces a burst (Phase 2A, A2).
- **Clock domains** (Phase 1 F1, measured): simulator stamps `time()+37 s`; tracker stamps `CLOCK_TAI`, which equals realtime on this host (TAI offset 0 s). Matching across streams therefore depends on the host configuration.
- **Estimate stamp** (`tracking_system/main.cpp:191`): publish time, not the measurement epoch (Phase 2A, A3).
- **Orchestrator truth match** (`ai_orchestrator/main.py:121`): 50 ms window. Estimates with no truth packet in window are skipped silently (`:224–228`).
- **Receive policy**: tracker `rcvhwm=16, conflate=0` keeps the oldest backlog (Phase 2A, A6). Orchestrator and viz use `RCVHWM=64/512`.

### 3.2 Bug fixes (non-engagement modules)

Severity: **Critical** = wrong output or silent failure on a supported configuration; **Medium** = wrong telemetry or incorrect behavior under load or edge conditions; **Minor** = hygiene.

**Critical**

| # | File | Function / location | Fix |
|---|---|---|---|
| C1 | `tracking_system/main.cpp` | `EKF_CA::update` (`:123–144`) | Add a recovery path after consecutive gate rejections (reset or inflate P). Currently a real manoeuvre diverges (Phase 2A, A1, measured ~800 m error). |
| C2 | `ai_orchestrator/main.py` | `_match` (`:283–297`) and the loop `continue` (`:224–228`) | Make clock domains identical, and count unmatched estimates. Currently zero truth comparisons occur silently when the TAI offset is 0 (Phase 1 F1). |
| C3 | `simulation_engine/main.jl` | `run_simulation` (`:199`), `tracking_system/main.cpp` `now_tai_ns` (`:171–182`) | One clock source for all producers: `CLOCK_TAI` in both, with no hard-coded `+37 s`. Add a startup check that refuses to run if TAI and realtime disagree unexpectedly. |
| C4 | `tracking_system/main.cpp` | `publish_estimate` (`:186–201`) | Stamp the estimate with the measurement epoch (`in.timestamp_ns`), not `now_tai_ns()` (Phase 2A, A3). |

**Medium**

| # | File | Function / location | Fix |
|---|---|---|---|
| M1 | `tracking_system/main.cpp` | `main` receive loop (`:215–222`) | `conflate=1` on the SUB socket to keep the newest packet (A6). |
| M2 | `tracking_system/main.cpp` | `main` dt handling (`:272–277`) | Clamp tiny `dt` values, and stamp from simulation time (A2). |
| M3 | `tracking_system/main.cpp` | status flags (`:282–284`) | Publish LOCKED/LOST_TRK and a "not converged" state; stop reporting every gate rejection as `MANEUVER` alone (A4, Phase 1 F3). |
| M4 | `tracking_system/main.cpp` | `Q_JERK_PSD` (`:55`) | Derive from the truth model and verify with an NEES consistency test (A7). |
| M5 | `simulation_engine/main.jl` | `init(prob, SOSRI(); …)` (`:161–162`) | Set `abstol`/`reltol` and `dtmax` explicitly, then check the integration error against a reference run (A5). |
| M6 | `simulation_engine/main.jl` | ground impact (`:188–196`) | Clamp impact state to z=0 and send an explicit end-of-track flag (A10). |
| M7 | `shared/messages.h` | comments at `:41`, `:88`, `:144` | Escape `/*` inside comments to silence `-Wcomment` (Phase 1 F5). |
| M8 | `ai_orchestrator/main.py` | header and FSM comments | Correct the statement that a LOCKED flag is raised on the wire (Phase 1 F3). |

**Minor**

| # | File | Location | Fix |
|---|---|---|---|
| m1 | `tracking_system/main.cpp` | `set_initialised` (`:149`) | Remove dead code (A12). |
| m2 | `tracking_system/main.cpp` | `S.llt()` (`:128`) | Check `info() == Success` (A13). |
| m3 | `tracking_system/main.cpp` | `pub.send` (`:300–305`) | Count and report drops (A14). |
| m4 | `simulation_engine/main.jl` | `:140` | Correct the comment about drop policy (A8). |
| m5 | `simulation_engine/main.jl` | `:192,194,199` | Use exact `clock_gettime` instead of `round(time()*1e9)` (A9). |
| m6 | `simulation_engine/main.jl` | `:220–221` | Set LINGER and flush before close (A11). |
| m7 | `shared/messages.h` | `:9–11`, `:64–66` | Correct the C-ABI and Julia/numpy claims; add a C11 compile test (Phase 1 F4). |
| m8 | `shared/messages.h` | `:12–15` | Add a runtime endianness check in Julia and C++ (Phase 1 F7). |

### 3.3 Dead config keys

The only config file in the repo is `engagement_engine/config.yaml`, which is excluded from this review. The sim, tracker, orchestrator, IR sensor, and viz take their parameters from constants and CLI arguments, not from config files. Endpoints are hard-coded in six places (Phase 1, section 1.1). No other dead keys were found in scope.

### 3.4 Frontend Visualization Specification

This section covers the **target and tracking** views only: the ballistic target, the OU wind, the EKF estimate, the 5556/5558 telemetry, and the orchestrator diagnostics. The interceptor, guidance, and engagement-outcome views are not specified here.

#### 3.4.1 Target dynamics (`simulation_engine/main.jl`)

State: `x = [r_x r_y r_z | v_x v_y v_z | W_x W_y W_z]`, 9-D, with the published part `[r, v]`.

- Drift: `ṙ = v`, `v̇ = W − g·ẑ` (no commanded acceleration, `a_cmd = 0`), `Ẇ = −θ·W`.
- Diffusion: noise on `W` only, `σ_W = σ_w` per component.
- Parameters: `θ = 0.5 s⁻¹` (τ = 2 s), `σ_w = 2.5 m/s²/√s`, `g = 9.80665 m/s²`.
- Initial conditions: `r₀ = (0, 0, 10) m`, `v₀ = (50, 0, 250) m/s`, `W₀ = (0, 0, 0)`.
- Solver: SOSRI, initial `dt = 1e-3`, adaptive; output every `dt_publish = 0.01 s`. Tolerances are unset (Phase 2A, A5). Reference the solver output only after setting them.
- Seed: `Random.seed!(0xA3615)`.
- Termination: ground impact when `z ≤ 0`; the final packet carries the state at `z ≤ 0`, so clamp it to z = 0 when rendering (M6).
- Wall-clock pacing: real time at 100 Hz, no catch-up cap.

Expected stochastic statistics (for validation): stationary wind σ = σ_w/√(2θ) = 2.5 m/s².

#### 3.4.2 Tracker (`tracking_system/main.cpp`)

State: 9-D constant-acceleration model `[p(3) v(3) a(3)]`.

- `F(dt)`: `I`, with `dt·I` in the p–v block, `½dt²·I` in the p–a block, and `dt·I` in the v–a block.
- `Q(dt) = q·[[dt⁵/20, dt⁴/8, dt³/6], [dt⁴/8, dt³/3, dt²/2], [dt³/6, dt²/2, dt]] ⊗ I₃`, with `q = Q_JERK_PSD = 4.0`.
- Measurement: `z = [p; v] + noise`, `H = [I₆ | 0]`, `R = diag(0.05² ×3, 0.20² ×3)`.
- Initial covariance on seed: `diag(0.05² ×3, 0.20² ×3, 25 ×3)`, and `x₀ = [z; 0; 0; 0]`.
- Update: standard innovation/Kalman step, Joseph-form `P`, Mahalanobis `d² = yᵀS⁻¹y`.
- Gate: a measurement is discarded when `d² > 16.81`. Required behaviour: add a recovery rule (C1).
- Published: 6-D `state = [p; v]`, `cov_diag = diag(P[0:6, 0:6])`, `flags = MANEUVER` on gate rejection (current behaviour, see M3).

Validation values measured in Phase 2A: nominal gate rejection rate ≈1.15%; a 2 s, 30 m/s² kick gives ~800 m peak error. Use these as test fixtures for the frontend.

#### 3.4.3 Wire formats the frontend must decode

All streams use the same 128-byte record. Little-endian, no padding between fields.

| Offset | Bytes | Field | Type |
|---|---|---|---|
| 0 | 4 | `packet_id` | `u32` |
| 4 | 4 | `producer_id` | `u32` |
| 8 | 8 | `timestamp_ns` | `u64` |
| 16 | 48 | `state[0..5]` | `f64 ×6` |
| 64 | 48 | `cov_diag[0..5]` | `f64 ×6` |
| 112 | 2 | `schema_version` | `u16` (= 1) |
| 114 | 2 | `flags` | `u16` |
| 116 | 12 | padding (zero) | — |

Routing: `producer_id` 1 = truth (5555), 2 = tracker estimate (5556), 5 = IR detection (5558). Packets with `schema_version ≠ 1` should be rejected. Do not rely on port alone.

Flag bits: `0x0001` MANEUVER, `0x0002` LOST_TRK (never set in current code), `0x0004` LOCKED (never set on 5556), `0x8000` TEST (IR false alarm).

Interpretation of `cov_diag` depends on producer: for `producer_id` 1 and 2 it is the variance diagonal (m², m²/s²). For `producer_id` 5, slots 0–3 are variances, slot 4 is SNR, and slot 5 is transmission τ. The IR sensor's `cov_diag` slots 4 and 5 are not covariances (Phase 1 F2).

#### 3.4.4 Orchestrator diagnostics (`ai_orchestrator/main.py`)

Per matched estimate, the orchestrator computes `d²` between the estimate and the truth packet, using `S_diag = cov_diag + R_DIAG`, where `R_DIAG = [0.05² ×3, 0.20² ×3]`. It keeps a 3-frame streak, reports `χ²₉₉(6) = 16.81` alerts, and writes a CSV. The lock FSM is orchestrator-internal (`SEARCH → TRACKING → LOCKED`, per its header), and its state is not on the wire.

#### 3.4.5 Frontend requirements

Panels and controls that must exist:

1. **3-D scene**: target trajectory (truth from 5555, 100 Hz), tracker estimate (5556), and 3σ ellipsoid from `cov_diag[0:3]`. Axis units metres; z up.
2. **Telemetry strip**: time-series of `|r|`, `|v|`, `σ_p = √Σcov_diag[0:3]`, and `d²` per estimate.
3. **IR panel**: detections from 5558, drawn as filled dots (true) and hollow crosses (`TEST` flag). Show SNR (`cov_diag[4]`) and τ (`cov_diag[5]`).
4. **Controls**: playback speed (affects only the viewer, not the sim), pause, a window for the d²/σ history, and a toggle to show or hide the 3σ ellipsoid.
5. **Diagnostics**: packets per second per port, schema and producer validation failures, and the count of gate rejections per window.
6. **Clock display**: show the per-stream timestamp domain and flag if the estimate and truth timestamps differ by more than 50 ms (C2, C3).

Behaviour the spec must reproduce: the gate-rejection pattern and recovery shown in 3.4.2 (C1), and the stale-backlog behaviour when the viewer falls behind (M1).

#### 3.4.6 Withheld

The interceptor state machine, guidance law, and engagement outcome logic are not included in this specification.

*Phase 3 complete, with the limits stated above.*

### 3.5 Addendum — notebook window and edge-case findings

Added after checking `analysis.ipynb` and the orchestrator's alert test.

| # | Sev | Location | Finding | Fix |
|---|---|---|---|---|
| E1 | Medium | `analysis.ipynb` cell 2 (`ss = df[df.t_s >= WARMUP_S]`), `WARMUP_S = 10.0` | The selection uses `>=`, but the post-warmup labels in cells 4 and 8 say `t > 10 s`. The boundary sample is included in the statistics and excluded from the label. | Use `>` everywhere, or change the label. |
| E2 | Medium | `analysis.ipynb` cell 2 (`len(df) / df.t_s.iloc[-1]`) and cell 4 (`ss.maneuver.sum() / len(ss)`) | If the run is shorter than `WARMUP_S`, `ss` is empty, so the ratio divides by zero. Cell 8's RMSE over the same slice is undefined. The notebook does not check for this. | Guard for `len(ss) == 0` and for a single-row `df` before dividing. |
| E3 | Medium | `ai_orchestrator/main.py` alert test, `is_alert = d2 > CHI2_99_DOF6` | When the estimate has NaN or Inf values, `d2` is NaN, and `NaN > 16.81` is False. A non-finite estimate is therefore never flagged as an alert and is silently counted as "no alert". | Test `not np.isfinite(d2) or d2 > CHI2_99_DOF6` and count non-finite inputs separately. |
| E4 | Medium | `tracking_system/main.cpp` `publish_estimate` (`:186–201`) | There is no finiteness check before publishing. A NaN produced by the EKF goes out on 5556, and consumers see it as a valid estimate. | Check `std::isfinite` on `state` and `cov_diag`. On failure, skip the publish, set a flag, and reset the filter. |
| E5 | Low | `analysis.ipynb` cell 23 | `axhline(5.0)` and `hist` bins hard-code the lethal radius, which duplicates `lethal_radius_m` in `engagement_engine/config.yaml`. The value currently matches. The chart can drift if the config changes. | Read the value from the config file. |
| E6 | Low | `ai_orchestrator/main.py` `sigma_p` / `mahalanobis_sq` | `np.maximum(cov, 1e-12)` and `max(..., 0.0)` clamp negative variances silently, so a negative `cov_diag` (a P-matrix error) is hidden rather than reported. | Count and report clamped values. |
| E7 | Low | `viz_live.py` (`np.sqrt(cov_diag[0:3])` at ~line 405) | The square root of a negative variance returns NaN, and the ellipsoid is not drawn. The viewer gives no indication of why. | Report invalid covariance in the diagnostics panel. |

**Impact on the frontend spec (3.4):** add the following. Treat NaN or Inf in any packet field as invalid. Show it in the diagnostics panel rather than drawing it. Do not count it as a gate pass or fail.

*Phase 3 addendum complete.*
