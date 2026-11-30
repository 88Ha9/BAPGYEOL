"""보호자 웹 정적 파일 내려주기."""


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.content_type
    assert "밥결" in r.get_data(as_text=True)


def test_missing_web_file_is_404(client):
    assert client.get("/no-such-file.js").status_code == 404


def test_path_outside_web_dir_blocked(client):
    assert client.get("/../server/.env").status_code == 404
    assert client.get("/%2e%2e/server/.env").status_code == 404


def test_unknown_api_still_json(client):
    r = client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.get_json()["error"]["code"] == "NOT_FOUND"
