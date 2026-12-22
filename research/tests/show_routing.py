"""Replay labeled development controls through the application's verification policy."""
from calibration_cases import controls
from invoices.extraction import Invoice
from invoices.validation import verify


def main():
    print(f"{'Case':24} {'Score':>6}  Decision")
    for name, text, fields, _ in controls():
        result = verify(Invoice.model_validate(fields), text, 1, ["pdf_text"], image_available=True)
        print(f"{name:24} {result['scores']['overall']:6.2f}  {result['routing']['decision']}")


if __name__ == "__main__":
    main()
