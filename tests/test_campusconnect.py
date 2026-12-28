"""
Automated Pytest suite for CampusConnect.
Owned by Member 5 (branch: feat/admin-analytics).

Covers:
- Admin dashboard & analytics JSON API access control and KPI accuracy
- Event seat availability, seat-limit blocking, and duplicate registration blocking
- QR token uniqueness and duplicate QR scan rejection logic
- Certificate download security (locked when attended == False, allowed when attended == True)

Uses an isolated in-memory SQLite database (sqlite:///:memory:).
"""

from datetime import datetime, timedelta
import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app
from models import Event, Registration, User, db
from routes.admin import admin_bp


# -----------------------------------------------------------------------------
# Fixtures & Helpers
# -----------------------------------------------------------------------------
@pytest.fixture
def app():
    """Creates an isolated Flask app configured with an in-memory SQLite DB."""
    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        }
    )

    # Register admin_bp only if app.py has not already registered it
    if "admin" not in test_app.blueprints:
        test_app.register_blueprint(admin_bp)

    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    """Provides a Flask test client bound to the test application."""
    return app.test_client()


def create_user(name: str, email: str, password: str, role: str = "student") -> User:
    """Helper to create and persist a User inside an active app context."""
    user = User(name=name, email=email, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def create_event(
    title: str,
    created_by: int,
    max_seats: int = 10,
    days_ahead: int = 5,
    deadline_days_ahead: int = 3,
    venue: str = "Main Auditorium",
) -> Event:
    """Helper to create and persist an Event inside an active app context."""
    now = datetime.utcnow()
    event = Event(
        title=title,
        description=f"Test description for {title}",
        venue=venue,
        event_date=now + timedelta(days=days_ahead),
        reg_deadline=now + timedelta(days=deadline_days_ahead),
        max_seats=max_seats,
        created_by=created_by,
    )
    db.session.add(event)
    db.session.commit()
    return event


def login(client, email: str, password: str):
    """Logs a user in through the /login route."""
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )


def verify_qr_scan(qr_token: str) -> tuple[bool, str]:
    """
    Reference QR attendance verification check against Registration.
    (routes/attendance.py is developed on a separate branch; this validates
    the core duplicate-scan prevention contract on the shared SQLAlchemy model.)
    """
    registration = Registration.query.filter_by(qr_token=qr_token).first()
    if registration is None:
        return False, "Invalid QR token"

    if registration.attended:
        return False, "Duplicate scan rejected: attendance already marked"

    registration.attended = True
    registration.attended_at = datetime.utcnow()
    db.session.commit()
    return True, "Attendance marked successfully"


def can_download_certificate(registration: Registration) -> tuple[bool, int]:
    """
    Reference certificate eligibility security check against Registration.
    (routes/certificates.py is developed on a separate branch; this validates
    that certificates stay locked unless attended == True.)
    """
    if not registration.attended:
        return False, 403
    return True, 200


# -----------------------------------------------------------------------------
# 1. Event Seat Limit & Duplicate Registration Blocking
# -----------------------------------------------------------------------------
def test_event_seat_availability(app):
    """Event with 1 seat becomes full and closed after 1 registration."""
    with app.app_context():
        student = create_user("Test Student", "student@test.com", "test123")
        admin = create_user("Test Admin", "admin@test.com", "admin123", role="admin")
        event = create_event("Python Workshop", created_by=admin.id, max_seats=1)

        registration = Registration(user_id=student.id, event_id=event.id)
        db.session.add(registration)
        db.session.commit()

        db.session.refresh(event)
        assert event.seats_remaining() == 0
        assert event.is_registration_open() is False


def test_event_has_available_seats(app):
    """Event with 10 unused seats remains open for registration."""
    with app.app_context():
        admin = create_user("Test Admin", "admin2@test.com", "admin123", role="admin")
        event = create_event("AI Workshop", created_by=admin.id, max_seats=10)

        assert event.seats_remaining() == 10
        assert event.is_registration_open() is True


