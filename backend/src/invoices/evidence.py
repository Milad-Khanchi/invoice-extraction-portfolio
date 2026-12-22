"""High-specificity source signals for applicability, identifiers and tax components."""
from decimal import Decimal
import re

ID = re.compile(r"\b(?:invoice|bill)[ \t]*(?:no\b\.?|number\b|#)[ \t]*:?[ \t]*([\w/-]+)", re.I)
NO_DUE = re.compile(
    r"\bno due date(?: (?:is )?(?:specified|stated|provided|given))?(?: (?:on|in) this (?:document|invoice))?(?=[.,;]|$)"
    r"|\bdue date\s*:\s*(?:n/a|none|not specified)(?=[.,;]|$)", re.I)
NO_ITEMS = re.compile(
    r"\b(?:item[- ]level details|line items|itemized details)\b[^.!?]{0,120}"
    r"\bnot (?:reproduced|shown|included|listed|provided) (?:on|in) this invoice\b", re.I)
TABLE = re.compile(
    r"\b(?:qty|quantity|unit price)\b|(?:\d+[.,]\d{2}\b.*){2}|"
    r"^\D+\s+\d+\s+\d+(?:\.\d+)?\s+\d+(?:\.\d+)?$", re.I)
COMPONENT = re.compile(r"^(GST|QST|PST|HST)\b", re.I)
AMOUNT = re.compile(
    r"^(GST|QST|PST|HST|(?:total )?tax|tax total)\b\s*:?\s*"
    r"(?:\(?\d+(?:\.\d+)?%\)?\s*)?(?:CAD\s*)?\$?"
    r"(-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})(?: CAD)?$", re.I)


def identifiers(text):
    for match in ID.finditer(text):
        # Ignore natural-language references such as "quote the invoice number with ...".
        prefix = text[max(0, match.start() - 50):match.start()]
        if (re.search(r"\b(?:include|quote|mention|reference|provide) (?:the |your )?$", prefix, re.I)
                and match[1].casefold() in {"with", "when", "on", "in", "for", "to"}):
            continue
        yield match[1]


def omitted_items(lines):
    # Match wrapped statements within a page, retaining the actual supporting excerpt.
    for i, (page, line) in enumerate(lines):
        excerpt = line
        for next_page, continuation in lines[i+1:i+3]:
            if next_page != page:
                break
            excerpt += " " + continuation
        match = NO_ITEMS.search(excerpt)
        if match:
            return page, match[0]
    return None


def split_tax(lines):
    """Return None without a split, an empty tuple on conflict, or the sum and evidence."""
    parts = [(page, line) for page, line in lines if COMPONENT.match(line)]
    if len(parts) < 2:
        return None
    values = {}
    for page, line in parts:
        match = AMOUNT.fullmatch(line)
        if not match or match[1].upper() in values:
            return ()
        values[match[1].upper()] = Decimal(match[2].replace(",", ""))
    total = sum(values.values())
    for _, line in lines:
        if re.match(r"^(?:total )?tax\b", line, re.I):
            summary = AMOUNT.fullmatch(line)
            if not summary or Decimal(summary[2].replace(",", "")) != total:
                return ()
    return total, parts
