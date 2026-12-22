# Glide Lab

[**Explore the data**](https://pier-car.github.io/aegis-link/glide/?lang=en) · [Italiano](https://pier-car.github.io/aegis-link/glide/?lang=it) · [Julia simulator](experiment.jl) · [C++ estimators](polar.cpp) · [Python analysis](analyse.py) · [Tests](test_study.py)

**How much does rising air distort a sailplane's estimated performance?** A variometer measures descent relative to the ground. Even a perfect reading cannot by itself separate an efficient glider from a glider flying through rising air.

I compare three ways of estimating a still-air sink curve, known as the *polar*, from synthetic steady-glide logs. In the main study, adding an unmodeled 0.18 m/s updraft raises the extended Kalman filter's mean curve error from **4.75 to 12.74 cm/s**. Its measurement residuals still look plausible. A second simulation with fresh random draws reproduces the effect.

This is a self-contained, offline study of performance identification. The estimators operate on airspeed and variometer logs. The parent project's flight reconstruction demo is separate.

## A one-minute walkthrough

1. In **Monte Carlo**, choose **Variable speed** and **EKF − KF**. Click **300** and then **10,000**. The estimated difference changes sign. Both intervals include zero. Below the table, check the size of the difference in a separate run of 100,000 trials.
2. Switch to **Persistent lift**. Compare the errors and the two uncertainty diagnostics. The EKF has lower average error than the KF in this condition, yet all three methods suffer.
3. In **Trial replay**, press **Play**. The orange dots are measurements, the green line is the estimate and the dashed line is the simulator's true curve. Switch to **Single speed**. Observations at 26 m/s constrain just one combination of the two curve coefficients.
4. Use **How it works** for the design and assumptions. The bilingual [standalone HTML](../docs/glide/index.html) contains precomputed results. It runs offline with JavaScript enabled. The replay shows the first three primary trials at five-sample intervals.

## Results

Each method estimates a complete curve. The primary metric is the **mean of the per-trial final curve RMSE** in cm/s. Lower is better. A negative EKF − KF difference favors the EKF. The intervals are paired percentile bootstrap intervals at 95%.

| Simulation | Condition | KF | EKF | UKF | EKF − KF [95% interval] |
|---|---|---:|---:|---:|---:|
| 10,000 | Variable speed | 4.734 | 4.747 | 4.709 | +0.0124 [−0.0044, +0.0289] |
| 10,000 | Single speed | 6.018 | 6.030 | 5.983 | +0.0127 [−0.0056, +0.0313] |
| 10,000 | Persistent lift | 14.237 | 12.743 | 13.262 | −1.4936 [−1.5205, −1.4645] |
| Independent 100,000 | Variable speed | 4.723 | 4.731 | 4.694 | +0.0082 [+0.0031, +0.0134] |
| Independent 100,000 | Single speed | 6.016 | 6.036 | 5.985 | +0.0207 [+0.0149, +0.0266] |
| Independent 100,000 | Persistent lift | 14.231 | 12.751 | 13.270 | −1.4801 [−1.4888, −1.4711] |

**Size matters.** In variable-speed flight the replication resolves a gap of about 0.17% of the KF's mean error. In persistent lift the EKF's advantage over the KF is about 10.4%. These percentages use unrounded results. A small uncertainty interval can still describe a negligible difference. The comparison changes both parameterization and inference method, so it cannot isolate the effect of linearization alone.

## How the Monte Carlo works

1. **Draw a trial.** Julia samples one pair of physical parameters, a speed order, a time-correlated air process, sensor noise and a missing-data mask. One trial contains three related logs. The controls change either speed or mean lift, while the other random inputs stay matched.
2. **Fit the same observations.** The linear Kalman filter (KF), extended Kalman filter (EKF) and unscented Kalman filter (UKF) receive the same log. A trial supplies three comparisons in each condition. The 10,000 primary trial IDs produce 30,000 logs, 90,000 fits and 4,750,485 usable readings. The independent sampling unit remains the trial ID.
3. **Score before averaging.** Evaluate each final estimate against the true still-air curve at 32 unobserved speeds from 21.25 to 36.75 m/s in 0.5 m/s steps. Square the differences, average across speeds and take the square root. Repeat for every trial. The median and 90th percentile describe the spread of these trial errors.
4. **Compare within trials.** Subtract the two RMSEs for the same trial to form a difference $d_i$. Report the mean difference and its Monte Carlo standard error, $s_d/\sqrt{N}$, using the sample standard deviation of the differences. Apply the same formula to the individual errors for the method-specific MCSE. Win fraction counts strict improvements and ignores their magnitude.
5. **Quantify simulation uncertainty.** Draw $N$ trial IDs with replacement, keeping every method and condition together. Average each difference. Repeat 4,000 times and take percentiles 2.5 and 97.5. Resampling individual sensor readings would break the time dependence and the pairing. These intervals are pointwise, with no adjustment for multiple comparisons.
6. **Check sensitivity to repetition.** The chart shows the first 100, 300, 1,000, 3,000 and 10,000 trial IDs. They overlap. The independent replication uses 100,000 new IDs from a different simulation seed group. It has the same model assumptions and is reported separately. Neither run stops when an interval excludes zero.

For **EKF − KF at variable speed**, the MCSE falls from 0.0440 cm/s at 300 trials to 0.0085 at 10,000 and 0.0027 in the independent replication. Increasing the number of trials improves the precision of the estimated mean. Increasing the bootstrap count refines the estimated interval endpoints. Neither corrects a biased model.

### Interpreting the diagnostics

- **NIS** is the squared measurement innovation divided by its predicted variance, averaged over available observations within each trial. The reference mean is 1.
- **NEES** is the covariance-normalized squared error across the three state coordinates, averaged over all scheduled samples in each trial. The reference mean is 3. Only a simulator with known truth makes this check possible here.
- Trial averages have equal weight. For the EKF, going from variable speed to persistent lift changes mean NIS from 0.999 to 1.017 and mean NEES from 3.085 to 5.953. This illustrates how plausible residuals can coexist with poorly calibrated state uncertainty. The coordinate systems differ and successive samples are correlated. Treat these reference means as diagnostic guides.

## Reproduce the study

Tested on Linux with Julia 1.10.10 (standard library), GCC 14.2 with C++20, Eigen 3.4, Python 3.12 and NumPy 2.3.5. From the repository root on Linux or WSL, with Julia and g++ on PATH and Eigen headers installed, run

```bash
python3 -m venv .venv-glide
source .venv-glide/bin/activate
python -m pip install numpy==2.3.5
export OPENBLAS_NUM_THREADS=1
python glide/analyse.py --quick
python glide/test_study.py -v
python glide/analyse.py
python glide/analyse.py --trials 100000 --seed 1
```

The quick check uses six trials. The last two commands independently compare the primary checkpoints and the replication endpoint with the dashboard. Use the tested versions to reproduce the random draws. Set `JULIA`, `CXX` or `EIGEN_INCLUDE` to change the defaults of `julia`, `g++` and `/usr/include/eigen3`.

### Run a new experiment

```bash
python glide/analyse.py --trials 50000 --seed 2 --workers 4 --bootstrap 4000 --export results-50k
```

| Option | Default | Meaning |
|---|---:|---|
| `--trials` | 10,000 | From 3 to 100,000 per condition. With the same seed, larger runs retain the same prefix. |
| `--seed` | 0 | Simulation stream group, 0 to 1,000,000,000. Use a fresh group for an independent replication. |
| `--workers` | Up to 4 | From 1 to 64 Julia threads. Threads do not change the trial order. |
| `--bootstrap` | 4,000 | From 100 to 20,000 resamples per checkpoint. Low counts are for quick checks. |
| `--export` | Off | Write per-trial scores to `trials.csv` and checkpoints plus replays to `summary.json` in a new directory. |
| `--refresh` | Off | Rebuild both published datasets and replace the embedded JSON only after both complete. Requires the default trial, seed and bootstrap settings. |

The browser CSV contains 108 summary rows across five primary checkpoints and one replication endpoint. Filter `record_type` by `method` for individual metrics or `contrast` for paired comparisons. The CLI export gives the underlying trial-level scores. Neither export needs a server.

## Performance and storage

| Trials per condition | Previous wall time | Current wall time | Previous temporary data | Current temporary data |
|---|---:|---:|---:|---:|
| 300 | 6.14 s | 4.53 s | 121.57 MB | 0.79 MB |
| 1,000 | 13.63 s | 4.51 s | — | 1.23 MB |
| 10,000 | — | 5.72 s | — | 6.84 MB |
| 100,000 | — | 15.03 s | — | 63.00 MB |

Wall times are local measurements, including C++ compilation, Julia startup, analysis and checks. The first three rows use the median of three runs. The last row is one replication run. The new implementation uses four Julia threads, single-threaded OpenBLAS and 4,000 bootstrap resamples per checkpoint. The [previous version](https://github.com/pier-car/aegis-link/tree/186c76c8665e7e056fdb56cd6e4cdaff7b456a85/glide) used its original pipeline, with the trial count passed to `analyse.run` for the 1,000-trial benchmark. Timing noise and compilation costs dominate small runs. Dashes indicate unreported measurements. MB counts raw temporary records in decimal units and excludes binaries and optional exports.

- **Julia** generates batches of up to 256 trials. Each thread reuses its observation and state buffers. Six Xoshiro streams use `1000000 * seed + 100000 * stream + trial` for parameters, speed order, air, noise and omissions. Results are saved in trial order.
- **C++** processes one observation matrix per call through a shared library. Only time, known airspeed, reading availability and measured sink enter the estimator. Julia uses the returned Cholesky factors to score state errors by triangular solves.
- **Python** reads 26 doubles per condition and trial. Full histories are retained temporarily for only the first three and last trials. Curve evaluation uses blocks of 1,024 trials. Bootstrap index batches are capped at 131,072 entries, with a fixed NumPy seed of 20261222. The compact summaries and per-trial scores still grow linearly with trial count.

## Physics and measurement assumptions

For shallow steady glides at constant density and loading, a parabolic drag polar gives a useful approximation. With lift approximately equal to weight, parasite drag varies as speed squared and induced drag as inverse speed squared. Multiplying drag by speed and dividing by weight gives the rate of potential energy loss per unit weight. Writing the two terms in terms of minimum sink rate $s_*$ and its airspeed $V_*$ gives

$$
s(V)=\frac{s_*}{4}\left[r^3+\frac{3}{r}\right],\qquad r=V/V_*.
$$

Differentiating confirms a minimum at $V=V_*$. We take sink as positive down and vertical air velocity $w$ as positive up. The idealized uncompensated vertical-speed reading, expressed positive down, is $z=s(V)-w+\epsilon$. Known airspeed is an experimental input. The instrument contributes Gaussian noise with standard deviation 0.07 m/s.

Each record has 12 steady legs of 15 one-second samples. Fifteen intervening seconds are unobserved between legs. The air process evolves through the gaps. The first reading is at 0 s, the last at 344 s. The variable-speed condition uses two independent permutations of 21, 23, 26, 29, 33 and 37 m/s. The fixed-speed condition uses only 26 m/s. Each scheduled reading is independently missing with probability 0.12.

The air process is a stationary Gaussian Ornstein–Uhlenbeck process with standard deviation 0.21 m/s and correlation time 12 s. At each elapsed interval the transition factor is $a=\exp(-\Delta t/12)$ and the process variance is $0.21^2(1-a^2)$. The persistent-lift experiment offsets the simulated air by +0.18 m/s while leaving every filter's prior unchanged. The two polar parameters remain constant within a record.

## Where the nonlinearity enters

The EKF and UKF use the state $x=(u,b,w)$ with $u=\log(s_*/0.66)$ and $b=\log(V_*/23)$ in SI units. The first two parameters have independent zero-mean Gaussian priors with standard deviations 0.14 and 0.065. Synthetic truth is drawn from those priors. For $q=V/23$, define

$$
D=0.165q^3 e^{u-3b},\qquad I=0.495q^{-1}e^{u+b}.
$$

The observation is $h(x)=D+I-w$. The EKF evaluates the nonlinear function at the predicted mean and recalculates its Jacobian at every available reading,

$$
H(x)=\begin{bmatrix}D+I & I-3D & -1\end{bmatrix}.
$$

The state transition is linear. The observation is nonlinear in the physical parameterization. The UKF propagates seven sigma points through that same observation with scaled transform parameters $\alpha=1,\beta=2,\kappa=0$. The linear prediction is exact for both filters.

The KF instead estimates $A=0.165 e^{u-3b}$ and $B=0.495 e^{u+b}$ directly, so the observation becomes $Aq^3+B/q-w$. It uses the exact prior mean and covariance of these lognormal coefficients, including their correlation. The KF is a linear minimum-mean-square baseline. Its Gaussian approximation to the coefficients has no positivity constraint. For EKF and UKF the predicted curve uses the lognormal moments of their Gaussian posterior approximations, including the variance correction. All methods use the same physical units for scoring.

## Validation and limitations

- Julia and C++ check the polar minimum, 27 central-difference Jacobian components, missing observations, measurement flags, timestamps, finite values and positive-definite posterior covariances. The estimator rejects empty histories and malformed observations.
- Python checks every summary for ordering, pairing of physical parameters and counts, valid factors and finite scores. For the first three and last IDs it reconstructs the full covariances and recomputes RMSE, NIS and NEES using NumPy. It also checks the speed schedule, observation masks and the exact offset between the two variable-speed conditions.
- For those detailed histories an independent batch linear solve marginalizes the correlated air process. The two KF coefficients and their covariance must agree to within an absolute tolerance of $10^{-10}$. This reference checks the linear solution only.
- [Regression tests](test_study.py) compare chunked bootstrap intervals to direct resampling, check the sign and scale of paired effects, exercise bad settings, compare one and four threads and retain a numerical reference from the original 300 trials. During the migration, the 8,100 original scores agreed within $2\times10^{-14}$ in the test environment.
- Known airspeed, quasi-steady legs and a fixed polar are simplifications. The study omits stall, speed-transition dynamics, instrument lag and real-world calibration. Truth comes from the same polar family used for estimation. A second synthetic simulation tests repeatability under these assumptions. Validation against flight data remains open.

## Background reading

- NASA Glenn on the [drag equation](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/drag-equation/) and [induced drag](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/induced-drag-coefficient/).
- [Optimal Paths in Gliding Flight](https://vtechworks.lib.vt.edu/handle/10919/52783), Virginia Tech, for the glide polar and minimum sink.
- Särkkä and Svensson, [Bayesian Filtering and Smoothing, 2nd edition](https://users.aalto.fi/~ssarkka/pub/bfs_book_2023_online.pdf), sections 7.2 and 8.8.
- Morris, White and Crowther, [Using simulation studies to evaluate statistical methods](https://pmc.ncbi.nlm.nih.gov/articles/PMC6492164/), on planning simulation studies and reporting Monte Carlo uncertainty.
