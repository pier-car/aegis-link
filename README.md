# AEGIS-LINK

**How much of a flight path can you reconstruct from noisy measurements?** I built AEGIS-LINK to explore this question across three languages. Julia simulates a moving point under gravity and random acceleration. C++ estimates its motion from noisy position and velocity. Python checks the result against the simulated reference and records a separate passive infrared experiment.

[Open the browser experiment](https://pier-car.github.io/aegis-link/) · [Inspect the C++ filter](tracking_system/main.cpp) · [Explore the notebook](analysis.ipynb) · [Run the tests](#verification)

![3D position RMSE per complete second in the browser model, seed 668181. Raw errors are around 8 to 9 cm, filtered errors around 1 to 2 cm.](docs/img/position-error.png)

## A result you can reproduce

Open the browser experiment, keep the default settings and press **Play**. After ten simulated seconds, the first tile compares the filtered position against the raw position measurement. The seed fixes the synthetic input. Changing model parameters starts a fresh trial.

The table reports **3D position RMSE in the browser model**. Both columns use the same timestamps and the same simulated reference. The estimator also uses velocity measurements and the history of the trajectory. The chart above uses complete one-second windows. The table includes every retained sample through the end of each run.

| Seed | Samples after 10 s | Raw | Filtered | Reduction |
|---:|---:|---:|---:|---:|
| 668181 | 3,757 | 8.59 cm | 1.63 cm | 81.1% |
| 1 | 3,705 | 8.61 cm | 1.76 cm | 79.5% |
| 2 | 4,670 | 8.64 cm | 1.73 cm | 80.0% |
| 3 | 4,008 | 8.67 cm | 1.83 cm | 78.9% |

The [browser check](tools/check_workbench.py) captures inputs before the update, recalculates both errors and checks them against the displayed accumulators. Reductions use unrounded values. These four default scenarios illustrate noise reduction under the chosen assumptions. They provide no evidence about field performance, anomaly detection rates, transport latency or the accuracy of other implementations.

## Which version am I looking at?

| Version | What runs | Where to start |
|---|---|---|
| [Browser](docs/index.html) | Standalone JavaScript model, diagnostics and binary packet inspector. Works offline. | Press Play. Use “Decode a Python IR sample” to inspect a fixed example. |
| [Streamlit](webapp/README.md) | Legacy Python visualization. Its random draws are coupled across branches. Excluded from the comparisons above. | See the limitations before interpreting a run. |
| Native demo | Five processes communicating over loopback ZeroMQ. Separate logger, viewer and notebook. | Follow the local setup below. |

The browser uses a discrete wind update and trapezoidal kinematics. Streamlit uses an Euler–Maruyama approximation. Julia uses the SOSRI stochastic solver. Equal seeds across implementations do not imply equal trajectories.

## What the sensors actually measure

The C++ filter reads only the simulator stream. It adds synthetic Gaussian noise to position and velocity before estimation. The plots are visualizations. **There is no active radar model or radar–infrared fusion.**

The [ground-based passive infrared model](ir_sensor/main.py) sees the same simulated flight through a separate branch. It draws detections, noisy directions and occasional false alarms. To plot a point in 3D, it draws a range proxy around the *known simulated distance*. That assumption makes the illustration possible. A passive sensor alone would not have that ground-truth distance.

The IR output feeds the viewer, CSV and notebook. It never updates the Kalman state. [The subscriber checks](tests/test_logging.py) exercise the actual Python loggers on synthetic messages. [A rendering test](tests/test_render.py) compares the browser fixture with the Python sensor serializer.

The separate legacy Streamlit app draws wind, measurements and IR events from one random generator. Changing an IR setting can therefore change later simulated inputs. This is a reproducibility issue and does not indicate sensor fusion. Use the browser workbench for the controlled comparison above and the native logs to inspect the separate IR branch.

## Native data flow

| Process | Reads | Writes |
|---|---|---|
| [Julia simulator](simulation_engine/main.jl) | Initial conditions, stochastic forcing | Reference state on `:5555` |
| [C++20 tracker](tracking_system/main.cpp) | Reference stream on `:5555` | Estimated state on `:5556` |
| [Python diagnostics](ai_orchestrator/main.py) | Reference and estimate | Paired residuals and local status in `run.csv` |
| [Python IR model](ir_sensor/main.py) | Reference on `:5555` | Independent observations on `:5558` and in `ir_sensor.csv` |
| [Scenario engine](engagement_engine/main.py) | Reference and estimate | Illustrative scenario states on `:5557` and in `engagement.csv` |

The diagnostic process publishes no commands. Its local status and the scenario engine's internal states are distinct. Scenario outcomes are labels generated by a toy model. They have no operational validation.

### Dynamics and estimation

The reference is a ballistic point mass. The wind term represents correlated random acceleration. Each component follows an Ornstein–Uhlenbeck process with a nominal correlation time of two seconds. There is no powered rocket flight model. In the native example the run ends at the first sampled ground crossing.

The tracker uses nine state variables, three each for position, velocity and acceleration. Its transition and measurement equations are linear. Some source identifiers retain the historical name `EKF`. This implementation uses a constant-acceleration **linear Kalman filter** with a white-jerk process model, a six-component innovation gate and a Joseph covariance update.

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
