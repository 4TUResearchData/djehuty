"""
The edit form of a new-version draft lists the same references, keywords
and funding as the draft's preview.

The form fetches these lists through the API, the preview renders the
draft server-side. Once a container holds a published version and a
draft, both must read the draft.

Run with:
    cd tests/e2e && python -m pytest tests/test_draft_form_matches_preview.py -v
"""

from pathlib import Path

import pytest
from helpers.dataset import create_draft_dataset, get_container_uuid_from_url
from helpers.publish import create_private_link, fill_required_fields_and_publish
from pages.dataset_editor_page import DatasetEditorPage
from playwright.sync_api import Page, expect

PUBLISHED_REFERENCE = "https://doi.org/10.1234/published-reference"
PUBLISHED_TAGS = ["published-1", "published-2", "published-3", "published-4"]
PUBLISHED_FUNDING = "Published grant"

DRAFT_REFERENCE = "https://doi.org/10.1234/draft-only-reference"
DRAFT_TAG = "draft-only"
DRAFT_FUNDING = "Draft-only grant"


def _add_reference(page: Page, container_uuid: str, url: str):
    response = page.request.post(
        f"/v3/datasets/{container_uuid}/references", data={"references": [{"url": url}]}
    )
    assert response.ok, f"Add reference failed: {response.status} {response.text()}"


def _add_tag(page: Page, container_uuid: str, tag: str):
    response = page.request.post(f"/v3/datasets/{container_uuid}/tags", data={"tags": [tag]})
    assert response.ok, f"Add tag failed: {response.status} {response.text()}"


def _add_funding(page: Page, container_uuid: str, title: str):
    response = page.request.post(
        f"/v2/account/articles/{container_uuid}/funding",
        data={"funders": [{"title": title, "grant_code": "G-1", "funder_name": "Funder"}]},
    )
    assert response.ok, f"Add funding failed: {response.status} {response.text()}"


def _texts(locator) -> list[str]:
    return sorted(text.strip() for text in locator.all_text_contents())


@pytest.fixture()
def published_dataset(authenticated_page: Page, tmp_path: Path) -> str:
    """Publish v1 with one reference, four keywords and one funding."""
    test_file = tmp_path / "draft-form-test.txt"
    test_file.write_bytes(b"Draft form test file.\n")

    container_uuid = get_container_uuid_from_url(create_draft_dataset(authenticated_page))
    editor = DatasetEditorPage(authenticated_page)
    editor.wait_for_ready()
    editor.upload_file(str(test_file))
    editor.save()

    _add_reference(authenticated_page, container_uuid, PUBLISHED_REFERENCE)
    _add_funding(authenticated_page, container_uuid, PUBLISHED_FUNDING)
    fill_required_fields_and_publish(
        authenticated_page, container_uuid, tags=PUBLISHED_TAGS, title="Draft form test"
    )

    authenticated_page.goto("/login")
    authenticated_page.wait_for_url("**/my/dashboard**")
    for _ in range(5):
        response = authenticated_page.goto(f"/datasets/{container_uuid}")
        authenticated_page.wait_for_load_state("domcontentloaded")
        if response and response.status == 200 and authenticated_page.locator("#metadata").count():
            break
        authenticated_page.wait_for_timeout(3000)

    return container_uuid


@pytest.mark.versioning
def test_new_version_form_lists_what_the_preview_shows(
    authenticated_page: Page, published_dataset: str, screenshot
):
    page = authenticated_page
    container_uuid = published_dataset

    page.goto(f"/my/datasets/{container_uuid}/new-version-draft")
    page.wait_for_url("**/my/datasets/*/edit")
    _add_reference(page, container_uuid, DRAFT_REFERENCE)
    _add_tag(page, container_uuid, DRAFT_TAG)
    _add_funding(page, container_uuid, DRAFT_FUNDING)

    expected_references = sorted([PUBLISHED_REFERENCE, DRAFT_REFERENCE])
    expected_tags = sorted([*PUBLISHED_TAGS, DRAFT_TAG])
    expected_funding = sorted([PUBLISHED_FUNDING, DRAFT_FUNDING])

    page.goto(f"/my/datasets/{container_uuid}/edit")
    DatasetEditorPage(page).wait_for_ready()
    form_references = page.locator("#references-list tbody tr td:first-child a")
    form_tags = page.locator("#tags-list li span")
    form_funding = page.locator("#funding-list tbody tr td:first-child")
    expect(form_references).to_have_count(len(expected_references))
    expect(form_tags).to_have_count(len(expected_tags))
    expect(form_funding).to_have_count(len(expected_funding))
    screenshot(page, "draft-form-lists")

    assert _texts(form_references) == expected_references
    assert _texts(form_tags) == expected_tags
    assert _texts(form_funding) == expected_funding

    page.goto(f"/private_datasets/{create_private_link(page, container_uuid)}")
    page.wait_for_load_state("domcontentloaded")
    screenshot(page, "draft-preview-lists")

    assert _texts(page.locator("#references li a")) == expected_references
    assert _texts(page.locator("#tags a.public-button")) == expected_tags
    assert _texts(page.locator("#funding .funding_title")) == expected_funding
