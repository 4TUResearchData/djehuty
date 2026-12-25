"""Checks that each update goes to the SPARQL endpoint once.

All request threads share one SparqlInterface. An update that is sent again,
such as the one that deletes a dataset's old authors, can arrive after the new
authors were saved and delete those too.
"""

import threading
from io import BytesIO
from types import SimpleNamespace
from urllib.error import URLError

import pytest
from rdflib import URIRef
from rdflib.plugins.stores import sparqlconnector

from djehuty.web import database
from djehuty.web.config import config

ACCOUNT = "11111111-1111-4111-8111-111111111111"
SAVED = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"
NO_RESULTS = b'{"head": {"vars": []}, "results": {"bindings": []}}'


class Endpoint:
    """Stands in for the SPARQL server and records the updates it gets."""

    def __init__(self):
        self.updates = []
        self.is_down = False
        self.drops_next = False
        self.first_arrived = threading.Event()
        self.answer_first = threading.Event()

    def urlopen(self, request):
        if self.is_down or self.drops_next:
            self.drops_next = False
            raise URLError("the endpoint is down")
        if request.get_header("Content-type", "").startswith("application/sparql-update"):
            self.updates.append(request.data.decode())
            if not self.first_arrived.is_set():
                self.first_arrived.set()
                self.answer_first.wait(timeout=5)
        headers = {"Content-Type": "application/sparql-results+json"}
        return SimpleNamespace(read=BytesIO(NO_RESULTS).read, headers=headers)

    def times_sent(self, item_uuid):
        return sum(update.count(item_uuid) for update in self.updates)


@pytest.fixture
def endpoint(monkeypatch):
    endpoint = Endpoint()
    monkeypatch.setattr(sparqlconnector, "urlopen", endpoint.urlopen)
    return endpoint


@pytest.fixture
def db(endpoint, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "endpoint", "http://sparql.invalid/sparql")
    monkeypatch.setattr(config, "update_endpoint", None)
    monkeypatch.setattr(config, "state_graph", "https://data.4tu.nl/portal/test")
    # An audit hook cannot be removed again, so keep it out of the other tests.
    monkeypatch.setattr(database.sys, "addaudithook", lambda hook: None)
    interface = database.SparqlInterface()
    interface.setup_sparql_endpoint()
    interface.cache.storage = str(tmp_path)
    return interface


def delete_authors(db, item_uuid):
    return db.delete_associations(item_uuid, ACCOUNT, "authors")


def read(db):
    db.container_items(item_uuid=OTHER)


def write(db):
    assert delete_authors(db, OTHER)


@pytest.mark.parametrize("other_request", [read, write])
def test_another_request_does_not_send_an_update_again(db, endpoint, other_request):
    saving = threading.Thread(target=delete_authors, args=(db, SAVED))
    saving.start()
    assert endpoint.first_arrived.wait(timeout=5)

    other_request(db)  # While the first update is still on its way.
    endpoint.answer_first.set()
    saving.join(timeout=5)

    assert endpoint.times_sent(SAVED) == 1
    assert endpoint.times_sent(OTHER) == (1 if other_request is write else 0)


def test_a_failed_update_is_not_sent_later(db, endpoint):
    endpoint.answer_first.set()
    endpoint.is_down = True
    assert not delete_authors(db, SAVED)

    endpoint.is_down = False
    write(db)

    assert endpoint.times_sent(SAVED) == 0
    assert endpoint.times_sent(OTHER) == 1


@pytest.mark.parametrize("authors", [[URIRef("author:new")], []])
def test_a_list_stays_as_it_was_when_the_old_one_cannot_be_deleted(
    db, endpoint, monkeypatch, authors
):
    endpoint.answer_first.set()
    monkeypatch.setattr(db, "container_items", lambda **_: [{"uri": f"dataset:{SAVED}"}])

    endpoint.drops_next = True
    assert not db.update_item_list(SAVED, ACCOUNT, authors, "authors")
    assert endpoint.updates == []

    assert db.update_item_list(SAVED, ACCOUNT, authors, "authors")
    assert len(endpoint.updates) == (2 if authors else 1)
