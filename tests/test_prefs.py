"""UI prefs: a server-side bag of look-and-feel scalars, so the chosen
theme survives a server restart and a cleared browser. Exercised through
a bare FastAPI app carrying only this router — seymour.app's lifespan
launches an engine, which a route test has no business doing."""

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from seymour.db import get_state, init_db, set_state
from seymour.routes.prefs import STATE_KEY, router

app = FastAPI()
app.include_router(router)
client = TestClient(app)

URL = "/api/prefs"


def setup_module():
    init_db()


def teardown_function():
    # Each test leaves the store empty for the next; cleared AFTER rather
    # than before so the first test still sees the no-row-at-all case.
    set_state(STATE_KEY, "{}")


def test_empty_get_before_anything_is_saved():
    assert STATE_KEY == "ui_prefs"          # the contract with the database
    assert get_state(STATE_KEY) is None     # no row yet, not even "{}"
    assert client.get(URL).json() == {"prefs": {}, "saved": False}


def test_put_merges_partial_updates_across_calls():
    first = client.put(URL, json={"theme": "dark", "density": "compact", "font_px": 14, "motion": False})
    assert first.status_code == 200
    assert first.json() == {"prefs": {"theme": "dark", "density": "compact", "font_px": 14, "motion": False},
                            "saved": True}
    # A partial update touches only the keys it names.
    second = client.put(URL, json={"theme": "light"})
    assert second.json()["prefs"] == {"theme": "light", "density": "compact", "font_px": 14, "motion": False}
    assert client.get(URL).json() == second.json()
    # …and it is really in app_state as JSON, where a restart will find it.
    assert json.loads(get_state(STATE_KEY)) == second.json()["prefs"]


def test_non_object_body_is_422():
    for body in (["theme", "dark"], "dark", 42, None):
        assert client.put(URL, json=body).status_code == 422, body
    assert client.get(URL).json() == {"prefs": {}, "saved": False}


def test_nested_value_is_422_and_nothing_is_written():
    client.put(URL, json={"theme": "dark"})
    for body in ({"theme": {"mode": "dark"}}, {"tabs": [1, 2]}, {"theme": None},
                 {"theme": "dark", "extra": {"nested": True}}):   # one bad key spoils the batch
        assert client.put(URL, json=body).status_code == 422, body
    assert client.get(URL).json()["prefs"] == {"theme": "dark"}


def test_defensive_bounds_are_422():
    assert client.put(URL, json={"bad key": "x"}).status_code == 422
    assert client.put(URL, json={"k" * 65: "x"}).status_code == 422
    assert client.put(URL, json={"k" * 64: "x"}).status_code == 200
    assert client.put(URL, json={"long": "x" * 201}).status_code == 422
    assert client.put(URL, json={"long": "x" * 200}).status_code == 200
    # The key cap applies to the MERGED object, not the update alone.
    assert client.put(URL, json={f"k{i}": i for i in range(62)}).status_code == 200
    assert client.put(URL, json={"k_over": 1}).status_code == 422
    assert len(client.get(URL).json()["prefs"]) == 64


def test_delete_clears():
    client.put(URL, json={"theme": "dark"})
    assert client.delete(URL).json() == {"prefs": {}, "saved": False}
    assert client.get(URL).json() == {"prefs": {}, "saved": False}
    assert get_state(STATE_KEY) == "{}"


def test_corrupted_stored_json_reads_as_empty_and_heals_on_put():
    set_state(STATE_KEY, "{not json")
    assert client.get(URL).status_code == 200
    assert client.get(URL).json() == {"prefs": {}, "saved": False}
    set_state(STATE_KEY, "[1, 2]")             # valid JSON, wrong shape
    assert client.get(URL).json() == {"prefs": {}, "saved": False}
    set_state(STATE_KEY, "{not json")
    assert client.put(URL, json={"theme": "dark"}).json() == {"prefs": {"theme": "dark"}, "saved": True}
