"""Tests for searching in published datasets.

A search runs two queries: one finds the datasets for a single page of results,
the other retrieves their details.  These tests use the real ``SparqlInterface``
with an in-memory store, so they do not need Virtuoso.
"""

import json
import tempfile

import pytest
from rdflib import RDFS, XSD, Graph, URIRef
from werkzeug.test import Client

from djehuty.utils import rdf
from djehuty.web.config import config
from djehuty.web.database import SparqlInterface
from djehuty.web.wsgi import WebServer

OLDEST = "Solar panel measurements"
MIDDLE = "River depth survey"
NEWEST = "Wind and solar yield"
DRAFT = "Solar draft"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(config, "endpoint", "memory://test")
    monkeypatch.setattr(config, "update_endpoint", None)
    monkeypatch.setattr(config, "state_graph", "https://data.4tu.nl/portal/test")
    monkeypatch.setattr(config, "disable_collaboration", True)
    interface = SparqlInterface()
    interface.setup_sparql_endpoint()
    interface.cache.storage = tempfile.mkdtemp()
    graph = Graph()
    graph.add((rdf.DJHT["DatasetContainer"], RDFS.subClassOf, rdf.DJHT["Container"]))
    interface.add_triples_from_graph(graph)

    owner = interface.insert_account(email="o@example.org", first_name="O", last_name="W")
    authors = [
        URIRef(rdf.uuid_to_uri(interface.insert_author(full_name=name), "author"))
        for name in ("Ada Lovelace", "Grace Hopper", "Mary Jackson")
    ]

    # Not in order of publication, so that the order must come from the date.
    add(interface, owner, MIDDLE, "2022-05-01", group_id=2, description="Collected by boat")
    add(interface, owner, NEWEST, "2024-05-01", group_id=1, description="Collected by drone")
    add(
        interface,
        owner,
        OLDEST,
        "2020-05-01",
        group_id=1,
        description="Collected on a roof",
        authors=authors,
        tags=[{"tag": "energy"}, {"tag": "rooftop"}, {"tag": "solar energy"}],
    )
    interface.insert_dataset(title=DRAFT, account_uuid=owner)
    return interface


def add(db, owner, title, date, **values):
    """Insert a dataset and publish it on DATE."""

    posted = f"{date}T10:00:00" if date else None
    container_uuid, uuid = db.insert_dataset(
        title=title, account_uuid=owner, posted=posted, **values
    )
    container = URIRef(rdf.uuid_to_uri(container_uuid, "container"))
    dataset = URIRef(rdf.uuid_to_uri(uuid, "dataset"))
    graph = Graph()
    graph.add((container, rdf.DJHT["latest_published_version"], dataset))
    versions = db.wrap_in_blank_node(uuid, "dataset", index=1)
    rdf.add(graph, container, rdf.DJHT["published_versions"], versions, "url")
    assert db.add_triples_from_graph(graph)


def search(db, *words, scope=None, **options):
    """Return the titles of the datasets that match all WORDS, in order."""

    query = {"operator": "AND", "search_for": list(words), "scope": scope}
    records = db.datasets(search_for=query, **{"is_latest": True, "use_cache": False, **options})
    return [record["title"] for record in records]


def record_queries(db, monkeypatch):
    """Return a list that gathers every query that is sent to the store."""

    queries = []
    run_query = db._SparqlInterface__run_query

    def run(query, *args, **kwargs):
        queries.append(query)
        return run_query(query, *args, **kwargs)

    monkeypatch.setattr(db, "_SparqlInterface__run_query", run)
    return queries


@pytest.mark.parametrize(
    ("word", "scope", "titles"),
    [
        ("solar", ["title"], [NEWEST, OLDEST]),
        ("boat", ["description"], [MIDDLE]),
        ("rooftop", ["tag"], [OLDEST]),
        ("hopper", ["author"], [OLDEST]),
        ("SOLAR", ["title"], [NEWEST, OLDEST]),
        ("hopper", ["title", "description", "tag"], []),
        ("rooftop", None, [OLDEST]),
        ("nowhere", None, []),
    ],
)
def test_search_looks_in_the_chosen_fields(db, word, scope, titles):
    assert search(db, word, scope=scope) == titles


@pytest.mark.parametrize(
    ("words", "titles"),
    [
        (("wind", "solar"), [NEWEST]),
        (("solar", "energy"), [OLDEST]),  # both are in one tag
        (("rooftop", "energy"), []),  # each is in a tag of its own
        (("solar", "drone"), []),  # one is in the title, the other in the description
    ],
)
def test_all_words_must_be_in_the_same_field(db, words, titles):
    assert search(db, *words) == titles


def test_dataset_with_many_tags_and_authors_is_found_once(db):
    assert search(db, "a", scope=["title", "tag", "author"]).count(OLDEST) == 1


def test_search_without_words_returns_all_published_datasets(db):
    assert search(db) == [NEWEST, MIDDLE, OLDEST]
    assert search(db, groups=[1]) == [NEWEST, OLDEST]


@pytest.mark.parametrize("is_latest", [True, None])
def test_drafts_are_never_found(db, is_latest):
    assert DRAFT not in search(db, "solar", is_latest=is_latest)


