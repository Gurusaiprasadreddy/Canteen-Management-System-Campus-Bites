import pytest


def signup(client, role, **extra):
    body = {"email": f"{role}@x.com", "password": "secret1", "name": "X", **extra}
    return client.post(f"/api/auth/{role}/signup", json=body)


def test_staff_signup_needs_invite_code(client, db):
    assert signup(client, "management").status_code == 403
    assert signup(client, "management", invite_code="wrong").status_code == 403
    assert signup(client, "management", invite_code="mgmt-code").status_code == 200
    assert signup(client, "crew", canteen_id="mba", invite_code="mgmt-code").status_code == 403
    assert signup(client, "crew", canteen_id="nowhere", invite_code="crew-code").status_code == 400
    assert signup(client, "crew", canteen_id="mba", invite_code="crew-code").status_code == 200


def test_staff_signup_disabled_without_code(client, db, monkeypatch):
    monkeypatch.setenv("MANAGEMENT_SIGNUP_CODE", "")
    assert signup(client, "management", invite_code="").status_code == 403


@pytest.fixture
def otp(monkeypatch):
    import email_utils
    sent = {}

    async def fake_send(to, code):
        sent["code"] = code
        return "email"
    monkeypatch.setattr(email_utils, "send_otp", fake_send)
    return sent


STUDENT = {"roll_number": "CB.SC.U4CSE23001", "password": "secret1", "name": "S", "email": "s@x.com"}


def test_student_registers_with_otp_and_logs_in(client, db, otp):
    assert client.post("/api/auth/student/send-otp", json={"email": "s@x.com"}).status_code == 200
    assert client.post("/api/auth/student/send-otp", json={"email": "s@x.com"}).status_code == 429
    register = "/api/auth/student/register"
    assert client.post(register, json={**STUDENT, "otp": "000000"}).status_code == 400
    assert client.post(register, json={**STUDENT, "otp": otp["code"]}).status_code == 200
    login = {"roll_number": STUDENT["roll_number"], "password": "secret1"}
    assert client.post("/api/auth/student/login", json=login).status_code == 200
    assert client.post("/api/auth/student/login", json={**login, "password": "nope"}).status_code == 401


def test_otp_locks_after_five_wrong_attempts(client, db, otp):
    client.post("/api/auth/student/send-otp", json={"email": "s@x.com"})
    for _ in range(5):
        client.post("/api/auth/student/register", json={**STUDENT, "otp": "000000"})
    response = client.post("/api/auth/student/register", json={**STUDENT, "otp": otp["code"]})
    assert response.status_code == 429


@pytest.mark.parametrize("secret", ["", "default_secret", "your-super-secret-key-here"])
def test_public_jwt_secrets_are_refused(monkeypatch, secret):
    from auth_utils import jwt_secret
    monkeypatch.setenv("JWT_SECRET", secret)
    with pytest.raises(RuntimeError):
        jwt_secret()


def test_assignment_routes_need_login(client, db, auth):
    import server
    paths = [r for r in server.app.routes if r.path.startswith("/api/assignment")]
    assert len(paths) == 74
    for route in paths:
        url = route.path
        for name in route.param_convertors:
            url = url.replace("{%s}" % name, "x")
        for method in route.methods:
            assert client.request(method, url).status_code == 401, (method, url)
    assert client.get("/api/assignment/students", headers=auth("A", "student")).status_code == 200


def test_cors_only_allows_the_frontend(client):
    def allowed(origin):
        return client.get("/api/health", headers={"Origin": origin}).headers.get("access-control-allow-origin")
    assert allowed("http://localhost:3000") == "http://localhost:3000"
    assert allowed("https://evil.example") is None


def test_no_duplicate_routes(client):
    import server
    seen = [(m, r.path) for r in server.app.routes for m in getattr(r, "methods", None) or []]
    assert len(seen) == len(set(seen))
