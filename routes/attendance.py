"""
QR Pass & Attendance Scanner module for CampusConnect.
Handles student QR entry pass viewing/downloading, QR image generation in memory,
admin webcam QR scanning with html5-qrcode, and duplicate-entry prevention.

Owned by Member 3 (QR Pass & Attendance Module).
"""

from datetime import datetime
from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError

from decorators import admin_required
from models import Event, Registration, db
from utils.qr_helper import generate_qr_code

# Blueprint initialization with url_prefix '/attendance'
attendance_bp = Blueprint("attendance", __name__, url_prefix="/attendance")


@attendance_bp.route("/my-passes", methods=["GET"])
@attendance_bp.route("/", methods=["GET"])
@login_required
def my_passes():
    """
    Displays the authenticated student's event registrations along with their unique QR entry passes.

    Each pass showcases event information, check-in status (pending vs attended),
    and an embedded QR code generated in memory from the registration's qr_token.
    """
    # Query student's registrations ordered from most recent to oldest
    registrations = (
        Registration.query.filter_by(user_id=current_user.id)
        .order_by(Registration.registered_at.desc())
        .all()
    )

    return render_template(
        "attendance/my_pass.html",
        registrations=registrations,
        now=datetime.utcnow(),
    )


@attendance_bp.route("/qr/<int:reg_id>", methods=["GET"])
@attendance_bp.route("/qr-image/<int:reg_id>", methods=["GET"])
@login_required
def qr_image(reg_id: int):
    """
    Generates and returns an in-memory PNG QR code image for a specific event registration.

    Security check:
    Ensures that only the student who owns the registration or an authorized administrator
    can access and view the raw QR code image.
    """
    # Query registration by primary key using SQLAlchemy 2.0 modern API
    registration = db.get_or_404(Registration, reg_id)

    # Restrict viewing to pass owner or administrators
    if not current_user.is_admin() and registration.user_id != current_user.id:
        abort(403)

    # Generate in-memory PNG stream via qr_helper
    image_stream = generate_qr_code(registration.qr_token)

    return send_file(
        image_stream,
        mimetype="image/png",
        download_name=f"CampusConnect_Pass_{registration.id}.png",
    )


@attendance_bp.route("/scanner", methods=["GET"])
@admin_required
def scanner():
    """
    Renders the live attendance scanner interface for event administrators.

    Features:
    1. Live camera scanner powered by the html5-qrcode CDN.
    2. Manual token input form for testing on laptops or desktops without webcams.
    3. Quick-test demo registrations list for rapid QA evaluation.
    4. Real-time audit table of recently verified attendees.
    """
    # Fetch recent successful check-ins for coordinator live monitoring
    recent_checkins = (
        Registration.query.filter_by(attended=True)
        .order_by(Registration.attended_at.desc())
        .limit(10)
        .all()
    )

    # Also fetch upcoming events for manual filter or context
    events = Event.query.order_by(Event.event_date.asc()).all()

    # Provide a list of registered passes to make manual testing convenient
    test_registrations = (
        Registration.query.order_by(Registration.registered_at.desc())
        .limit(8)
        .all()
    )

    return render_template(
        "attendance/scanner.html",
        recent_checkins=recent_checkins,
        events=events,
        test_registrations=test_registrations,
    )


@attendance_bp.route("/verify", methods=["POST"])
@admin_required
def verify():
    """
    POST endpoint that verifies a student's QR token and records event attendance.

    Validation rules:
    - If token is missing or not found: rejects with error message.
    - If registration.attended is already True: rejects with 'Duplicate Entry Blocked' alert.
    - If valid and unattended: sets attended = True, attended_at = datetime.utcnow(), commits to DB.

    Supports dual-mode responses:
    - JSON payload/AJAX: Used by the live html5-qrcode webcam scanner for seamless asynchronous updates.
    - Form POST: Used by the manual laptop token input box with flash messages and redirects.
    """
    is_json = request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest"

    # Extract token from either JSON payload or Form data
    token = None
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        token = payload.get("qr_token") or payload.get("token")
    if not token:
        token = request.form.get("qr_token") or request.form.get("token")

    # Sanitize token input
    token = token.strip() if token else ""

    if not token:
        message = "QR Token is required."
        if is_json:
            return jsonify({"success": False, "status": "error", "message": message}), 400
        flash(message, "danger")
        return redirect(url_for("attendance.scanner"))

    # Query registration by unique qr_token
    registration = Registration.query.filter_by(qr_token=token).first()

    # 1. Reject if no registration matches the token
    if not registration:
        message = f"Invalid QR Token: No registration found for '{token}'."
        if is_json:
            return jsonify({
                "success": False,
                "status": "not_found",
                "message": message,
            }), 404
        flash(message, "danger")
        return redirect(url_for("attendance.scanner"))

    # 2. Duplicate Entry Prevention: Reject if already marked attended
    if registration.attended:
        timestamp_str = (
            registration.attended_at.strftime("%b %d, %Y at %I:%M %p")
            if registration.attended_at
            else "previously"
        )
        duplicate_message = (
            f"Duplicate Entry Blocked — Already Scanned: '{registration.student.name}' "
            f"checked in on {timestamp_str} for '{registration.event.title}'."
        )

        if is_json:
            return jsonify({
                "success": False,
                "status": "duplicate",
                "message": duplicate_message,
                "student_name": registration.student.name,
                "student_email": registration.student.email,
                "event_title": registration.event.title,
                "attended_at": timestamp_str,
                "cert_code": registration.cert_code,
            }), 409

        flash(duplicate_message, "warning")
        return redirect(url_for("attendance.scanner"))

    # 3. Mark attendance and record timestamp
    try:
        now = datetime.utcnow()
        registration.attended = True
        registration.attended_at = now
        db.session.commit()

        success_message = (
            f"Attendance verified successfully for {registration.student.name} "
            f"({registration.event.title})!"
        )

        if is_json:
            return jsonify({
                "success": True,
                "status": "verified",
                "message": success_message,
                "student_name": registration.student.name,
                "student_email": registration.student.email,
                "event_title": registration.event.title,
                "attended_at": now.strftime("%b %d, %Y at %I:%M %p"),
                "cert_code": registration.cert_code,
            }), 200

        flash(success_message, "success")
        return redirect(url_for("attendance.scanner"))

    except SQLAlchemyError:
        db.session.rollback()
        error_message = "A database error occurred while updating attendance. Please try again."
        if is_json:
            return jsonify({"success": False, "status": "error", "message": error_message}), 500
        flash(error_message, "danger")
        return redirect(url_for("attendance.scanner"))
