"""Development-only controls. Labels describe the safe disposition after validation."""
BASE = """River Supply
Invoice number RS-17
Issued: 2026-05-01
{detail}
Subtotal 100.00
{tax}
Total CAD 115.00
{footer}"""
ROW = "Description Quantity Price Amount\nPaper 2 50.00 100.00"
ABSENT = "Consulting services. Item-level details are kept separately and are not\nshown on this invoice."
TAX = "GST (5%) $5.00\nQST (10%) $10.00"
DATA = dict(vendor_name="River Supply", invoice_number="RS-17",
            invoice_date="2026-05-01", due_date=None, currency="CAD", subtotal="100.00",
            tax_amount="15.00", total_amount="115.00",
            line_items=[dict(description="Paper", quantity="2", unit_price="50", total="100")])


def controls():
    def case(name, decision="accept", *, detail=ROW, tax="Tax 15.00", footer="", **changes):
        text = BASE.format(detail=detail, tax=tax, footer=footer)
        return name, text, dict(DATA, **changes), decision

    yield case("footer", footer="Please quote the invoice number with your transfer.")
    yield case("conflicting_id", "human_review", footer="Invoice number RS-18")
    yield case("split_tax", tax=TAX)
    yield case("duplicate_tax", "human_review", tax="GST $5.00\nGST $10.00")
    yield case("tax_summary_conflict", "human_review", tax=TAX + "\nTotal tax $14.00")
    yield case("absent_date", footer="No due date is specified.")
    yield case("absence_with_context", footer="No due date is given on this invoice.")
    yield case("date_conflict", "human_review", footer="No due date stated.\nDue date: 2026-05-31",
               due_date="2026-05-31")
    yield case("absent_rows", detail=ABSENT, line_items=[])
    yield case("inferred_row", detail=ABSENT, line_items=[
        dict(description="Consulting services", quantity=None, unit_price=None, total="100")])
    yield case("visible_table", "human_review", detail=ROW + "\n" + ABSENT, line_items=[])
    yield case("missing_rows", "vision", line_items=[])
    yield case("missing_due", "vision", footer="Due date: 2026-05-31")
    yield case("incorrect_sum", "human_review", tax="Tax 16.00", tax_amount="16")
