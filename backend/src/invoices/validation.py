"""Source support and arithmetic checks for invoice candidates."""
from datetime import date, datetime
from decimal import Decimal, localcontext
import re

from .evidence import NO_DUE, TABLE, identifiers, omitted_items, split_tax
from .extraction import Invoice
from .routing import route, score_evidence

DATE = (r"\b(?:\d{4}-\d\d-\d\d|\d{1,2}/\d{1,2}/\d{4}|"
        r"\d{1,2} [A-Za-z]+ \d{4}|[A-Za-z]+ \d{1,2}, \d{4})\b")
LABELS = {
    "subtotal": r"sub[ -]?total",
    "tax_amount": r"(?:sales tax|tax|vat|gst(?:/hst)?|hst)",
    "total_amount": r"(?:(?:grand |invoice )?total(?: due)?)",
}
DUE_AMOUNT = r"\b(?:amount|balance) due\b"
SYMBOLS = {"CA$": "CAD", "C$": "CAD", "A$": "AUD", "AU$": "AUD",
           "US$": "USD", "£": "GBP", "€": "EUR", "₹": "INR"}


def currency(text):
    codes = set(re.findall(r"\b(?:USD|CAD|GBP|EUR|ZAR|AUD|INR)\b", text))
    codes.update(code for symbol, code in SYMBOLS.items()
                 if re.search(r"(?<![A-Za-z])" + re.escape(symbol), text))
    if re.search(r"\bR\d", text) and ".co.za" in text:
        codes.add("ZAR")
    seller = re.split(r"\bbill to\b", text, maxsplit=1, flags=re.I)[0]
    if re.search(r"(?<![A-Za-z])\$", text) and re.search(r", [A-Z]{2} \d{5}\b", seller):
        codes.add("USD")
    return next(iter(codes)) if len(codes) == 1 else None


def date_order(text, code):
    orders = set()
    for first, second in re.findall(r"\b(\d{1,2})/(\d{1,2})/\d{4}\b", text):
        if int(first) > 12:
            orders.add("day")
        if int(second) > 12:
            orders.add("month")
    if orders:
        return next(iter(orders)) if len(orders) == 1 else None
    seller = re.split(r"\bbill to\b", text, maxsplit=1, flags=re.I)[0]
    if code == "USD" and re.search(r", [A-Z]{2} \d{5}\b", seller):
        return "month"
    if code in {"GBP", "ZAR"} and re.search(r"\.co\.(?:uk|za)\b|\bUK\b", seller):
        return "day"
    return None


def parse_date(raw, order):
    formats = ["%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y"]
    if "/" in raw:
        a, b, _ = map(int, raw.split("/"))
        if order == "month":
            formats.append("%m/%d/%Y")
        elif order == "day" or a == b:
            formats.append("%d/%m/%Y")
    for fmt in formats:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def field_dates(line, key):
    for match in re.finditer(DATE, line):
        prefix = line[:match.start()]
        due = bool(re.search(r"\bdue(?: date)?\s*:?\s*$", prefix, re.I))
        if due == (key == "due_date"):
            yield match[0]


def supports(line, key, value, code, order=None):
    if key == "currency":
        return value == code and (value in line or currency(line) == code
                                  or (code == "USD" and "$" in line)
                                  or (code == "ZAR" and re.search(r"\bR\d", line)))
    if isinstance(value, date):
        return any(parse_date(raw, order) == value for raw in field_dates(line, key))
    if isinstance(value, Decimal):
        if key in LABELS:
            label = re.search(rf"\b{LABELS[key]}\b", line, re.I)
            if not label or (key == "total_amount" and re.search(r"\bsub[ -]?total\b", line, re.I)):
                return False
            line = line[label.end():]
        raw = format(value, "f")
        if "." in raw:
            raw = raw.rstrip("0").rstrip(".")
        formats = {raw, format(Decimal(raw), ",f"), format(Decimal(raw), ",f").replace(",", " ")}
        suffix = "0*" if "." in raw else r"(?:\.0+)?"
        if key in LABELS:
            suffix += r"\s*(?:[A-Z]{3})?\s*$"
            line = re.sub(r"(?<=\d) (?=\d{3}(?:[ .]|$))", "", line)
        return any(re.search(r"(?<![\d.,-])" + re.escape(v) + suffix + r"(?![\d.,%])", line)
                   for v in formats)
    pattern = r"(?<!\w)" + re.escape(" ".join(value.split())) + r"(?!\w)"
    flags = 0 if key == "invoice_number" else re.I
    for match in re.finditer(pattern, line, flags):
        # A matching substring can belong to another field or omit a pack size.
        if key == "invoice_number" and re.search(
            r"\b(?:purchase\s+order|p\.?o\.?)\s*(?:number|no\.?)?[\s:#-]*$",
            line[:match.start()], re.I
        ):
            continue
        if key == "description" and re.match(r"\s*\([^)]*\)", line[match.end():]):
            continue
        return True
    return False


