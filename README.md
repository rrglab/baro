# BARO

Turn observed signals into traceable, deterministic pipeline receipts. Compare measured values against explicit, versioned baselines and distinguish deviation from insufficient evidence.

## Start here

```sh
git clone https://github.com/rrglab/baro.git
cd baro
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
python examples/pipeline_protocol_demo.py
```

Python 3.11+. No runtime dependencies for the default pipeline. Tracing is disabled unless a caller explicitly supplies a tracer. The score and source data are supplied by the caller; receipts verify integrity, not the truth or causal significance of observations. This is not a forecasting or action-authorization system.

**AI agent?** Read [AGENTS.md](AGENTS.md). MIT license.
