from backend import main

def test_admin_auth_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(main.services, "ADMIN_USERNAME", "howard")
    monkeypatch.setattr(main.services, "ADMIN_PASSWORD", "oldpass")
    path = tmp_path / "admin_auth.json"
    auth = main.load_admin_auth(path)
    assert auth["username"] == "howard"
    assert main.verify_admin("howard", "oldpass", auth)
    assert not main.verify_admin("howard", "wrong", auth)
    assert not main.verify_admin("other", "oldpass", auth)
    salt = "00" * 16
    main.save_admin_auth({"username": "newname", "salt": salt, "password_hash": main._hash_password("newpass", salt)}, path)
    auth2 = main.load_admin_auth(path)
    assert main.verify_admin("newname", "newpass", auth2)
    assert not main.verify_admin("howard", "oldpass", auth2)


def test_login_requires_username_and_rate_limits_failures():
    from fastapi.testclient import TestClient

    client = TestClient(main.app)
    assert client.get('/api/admin-auth').status_code == 401
    for _ in range(5):
        assert client.post('/api/login', json={'credential': main.ADMIN_PASSWORD}).status_code == 401
    assert client.post('/api/login', json={'username': main.ADMIN_USERNAME, 'credential': main.ADMIN_PASSWORD}).status_code == 429
