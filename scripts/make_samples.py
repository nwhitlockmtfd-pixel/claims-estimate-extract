"""Write the synthetic sample PDFs into samples/.

    python scripts/make_samples.py [output_folder]
"""
from __future__ import annotations

import sys
import textwrap
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).parent))
import sample_data as data  # noqa: E402

COLUMNS = [(40, "#"), (60, "DESCRIPTION"), (300, "QTY"), (345, "UNIT"), (380, "PRICE"), (425, "TAX"), (465, "RCV"), (515, "DEPREC."), (565, "ACV")]


def money(value: str | Decimal) -> str:
    return f"{Decimal(value):,.2f}"


def make_estimate(path: Path) -> None:
    pdf = canvas.Canvas(str(path), pagesize=letter)
    pdf.setTitle("Sample estimate (synthetic)")
    rows = data.lines()
    for page in (1, 2):
        y = 750
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(40, y, data.HEADER["carrier"])
        pdf.setFont("Helvetica", 8)
        pdf.drawRightString(590, y, "SAMPLE ESTIMATE. Synthetic data, not a real claim.")
        y -= 18
        if page == 1:
            for label, key in [("Insured", "insured_name"), ("Claim Number", "claim_number"), ("Policy Number", "policy_number"),
                               ("Date of Loss", "date_of_loss"), ("Type of Loss", "type_of_loss"), ("Price List", "price_list")]:
                pdf.drawString(40, y, f"{label}: {data.HEADER[key]}")
                y -= 12
            y -= 8
        section = None
        for row in [r for r in rows if r["page"] == page]:
            if row["section"] != section:
                section = row["section"]
                y -= 6
                pdf.setFont("Helvetica-Bold", 9)
                pdf.drawString(40, y, section)
                y -= 14
                pdf.setFont("Helvetica-Bold", 7)
                for x, label in COLUMNS:
                    pdf.drawString(x, y, label) if x < 300 else pdf.drawRightString(x + 25, y, label)
                y -= 12
            pdf.setFont("Helvetica", 7)
            pdf.drawString(40, y, f"{row['line_number']}.")
            pdf.drawString(60, y, row["description"])
            values = [row["quantity"], row["unit"], money(row["unit_price"]), money(row["tax"]), money(row["rcv"]),
                      money(row["depreciation"]), money(row["acv"])]
            for (x, _), value in zip(COLUMNS[2:], values):
                pdf.drawRightString(x + 25, y, value)
            y -= 13
        if page == 2:
            totals = data.totals()
            y -= 14
            pdf.setFont("Helvetica-Bold", 9)
            pdf.drawString(40, y, "Summary for Dwelling")
            y -= 14
            pdf.setFont("Helvetica", 8)
            for label, key in [("Replacement Cost Value", "rcv_total"), ("Less Depreciation", "depreciation_total"),
                               ("Actual Cash Value", "acv_total"), ("Less Deductible", "deductible"), ("Net Claim", "net_claim")]:
                pdf.drawString(40, y, label)
                pdf.drawRightString(300, y, money(totals[key]))
                y -= 12
        pdf.setFont("Helvetica", 7)
        pdf.drawString(40, 30, f"Page: {page}")
        pdf.showPage()
    pdf.save()


def make_policy(path: Path) -> None:
    pdf = canvas.Canvas(str(path), pagesize=letter)
    pdf.setTitle("Sample policy language (synthetic)")
    for banner, paragraphs in data.POLICY_PAGES:
        y = 750
        pdf.setFont("Helvetica-Oblique", 8)
        pdf.drawString(50, y, banner)
        y -= 24
        for paragraph in paragraphs:
            heading = paragraph.startswith("SECTION")
            pdf.setFont("Helvetica-Bold" if heading else "Helvetica", 10)
            for line in textwrap.wrap(paragraph, 92):
                pdf.drawString(50, y, line)
                y -= 13
            y -= 6
        pdf.showPage()
    pdf.save()


def main(folder: str = "samples") -> None:
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    make_estimate(out / "sample_estimate.pdf")
    make_policy(out / "sample_policy.pdf")
    print(f"wrote {out / 'sample_estimate.pdf'} and {out / 'sample_policy.pdf'}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
