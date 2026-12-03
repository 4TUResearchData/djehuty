"""Unit tests for POST /v3/physical-samples/<uuid>/creators."""

from fastapi.testclient import TestClient
from rdflib import URIRef

from djehuty.application import create_app

CONTAINER_UUID = "a1111111-1111-4111-8111-111111111111"
EXISTING_UUID = "b2222222-2222-4222-8222-222222222222"
ORCID = "0000-0002-1825-0097"
AUTH = {"Authorization": "good"}
BASE = f"/v3/physical-samples/{CONTAINER_UUID}/creators"


class _Db:
    """Fake database with just the calls the endpoint makes."""

    def __init__(self):
        self.updated = None
        self.inserted = []

    def account_by_session_token(self, token):
        return {"uuid": "acct-1", "email": "x"} if token == "good" else None

    def physical_samples(self, **kwargs):
        return [{"sample_uuid": "sample-1", "container_uuid": CONTAINER_UUID}]

    def physical_sample_creators(self, container_uuid, account_uuid):
        return [{"uuid": EXISTING_UUID}]

    def authors(self, orcid_id=None, email=None, is_active=None, **kwargs):
        return [{"uuid": EXISTING_UUID}] if orcid_id == ORCID and is_active else []

    def insert_author(self, **record):
        self.inserted.append(record)
        return "c3333333-3333-4333-8333-333333333333"

    def update_item_list(self, item_uuid, account_uuid, items, predicate):
        self.updated = (item_uuid, account_uuid, list(items), predicate)
        return True


def _client():
    """Build a test client around a fresh fake and return both."""
    db = _Db()
    return TestClient(create_app(db)), db


def test_an_existing_creator_added_again_is_stored_once():
    """Picking a creator already on the sample does not list them twice."""
    client, db = _client()
    response = client.post(BASE, json={"authors": [{"uuid": EXISTING_UUID}]}, headers=AUTH)
    assert response.status_code == 204
    assert db.updated[2] == [URIRef(f"author:{EXISTING_UUID}")]
    assert db.updated[3] == "creators"


def test_a_new_creator_with_an_active_authors_orcid_reuses_them():
    """A new creator matching an active author's ORCID reuses that author."""
    client, db = _client()
    new_author = {"first_name": "Other", "last_name": "Name", "orcid_id": ORCID}
    response = client.post(BASE, json={"authors": [new_author]}, headers=AUTH)
    assert response.status_code == 204
    assert db.inserted == []
    assert db.updated[2] == [URIRef(f"author:{EXISTING_UUID}")]
