"""
End-to-end integration tests covering all 5 CampusConnect modules:
auth, events, attendance (QR pass & scanner), certificates (PDF & verification),
and admin analytics.
"""

from datetime import datetime, timedelta
import pytest

from app import create_app, seed_initial_data
from models import Event, Registration, User, db
from utils.pdf_helper import generate_certificate_pdf
from utils.qr_helper import generate_qr_code


@pytest.fixture
def app():
    """Creates an isolated Flask app with all 5 blueprints registered."""
    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        }
    )

    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email: str, password: str):
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def test_all_five_blueprints_registered(app):
    """Verify all 5 team blueprints are registered on the application."""
    assert {"auth", "events", "attendance", "certificates", "admin"}.issubset(
        set(app.blueprints.keys())
    )


def test_seed_initial_data_populates_demo_records(app):
    """Verify seed_initial_data creates demo admin, students, events, and sample registration."""
    with app.app_context():
        seed_initial_data()
        assert User.query.filter_by(role="admin").count() == 1
        assert User.query.filter_by(role="student").count() == 2
        assert Event.query.count() == 2
        assert Registration.query.count() == 1

        # Calling a second time is idempotent
        seed_initial_data()
        assert User.query.count() == 3


def test_auth_lifecycle_and_navbar_links(app, client):
    """Verify registration, login, index/profile views, navbar links, and logout."""
    # Register a new student
    reg_res = client.post(
        "/register",
        data={
            "name": "Neha Patel",
            "email": "neha@campusconnect.edu",
            "password": "password123",
        },
        follow_redirects=True,
    )
    assert reg_res.status_code == 200
    assert b"Account created successfully!" in reg_res.data

    # Log in as the new student
    login_res = login(client, "neha@campusconnect.edu", "password123")
    assert login_res.status_code == 200
    assert b"Welcome, Neha Patel" in login_res.data
    assert b"My QR Passes" in login_res.data
    assert b"Certificates" in login_res.data
    assert b"QR Scanner" not in login_res.data
    assert b"Admin Dashboard" not in login_res.data

    # Landing route "/" works for authenticated users too
    index_res = client.get("/")
    assert index_res.status_code == 200
    assert b"Neha Patel" in index_res.data

    # Log out
    logout_res = client.get("/logout", follow_redirects=True)
    assert logout_res.status_code == 200
    assert b"You have been logged out." in logout_res.data


def test_qr_and_pdf_helpers_validation_and_bytes(app):
    """Verify QR PNG and PDF certificate helpers produce valid binary output and reject bad inputs."""
    with pytest.raises(ValueError):
        generate_qr_code("")

    qr_stream = generate_qr_code("sample-token-123")
    qr_bytes = qr_stream.getvalue()
    assert qr_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ValueError):
        generate_certificate_pdf(None)


