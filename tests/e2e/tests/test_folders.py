"""
Folder tests: datasets whose files are in folders.

Covers:
    - Upload a folder with the "select a folder" button
    - A file named like a folder is refused, and the page says why
    - The dataset page shows the files in folders that open and close,
      with the top levels open
    - A single file downloads under its own name
    - The "download all files" ZIP keeps the folders
"""

import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from helpers.dataset import create_draft_dataset
from helpers.publish import create_private_link
from pages.dataset_editor_page import DatasetEditorPage
from playwright.sync_api import Page, expect

# The folder 'survey' to upload: each file's name and content
FOLDER_FILES = {
    "survey/README.md": b"About this survey\n",
    "survey/raw/notes.txt": b"Field notes\n",
    "survey/raw/microscopy/image1.txt": b"Not really an image\n",
    "survey/raw/microscopy/day2/image2.txt": b"Not really an image either\n",
}
DEEP_IMAGE = "survey/raw/microscopy/day2/image2.txt"


@pytest.fixture()
def folder(tmp_path: Path) -> str:
    """Create the folder 'survey', with its subfolders, and return its path."""
    for name, content in FOLDER_FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return str(tmp_path / "survey")


@pytest.fixture()
def dataset_with_folder(authenticated_page: Page, folder: str) -> Iterator[DatasetEditorPage]:
    """Create a draft dataset, upload the folder, and yield the editor.

    Tears down by deleting the dataset after the test.
    """
    url = create_draft_dataset(authenticated_page)
    editor = DatasetEditorPage(authenticated_page)
    editor.wait_for_ready()
    editor.upload_folder(folder, expected_count=len(FOLDER_FILES))
    yield editor
    authenticated_page.goto(url)
    authenticated_page.wait_for_load_state("domcontentloaded")
    DatasetEditorPage(authenticated_page).delete()


@pytest.mark.files
class TestFolders:
    """Test datasets whose files are in folders."""

    def test_upload_a_folder_keeps_its_folders(self, dataset_with_folder, screenshot):
        """Every file of the folder is stored with its folders in its name."""
        editor = dataset_with_folder
        screenshot(editor.page, "editor-after-folder-upload")
        assert sorted(editor.get_file_names()) == sorted(FOLDER_FILES)

    def test_a_refused_upload_says_why(self, dataset_with_folder, tmp_path: Path, screenshot):
        """A file named like a folder of the dataset is refused, and the page says why."""
        editor = dataset_with_folder
        page = editor.page
        # A file named just 'survey', next to the folder 'survey' already uploaded
        single = tmp_path / "single"
        single.mkdir()
        (single / "survey").write_bytes(b"A file named like the folder\n")

        with page.expect_file_chooser() as fc_info:
            page.locator("form#dropzone-field").click()
        fc_info.value.set_files(str(single / "survey"))

        expect(page.locator("#message")).to_contain_text(
            "Failed to upload survey: "
            "A file and a folder in the same dataset must not share a name."
        )
        screenshot(page, "refused-upload-message")
        # The refused file was not added: ask the server, as the file table on
        # the page shows the same 3 files until it is drawn again
        response = page.request.get(f"/v2/account/articles/{editor.container_uuid}/files")
        assert response.ok
        assert sorted(record["name"] for record in response.json()) == sorted(FOLDER_FILES)

    def test_dataset_page_shows_the_folders(self, dataset_with_folder, screenshot):
        """The dataset page shows the files in folders, and downloads one by its own name."""
        editor = dataset_with_folder
        page = editor.page
        link_id = create_private_link(page, editor.container_uuid)
        page.goto(f"/private_datasets/{link_id}")

        files = page.locator("#files")
        expect(files.locator("h3")).to_have_text(f"Files ({len(FOLDER_FILES)})")
        # Folders 3 levels deep or less start open (file_names.OPEN_LEVELS)
        image = files.get_by_role("link", name="image1.txt", exact=True)
        deep_image = files.get_by_role("link", name="image2.txt", exact=True)
        expect(image).to_be_visible()
        expect(deep_image).to_be_hidden()
        files.locator("summary", has_text="day2").click()
        expect(deep_image).to_be_visible()
        expect(deep_image).to_have_attribute("title", DEEP_IMAGE)
        screenshot(page, "dataset-page-folders-open")

        with page.expect_download() as download_info:
            deep_image.click()
        download = download_info.value
        assert download.suggested_filename == "image2.txt"
        assert Path(download.path()).read_bytes() == FOLDER_FILES[DEEP_IMAGE]

    def test_zip_keeps_the_folders(self, dataset_with_folder):
        """The 'download all files' ZIP has the files in their folders."""
        editor = dataset_with_folder
        response = editor.page.request.get(
            f"/ndownloader/items/{editor.container_uuid}/versions/draft"
        )
        assert response.ok
        with zipfile.ZipFile(io.BytesIO(response.body())) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            assert {name: archive.read(name) for name in names} == FOLDER_FILES
