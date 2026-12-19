# AEGIS-LINK · Legacy Streamlit visualization

For the reproducible position-error comparison, open the [browser experiment](https://pier-car.github.io/aegis-link/). For passive infrared observations, see the [native recording notebook](../analysis.ipynb).

## Scope

This older application runs a separate Python simulation on a Streamlit server. It uses Euler–Maruyama integration and a simplified infrared illustration. It does not read the native ZeroMQ streams. Charts and CSV exports describe this Python run only.

## Important limits

- The filter reads noisy synthetic position and velocity. The IR dots represent separate generated observations. No active radar or radar–infrared fusion is implemented.
- The legacy app uses one random generator across the simulation and IR branches. Changing IR settings can consume a different number of draws, changing subsequent simulated motion and measurement noise. Keeping the same seed is insufficient for a controlled comparison across these settings.
- The displayed position RMSE uses the complete run, including initialization. The final ground sample may reuse an earlier estimate. The exported trajectory is downsampled.
- After changing parameters, run the simulation again before reading the plots. Some annotations use the current sidebar settings. The browser results in the main README were calculated independently.

## Local viewing

With an active Python virtual environment, run these commands from the repository root.

```bash
python -m pip install -r webapp/requirements.txt
python -m streamlit run webapp/app.py
```

Open the local address printed by Streamlit. The [main README](../README.md) describes the reference implementations and verification steps.
