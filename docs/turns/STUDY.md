# Flight Lab · What changes when the aircraft turns?

[Flight 1 · replay a turn](https://pier-car.github.io/aegis-link/turns/?lang=en&t=63&view=zoom&stage=prior) · [Flight 2 · compare regimes](https://pier-car.github.io/aegis-link/turns/?lang=en&scenario=regimes&t=66) · [Back to AEGIS-LINK](../../README.md)

This offline experiment reconstructs the motion of the simulated aircraft carrying its own GPS. It compares two horizontal navigation models on the same recorded fixes. The 3D view is an illustration of the reference flight. All distances in the results are horizontal, in metres.

## Two useful observations

In flight 1, use **Zoom** at 63 s and switch from **Before GPS** to **After GPS**. A straight-line prediction misses by 48.6 m and a turning prediction by 21.9 m. After the same reading their errors are 27.1 m and 10.6 m. At 66 s, the ordering reverses. Watch the green diamond move farther from the white center than the orange square. The filters never see that center.

Flight 2 adds an interval of correlated acceleration and two stronger lateral pulses in each direction. The table below the plot always evaluates the whole recording after the measurement step. Selecting a row jumps to an example. The two flights have different paths after 53 s. Series 17 is the initial GPS draw in both. The single-flight dashboard and the 64-flight report below are distinct.

## Reproduce the results

Use Linux or WSL with Python 3.11+ and Chromium support. From the repository root, a clean Python setup for Flight Lab is

```bash
python3 -m venv .venv-flight
source .venv-flight/bin/activate
python -m pip install numpy playwright
python -m playwright install chromium
python tools/check_turns.py
python tools/check_turns.py --sweep
```

If Chromium is already installed, set `CHROMIUM` to its executable path. The default checks validate both examples, preserve the original numerical comparison and check the bundled code. The optional sweep reports all regimes with and without gating. After editing a model source, run `python tools/check_turns.py --sync` to rebuild the embedded JavaScript and rerun checks. No external scripts are needed to open [index.html](index.html).

For the existing Python regression suite, follow the [native setup](../../README.md#local-setup) first. The C and C++ commands compile the layout assertions in the shared header and check the version.

```bash
MPLBACKEND=Agg .venv/bin/python -m unittest discover -s tests -v
printf '#include "shared/messages.h"\n_Static_assert(AEGIS_SCHEMA_V == 1, "schema");\n' | cc -std=c11 -I. -x c -fsyntax-only -
printf '#include "shared/messages.h"\nstatic_assert(AEGIS_SCHEMA_V == 1);\n' | c++ -std=c++20 -I. -x c++ -fsyntax-only -
```

## Assumptions and boundaries

- The [simulator](../../simulation_engine/flight_lab.js) owns the reference state. East and north are in metres, heading is clockwise from north, altitude is 480 m, initial airspeed is 42 m/s. A constant eastward wind of 0 or 6 m/s is added to ground velocity. The terrain is fictional. This is a kinematic model with prescribed bank or acceleration, without an aerodynamic, propulsion or autopilot model.
- Each flight lasts 120 seconds. Heading and position advance at 20 Hz. In the coordinated legs, heading rate follows the [coordinated level turn relation](https://www.faa.gov/sites/faa.gov/files/about/office_org/headquarters_offices/avs/MP-086-23.pdf#page=7). At fixed airspeed, the turn rate is proportional to the tangent of bank. We use midpoint integration. The second flight assigns each fix to the regime at its timestamp, including the entry sample.
- The [estimators](../../tracking_system/flight_lab.js) receive time-ordered GPS fixes at 1 Hz with independent, zero-mean Gaussian errors per axis, plus the per-axis standard deviation. Flight phase, bank schedule, wind and true position are excluded. Both filters use the first two fixes to initialize position and velocity. The difference of those readings is correlated with the second reading, and this cross-covariance is retained.
- The KF state contains east and north positions and velocities. It assumes constant velocity in prediction. The EKF adds signed angular rate of ground velocity. Its one-second prediction rotates velocity and integrates the corresponding circular arc with a continuous straight-line limit. The covariance uses the local transition Jacobian. Both observations are linear position projections. Comparing these results changes the motion model as well as the estimator.
- Both models allow independent random accelerations held for one second with standard deviation 2.2 m/s² per axis. The EKF starts with zero estimated rate and a 3.5°/s standard deviation. Its rate random walk adds a standard deviation of 1.65°/s per step. These are illustrative assumptions. No fitting to flight records was performed.
- Flight 2 has an optional joint innovation gate. It compares the pre-update NIS to 13.816, the nominal 99.9th percentile for two degrees of freedom. A rejected measurement skips the correction. Two consecutive rejections start a new segment with the last two fixes. The restart is counted and its error retained. A restart can reuse a bad fix. The rule assumes isolated GPS errors and is not a general solution to persistent faults. Flight 1 leaves the gate off.
- Accepted updates run sequentially along the two independent measurement axes. Joseph-form covariance updates are symmetrized. A separate finiteness, symmetry and Cholesky check tests the initial, predicted and final covariance. Positive definiteness is stronger than positive semidefiniteness in this setting.

### Regimes in Flight 2

| Regime | Scored integer seconds, inclusive | Reference motion |
|---|---|---|
| Uniform | 2–15, 41–52, 106–120 | Constant horizontal velocity, including the first fixes after a change |
| Roll | 16–18, 38–40 | Three-second cosine ramps into and out of the left turn |
| CT | 19–37 | Constant 20° left bank in still air |
| Singer | 53–77 | Independent correlated acceleration on each horizontal axis |
| Transient | 78–105 | Two 14 s cycles of signed lateral acceleration, peak magnitude 6.5 m/s² |

In the Singer interval the acceleration starts at zero. Each component follows a first-order Gauss–Markov process with correlation time 2.5 s and stationary standard deviation 0.45 m/s². With a 0.05 s step the retention factor is $\rho=\exp(-0.05/2.5)$ and the innovation standard deviation is $0.45\sqrt{1-\rho^2}$. The acceleration transition is exact. The position and velocity integration approximates acceleration as constant within each short step. The higher-acceleration interval is relative to the other legs of this synthetic flight.

## What was measured

The report uses GPS seeds 1–64 and acceleration seeds 303–366 with a separate random stream. Each trial has 119 scored fixes. Each filter sees the same measurements in both gate conditions. The simulation uses 9 m standard deviation on each GPS axis and no wind. All fixes including rejections and restarts contribute to the scores.

- **RMSE** is the square root of the mean squared horizontal distance, pooled over the indicated samples.
- **NEES** is the mean squared state error weighted by the inverse of the posterior covariance. The reference means are 4 and 5 for the two state dimensions. The separate position-only NEES uses the two-dimensional marginal, reference 2 for both. Synthetic truth is used only in scoring and rendering.
- **NIS** is the squared pre-update innovation weighted by the inverse innovation covariance, with reference mean 2. It includes every attempted measurement, even when the gate rejects it. A large value can also reflect an incorrect motion model.
- The calculations use triangular solves. Successive fixes are correlated. The reference values are diagnostic guides, not independent-sample confidence bounds. The table shows the gated run. The command prints both conditions and the position-only NEES.

| Regime | Fixes | KF RMSE | EKF RMSE | KF NEES | EKF NEES | KF NIS | EKF NIS | Restarts KF / EKF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Uniform | 2,624 | 9.545 | 9.407 | 2.869 | 3.065 | 2.149 | 1.822 | 8 / 0 |
| Roll | 384 | 11.103 | 8.822 | 5.109 | 2.765 | 2.892 | 1.605 | 0 / 0 |
| CT | 1,216 | 13.228 | 9.180 | 8.730 | 2.693 | 4.040 | 1.709 | 3 / 0 |
| Singer | 1,600 | 8.327 | 9.152 | 2.319 | 2.564 | 1.679 | 1.637 | 0 / 0 |
| Transient | 1,792 | 13.685 | 12.327 | 13.867 | 10.959 | 4.073 | 3.200 | 16 / 10 |

The [offline table audit](../../tests/offline_vv/README.md) checks these values against the recorded output. The two NIS columns use the innovation scores. The separate position-only NEES values describe state errors.

**Why the gate deserves attention.** Without the gate, transient RMSE was 12.686 m for KF and 11.314 m for EKF. Enabling the gate made both worse in this experiment without injected outliers. The synthetic outlier is tested separately. The transients also show overconfidence in both full states, even where an estimate is closer on average.

**IMM decision.** The two models have complementary strengths, particularly in steady turns versus correlated acceleration. A multiple-model comparison would be interesting, but adding an interacting multiple model (IMM) now would introduce mixing between unequal state spaces and new transition assumptions while the individual uncertainties remain poorly calibrated. This release reports the two tested baselines. There is no IMM result.

### Checks and compatibility

[The verification tool](../../tools/check_turns.py) checks both Jacobians by finite differences, including zero and near-zero rotation. It independently recomputes the motion with complex arithmetic and the correction with a joint NumPy solve. It tests covariance failure cases, repeatability, wind drift, causal predictions, single outliers, restarts and regime scores.

This work adds browser-only sources in the two engine directories. The Julia and C++ executables, ZeroMQ connections, 128-byte packet layout and schema version 1 remain unchanged. The new comparison has no command interface or connection to the legacy scenario engine.
