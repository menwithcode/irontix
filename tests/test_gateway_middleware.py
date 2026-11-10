from app.gateway.middleware import _client_ip


def test_client_ip_trusts_the_rightmost_forwarded_entry(app):
    with app.test_request_context(
        "/", headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.5"}
    ):
        assert _client_ip() == "10.0.0.5"


def test_client_ip_ignores_attacker_supplied_spoofed_prefix(app):
    with app.test_request_context(
        "/", headers={"X-Forwarded-For": "1.2.3.4, 10.0.0.5"}
    ):
        first = _client_ip()
    with app.test_request_context(
        "/", headers={"X-Forwarded-For": "9.9.9.9, 10.0.0.5"}
    ):
        second = _client_ip()
    assert first == second == "10.0.0.5"


def test_client_ip_falls_back_to_remote_addr_with_no_forwarded_header(app):
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        assert _client_ip() == "127.0.0.1"


def test_client_ip_handles_a_single_entry_header(app):
    with app.test_request_context("/", headers={"X-Forwarded-For": "10.0.0.5"}):
        assert _client_ip() == "10.0.0.5"
