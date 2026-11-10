import os

import pytest

GIF = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "exercisedb_gifs", "0576.gif")


def test_api_responses_carry_a_strict_csp_and_permissions_policy(client):
    r = client.get("/healthz")
    assert r.headers["Content-Security-Policy"].startswith("default-src 'none'")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert "camera=()" in r.headers["Permissions-Policy"]


@pytest.mark.skipif(not os.path.exists(GIF), reason="the GIF folder is not in this checkout")
def test_exercise_gifs_are_cacheable(client):
    r = client.get("/static/exercisedb_gifs/0576.gif")
    assert r.status_code == 200
    assert "max-age=2592000" in r.headers["Cache-Control"] and "public" in r.headers["Cache-Control"]
    assert "Content-Security-Policy" not in r.headers
