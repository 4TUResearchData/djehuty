"""Tests for the order of published collections in the search results."""

import json
import tempfile

import pytest
from rdflib import RDFS, Graph, URIRef
from werkzeug.test import Client

from djehuty.utils import rdf
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface
from djehuty.web.wsgi import WebServer

BY_TITLE = ["apple harvest", "River depth", "  sand transport", "Solar panels"]
BY_DATE = ["Solar panels", "apple harvest", "  sand transport", "River depth"]


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(config, "endpoint", "memory://test")
    monkeypatch.setattr(config, "update_endpoint", None)
    monkeypatch.setattr(config, "state_graph", "https://data.4tu.nl/portal/test")
    interface = SparqlInterface()
    interface.setup_sparql_endpoint()
    interface.cache.storage = tempfile.mkdtemp()
    graph = Graph()
    graph.add((rdf.DJHT["CollectionContainer"], RDFS.subClassOf, rdf.DJHT["Container"]))
    interface.add_triples_from_graph(graph)

    owner = interface.insert_account(email="o@example.org", first_name="O", last_name="W")
    add(interface, owner, "River depth", "2023-05-01")
    add(interface, owner, "Solar panels", "2020-05-01")
    add(interface, owner, "  sand transport", "2022-05-01")
    add(interface, owner, "apple harvest", "2021-05-01")
    return interface


def add(db, owner, title, date):
    """Insert a collection and publish it on DATE."""

    posted = f"{date}T10:00:00" if date else None
    container_uuid, uuid = db.insert_collection(title=title, account_uuid=owner, posted=posted)
    container = URIRef(rdf.uuid_to_uri(container_uuid, "container"))
    graph = Graph()
    versions = db.wrap_in_blank_node(uuid, "collection", index=1)
    rdf.add(graph, container, rdf.DJHT["published_versions"], versions, "url")
    assert db.add_triples_from_graph(graph)


def search(db, order, direction, **options):
    """Return the titles of the published collections, in order."""

    records = db.collections(order=order, order_direction=direction, use_cache=False, **options)
    return [record.get("title") for record in records]


@pytest.mark.parametrize(("order", "titles"), [("title", BY_TITLE), ("timeline_posted", BY_DATE)])
def test_collections_are_sorted_across_pages(db, order, titles):
    for direction, expected in (("asc", titles), ("desc", titles[::-1])):
        first = search(db, order, direction, limit=2)
        second = search(db, order, direction, limit=2, offset=2)
        assert first + second == expected


@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_collections_without_a_title_or_date_come_last(db, direction):
    owner = db.insert_account(email="p@example.org", first_name="P", last_name="W")
    add(db, owner, None, "2019-05-01")
    add(db, owner, "Undated", None)

    assert search(db, "title", direction)[-1] is None
    assert search(db, "timeline_posted", direction)[-1] == "Undated"


def test_other_orders_still_work(db):
    assert sorted(search(db, "created_date", "asc")) == sorted(BY_TITLE)
    assert sorted(search(db, None, None)) == sorted(BY_TITLE)


@pytest.mark.parametrize(("direction", "titles"), [("asc", BY_TITLE), ("desc", BY_TITLE[::-1])])
def test_search_endpoint(db, direction, titles):
    server = WebServer()
    server.db = db
    server.log_access = lambda request: None
    response = Client(server).post(
        "/v2/collections/search",
        data=json.dumps({"order": "title", "order_direction": direction}),
        content_type="application/json",
        headers={"Accept": "application/json"},
    )

    assert response.status_code == 200
    assert [record["title"] for record in response.json] == titles
