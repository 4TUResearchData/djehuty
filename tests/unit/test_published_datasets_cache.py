"""Unit tests for what clears the cached lists of published datasets

Saving a draft must leave them alone, and every change to a published dataset
must clear them.  These drive the real ``SparqlInterface`` against an in-memory
rdflib store (same approach as ``test_version_numbering_store.py``).
"""

import tempfile
import uuid

import pytest
from rdflib import RDF, RDFS, XSD, Graph, URIRef

from djehuty.utils import rdf
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface


@pytest.fixture
def db():
    config.endpoint = "memory://test"
    config.update_endpoint = None
    config.state_graph = "https://data.4tu.nl/portal/test"
    interface = SparqlInterface()
    interface.setup_sparql_endpoint()
    interface.cache.storage = tempfile.mkdtemp()
    graph = Graph()
    graph.add((rdf.DJHT["DatasetContainer"], RDFS.subClassOf, rdf.DJHT["Container"]))
    interface.add_triples_from_graph(graph)
    return interface


@pytest.fixture
def owner(db):
    return db.insert_account(email="o@4tu.nl", first_name="O", last_name="W")


@pytest.fixture
def queries(db, monkeypatch):
    """The read queries that reached the store instead of the cache."""
    sent = []
    original = db.sparql.query

    def query(text, *args, **kwargs):
        sent.append(text)
        return original(text, *args, **kwargs)

    monkeypatch.setattr(db.sparql, "query", query)
    return sent


def _publish(db, owner, title="Published", version=1):
    container_uuid, _ = db.insert_dataset(title=title, account_uuid=owner)
    _publish_draft(db, owner, container_uuid, version)
    return container_uuid


def _publish_draft(db, owner, container_uuid, version):
    draft = db.datasets(container_uuid=container_uuid, is_published=False, use_cache=False)[0]
    review_uri = db.insert_review(draft["uri"])
    assert db.update_review(
        review_uri, author_account_uuid=owner, assigned_to=owner, status="assigned"
    )
    assert db.publish_dataset(container_uuid, owner, version)


def _public_list(db):
    return db.datasets(is_published=True, is_latest=True)


def _titles(records):
    return sorted(record["title"] for record in records)


def _insert_draft(db, owner):
    return db.insert_dataset(title="Draft", account_uuid=owner)


def _save_draft(db, owner):
    container_uuid, dataset_uuid = _insert_draft(db, owner)
    assert db.update_dataset(dataset_uuid, owner, title="Saved draft", tags=[{"tag": "one"}])
    return container_uuid, dataset_uuid


def _add_file_to_draft(db, owner):
    _, dataset_uuid = _insert_draft(db, owner)
    assert db.insert_file(
        name="a.txt", size=1, dataset_uri=f"dataset:{dataset_uuid}", account_uuid=owner
    )


def _lift_embargo_of_draft(db, owner):
    _, dataset_uuid = _insert_draft(db, owner)
    assert db.delete_dataset_embargo(f"dataset:{dataset_uuid}", owner)


def _add_git_repository_to_draft(db, owner):
    _, dataset_uuid = _insert_draft(db, owner)
    assert db.update_dataset_git_uuid(dataset_uuid, owner)[0]


def _delete_draft(db, owner):
    container_uuid, dataset_uuid = _insert_draft(db, owner)
    assert db.delete_dataset_draft(container_uuid, dataset_uuid, owner, owner)


@pytest.mark.parametrize(
    "change_draft",
    [
        _insert_draft,
        _save_draft,
        _add_file_to_draft,
        _lift_embargo_of_draft,
        _add_git_repository_to_draft,
        _delete_draft,
    ],
)
def test_draft_changes_keep_the_public_lists_cached(db, owner, queries, change_draft):
    _publish(db, owner)
    _public_list(db)
    change_draft(db, owner)

    queries.clear()
    assert _titles(_public_list(db)) == ["Published"]
    assert queries == []


def test_saved_draft_is_visible_to_its_owner(db, owner):
    container_uuid, dataset_uuid = _insert_draft(db, owner)
    for lookup in ({"account_uuid": owner}, {}):
        records = db.datasets(container_uuid=container_uuid, is_published=False, **lookup)
        assert _titles(records) == ["Draft"]

    assert db.update_dataset(dataset_uuid, owner, title="Saved draft")

    for lookup in ({"account_uuid": owner}, {}):
        records = db.datasets(container_uuid=container_uuid, is_published=False, **lookup)
        assert _titles(records) == ["Saved draft"]


def test_publishing_shows_up_in_the_public_lists(db, owner):
    _publish(db, owner, "First")
    assert _titles(_public_list(db)) == ["First"]
    _publish(db, owner, "Second")
    assert _titles(_public_list(db)) == ["First", "Second"]


def _published_record(db, container_uuid):
    return db.datasets(container_uuid=container_uuid, is_published=True, is_latest=True)[0]


