"""Unit tests for GET /v3/datasets/<id>/references and /tags."""

import pytest
from fastapi.testclient import TestClient

from djehuty.application import create_app

AUTH = {"Authorization": "tok"}
CONTAINER = "96ce94cb-7e76-4fe0-8dc3-70b947165b72"
PUBLISHED = {"uuid": "v1", "uri": "dataset:v1", "account_uuid": "owner-1"}
DRAFT = {"uuid": "draft", "uri": "dataset:draft", "account_uuid": "owner-1"}

REFERENCES = {
    "dataset:v1": [{"url": "https://doi.org/10.1234/published"}],
    "dataset:draft": [
        {"url": "https://doi.org/10.1234/published"},
        {"url": "https://doi.org/10.1234/draft-only"},
    ],
}
COLLECTION = {"uuid": "collection", "uri": "collection:draft", "account_uuid": "owner-1"}
ELEVEN_TAGS = [{"tag": f"tag-{number}"} for number in range(11)]
TAGS = {
    "dataset:v1": [{"tag": "published"}],
    "dataset:draft": ELEVEN_TAGS,
    "collection:draft": ELEVEN_TAGS,
}


class _Cache:
    def invalidate_by_prefix(self, prefix):
        pass


class _Db:
    def __init__(self, published=True):
        self.cache = _Cache()
        self.published = published

    def account_by_session_token(self, token):
        return {"tok": {"uuid": "owner-1"}, "other": {"uuid": "other-2"}}.get(token)

    def datasets(self, is_published=True, is_latest=None, account_uuid=None, **kwargs):
        if is_published is False:
            return [DRAFT] if account_uuid == "owner-1" else []
        if is_published is None and is_latest is None:
            # without a version filter, the draft can be found too
            return [DRAFT]
        return [PUBLISHED] if self.published and is_latest else []

    def references(self, item_uri=None, **kwargs):
        return REFERENCES[item_uri]

    def collections(self, **kwargs):
        return [COLLECTION]

    def tags(self, item_uri=None, limit=10, **kwargs):
        return TAGS[item_uri][:limit]

    def __getattr__(self, name):
        return lambda *a, **k: []


@pytest.fixture
def client():
    return TestClient(create_app(_Db()))


def test_references_lists_the_draft(client):
    response = client.get(f"/v3/datasets/{CONTAINER}/references", headers=AUTH)
    assert response.status_code == 200
    assert response.json() == [record["url"] for record in REFERENCES["dataset:draft"]]


def test_tags_lists_the_draft(client):
    response = client.get(f"/v3/datasets/{CONTAINER}/tags", headers=AUTH)
    assert response.status_code == 200
    assert response.json() == [record["tag"] for record in TAGS["dataset:draft"]]


@pytest.mark.parametrize(("query", "count"), [("", 11), ("?limit=10000", 11), ("?limit=5", 5)])
@pytest.mark.parametrize("item_type", ["datasets", "collections"])
def test_tags_honour_the_limit(client, item_type, query, count):
    response = client.get(f"/v3/{item_type}/{CONTAINER}/tags{query}", headers=AUTH)
    assert response.status_code == 200
    assert len(response.json()) == count


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "other"}], ids=["anonymous", "non-owner"]
)
@pytest.mark.parametrize("resource", ["references", "tags"])
def test_everyone_else_reads_the_published_version(client, resource, headers):
    response = client.get(f"/v3/datasets/{CONTAINER}/{resource}", headers=headers)
    assert response.status_code == 200
    expected = REFERENCES if resource == "references" else TAGS
    assert len(response.json()) == len(expected["dataset:v1"])


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "other"}], ids=["anonymous", "non-owner"]
)
@pytest.mark.parametrize("resource", ["references", "tags"])
def test_unpublished_dataset_is_hidden_from_everyone_else(resource, headers):
    unpublished = TestClient(create_app(_Db(published=False)))
    response = unpublished.get(f"/v3/datasets/{CONTAINER}/{resource}", headers=headers)
    assert response.status_code == 404
