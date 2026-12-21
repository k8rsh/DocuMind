"""Generate small fictional PDFs for a repeatable DocuMind walkthrough."""
from pathlib import Path
import pymupdf

OUT = Path(__file__).resolve().parent / "sample_docs"

DOCUMENTS = {
    "people_guide.pdf": [
        ("People Guide", "Eligible employees may work remotely up to two days each week after their manager approves the arrangement. Full-time staff receive twenty business days of annual leave each calendar year. Submit a leave request at least five business days before departure. Contractors follow the leave terms in their individual agreements; this guide does not specify a standard contractor annual-leave allowance."),
        ("Family leave and equipment", "The primary caregiver receives sixteen weeks of paid parental leave; the secondary caregiver receives six weeks. A home-office equipment stipend of 350 US dollars is available once every three years with manager approval."),
    ],
    "incident_playbook.pdf": [
        ("Incident response", "For a priority-one outage, the incident commander acknowledges the alert within fifteen minutes. The communications lead posts a status update at least every thirty minutes until restoration. When an access token is exposed, revoke it immediately, rotate dependent credentials, notify security on-call within ten minutes, and preserve audit logs."),
        ("Recovery objectives", "Production database snapshots run hourly. The recovery point objective is one hour and the recovery time objective is four hours. Staging database recovery targets do not apply to production."),
    ],
    "travel_standard.pdf": [
        ("Air and ground travel", "Economy airfare is the default. Premium economy may be booked for scheduled flights longer than six hours with director approval. Compact rental cars are standard; a larger class is allowed when at least three employees travel together or accessibility needs require it."),
        ("Expenses", "Itemized receipts for business expenses above 25 US dollars must be uploaded within five business days. Meal per diem is capped at 65 US dollars per travel day."),
    ],
    "purchasing_rules.pdf": [
        ("Approvals and retention", "A department manager may approve a purchase up to and including 5,000 US dollars. Purchases above 5,000 dollars require finance director approval before a purchase order is issued. Paid invoices and purchase orders are retained for seven years."),
        ("Purchase requests", "Purchase requests identify the business owner, cost center, supplier, total cost, and delivery date. Splitting requests to avoid approval limits is prohibited."),
    ],
}


def create_pdf(path: Path, pages: list[tuple[str, str]]) -> None:
    pdf = pymupdf.open()
    for title, body in pages:
        page = pdf.new_page(width=595, height=842)
        page.insert_text((54, 64), title, fontsize=18, fontname="helv")
        page.insert_textbox(pymupdf.Rect(54, 100, 540, 760), body, fontsize=12, fontname="helv", lineheight=1.5)
    pdf.save(path)
    pdf.close()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for filename, pages in DOCUMENTS.items():
        create_pdf(OUT / filename, pages)
    print(f"Created {len(DOCUMENTS)} sample PDFs in {OUT}")


if __name__ == "__main__":
    main()