def test_changing_an_embargo_shows_up_at_once(db, owner):
    container_uuid = _publish(db, owner)
    record = _published_record(db, container_uuid)
    assert not record["is_embargoed"]

    assert db.admin_update_embargo(record["uuid"], "2999-01-01")
    assert str(_published_record(db, container_uuid)["embargo_until_date"]) == "2999-01-01"


def test_changing_a_license_shows_up_at_once(db, owner):
    container_uuid = _publish(db, owner)
    record = _published_record(db, container_uuid)
    license_url = "https://creativecommons.org/publicdomain/zero/1.0/"
    graph = Graph()
    rdf.add(graph, URIRef(license_url), RDF.type, rdf.DJHT["License"], "uri")
    rdf.add(graph, URIRef(license_url), rdf.DJHT["id"], 2)
    rdf.add(graph, URIRef(license_url), rdf.DJHT["name"], "CC0", XSD.string)
    db.add_triples_from_graph(graph)

    assert db.admin_update_license(container_uuid, record["uuid"], license_url, owner, owner)
    assert _published_record(db, container_uuid)["license_url"] == license_url


def test_changing_a_doi_shows_up_at_once(db, owner):
    container_uuid = _publish(db, owner)
    record = _published_record(db, container_uuid)
    assert db.update_doi_after_publishing(record["uuid"], "dataset", "10.5072/new")
    assert _published_record(db, container_uuid)["doi"] == "10.5072/new"


def test_reserving_a_container_doi_shows_up_at_once(db, owner):
    """The container DOI is saved through a draft, but published versions show it too."""
    container_uuid = _publish(db, owner)
    record = _published_record(db, container_uuid)
    assert "container_doi" not in record
    assert "timeline_first_online" not in record

    draft_uuid = db.create_draft_from_published_dataset(container_uuid, owner)
    assert db.update_dataset(
        draft_uuid, owner, container_doi="10.5072/container", is_first_online=True
    )

    record = _published_record(db, container_uuid)
    assert record["container_doi"] == "10.5072/container"
    assert "timeline_first_online" in record


def test_changing_a_published_thumbnail_shows_up_at_once(db, owner):
    container_uuid, dataset_uuid = _insert_draft(db, owner)
    file_uuid = db.insert_file(
        name="a.png", size=1, dataset_uri=f"dataset:{dataset_uuid}", account_uuid=owner
    )
    _publish_draft(db, owner, container_uuid, 1)
    assert "thumb" not in _published_record(db, container_uuid)

    assert db.dataset_update_thumb(dataset_uuid, owner, file_uuid, "png", version=1)
    assert _published_record(db, container_uuid)["thumb"] == f"/thumbnails/{dataset_uuid}.png"


def test_removing_published_files_clears_the_public_lists(db, owner, queries):
    container_uuid = _publish(db, owner)
    record = _published_record(db, container_uuid)
    db.admin_remove_files_from_version(container_uuid, record["uuid"], [], owner, owner)

    queries.clear()
    _published_record(db, container_uuid)
    assert len(queries) == 1


def test_retracting_removes_it_from_the_public_lists(db, owner):
    container_uuid = _publish(db, owner)
    record = _published_record(db, container_uuid)
    assert _titles(_public_list(db)) == ["Published"]

    assert db.admin_retract_dataset(container_uuid, record["uuid"], owner, owner)
    assert _public_list(db) == []


@pytest.mark.parametrize("change", ["publish", "embargo"])
def test_a_visitor_during_the_change_does_not_keep_the_old_list(db, owner, monkeypatch, change):
    """A list that is read and cached just before the update lands must not stay."""
    container_uuid = _publish(db, owner, "First")
    record = _published_record(db, container_uuid)
    update = db.sparql.update

    def update_after_a_visit(*args, **kwargs):
        _public_list(db)
        return update(*args, **kwargs)

    if change == "publish":
        second, _ = db.insert_dataset(title="Second", account_uuid=owner)
        monkeypatch.setattr(db.sparql, "update", update_after_a_visit)
        _publish_draft(db, owner, second, 1)
        assert _titles(_public_list(db)) == ["First", "Second"]
    else:
        monkeypatch.setattr(db.sparql, "update", update_after_a_visit)
        assert db.admin_update_embargo(record["uuid"], "2999-01-01")
        assert str(_public_list(db)[0]["embargo_until_date"]) == "2999-01-01"


@pytest.mark.parametrize(
    "parameters",
    [{"collection_uri": f"collection:{uuid.uuid4()}"}, {"private_link_id_string": "abc"}],
)
def test_collection_contents_and_private_links_follow_the_draft_changes(db, queries, parameters):
    """These change without anything being published."""
    db.datasets(is_published=True, is_latest=True, **parameters)
    db.cache.invalidate_by_prefix("datasets")

    queries.clear()
    db.datasets(is_published=True, is_latest=True, **parameters)
    assert len(queries) == 1
