"""Unit tests for replacing an author's ORCID.

update_author.sparql must delete the author's existing orcid_id before it
inserts the new one. Its WHERE clause did not bind ?orcid, so the DELETE
matched nothing and every edit added another ORCID (issue #581).
"""

from rdflib import RDF, XSD, Literal, Namespace, URIRef

from djehuty.web import database
from djehuty.web.config import config

DJHT = Namespace("https://ontologies.data.4tu.nl/djehuty/0.0.1/")
STATE_GRAPH = "https://data.4tu.nl/portal/test"
ACCOUNT_UUID = "22222222-2222-4222-8222-222222222222"
AUTHOR_UUID = "11111111-1111-4111-8111-111111111111"
OLD_ORCID = "0000-0000-0000-0001"
NEW_ORCID = "0000-0000-0000-0002"


def test_changing_an_authors_orcid_removes_the_old_one(monkeypatch):
    """Replacing an ORCID leaves one orcid_id triple with the new value."""

    monkeypatch.setattr(config, "endpoint", "memory://")
    monkeypatch.setattr(config, "state_graph", STATE_GRAPH)
    db = database.SparqlInterface()
    db.setup_sparql_endpoint()

    author = URIRef(f"author:{AUTHOR_UUID}")
    account = URIRef(f"account:{ACCOUNT_UUID}")
    graph = URIRef(STATE_GRAPH)
    db.sparql.add((author, RDF.type, DJHT.Author, graph))
    db.sparql.add((author, DJHT.created_by, account, graph))
    db.sparql.add((author, DJHT.orcid_id, Literal(OLD_ORCID, datatype=XSD.string), graph))

    assert db.update_author(
        AUTHOR_UUID, ACCOUNT_UUID, "Ada", "Lovelace", "ada@example.org", NEW_ORCID
    )

    orcids = [
        str(value) for _, _, value, _ in db.sparql.quads((author, DJHT.orcid_id, None, graph))
    ]
    assert orcids == [NEW_ORCID]
