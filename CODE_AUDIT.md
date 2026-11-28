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
