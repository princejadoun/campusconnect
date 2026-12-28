"""
Admin Dashboard and Analytics routes for CampusConnect.
Owned by Member 5 (branch: feat/admin-analytics).

Provides:
- GET /admin/dashboard (and /admin/): KPI cards plus Events and Users tables.
- GET /admin/api/stats: JSON feed powering Chart.js analytics visualizations.
"""

from flask import Blueprint, jsonify, render_template
from sqlalchemy import func

from decorators import admin_required
from models import Event, Registration, User, db

# Admin Blueprint mounted at /admin
admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _attendance_counts_by_event() -> dict[int, int]:
    """Returns a mapping of event_id -> number of attended registrations."""
    rows = (
        db.session.query(Registration.event_id, func.count(Registration.id))
        .filter(Registration.attended.is_(True))
        .group_by(Registration.event_id)
        .all()
    )
    return {event_id: count for event_id, count in rows}


@admin_bp.route("/")
@admin_bp.route("/dashboard")
@admin_required
def dashboard():
    """Displays the admin analytics dashboard with KPIs and management tables."""
    # Core KPI counts
    total_students = User.query.filter_by(role="student").count()
    total_events = Event.query.count()
    total_registrations = Registration.query.count()
    total_attended = Registration.query.filter_by(attended=True).count()
    total_absent = total_registrations - total_attended

    # Guard against division by zero when no registrations exist yet
    if total_registrations > 0:
        attendance_percentage = round((total_attended / total_registrations) * 100, 2)
    else:
        attendance_percentage = 0.0

    # Fetch table records and per-event attendance counts in a single grouped query
    events = Event.query.order_by(Event.event_date.desc()).all()
    users = User.query.order_by(User.created_at.desc()).all()
    attendance_map = _attendance_counts_by_event()

    return render_template(
        "admin/dashboard.html",
        total_students=total_students,
        total_events=total_events,
        total_registrations=total_registrations,
        total_attended=total_attended,
        total_absent=total_absent,
        attendance_percentage=attendance_percentage,
        events=events,
        users=users,
        attendance_map=attendance_map,
    )


@admin_bp.route("/api/stats")
@admin_required
def api_stats():
    """Returns event registration and attendance analytics as JSON for Chart.js."""
    events = Event.query.order_by(Event.event_date.asc()).all()
    attendance_map = _attendance_counts_by_event()

    event_labels = []
    registration_counts = []
    attendance_counts = []

    for event in events:
        event_labels.append(event.title)
        registration_counts.append(event.registered_count())
        attendance_counts.append(attendance_map.get(event.id, 0))

    total_registrations = sum(registration_counts)
    total_attended = sum(attendance_counts)
    total_absent = total_registrations - total_attended

    return jsonify(
        {
            "event_labels": event_labels,
            "registration_counts": registration_counts,
            "attendance_counts": attendance_counts,
            "attendance_summary": {
                "attended": total_attended,
                "absent": total_absent,
            },
        }
    )
