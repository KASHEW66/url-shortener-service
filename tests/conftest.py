import pytest

from shortener import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "links.sqlite"),
        "VISITOR_SALT": "test-salt",
        "SERVER_NAME": "sh.rt",
    })


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_link(client):
    def _make(url="https://example.com/some/page", **extra):
        resp = client.post("/api/links", json={"url": url, **extra})
        assert resp.status_code == 201, resp.get_json()
        return resp.get_json()
    return _make