def test_duplicate_registration_blocked_by_db_constraint(app):
    """SQLite unique constraint blocks duplicate (user_id, event_id) records."""
    with app.app_context():
        admin = create_user("Admin", "dup_admin@test.com", "admin123", role="admin")
        student = create_user("Student", "dup_student@test.com", "student123")
        event = create_event("Security Seminar", created_by=admin.id, max_seats=20)

        first = Registration(user_id=student.id, event_id=event.id)
        db.session.add(first)
        db.session.commit()

        duplicate = Registration(user_id=student.id, event_id=event.id)
        db.session.add(duplicate)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_event_seat_limit_and_duplicate_blocked_via_route(app, client):
    """POST /events/<id>/register blocks both duplicate registrations and full events."""
    with app.app_context():
        admin = create_user("Admin", "route_admin@test.com", "admin123", role="admin")
        student1 = create_user("Student One", "s1@test.com", "student123")
        student2 = create_user("Student Two", "s2@test.com", "student123")
        event = create_event("One-Seat Lab", created_by=admin.id, max_seats=1)
        event_id = event.id

    # Student 1 registers successfully and takes the only seat
    login(client, "s1@test.com", "student123")
    res_first = client.post(f"/events/{event_id}/register", follow_redirects=True)
    assert res_first.status_code == 200
    assert b"Successfully registered" in res_first.data

    # Student 1 tries to register a second time -> duplicate blocked
    res_dup = client.post(f"/events/{event_id}/register", follow_redirects=True)
    assert res_dup.status_code == 200
    assert b"already registered" in res_dup.data

    # Log out Student 1 and log in Student 2 -> full event blocked
    client.get("/logout")
    login(client, "s2@test.com", "student123")
    res_full = client.post(f"/events/{event_id}/register", follow_redirects=True)
    assert res_full.status_code == 200
    assert b"fully booked" in res_full.data

    with app.app_context():
        assert Registration.query.filter_by(event_id=event_id).count() == 1


# -----------------------------------------------------------------------------
# 2. QR Token Uniqueness & Duplicate QR Scan Rejection
# -----------------------------------------------------------------------------
def test_registration_has_unique_codes(app):
    """Each registration gets distinct QR tokens and certificate verification codes."""
    with app.app_context():
        admin = create_user("Test Admin", "admin3@test.com", "admin123", role="admin")
        student1 = create_user("Student One", "student1@test.com", "test123")
        student2 = create_user("Student Two", "student2@test.com", "test123")
        event = create_event("AI Workshop", created_by=admin.id, max_seats=10)

        reg1 = Registration(user_id=student1.id, event_id=event.id)
        reg2 = Registration(user_id=student2.id, event_id=event.id)
        db.session.add_all([reg1, reg2])
        db.session.commit()

        assert reg1.qr_token != reg2.qr_token
        assert reg1.cert_code != reg2.cert_code


def test_duplicate_qr_scan_rejected(app):
    """First valid QR scan marks attendance; second scan with the same token is rejected."""
    with app.app_context():
        admin = create_user("Admin", "qr_admin@test.com", "admin123", role="admin")
        student = create_user("Student", "qr_student@test.com", "student123")
        event = create_event("QR Check-in Expo", created_by=admin.id, max_seats=50)

        reg = Registration(user_id=student.id, event_id=event.id)
        db.session.add(reg)
        db.session.commit()

        # Unknown token is rejected
        ok_invalid, msg_invalid = verify_qr_scan("non-existent-qr-token")
        assert ok_invalid is False
        assert "Invalid" in msg_invalid

        # First valid scan succeeds and records timestamp
        ok_first, _ = verify_qr_scan(reg.qr_token)
        assert ok_first is True
        db.session.refresh(reg)
        assert reg.attended is True
        assert reg.attended_at is not None
        first_scan_time = reg.attended_at

        # Second scan with the exact same QR token is rejected without altering timestamp
        ok_second, msg_second = verify_qr_scan(reg.qr_token)
        assert ok_second is False
        assert "Duplicate" in msg_second
        db.session.refresh(reg)
        assert reg.attended is True
        assert reg.attended_at == first_scan_time


# -----------------------------------------------------------------------------
# 3. Certificate Download Security
# -----------------------------------------------------------------------------
def test_certificate_download_security(app):
    """Certificates are locked when attended == False and allowed when attended == True."""
    with app.app_context():
        admin = create_user("Admin", "cert_admin@test.com", "admin123", role="admin")
        student = create_user("Student", "cert_student@test.com", "student123")
        event = create_event("Certificate Bootcamp", created_by=admin.id, max_seats=30)

        reg = Registration(user_id=student.id, event_id=event.id, attended=False)
        db.session.add(reg)
        db.session.commit()

        # Before attendance is marked -> locked (403)
        allowed_before, status_before = can_download_certificate(reg)
        assert allowed_before is False
        assert status_before == 403

        # After attendance is marked -> unlocked (200) with unique cert_code
        reg.attended = True
        reg.attended_at = datetime.utcnow()
        db.session.commit()

        allowed_after, status_after = can_download_certificate(reg)
        assert allowed_after is True
        assert status_after == 200
        assert reg.cert_code.startswith("CC-")


