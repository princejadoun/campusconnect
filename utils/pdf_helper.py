"""
PDF Certificate generation utility for CampusConnect.
Generates in-memory ReportLab PDF certificates without writing temporary files.
"""

import io
from datetime import datetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas


def _draw_fitted_centered_text(
    pdf: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    font_name: str,
    initial_size: int,
    min_size: int,
    max_width: float,
) -> None:
    """Draws centered text, stepping down font size if it exceeds max_width."""
    size = initial_size
    while size > min_size and pdf.stringWidth(text, font_name, size) > max_width:
        size -= 1
    pdf.setFont(font_name, size)
    pdf.drawCentredString(x, y, text)


def generate_certificate_pdf(registration) -> io.BytesIO:
    """
    Generates an in-memory PDF participation certificate for an attended registration.

    :param registration: Registration ORM instance with student, event, and cert_code.
    :return: Seeked io.BytesIO stream containing the rendered PDF document.
    :raises ValueError: If registration lacks required student, event, or cert_code data.
    """
    if registration is None or not registration.cert_code:
        raise ValueError("Valid registration with a certificate code is required.")
    if registration.student is None or registration.event is None:
        raise ValueError("Registration must include student and event details.")

    student_name = registration.student.name
    event = registration.event
    event_title = event.title
    event_venue = event.venue
    event_date_str = event.event_date.strftime("%d %B %Y")
    issued_dt = registration.attended_at or event.event_date or datetime.utcnow()
    issued_date_str = issued_dt.strftime("%d %B %Y")
    organizer_name = event.creator.name if getattr(event, "creator", None) else "CampusConnect Coordinator"

    buffer = io.BytesIO()
    page_width, page_height = landscape(A4)
    center_x = page_width / 2.0
    max_text_width = page_width - 2.4 * inch

    pdf = canvas.Canvas(buffer, pagesize=landscape(A4))
    pdf.setTitle(f"CampusConnect Certificate - {student_name}")
    pdf.setAuthor("CampusConnect")

    # Background tint
    pdf.setFillColor(colors.HexColor("#FCFDFF"))
    pdf.rect(0, 0, page_width, page_height, fill=1, stroke=0)

    # Outer navy border and inner gold accent border
    pdf.setStrokeColor(colors.HexColor("#0D47A1"))
    pdf.setLineWidth(4)
    pdf.rect(0.45 * inch, 0.45 * inch, page_width - 0.9 * inch, page_height - 0.9 * inch)

    pdf.setStrokeColor(colors.HexColor("#D4AF37"))
    pdf.setLineWidth(1.5)
    pdf.rect(0.6 * inch, 0.6 * inch, page_width - 1.2 * inch, page_height - 1.2 * inch)

    # Top header banner
    pdf.setFillColor(colors.HexColor("#0D47A1"))
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawCentredString(center_x, page_height - 1.25 * inch, "CAMPUSCONNECT")

    pdf.setFillColor(colors.HexColor("#1F2937"))
    pdf.setFont("Times-Bold", 32)
    pdf.drawCentredString(center_x, page_height - 1.85 * inch, "CERTIFICATE OF PARTICIPATION")

    # Decorative divider rule
    pdf.setStrokeColor(colors.HexColor("#D4AF37"))
    pdf.setLineWidth(2)
    pdf.line(center_x - 2.0 * inch, page_height - 2.05 * inch, center_x + 2.0 * inch, page_height - 2.05 * inch)

    # Recipient presentation
    pdf.setFillColor(colors.HexColor("#4B5563"))
    pdf.setFont("Helvetica", 14)
    pdf.drawCentredString(center_x, page_height - 2.6 * inch, "This is to proudly certify that")

    pdf.setFillColor(colors.HexColor("#0D47A1"))
    _draw_fitted_centered_text(
        pdf,
        student_name,
        center_x,
        page_height - 3.25 * inch,
        "Times-BoldItalic",
        34,
        18,
        max_text_width,
    )

    # Subtle underline beneath student name
    pdf.setStrokeColor(colors.HexColor("#CBD5E1"))
    pdf.setLineWidth(1)
    pdf.line(center_x - 2.5 * inch, page_height - 3.42 * inch, center_x + 2.5 * inch, page_height - 3.42 * inch)

    # Event details
    pdf.setFillColor(colors.HexColor("#4B5563"))
    pdf.setFont("Helvetica", 14)
    pdf.drawCentredString(center_x, page_height - 3.9 * inch, "has actively participated in the campus event")

    pdf.setFillColor(colors.HexColor("#111827"))
    _draw_fitted_centered_text(
        pdf,
        event_title,
        center_x,
        page_height - 4.45 * inch,
        "Helvetica-Bold",
        22,
        13,
        max_text_width,
    )

    pdf.setFillColor(colors.HexColor("#4B5563"))
    pdf.setFont("Helvetica", 12)
    _draw_fitted_centered_text(
        pdf,
        f"Held on {event_date_str} at {event_venue}",
        center_x,
        page_height - 4.88 * inch,
        "Helvetica",
        12,
        9,
        max_text_width,
    )

    # Footer metadata & verification block
    footer_y = 1.25 * inch
    left_x = 1.15 * inch
    right_x = page_width - 1.15 * inch

    pdf.setStrokeColor(colors.HexColor("#94A3B8"))
    pdf.setLineWidth(0.8)
    pdf.line(left_x, footer_y + 0.35 * inch, left_x + 2.5 * inch, footer_y + 0.35 * inch)
    pdf.line(right_x - 2.5 * inch, footer_y + 0.35 * inch, right_x, footer_y + 0.35 * inch)

    pdf.setFillColor(colors.HexColor("#111827"))
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left_x, footer_y + 0.14 * inch, organizer_name)
    pdf.setFillColor(colors.HexColor("#6B7280"))
    pdf.setFont("Helvetica", 9)
    pdf.drawString(left_x, footer_y - 0.04 * inch, f"Event Organizer  |  Issued: {issued_date_str}")

    pdf.setFillColor(colors.HexColor("#0D47A1"))
    pdf.setFont("Courier-Bold", 11)
    pdf.drawRightString(right_x, footer_y + 0.14 * inch, f"ID: {registration.cert_code}")
    pdf.setFillColor(colors.HexColor("#6B7280"))
    pdf.setFont("Helvetica", 9)
    pdf.drawRightString(right_x, footer_y - 0.04 * inch, "Verified via CampusConnect QR Attendance")

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return buffer
