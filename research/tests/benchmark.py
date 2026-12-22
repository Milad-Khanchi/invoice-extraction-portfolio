"""Offline text benchmark. Only export document IDs and text to extractors."""

import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import re

FIXTURES = Path(__file__).parent / "fixtures"
HEADERS = (
    "vendor_name", "invoice_number", "invoice_date", "due_date",
    "currency", "subtotal", "tax_amount", "total_amount",
)
NUMBERS = {"subtotal", "tax_amount", "total_amount", "quantity", "unit_price", "total"}
ITEM_FIELDS = ("description", "quantity", "unit_price", "total")
SPLITS = ("dev", "holdout", "review")


def cases(split):
    if split == "review":
        return json.loads((FIXTURES / "review.json").read_text(encoding="utf-8"))

    if split not in {"dev", "holdout"}:
        raise ValueError("Unknown benchmark split")
    selected = []
    with (FIXTURES / "hyperbots.jsonl").open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            row_split = "dev" if row["id"] <= "syn-inv-0040" else "holdout"
            if row_split != split:
                continue
            labels = row["labels"]
            fields = labels["entities"]
            expected = {
                key: fields["date" if key == "invoice_date" else key] for key in HEADERS
            }
            expected["line_items"] = labels["line_items"]
            selected.append({"id": row["id"], "text": row["ocr_text"], "expected": expected})
    return selected


def inputs(records):
    return {row["id"]: row["text"] for row in records}


def normalize(key, value):
    if key in NUMBERS:
        # Only remove commas that actually group thousands.
        number = str(value).strip()
        pattern = r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?"
        if not re.fullmatch(pattern, number):
            raise ValueError(f"Invalid numeric value for {key}")
        return Decimal(number.replace(",", ""))
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid text for {key}")
    if key in {"description", "vendor_name"}:
        return " ".join(value.casefold().split())
    return value.strip()


def matches(key, expected, predicted):
    if key not in predicted:
        return False
    if expected is None:
        return predicted[key] is None
    reference = normalize(key, expected)
    try:
        return normalize(key, predicted[key]) == reference
    except ValueError:
        return False


def items(rows):
    """Match complete rows as a multiset so duplicates count exactly once each."""
    if not isinstance(rows, list):
        raise ValueError("line_items must be an array")
    result = Counter()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each line item must be an object")
        try:
            item = tuple(normalize(key, row.get(key)) for key in ITEM_FIELDS)
        except ValueError:
            item = None  # An incomplete prediction still counts toward precision.
        result[item] += 1
    return result


def score(records, predictions):
    ids = {row["id"] for row in records}
    if not ids or len(ids) != len(records):
        raise ValueError("Empty benchmark or duplicate case IDs")
    if not isinstance(predictions, dict) or predictions.keys() != ids:
        raise ValueError("Predictions must contain exactly the IDs in this split")

    correct = dict.fromkeys(HEADERS, 0)
    matched = predicted_count = expected_count = 0
    errors = {}
    review = {"missed": 0, "unnecessary": 0, "missing_decision": 0}
    for row in records:
        reference = row["expected"]
        predicted = predictions[row["id"]]
        if not isinstance(predicted, dict):
            raise ValueError("Each prediction must be an object")
        missed = []
        for field in HEADERS:
            if matches(field, reference[field], predicted):
                correct[field] += 1
            else:
                missed.append(field)

        gold = items(reference["line_items"])
        actual = items(predicted.get("line_items", []))
        matched += sum((gold & actual).values())
        expected_count += sum(gold.values())
        predicted_count += sum(actual.values())
        if gold != actual:
            missed.append("line_items")

        if "needs_review" in reference:
            decision = predicted.get("needs_review")
            if decision is not reference["needs_review"]:
                missed.append("needs_review")
                if not isinstance(decision, bool):
                    review["missing_decision"] += 1
                elif decision:
                    review["unnecessary"] += 1
                else:
                    review["missed"] += 1
        if missed:
            errors[row["id"]] = missed

    return {
        "documents": len(records),
        "exact_documents": len(records) - len(errors),
        "correct_by_field": correct,
        "header_accuracy": sum(correct.values()) / (len(records) * len(HEADERS)),
        "line_items": {
            "matched": matched, "expected": expected_count, "predicted": predicted_count,
            "f1": 2 * matched / (expected_count + predicted_count),
        },
        "review": review if "needs_review" in records[0]["expected"] else None,
        "errors": errors,
    }


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inputs", "score"))
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--predictions", type=Path)
    args = parser.parse_args()
    records = cases(args.split)
    if args.action == "inputs":
        print(json.dumps(inputs(records), ensure_ascii=False, indent=2))
        return
    if not args.predictions:
        parser.error("Provide --predictions with the saved JSON file")
    try:
        predictions = json.loads(
            args.predictions.read_text(encoding="utf-8"),
            object_pairs_hook=unique_keys,
            parse_float=Decimal,
        )
        report = score(records, predictions)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"split": args.split, **report}, indent=2))
    if args.split == "review" and report["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