def verify(invoice: Invoice, text: str, pages: int, methods: list[str], *,
           ocr_confidence=None, image_available=False, fallback_used=False):
    if pages < 1 or len(methods) != pages:
        raise ValueError("Expected a positive page count")
    sources = text.rstrip("\f").split("\f")
    lines = [(i, " ".join(line.replace("|", " ").split()))
             for i, source in enumerate(sources, 1) for line in source.splitlines() if line.strip()]
    code = currency(text)
    order = date_order(text, code)
    fields, evidence, checks, reasons = {}, {}, {}, []
    conflicts = []
    ids = set(identifiers(text))
    excluded = []
    tax = split_tax(lines)
    allow_due = not re.search(
        r"\b(?:deposit|payment received|amount paid|previous balance|credit applied|"
        r"prepayment|paid to date|prior balance)\b", text, re.I
    ) and not any(re.search(r"^(?:grand |invoice )?total\b.*\d", line, re.I) for _, line in lines)

    def flag(reason, paths, message):
        reasons.append({"code": reason, "fields": paths, "explanation": message})

    def link(path, key, value, candidates):
        fields[path] = 0
        if value is None:
            flag("missing", [path], "Required value is missing.")
            return
        for page, line in candidates:
            if (key == "total_amount" and allow_due and re.search(DUE_AMOUNT, line, re.I)
                    and supports(re.sub(DUE_AMOUNT, "Total", line, flags=re.I), key, value, code)):
                fields[path] = 50
                evidence[path] = [{"page": page, "excerpt": line, "method": methods[page - 1]}]
                return
            if supports(line, key, value, code, order):
                fields[path] = 100
                evidence[path] = [{"page": page, "excerpt": line, "method": methods[page - 1]}]
                return
        flag("unsupported", [path], "Could not verify the value in the source.")

    def check(name, paths, values, predicate):
        if any(v is None for v in values):
            checks[name] = "blocked"
        elif predicate(*values):
            checks[name] = "pass"
        else:
            checks[name] = "fail"
            flag(name, paths, "The printed values do not reconcile.")

    def exclude(key, source, replacement):
        nonlocal invoice
        page, line = source
        evidence[key] = [{"page": page, "excerpt": line, "method": methods[page - 1]}]
        excluded.append(key)
        invoice = invoice.model_copy(update={key: replacement})

    due = next(((page, line) for page, line in lines if NO_DUE.search(line)), None)
    if due:
        if any(re.search(r"\bdue(?: date)?\s*:?\s*\d", line, re.I) for _, line in lines) or any(
                raw for _, line in lines for raw in field_dates(line, "due_date")):
            conflicts.append("date_conflict")
            flag("date_conflict", ["due_date"], "Printed due date contradicts an absence statement.")
        else:
            exclude("due_date", due, None)
    omission = omitted_items(lines)
    if omission:
        visible_row = any(
            item.description and item.total is not None
            and supports(line, "description", item.description, code)
            and supports(line, "total", item.total, code)
            for item in invoice.line_items for _, line in lines
        )
        if visible_row or any(TABLE.search(line) for _, line in lines):
            conflicts.append("table_conflict")
            flag("table_conflict", ["line_items"], "Table evidence contradicts an absence statement.")
        else:
            exclude("line_items", omission, [])

    if len(ids) > 1 or (ids and invoice.invoice_number and invoice.invoice_number not in ids):
        conflicts.append("identifier_conflict")
        flag("identifier_conflict", ["invoice_number"], "Explicit invoice identifiers disagree.")

    coverage = 100 * sum(bool(s.strip()) for s in sources[:pages]) / pages
    if coverage < 100:
        flag("page_missing", [], "One or more expected pages lack text.")
    for key, value in invoice.model_dump(exclude={"line_items"}).items():
        if key in excluded:
            continue
        if key == "tax_amount" and tax is not None:
            if not tax:
                fields[key] = 0
                conflicts.append("tax_conflict")
                flag("tax_conflict", [key], "Tax components are ambiguous or disagree with printed tax.")
            elif tax[0] == value:
                fields[key] = 100
                evidence[key] = [{"page": page, "excerpt": line, "method": methods[page - 1]}
                                 for page, line in tax[1]]
            else:
                fields[key] = 0
                flag("missing" if value is None else "unsupported", [key],
                     "Tax amount must match the sum of printed components.")
            continue
        if key in {"invoice_date", "due_date"}:
            dates = [(page, line, parse_date(raw, order)) for page, line in lines
                     for raw in field_dates(line, key)]
            if key == "due_date" and value is None and not dates and not re.search(
                    r"\bdue date\b|^\s*(?:payment )?due:", text, re.I | re.M):
                continue
            ambiguous = [row for row in dates if row[2] is None]
            if ambiguous:
                page, line, _ = ambiguous[0]
                fields[key] = 50
                evidence[key] = [{"page": page, "excerpt": line, "method": methods[page - 1]}]
                conflicts.append("ambiguous_date")
                flag("ambiguous_date", [key], "Cannot resolve the source date unambiguously.")
                continue
            if len({row[2] for row in dates}) > 1:
                if all(re.search(r"\b(?:issued|date|due)\b", line, re.I) for _, line, _ in dates):
                    conflicts.append("date_conflict")
                flag("date_conflict", [key], "Multiple source dates need disambiguation.")
        link(key, key, value, lines)
    if invoice.due_date and invoice.invoice_date and invoice.due_date < invoice.invoice_date:
        conflicts.append("date_order")
        flag("date_order", ["invoice_date", "due_date"], "Due date precedes issue date.")

    remaining = lines.copy()
    cells = []
    with localcontext() as context:
        context.prec = 48
        for i, item in enumerate(invoice.line_items):
            prefix = f"line_items[{i}]."
            rows = [r for r in remaining if item.description and
                    supports(r[1], "description", item.description, code)]
            values = item.model_dump()
            if rows:
                best = max(rows, key=lambda r: sum(bool(supports(r[1], k, v, code))
                                                   for k, v in values.items() if v is not None))
                remaining.remove(best)
                rows = [best]
            for key, value in values.items():
                link(prefix + key, key, value, rows)
                cells.append(fields[prefix + key])
            check(f"row_{i}_mismatch", [prefix + k for k in values],
                  [item.quantity, item.unit_price, item.total], lambda q, p, t: q * p == t)
        if not cells and not omission:
            flag("no_rows", ["line_items"], "No line items recovered.")
        if "line_items" not in excluded:
            check("subtotal_mismatch", ["line_items", "subtotal"],
                  [invoice.subtotal] + ([i.total for i in invoice.line_items] or [None]),
                  lambda subtotal, *amounts: sum(amounts) == subtotal)
        check("total_mismatch", ["subtotal", "tax_amount", "total_amount"],
              [invoice.subtotal, invoice.tax_amount, invoice.total_amount], lambda s, t, a: s + t == a)
    if checks["total_mismatch"] == "fail" and all(
            fields[k] > 0 for k in ("subtotal", "tax_amount", "total_amount")):
        conflicts.append("total_mismatch")
    if checks.get("subtotal_mismatch") == "fail" and fields["subtotal"] and cells and all(cells):
        conflicts.append("subtotal_mismatch")
    for i in range(len(invoice.line_items)):
        name = f"row_{i}_mismatch"
        if checks[name] == "fail" and all(cells[4*i:4*i+4]):
            conflicts.append(name)

    scores = score_evidence(fields, checks, coverage, ocr_confidence,
                            sum(r["code"] == "missing" for r in reasons),
                            items_applicable="line_items" not in excluded)
    scores["not_applicable"] = excluded
    routing = route(scores["overall"], [r["code"] for r in reasons], conflicts,
                    image_available=image_available, fallback_used=fallback_used)
    if routing["decision"] != "accept" and not reasons:
        flag("low_score", [], "Verification score fell below the acceptance threshold.")
    result = invoice.model_dump(mode="json")
    for reason in reasons:
        if reason["code"] == "ambiguous_date":
            result[reason["fields"][0]] = None
    return dict(result, schema_version="1.0", evidence=evidence, review_reasons=reasons,
                needs_review=routing["decision"] != "accept", scores=scores, routing=routing)
