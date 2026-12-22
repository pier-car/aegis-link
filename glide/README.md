# Glide Lab

[**Open the experiment**](https://pier-car.github.io/aegis-link/glide/) · [Simulator](experiment.jl) · [Estimators](polar.cpp) · [Validation](analyse.py)

Can a variometer tell us how a sailplane would descend in still air? Rising air changes the reading even though the aircraft's aerodynamic properties are unchanged. This experiment separates those effects with a simple physical model and tests how estimation fails when an assumption breaks.

Glide Lab is an independent, offline study of **aircraft performance identification**. It uses synthetic steady-glide records and estimates a curve. It has no network interface, trajectory state, or dependency on the parent simulator. Its EKF and UKF are specific to this experiment.

## A one-minute walkthrough

1. Open **Variable speed** and press **Play**. The orange dots are noisy readings. The green curve estimates descent in still air. The dashed curve comes from the simulator and is available only for scoring.
2. Select **Single speed**. With only one speed the data constrain one combination of two coefficients. A plausible fit near the observations says little about the rest of the curve.
3. Switch to **Persistent lift**. The simulator adds a mean upward current unknown to the estimators. Look at the rise in state error even though the innovation statistic remains near its nominal mean.
4. Compare the first trial with the full table. The dashboard replays saved estimates from trial 1 at five-sample intervals. Changing methods or conditions selects another recording at the same time. The table always uses completed trials.

## What the experiment found

Mean final curve RMSE in **cm/s**, over 300 paired trials per condition. A smaller value means closer agreement with the true still-air curve.

| Condition | KF | EKF | UKF | EKF minus KF, paired 95% bootstrap interval |
|---|---:|---:|---:|---:|
| Variable speed | 4.70 | 4.68 | 4.65 | −0.018 [−0.107, +0.070] |
| Single speed | 5.97 | 5.98 | 5.92 | +0.002 [−0.095, +0.096] |
| Persistent lift | 14.15 | 12.68 | 13.19 | −1.474 [−1.623, −1.333] |

In the nominal case the data do not establish an EKF advantage. Under persistent lift the EKF has lower average error than the KF, yet its own average error grows from 4.68 to 12.68 cm/s. The same model misspecification affects all three. The comparison changes both parameterization and inference method, so it cannot isolate the effect of linearization alone.

## Reproduce the study

Tested with Julia 1.10.10 (standard library only), a C++20 compiler, Eigen 3.4, Python 3.12 and NumPy 2.3.5. Run from the repository root on Linux or WSL with Julia and g++ on PATH and Eigen headers installed. The parent project's virtual environment also works if it has this NumPy version.

```bash
python3 -m venv .venv-glide
.venv-glide/bin/python -m pip install numpy==2.3.5
OPENBLAS_NUM_THREADS=1 .venv-glide/bin/python glide/analyse.py --quick
OPENBLAS_NUM_THREADS=1 .venv-glide/bin/python glide/analyse.py
```

The quick check uses six trials. The full command rebuilds the C++ program, reruns Julia, recomputes 900 records, and compares the numerical results with the embedded replay. Temporary files are cleaned up automatically. Set `JULIA`, `CXX` or `EIGEN_INCLUDE` to override the defaults of `julia`, `g++` and `/usr/include/eigen3`. Use `--refresh` only to regenerate the embedded data in [the standalone HTML](../docs/glide/index.html). Its explanatory text and this table should be reviewed separately if the model changes.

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

- Julia generates separate truth and observation files. Only observations enter the C++ executable. Identical trial IDs share polar parameters, random draws and missing-data masks across scenarios. Xoshiro seed equals 100,000 times stream number plus trial ID. Streams 1–6 represent sink, speed, speed order, air, instrument noise and omissions.
- Tests check the minimum of the polar, 27 central-difference Jacobian components, missing observations, malformed logs, time order, finite values and positive-definite posterior covariances. Python also compares the first and last trial of each condition with an independent batch linear solution that marginalizes the correlated air process. Absolute tolerance is 1e-10 for the two KF coefficients and their covariance.
- The final curve is scored at 32 distinct test speeds from 21.25 through 36.75 m/s in 0.5 m/s increments. RMSE is taken over those speeds per trial, then summarized across trials. These are synthetic reference values from the same polar family. There is no independent flight dataset.
- NIS is the squared innovation divided by its variance, averaged over available observations per trial. NEES is the covariance-normalized squared error in all three state coordinates, averaged over scheduled samples. Trial averages receive equal weight. Reference means of 1 and 3 are diagnostic guides. The coordinate systems differ and time samples are correlated.
- The percentile bootstrap resamples whole paired trials 4,000 times (NumPy seed 20261222). Its intervals describe Monte Carlo uncertainty within these assumptions. They are pointwise, without multiplicity adjustment.
- Known airspeed, quasi-steady legs and a fixed polar are simplifications. No stall, speed-transition dynamics, instrument lag or real-world calibration is modeled. This is a numerical study only.

## Background reading

- NASA Glenn on the [drag equation](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/drag-equation/) and [induced drag](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/induced-drag-coefficient/).
- [Optimal Paths in Gliding Flight](https://vtechworks.lib.vt.edu/handle/10919/52783), Virginia Tech, for the glide polar and minimum sink.
- Särkkä and Svensson, [Bayesian Filtering and Smoothing, 2nd edition](https://users.aalto.fi/~ssarkka/pub/bfs_book_2023_online.pdf), sections 7.2 and 8.8.
