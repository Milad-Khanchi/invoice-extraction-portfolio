# Invoice extraction experiments

The prototype under `src/invoices` is isolated from the deployed backend. Use the [benchmark protocol](../docs/codex/BENCHMARK.md) and [fixture provenance](tests/fixtures/README.md) to reproduce the evaluation.

From the repository root, run `make test-research` for offline regression tests. Use `make benchmark-ingestion` to compare text reading and OCR on the pinned public documents. Use `make mlflow-ui` to inspect locally generated experiment runs. The targets `paid-inputs`, `paid-dev-inputs` and `vision-inputs` send data to a provider and can incur charges. The paired scoring targets read the generated caches. Generated results and caches stay local.
