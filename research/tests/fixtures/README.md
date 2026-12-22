# Fixture provenance

[Hyperbots Inc., Synthetic Invoice Extraction (2026)](https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-extraction), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The file `hyperbots.jsonl` is an unmodified copy of [data/test.jsonl](https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-extraction/resolve/0fbb5dd9571f5349f2932835a3ca7997d1a2e324/data/test.jsonl), renamed locally. The test code selects fields, renames dates, normalizes amounts and defines project-specific splits.

`review.json` contains original project examples. Keep these results separate from Hyperbots scores. See the [benchmark protocol](../../../docs/codex/BENCHMARK.md).

`raw/` contains five unmodified source documents from [InvoiceParser Pro, Invoice Extraction Benchmark v1](https://github.com/DrewKraken/invoice-extraction-benchmark/tree/835afa049c42b84bb618e54cf3ec2423ccaa48a5), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The manifest preserves the corresponding answer records and SHA-256 hashes. The image-only PDF is a project derivative of the included scan, generated with ImageMagick using lossless ZIP compression. It shares the scan's answer key.
