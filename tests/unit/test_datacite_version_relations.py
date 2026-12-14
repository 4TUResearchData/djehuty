"""The version links in the DataCite XML of a dataset.

A published dataset has a container DOI, which stands for the dataset as a
whole, and one DOI per version (container DOI + ".v1", ".v2", ...).
"""

from djehuty.web.xml_formatter import datacite_tree

NS = "{http://datacite.org/schema/kernel-4}"
CONTAINER_DOI = "10.4121/f0e1d2c3-b4a5-6789-a123-456789abcdef"


def _relations(doi, version):
    parameters = {
        "item": {"title": "A dataset", "description": "About it.", "version": version},
        "doi": doi,
        "container_doi": CONTAINER_DOI,
    }
    root = datacite_tree(parameters)
    return [
        (element.get("relationType"), element.text)
        for element in root.iter(f"{NS}relatedIdentifier")
    ]


def test_the_first_version_is_a_version_of_the_container():
    assert _relations(f"{CONTAINER_DOI}.v1", 1) == [("IsVersionOf", CONTAINER_DOI)]


def test_a_later_version_is_a_new_version_of_the_one_before():
    assert _relations(f"{CONTAINER_DOI}.v3", 3) == [
        ("IsVersionOf", CONTAINER_DOI),
        ("IsNewVersionOf", f"{CONTAINER_DOI}.v2"),
    ]


def test_the_container_has_every_version():
    assert _relations(CONTAINER_DOI, 3) == [
        ("HasVersion", f"{CONTAINER_DOI}.v1"),
        ("HasVersion", f"{CONTAINER_DOI}.v2"),
        ("HasVersion", f"{CONTAINER_DOI}.v3"),
    ]


def test_no_version_links_without_a_container_doi():
    parameters = {
        "item": {"title": "A dataset", "description": "About it.", "version": 2},
        "doi": f"{CONTAINER_DOI}.v2",
    }
    root = datacite_tree(parameters)
    assert root.find(f"{NS}relatedIdentifiers") is None


def test_the_container_keeps_a_retracted_newest_version():
    parameters = {
        "item": {"title": "A dataset", "description": "About it.", "version": 2},
        "doi": CONTAINER_DOI,
        "container_doi": CONTAINER_DOI,
        "highest_version": 3,
    }
    root = datacite_tree(parameters)

    links = [element.text for element in root.iter(f"{NS}relatedIdentifier")]

    assert links == [f"{CONTAINER_DOI}.v{number}" for number in (1, 2, 3)]
