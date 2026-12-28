"""
Automated PDF Certificate routes for CampusConnect.
Handles student certificate eligibility checks, in-memory PDF downloads,
and certificate code verification.
"""

from flask import Blueprint, abort, render_template, request, send_file
from flask_login import current_user, login_required

from models import Registration, db
from utils.pdf_helper import generate_certificate_pdf

certificates_bp = Blueprint("certificates", __name__, url_prefix="/certificates")


@certificates_bp.route("/", methods=["GET"])
@certificates_bp.route("/my-certificates", methods=["GET"])
@login_required
def my_certificates():
    """
    Displays all event registrations for the current user along with
    certificate download status (unlocked once attendance is verified).
    """
    registrations = (
        Registration.query.filter_by(user_id=current_user.id)
        .order_by(Registration.registered_at.desc())
        .all()
    )
    earned_count = sum(1 for reg in registrations if reg.attended)

    return render_template(
        "certificates/my_certificates.html",
        registrations=registrations,
        earned_count=earned_count,
    )


@certificates_bp.route("/download/<int:reg_id>", methods=["GET"])
@login_required
def download_certificate(reg_id: int):
    """
    Streams an in-memory PDF certificate for a registration.

    Security rules:
    - Only the owning student or an administrator may access the registration.
    - Returns 403 Forbidden unless registration.attended is True.
    """
    registration = db.get_or_404(Registration, reg_id)

    if not current_user.is_admin() and registration.user_id != current_user.id:
        abort(403)

    if not registration.attended:
        abort(403)

    pdf_stream = generate_certificate_pdf(registration)
    return send_file(
        pdf_stream,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"CampusConnect_Certificate_{registration.cert_code}.pdf",
    )


@certificates_bp.route("/verify", methods=["GET"])
@certificates_bp.route("/verify/<string:cert_code>", methods=["GET"])
def verify_certificate(cert_code: str | None = None):
    """Public verification page to confirm authenticity of a certificate code."""
    code = (cert_code or request.args.get("code", "")).strip().upper()
    registration = None
    searched = bool(code)

    if searched:
        registration = Registration.query.filter_by(cert_code=code, attended=True).first()

    return render_template(
        "certificates/verify.html",
        code=code,
        searched=searched,
        registration=registration,
    )
