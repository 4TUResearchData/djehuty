"""Tests for the admin_update_license.sparql template.

The licence update writes the new licence with this query. When DataCite
refuses a DOI record, the undo writes the old licence back with the same
query. For a dataset that had no licence, the undo passes None, and the query
must then only delete the licence.
"""

import os

from jinja2 import Environment, FileSystemLoader

TEMPLATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "src",
    "djehuty",
    "web",
    "resources",
    "sparql_templates",
)

CONTAINER_UUID = "f0e1d2c3-b4a5-6789-a123-456789abcdef"
DATASET_UUID = "a1b2c3d4-e5f6-7890-b234-567890abcdef"
NEW_LICENSE = "https://creativecommons.org/publicdomain/zero/1.0/"


def _render_update_license(new_license_url):
    environment = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=True)
    return environment.get_template("admin_update_license.sparql").render(
        {
            "state_graph": "djehuty://test",
            "container_uri": f"container:{CONTAINER_UUID}",
            "dataset_uri": f"dataset:{DATASET_UUID}",
            "new_license_url": new_license_url,
        }
    )


def test_clearing_the_licence_inserts_nothing():
    """With None, the query only deletes the licence. It must not insert the
    text "None" as a licence."""
    query = _render_update_license(None)
    changes = query.split("WHERE", 1)[0]
    assert "?dataset djht:license ?current_license" in changes
    assert "INSERT" not in changes
    assert "None" not in query


def test_setting_a_licence_replaces_the_old_one():
    """With a URL, the query deletes the old licence and inserts the new one."""
    query = _render_update_license(NEW_LICENSE)
    changes = query.split("WHERE", 1)[0]
    assert "?dataset djht:license ?current_license" in changes
    assert f"?dataset djht:license <{NEW_LICENSE}>" in changes
