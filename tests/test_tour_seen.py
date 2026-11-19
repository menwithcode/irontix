"""The feature tour is remembered on the server, per person, so it shows once and never again on another phone or browser."""


def _profile(client, headers):
    r = client.get("/v1/gym/profile", headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_a_new_person_has_not_seen_the_tour_and_marking_it_sticks(client, make_user):
    u = make_user()
    assert _profile(client, u["headers"])["tour_seen"] is False
    r = client.post("/v1/gym/tour-seen", headers=u["headers"])
    assert r.status_code == 200 and r.get_json() == {"tour_seen": True}
    assert _profile(client, u["headers"])["tour_seen"] is True


def test_marking_it_twice_is_harmless(client, make_user):
    u = make_user()
    assert client.post("/v1/gym/tour-seen", headers=u["headers"]).status_code == 200
    assert client.post("/v1/gym/tour-seen", headers=u["headers"]).status_code == 200
    assert _profile(client, u["headers"])["tour_seen"] is True


def test_it_is_per_person(client, make_user):
    a, b = make_user(), make_user()
    client.post("/v1/gym/tour-seen", headers=a["headers"])
    assert _profile(client, a["headers"])["tour_seen"] is True
    assert _profile(client, b["headers"])["tour_seen"] is False


def test_it_needs_a_signed_in_person(client):
    assert client.post("/v1/gym/tour-seen").status_code == 401


def test_an_invited_person_sees_it_once_even_from_another_phone(client, make_user):
    m = make_user()
    rel = client.post("/v1/relationships", json={"relation_type": "coach", "name": "Ravi", "age": 20, "level": "easy", "plan_code": "ppl_3day"},
                      headers=m["headers"]).get_json()

    def open_link(device):
        r = client.post("/v1/relationships/open", json={"invite_token": rel["invite_token"]}, headers={"X-Device-Id": device})
        assert r.status_code == 200, r.get_json()
        return {"X-Device-Id": device, "Authorization": f"Bearer {r.get_json()['access_token']}"}

    phone = open_link("ravi-phone")
    assert _profile(client, phone)["tour_seen"] is False                 # first time the link is opened: the tour is due
    client.post("/v1/gym/tour-seen", headers=phone)
    again = open_link("ravi-other-browser")                              # the same link in a new browser or in a chat app's built-in browser
    assert _profile(client, again)["tour_seen"] is True
