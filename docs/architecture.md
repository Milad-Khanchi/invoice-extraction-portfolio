# How an invoice reaches a decision

The API and batch CLI use the same extraction function. Each page contributes native PDF text or OCR text. A text model proposes the fields and line items. Local checks compare those values with the page evidence and recompute the arithmetic before deciding whether to accept, attempt an image repair, or flag the result. [Pipeline implementation](../backend/src/invoices/pipeline.py)

```mermaid
flowchart TD
    A[PDF or image] --> B[Native text or OCR by page]
    B --> C[Text model proposes invoice fields]
    C --> D[Check evidence, amounts and completeness]
    D -->|Sufficient evidence| E[Accept]
    D -->|Conflicting evidence| F[Human review]
    D -->|Repairable uncertainty and image available| G[One vision attempt]
    G -->|Valid patch| H[Repeat local checks]
    H --> E
    H --> F
    G -->|Timeout or unsafe patch| F
```

## Why a score of 100 can still mean review

The weighted score summarizes field evidence, arithmetic, line items, OCR confidence and completeness. A conflict takes precedence. For example, a document can support every proposed field while also displaying a second invoice number. Choosing between those numbers needs human judgment. The score is a routing input, not a calibrated probability of correctness. [Routing policy](../backend/src/invoices/routing.py)

After `make setup`, run `make explain-routing` to replay the development cases against the current policy. The command supplies synthetic text, a proposed extraction and an available-image flag. It performs no inference. Four cases illustrate the decision boundary. [Case definitions](../backend/tests/calibration_cases.py)

| Case | Score | Decision | Reason |
| --- | ---: | --- | --- |
| Consistent invoice with a payment footer | 100.00 | Accept | The fields reconcile and the footer introduces no conflict. |
| Second invoice number in the footer | 100.00 | Human review | Two invoice numbers conflict even though one matches the candidate. |
| Visible due date omitted from the candidate | 94.68 | Selective vision | A specific missing field can be checked against the image. |
| Visible table omitted from the candidate | 55.56 | Full vision | Missing rows leave too much of the proposed extraction unsupported. |

## What the model evaluation established

In a frozen run with Gemini 3.1 Flash Lite on 160 held-out synthetic texts, 154 invoices matched the reference exactly and were accepted. All six remaining invoices went to review. Their ten header discrepancies involved invoice or due dates. All 761 reference line items matched. Reported model charges totaled USD 0.115482 and p95 elapsed time was 1.657 seconds.

These historical measurements cover text inference and verification on templates shared with development. The inputs bypassed OCR and had no images for vision repair. Measuring recovery on blurry scans requires a separate labeled image set. The offline replay above exercises routing logic only. [Dataset, splits and scoring](codex/BENCHMARK.md)

## What happens if a saved upload is retried

The backend claims the idempotency key with the file digest before paid inference. Replaying a completed request with the same key and bytes returns the stored result. Reusing the key with different bytes returns a conflict. A new key starts a separate request. If the first process fails after a provider call and before the database commit, a retry can incur another charge.

On success, the database transaction records the extraction and its attempts together. Original file storage is a separate write. If persistence fails, the service attempts to remove the object it wrote. Run `make test-db` to exercise replay, concurrent claims, tenant boundaries and rollback against disposable PostgreSQL. [Upload implementation](../backend/src/invoices/services/uploads.py) · [Saved upload tests](../backend/integration_tests/test_saved_upload.py)