def test_deleted_datasets_are_not_found(db):
    records = db.datasets(is_latest=True, use_cache=False)
    uri = next(record["uri"] for record in records if record["title"] == NEWEST)
    graph = Graph()
    rdf.add(graph, URIRef(uri), rdf.DJHT["is_deleted"], True, XSD.boolean)
    db.add_triples_from_graph(graph)

    # With one result per page, a deleted dataset must not leave an empty page.
    assert search(db, "solar", limit=1) == [OLDEST]
    query = {"operator": "AND", "search_for": ["solar"], "scope": None}
    count = db.datasets(search_for=query, is_latest=True, return_count=True, use_cache=False)
    assert count == [{"datasets": 1}]


def test_pages_continue_where_the_previous_one_stopped(db):
    assert search(db, limit=2) == [NEWEST, MIDDLE]
    assert search(db, limit=2, offset=2) == [OLDEST]


def test_caller_can_choose_the_order(db):
    assert search(db, order="title", order_direction="asc") == [MIDDLE, OLDEST, NEWEST]
    assert search(db, order="timeline_posted", order_direction="asc") == [OLDEST, MIDDLE, NEWEST]


@pytest.mark.parametrize("order", ["unknown", "title) } UNION SELECT ?s WHERE { ?s ?p ?o"])
def test_unknown_order_is_ignored(db, monkeypatch, order):
    queries = record_queries(db, monkeypatch)
    assert search(db, order=order) == [NEWEST, MIDDLE, OLDEST]
    assert not any(order in query for query in queries)


@pytest.mark.parametrize("word", ['"', "\\", "'''", "} UNION { ?s ?p ?o", '") || ("a" = "a'])
def test_search_words_are_not_read_as_query_syntax(db, word):
    assert search(db, word) == []


def test_count_includes_matches_on_other_pages(db):
    query = {"operator": "AND", "search_for": ["solar"], "scope": None}
    count = db.datasets(search_for=query, is_latest=True, return_count=True, limit=1)
    assert count == [{"datasets": 2}]


def test_details_are_only_retrieved_for_the_page_that_is_shown(db, monkeypatch):
    queries = record_queries(db, monkeypatch)
    assert search(db, "solar", limit=1) == [NEWEST]

    assert len(queries) == 2
    assert "djht:description" in queries[1]
    assert queries[1].count("<dataset:") == 1


def test_no_details_are_retrieved_when_nothing_matches(db, monkeypatch):
    queries = record_queries(db, monkeypatch)
    assert search(db, "nowhere") == []
    assert len(queries) == 1


def test_more_than_a_hundred_results_are_complete_and_in_order(db):
    owner = db.insert_account(email="p@example.org", first_name="P", last_name="W")
    for number in range(105):
        add(db, owner, f"Series {number:03}", f"2010-{number // 28 + 1:02}-{number % 28 + 1:02}")

    titles = search(db, "series", limit=1000)
    assert titles == [f"Series {number:03}" for number in reversed(range(105))]


@pytest.mark.parametrize(
    ("body", "titles"),
    [
        ({"search_for": "solar"}, [NEWEST, OLDEST]),
        ({"search_for": '"solar yield"'}, [NEWEST]),
        ({"search_for": ""}, [NEWEST, MIDDLE, OLDEST]),
        ({}, [NEWEST, MIDDLE, OLDEST]),
        ({"groups": [2]}, [MIDDLE]),
        ({"page": 2, "page_size": 2}, [OLDEST]),
    ],
)
def test_search_endpoint(db, body, titles):
    server = WebServer()
    server.db = db
    server.log_access = lambda request: None
    response = Client(server).post(
        "/v3/datasets/search",
        data=json.dumps({"is_latest": 1, **body}),
        content_type="application/json",
        headers={"Accept": "application/json"},
    )

    assert response.status_code == 200
    assert [record["title"] for record in response.json] == titles


def test_dataset_with_two_dates_takes_one_place_on_the_page(db):
    records = db.datasets(is_latest=True, use_cache=False)
    uri = next(record["uri"] for record in records if record["title"] == NEWEST)
    graph = Graph()
    rdf.add(graph, URIRef(uri), rdf.DJHT["posted_date"], "2023-05-01T10:00:00", XSD.dateTime)
    db.add_triples_from_graph(graph)

    assert search(db, limit=2) == [NEWEST, MIDDLE]
    assert search(db, limit=2, offset=2) == [OLDEST]


def test_titles_are_sorted_without_looking_at_capitals_and_leading_spaces(db):
    owner = db.insert_account(email="p@example.org", first_name="P", last_name="W")
    add(db, owner, "  sand transport", "2021-01-01")
    add(db, owner, "apple harvest", "2021-01-02")

    titles = ["apple harvest", MIDDLE, "  sand transport", OLDEST, NEWEST]
    assert search(db, order="title", order_direction="asc") == titles
    assert search(db, order="title", order_direction="desc") == titles[::-1]


@pytest.mark.parametrize(
    ("direction", "titles"),
    [("asc", [OLDEST, MIDDLE, NEWEST]), ("desc", [NEWEST, MIDDLE, OLDEST])],
)
def test_datasets_without_a_date_come_last(db, direction, titles):
    owner = db.insert_account(email="p@example.org", first_name="P", last_name="W")
    add(db, owner, "Undated", None)

    found = search(db, order="timeline_posted", order_direction=direction)
    assert found == [*titles, "Undated"]
