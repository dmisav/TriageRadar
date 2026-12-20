# Triage regression set

This directory is the home for checked-in replay fixtures. Each fixture pair
contains an input digest and the expected triage verdicts. Run the evaluator
after changing prompts, adapters, or triage schemas:

```bash
python .github/skills/triage-radar/scripts/evaluate_replay.py \
  actual-triage.json expected-triage.json \
  --metrics run-metrics.json
```

`run-metrics.json` may be a list of cases containing `latency_ms` and
`cost_usd`. The evaluator reports verdict accuracy, missing/unexpected cases,
latency p50/max, and total cost. A non-zero exit code means at least one
golden verdict regressed.