def test_full_end_to_end_event_qr_certificate_admin_flow(app, client):
    """
    Full flow across all 5 modules:
    Admin creates event -> Student registers -> Views QR pass & PNG ->
    Admin scans QR (JSON) & duplicate blocked (409) ->
    Student views & downloads PDF certificate -> Admin verifies KPIs & API stats.
    """
    with app.app_context():
        admin = User(name="Prof. Coordinator", email="coord@test.edu", role="admin")
        admin.set_password("admin123")
        student = User(name="Rohan Mehta", email="rohan@test.edu", role="student")
        student.set_password("student123")
        other_student = User(name="Other Student", email="other@test.edu", role="student")
        other_student.set_password("student123")
        db.session.add_all([admin, student, other_student])
        db.session.commit()

    # 1. Admin creates an event
    login(client, "coord@test.edu", "admin123")
    now = datetime.utcnow()
    create_res = client.post(
        "/events/create",
        data={
            "title": "AI Systems Symposium 2026",
            "description": "Deep dive into scalable ML and Flask backends.",
            "venue": "Auditorium 1",
            "event_date": (now + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M"),
            "reg_deadline": (now + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
            "max_seats": "25",
        },
        follow_redirects=True,
    )
    assert create_res.status_code == 200
    assert b"AI Systems Symposium 2026" in create_res.data
    client.get("/logout")

    with app.app_context():
        event = Event.query.filter_by(title="AI Systems Symposium 2026").first()
        assert event is not None
        event_id = event.id

    # 2. Student registers for the event
    login(client, "rohan@test.edu", "student123")
    reg_res = client.post(f"/events/{event_id}/register", follow_redirects=True)
    assert reg_res.status_code == 200
    assert b"Successfully registered" in reg_res.data

    with app.app_context():
        reg = Registration.query.filter_by(event_id=event_id).first()
        assert reg is not None
        reg_id = reg.id
        qr_token = reg.qr_token
        cert_code = reg.cert_code

    # 3. Student views QR passes and fetches PNG image
    passes_res = client.get("/attendance/my-passes")
    assert passes_res.status_code == 200
    assert qr_token.encode("utf-8") in passes_res.data

    qr_img_res = client.get(f"/attendance/qr/{reg_id}")
    assert qr_img_res.status_code == 200
    assert qr_img_res.mimetype == "image/png"
    assert qr_img_res.data.startswith(b"\x89PNG\r\n\x1a\n")

    # 4. Certificate is locked (403) before attendance is verified
    locked_dl = client.get(f"/certificates/download/{reg_id}")
    assert locked_dl.status_code == 403
    my_certs_before = client.get("/certificates/")
    assert my_certs_before.status_code == 200
    assert b"Certificate Locked" in my_certs_before.data
    client.get("/logout")

    # 5. Another student cannot access QR image or certificate
    login(client, "other@test.edu", "student123")
    assert client.get(f"/attendance/qr/{reg_id}").status_code == 403
    assert client.get(f"/certificates/download/{reg_id}").status_code == 403
    client.get("/logout")

    # 6. Admin opens scanner and verifies QR token via AJAX JSON
    login(client, "coord@test.edu", "admin123")
    scanner_res = client.get("/attendance/scanner")
    assert scanner_res.status_code == 200
    assert b"QR Attendance Scanner" in scanner_res.data

    # Empty & unknown tokens rejected
    empty_res = client.post("/attendance/verify", json={"qr_token": "   "})
    assert empty_res.status_code == 400

    unknown_res = client.post("/attendance/verify", json={"qr_token": "does-not-exist"})
    assert unknown_res.status_code == 404

    # First valid scan succeeds
    verify_res = client.post("/attendance/verify", json={"qr_token": qr_token})
    assert verify_res.status_code == 200
    verify_data = verify_res.get_json()
    assert verify_data["success"] is True
    assert verify_data["status"] == "verified"
    assert verify_data["cert_code"] == cert_code

    # Duplicate scan rejected with 409
    dup_res = client.post("/attendance/verify", json={"qr_token": qr_token})
    assert dup_res.status_code == 409
    assert dup_res.get_json()["status"] == "duplicate"
    client.get("/logout")

    # 7. Student can now download PDF certificate and verify code
    login(client, "rohan@test.edu", "student123")
    my_certs_after = client.get("/certificates/")
    assert my_certs_after.status_code == 200
    assert b"Download PDF Certificate" in my_certs_after.data

    pdf_res = client.get(f"/certificates/download/{reg_id}")
    assert pdf_res.status_code == 200
    assert pdf_res.mimetype == "application/pdf"
    assert pdf_res.data.startswith(b"%PDF-")

    # Public certificate verification page
    verify_cert_ok = client.get(f"/certificates/verify/{cert_code}")
    assert verify_cert_ok.status_code == 200
    assert b"Valid Certificate" in verify_cert_ok.data
    assert b"Rohan Mehta" in verify_cert_ok.data

    verify_cert_bad = client.get("/certificates/verify/CC-INVALID0")
    assert verify_cert_bad.status_code == 200
    assert b"Certificate Not Found" in verify_cert_bad.data
    client.get("/logout")

    # 8. Admin dashboard & API stats reflect 100% attendance
    login(client, "coord@test.edu", "admin123")
    dash_res = client.get("/admin/dashboard")
    assert dash_res.status_code == 200
    assert b"100.0%" in dash_res.data

    stats_res = client.get("/admin/api/stats")
    assert stats_res.status_code == 200
    assert stats_res.get_json() == {
        "event_labels": ["AI Systems Symposium 2026"],
        "registration_counts": [1],
        "attendance_counts": [1],
        "attendance_summary": {"attended": 1, "absent": 0},
    }


def test_attended_without_timestamp_does_not_crash_templates(app, client):
    """Ensure my_passes and my_certificates render safely if attended=True and attended_at is None."""
    with app.app_context():
        admin = User(name="Admin", email="ts_admin@test.edu", role="admin")
        admin.set_password("admin123")
        student = User(name="Student", email="ts_student@test.edu", role="student")
        student.set_password("student123")
        db.session.add_all([admin, student])
        db.session.flush()

        now = datetime.utcnow()
        event = Event(
            title="Legacy Seed Event",
            description="Event with attended_at=None",
            venue="Room 1",
            event_date=now + timedelta(days=2),
            reg_deadline=now + timedelta(days=1),
            max_seats=10,
            created_by=admin.id,
        )
        db.session.add(event)
        db.session.flush()

        reg = Registration(
            user_id=student.id,
            event_id=event.id,
            attended=True,
            attended_at=None,
        )
        db.session.add(reg)
        db.session.commit()
        reg_id = reg.id

    login(client, "ts_student@test.edu", "student123")
    assert client.get("/attendance/my-passes").status_code == 200
    assert client.get("/certificates/").status_code == 200
    pdf_res = client.get(f"/certificates/download/{reg_id}")
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF-")
