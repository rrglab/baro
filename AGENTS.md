# Agent entry point — baro

`src/` implements baseline comparison and deterministic pipeline receipts; begin with `examples/pipeline_protocol_demo.py`. Read [README.md](README.md) for project scope.

## Verify locally

Use Python 3.11+ from a clean checkout. Run only the fixture commands below; report the exact revision, results and any skips.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
python examples/pipeline_protocol_demo.py
```

## Boundaries

Use synthetic inputs and a versioned baseline. Distinguish a deviation from insufficient evidence. Receipt integrity is not proof that an observation is correct, causal, or actionable.