# -----------------------------------------------------------------------------
# 4. Admin Dashboard & Analytics API Tests
# -----------------------------------------------------------------------------
def test_anonymous_cannot_access_admin_endpoints(client):
    """Unauthenticated visitors are redirected to /login for admin routes."""
    for path in ("/admin/", "/admin/dashboard", "/admin/api/stats"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]


def test_student_cannot_access_admin_dashboard(app, client):
    """Authenticated students are blocked from admin dashboard and stats API."""
    with app.app_context():
        create_user("Test Student", "student_admin@test.com", "student123")

    login(client, "student_admin@test.com", "student123")

    for path in ("/admin/", "/admin/dashboard", "/admin/api/stats"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/profile")


def test_admin_dashboard_kpis_and_tables(app, client):
    """Admin dashboard renders HTTP 200 with accurate KPIs and event/user tables."""
    with app.app_context():
        admin = create_user("Prof. Admin", "dash_admin@test.com", "admin123", role="admin")
        student1 = create_user("Aarav Sharma", "aarav@test.com", "student123")
        student2 = create_user("Priya Verma", "priya@test.com", "student123")
        event = create_event("Hackathon 2026", created_by=admin.id, max_seats=50)

        db.session.add_all(
            [
                Registration(user_id=student1.id, event_id=event.id, attended=True),
                Registration(user_id=student2.id, event_id=event.id, attended=False),
            ]
        )
        db.session.commit()

    login(client, "dash_admin@test.com", "admin123")
    response = client.get("/admin/dashboard")
    assert response.status_code == 200

    html = response.data.decode("utf-8")
    assert "Admin Analytics Dashboard" in html
    assert "50.0%" in html
    assert "Hackathon 2026" in html
    assert "Aarav Sharma" in html
    assert "Priya Verma" in html


def test_admin_api_stats_returns_expected_json(app, client):
    """GET /admin/api/stats returns accurate per-event and overall attendance JSON."""
    with app.app_context():
        admin = create_user("Prof. Admin", "stats_admin@test.com", "admin123", role="admin")
        student1 = create_user("Student One", "st1@test.com", "student123")
        student2 = create_user("Student Two", "st2@test.com", "student123")

        event1 = create_event("First Event", created_by=admin.id, max_seats=20, days_ahead=3, deadline_days_ahead=1)
        event2 = create_event("Second Event", created_by=admin.id, max_seats=20, days_ahead=8, deadline_days_ahead=6)

        db.session.add_all(
            [
                Registration(user_id=student1.id, event_id=event1.id, attended=True),
                Registration(user_id=student2.id, event_id=event1.id, attended=False),
                Registration(user_id=student1.id, event_id=event2.id, attended=True),
            ]
        )
        db.session.commit()

    login(client, "stats_admin@test.com", "admin123")
    response = client.get("/admin/api/stats")
    assert response.status_code == 200

    data = response.get_json()
    assert data["event_labels"] == ["First Event", "Second Event"]
    assert data["registration_counts"] == [2, 1]
    assert data["attendance_counts"] == [1, 1]
    assert data["attendance_summary"] == {"attended": 2, "absent": 1}


def test_admin_dashboard_handles_empty_registrations(app, client):
    """Dashboard and stats API handle zero registrations without division by zero."""
    with app.app_context():
        create_user("Prof. Admin", "empty_admin@test.com", "admin123", role="admin")

    login(client, "empty_admin@test.com", "admin123")

    dash_response = client.get("/admin/dashboard")
    assert dash_response.status_code == 200
    assert b"0.0%" in dash_response.data

    stats_response = client.get("/admin/api/stats")
    assert stats_response.status_code == 200
    assert stats_response.get_json() == {
        "event_labels": [],
        "registration_counts": [],
        "attendance_counts": [],
        "attendance_summary": {"attended": 0, "absent": 0},
    }
