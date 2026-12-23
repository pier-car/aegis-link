# AEGIS-LINK

**How accurately can we reconstruct a flight from noisy measurements?** In the default browser simulation, the 3D position error (RMSE) fell from **8.59 cm to 1.63 cm** over the same 3,757 samples. A linear Kalman filter combines noisy position and velocity readings with the previous estimate. The simulation provides the true path, so we can measure the error directly.

[**Try the demo**](https://pier-car.github.io/aegis-link/) · [**Flight Lab · KF and EKF in turns**](https://pier-car.github.io/aegis-link/turns/) · [C++ filter](tracking_system/main.cpp) · [Analysis notebook](analysis.ipynb) · [Reproduce the results](#verification)

Press **Play** and leave the controls unchanged. The run takes about 24 seconds at the default speed. The two paths nearly overlap at this scale. Look at the first tile for the difference in centimetres.

![3D position RMSE per complete second in the browser model, seed 668181. Raw errors are around 8 to 9 cm, filtered errors around 1 to 2 cm.](docs/img/position-error.png)

## A result you can reproduce

The first tile lists the **filtered estimate first** and the **raw measurement second**. Smaller is better. Both errors exclude the first ten simulated seconds. The seed fixes the synthetic input. Changing model parameters starts a fresh trial.

The **measurement history** marks rejected readings in red and shows when the filter last accepted one. Amber dashes mark the estimate at rejected samples in the 3D view. An accepted reading alone cannot establish that the estimate is accurate. Compare the current position error with the accumulated RMSE, which keeps the errors from earlier gaps after warm-up. Each number shows its own unit (cm, m or km).

**Why can ANEES show “above reference” at the end?** The position RMSE summarizes distances over the run after warm-up. ANEES checks whether position and velocity errors match the filter’s stated uncertainty over the most recent 100 samples. In the default run the final value is 8.38 against a reference mean of 6. The estimate can be close in centimetres while its uncertainty is too optimistic in that window. Adjacent errors are correlated, so the band is a visual guide.

The table reports **3D position RMSE in the browser model**. The chart above uses complete one-second windows. The table includes every retained sample through the end of each run.

| Seed | Samples after 10 s | Raw | Filtered | Reduction |
|---:|---:|---:|---:|---:|
| 668181 | 3,757 | 8.59 cm | 1.63 cm | 81.1% |
| 1 | 3,705 | 8.61 cm | 1.76 cm | 79.5% |
| 2 | 4,670 | 8.64 cm | 1.73 cm | 80.0% |
| 3 | 4,008 | 8.67 cm | 1.83 cm | 78.9% |

The [browser check](tools/check_workbench.py) captures inputs before the update, recalculates both errors and checks them against the displayed accumulators. Reductions use unrounded values. These four default scenarios illustrate noise reduction under the chosen assumptions. They provide no evidence about field performance, anomaly detection rates, transport latency or the accuracy of other implementations.

## Flight Lab · How do the estimates change in a turn?

[**Replay the flight**](https://pier-car.github.io/aegis-link/turns/?lang=en) · [Italiano](https://pier-car.github.io/aegis-link/turns/?lang=it) · [Inspect a prediction at 63 s](https://pier-car.github.io/aegis-link/turns/?lang=en&t=63&view=zoom&stage=prior) · [Standalone HTML](docs/turns/index.html)

Follow a light aircraft through six phases including a gentle turn, a tighter turn and an S-turn. Switch between the 3D chase view, the full route and a close-up. Pause at a GPS fix and toggle **Before GPS** and **After GPS**. A separate chart measures horizontal distance from the true aircraft position. The model runs offline in the browser.

- **Simulation.** The aircraft maintains 42 m/s airspeed and a constant altitude of 480 m over a fictional coast. Bank ramps smoothly over three seconds. The [coordinated turn relation](https://www.faa.gov/sites/faa.gov/files/about/office_org/headquarters_offices/avs/MP-086-23.pdf#page=7) gives the heading rate. The reference path uses 20 midpoint steps per second and optional constant wind. The rendered aircraft and scenery are illustrative.
- **Inputs.** Each filter sees the same synthetic horizontal positions once a second with independent Gaussian noise per axis. The first two fixes initialize position and velocity. Neither filter receives the reference state, bank schedule or wind.
- **Models.** The four-state linear KF projects horizontal velocity along a line. The five-state EKF estimates an additional ground turn rate. It propagates the state along an arc and uses the transition Jacobian to propagate covariance. Both use a linear observation. The comparison depends on model choice and process noise as well as filter type.
- **Scoring.** The point errors are Euclidean distances in metres. RMSE includes fixes 2 through 120, or the selected subset. With series 17, 9 m noise per axis and no wind, post-update RMSE is 13.64 m for KF, 9.77 m for EKF and 12.94 m for GPS. In this example the KF can perform worse than the raw fixes during turns. These are results from one synthetic flight, separate from the original nine-state tracker and the sailplane study.
- **Verification.** Run `python tools/check_turns.py` with NumPy, Playwright and Chromium. The [checks](tools/check_turns.py) verify causality, wind drift and the analytic Jacobian. They independently recalculate both estimates using numerical derivatives and a joint measurement update.

**Flight 2** adds correlated acceleration, stronger transient turns, optional innovation gating and a per-regime table. The [technical note](docs/turns/STUDY.md) gives the assumptions, tested commands, 64-flight results and limitations. [Open the regime comparison](https://pier-car.github.io/aegis-link/turns/?scenario=regimes&lang=en&t=66).

[**Step through an EKF restart**](https://pier-car.github.io/aegis-link/turns/?example=gps&lang=en) · [Italiano](https://pier-car.github.io/aegis-link/turns/?example=gps&lang=it)

This example replays one of the 64 simulated civilian flights (GPS seed 2, flight seed 304). Select each timestamp to see the horizontal EKF error after processing that fix. The filter rejects the fix at 96 s (45.2 m), restarts at 97 s (10.1 m), then accepts fixes at 98 s (23.6 m) and 99 s (8.1 m). The first accepted fix actually increases the error relative to the preceding second. This example uses the Flight Lab model. The nine-state browser simulation has a separate linear filter and its own results.

## Separate experiment · Glide Lab

[**Explore the sailplane data**](https://pier-car.github.io/aegis-link/glide/) · [Equations, code and validation](glide/README.md)

Can rising air make a sailplane look more efficient than it is? I compared a linear KF, an extended Kalman filter and an unscented Kalman filter on **10,000 paired synthetic trials per condition**, then repeated the study with **100,000 fresh draws per condition**. In the main study, unmodeled lift raised the EKF’s mean curve error from 4.75 to 12.74 cm/s while its measurement residuals still looked plausible. The interactive chart shows how the estimates change with sample size. Glide Lab estimates a still-air sink curve. The flight reconstruction demo above continues to use its original linear filter.

## Which version am I looking at?

| Version | What runs | Where to start |
|---|---|---|
| [Browser](docs/index.html) | Standalone JavaScript model, diagnostics and binary packet inspector. Works offline. | Press Play. Use “Decode a Python IR sample” to inspect a fixed example. |
| [Streamlit](webapp/README.md) | Legacy Python visualization. Its random draws are coupled across branches. Excluded from the comparisons above. | See the limitations before interpreting a run. |
| Native demo | Five processes communicating over loopback ZeroMQ. Separate logger, viewer and notebook. | Follow the local setup below. |

The browser uses a discrete wind update and trapezoidal kinematics. Streamlit uses an Euler–Maruyama approximation. Julia uses the SOSRI stochastic solver. Equal seeds across implementations do not imply equal trajectories.

## What the sensors actually measure

Some early project descriptions use “EKF” and “sensor fusion”. The equations and data flow below describe the current implementation. The recorded timestamps measure sample spacing and cannot establish end-to-end latency.

The C++ filter reads only the simulator stream. It adds synthetic Gaussian noise to position and velocity before estimation. The plots are visualizations. **There is no active radar model or radar–infrared fusion.**

The [ground-based passive infrared model](ir_sensor/main.py) sees the same simulated flight through a separate branch. It draws detections, noisy directions and occasional false alarms. To plot a point in 3D, it draws a range proxy around the *known simulated distance*. That assumption makes the illustration possible. A passive sensor alone would not have that ground-truth distance.

The IR output feeds the viewer, CSV and notebook. It never updates the Kalman state. [The subscriber checks](tests/test_logging.py) exercise the actual Python loggers on synthetic messages. [A rendering test](tests/test_render.py) compares the browser fixture with the Python sensor serializer.

The separate legacy Streamlit app draws wind, measurements and IR events from one random generator. Changing an IR setting can therefore change later simulated inputs. This is a reproducibility issue and does not indicate sensor fusion. Use the browser workbench for the controlled comparison above and the native logs to inspect the separate IR branch.

## Native data flow

I built the native pipeline in three languages. Julia simulates the flight, C++20 estimates the state, and Python pairs the records by timestamp and measures the error. The browser demo runs independently in JavaScript.

| Process | Reads | Writes |
|---|---|---|
| [Julia simulator](simulation_engine/main.jl) | Initial conditions, stochastic forcing | Reference state on `:5555` |
| [C++20 tracker](tracking_system/main.cpp) | Reference stream on `:5555` | Estimated state on `:5556` |
| [Python diagnostics](ai_orchestrator/main.py) | Reference and estimate | Paired residuals and local status in `run.csv` |
| [Python IR model](ir_sensor/main.py) | Reference on `:5555` | Independent observations on `:5558` and in `ir_sensor.csv` |
| [Scenario engine](engagement_engine/main.py) | Reference and estimate | Illustrative scenario states on `:5557` and in `engagement.csv` |

The diagnostic process publishes no commands. Its local status and the scenario engine's internal states are distinct. Scenario outcomes are labels generated by a toy model. They have no operational validation.

### Dynamics and estimation

The [Julia model](simulation_engine/main.jl#L80-L101) describes a ballistic point mass with drift affine in the state and additive noise. The wind term represents correlated random acceleration. Each component follows an Ornstein–Uhlenbeck process with a nominal correlation time of two seconds. There is no powered rocket flight model. In the native example the run ends at the first sampled ground crossing.

The tracker uses nine state variables, three each for position, velocity and acceleration. Its transition and measurement equations are linear. The [C++ class](tracking_system/main.cpp#L100-L143) retains the name `EKF_CA`. Its prediction uses `F(dt) * x` and the predicted measurement uses a fixed `H * x`. The time step can vary, but neither matrix depends on the estimated state. A curved trajectory alone does not require nonlinear estimation. This implementation uses a constant-acceleration **linear Kalman filter** with a white-jerk process model, a six-component innovation gate and a Joseph covariance update.

A rejected measurement can reflect an outlier or model mismatch. Persistent rejections can leave the estimate coasting. Alternative recovery controls on the browser page are experiments specific to that page.

### Packet and clock contract

[The shared header](shared/messages.h) defines a fixed 128-byte little-endian layout with compile-time size, alignment and offset checks. The C++ process explicitly copies packet bytes. Schema 1 uses the same physical layout for different producers.

| Offsets | Contents |
|---|---|
| 0–15 | Publisher sequence ID, producer ID and timestamp in nanoseconds |
| 16–63 | Six binary64 state values |
| 64–111 | Six producer-specific binary64 values |
| 112–127 | Schema version, flags and twelve padding bytes |

For truth and estimates, the six auxiliary values are diagonal variances. For IR they represent three position variances, a velocity variance proxy, SNR and atmospheric transmission. Scenario packets use their own diagnostic fields.

The simulator chooses a Unix epoch once and adds simulated elapsed time. The tracker and IR model preserve the event timestamp. The logger pairs exact integer timestamps in bounded ordered queues and reports unpaired samples. Publication order can differ between subscribers. The scenario log uses host time, so it stays on a separate timeline. All components should be rebuilt together after this clock change.

## Local setup

The setup script targets **Ubuntu 24.04 or WSL2**, with Python 3.11+ and Julia already on PATH. The committed Julia manifest records the environment used with Julia 1.10.10. The script installs build dependencies via apt, creates a local virtual environment, builds both C++ targets, instantiates Julia and runs local checks. Use `--skip-apt` with existing system dependencies. A GUI is needed only for the live viewer.

```bash
./install_all.sh
./run_demo.sh 30
.venv/bin/python -m jupyterlab analysis.ipynb
```

For the optional viewer, start `.venv/bin/python viz_live.py` in another terminal. The native demo binds to loopback by default. Ports 5555 through 5558 should be free.

The duration is a **wall-time recording budget** starting with paired data. A ground event may end a run earlier. There is a separate startup timeout, configurable with `--startup`. The 100 Hz grid is a simulation setting. Actual delivery depends on scheduling and queues. Slow subscribers can lose frames.

### Reading a recording

- [The launcher](tools/demo.py) stages each run under `logs/` and records a status file before publishing validated CSVs. A missing process, malformed record, stalled stream or empty tracking file fails the capture. A terminal event in the scenario process does not stop telemetry collection.
- `run_status.json` records seeds, counts, stop reason and SHA-256 hashes. The notebook checks these before reading the three files. A failed replacement leaves the previous CSVs on disk and marks the latest attempt as failed. Use a fresh recording for older CSVs without metadata.
- Zero IR detections are possible. The recorded input count and the detection, miss and false-alarm totals must agree with the CSV. An interrupted scenario is marked `INCOMPLETE` even if the tracking capture was valid.
- [The notebook](analysis.ipynb) excludes the first ten seconds of recorded data from its main RMSE. It reports insufficient data if the window is empty. The p99 of timestamp differences is **sample spacing**. End-to-end latency would require separate send and receive timestamps.
- The diagnostic score compares the posterior estimate with simulated truth using diagonal scaling. It is distinct from the tracker innovation statistic. Correlated time samples and simplified covariances limit statistical interpretations. The viewer's position score uses three components.

For repeatability, `./run_demo.sh 30 --seed 668181` records a base seed and the next two integers for the tracker and IR. `./mc_demo.sh 3 45 --seed 668181` schedules three trials with distinct seed triples. Only a complete batch publishes `mc_results.csv` and `mc_status.json`. Different seeds alone do not prove statistical independence. Process scheduling can change which frames arrive.

## Verification

Run the following checks after local setup. The native integration test requires the `stream_test` CMake target.

```bash
MPLBACKEND=Agg .venv/bin/python -m unittest discover -s tests -v
julia --project=simulation_engine tests/simulator.jl
```

For the browser results, install the optional Playwright tooling and run the reference check. Add `--chart` to regenerate the figure.

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python tools/check_workbench.py
```

The automated checks exercise synthetic inputs, in-memory ZeroMQ, the C++ packet writer, Python subscribers, UI rendering, seed replay and failure handling. The launcher tests use controlled child processes. A live five-process TCP run on the intended host remains a separate integration check.

## License

[MIT](LICENSE)
