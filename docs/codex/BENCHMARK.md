# Invoice benchmark protocol

Use [Hyperbots Synthetic Invoice Extraction](https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-extraction) to compare text extraction methods under identical inputs. Its English synthetic invoices include text, all eight requested header fields and detailed line items. The [pinned snapshot](../../research/tests/fixtures/README.md) runs offline. The scores below use our own rules.

## Evaluation order

| Split | Documents | Line items | Use |
| --- | ---: | ---: | --- |
| `dev` | 40 | 176 | Develop prompts and verification checks using IDs 0001–0040 |
| `review` | 4 | 4 | Check local review policy on original edge cases |
| `holdout` | 160 | 761 | Evaluate a frozen candidate on IDs 0041–0200 |

These are project splits of the published test data plus local review cases. Each Hyperbots split covers five layouts and six currencies. Both splits share templates, so holdout scores measure performance within this generator. Keep holdout predictions out of prompt selection. Record the code version, route, model, prompt version, cost, latency and date with each comparison.

The four local cases cover a valid zero-tax invoice, a conflicting printed total, an absent invoice number beside a purchase order, and an ambiguous date. Preserve the printed total, return explicit nulls for unknown fields, and flag the last three for review. Hyperbots supplies consistent arithmetic and lacks review labels.

## Reproduce a score

Run `make setup` and `make test-research`. Export reference-free inputs with `make -s benchmark-inputs SPLIT=review`. Save your predictions as a JSON object keyed by document ID and run `make -s benchmark SPLIT=review PREDICTIONS=predictions.json`. The scorer checks header accuracy, complete line-item precision and recall, exact documents, and review decisions. The tests also verify fixture hashes and deliberately introduce errors to check the scorer.
