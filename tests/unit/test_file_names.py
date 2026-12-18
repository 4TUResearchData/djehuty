"""File names may include folders, such as 'raw/microscopy/image1.tif'.

Covers the file_names service that checks such names, and the routes that
store them: the v3 upload and the v2 file registration, on the new and the
legacy stack. Also covers how the dataset page shows the folders, and the
name a downloaded file is saved under.
"""

import asyncio
import logging
import threading
import time

import jinja2
import pytest
from fastapi.testclient import TestClient
from werkzeug.http import parse_options_header
from werkzeug.test import Client
from werkzeug.wrappers import Response

from djehuty.application import create_app
from djehuty.services import file_names
from djehuty.utils import convenience
from djehuty.web import s3
from djehuty.web.config import config
from djehuty.web.locks import LockTypes
from djehuty.web.wsgi import WebServer

convenience.add_logging_level("ACCESS", logging.INFO + 5)
convenience.add_logging_level("AUDIT", logging.INFO + 6)

CONTAINER_UUID = "c" * 8 + "-cccc-4ccc-8ccc-" + "c" * 12
FILE_UUID = "f" * 8 + "-ffff-4fff-8fff-" + "f" * 12
DATASET = {
    "uuid": "d" * 8 + "-dddd-4ddd-8ddd-" + "d" * 12,
    "uri": "dataset:d",
    "container_uuid": CONTAINER_UUID,
    "account_uuid": "a1",
}
BOUNDARY = "djehuty-test-boundary"
CAFE_NFC = "Caf\u00e9"  # 'é' as one character, as Windows and Linux send it
CAFE_NFD = "Cafe\u0301"  # 'e' plus a combining accent, as macOS may send it
# Longer than 255 characters in all, though each folder and file name is shorter
DEEP_NAME = "raw/" + "a" * 200 + "/" + "b" * 200 + ".tif"
# Longer than 1024 characters in all
TOO_LONG_NAME = "a/" * 512 + "b"
PERSIAN = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645.txt"


# ---------------------------------------------------------------------------
# The service: normalize
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [
        ("data.csv", "data.csv"),
        ("raw/microscopy/image1.tif", "raw/microscopy/image1.tif"),
        ("a/b/c/d/e/f/g/deep.txt", "a/b/c/d/e/f/g/deep.txt"),
        ("/raw/image1.tif", "raw/image1.tif"),
        ("./raw//image1.tif", "raw/image1.tif"),
        ("raw/./image1.tif", "raw/image1.tif"),
        (".hidden", ".hidden"),
        ("notes..txt", "notes..txt"),
        ("...", "..."),
        ("Data (2024) & more/ünïcode [v2].txt", "Data (2024) & more/ünïcode [v2].txt"),
        # A backslash separates folders too, as in a Windows path: the name is
        # stored with '/'
        ("raw\\image1.tif", "raw/image1.tif"),
        ("raw\\microscopy/image1.tif", "raw/microscopy/image1.tif"),
        ("\\raw\\\\.\\image1.tif", "raw/image1.tif"),
        # Names are stored in Unicode NFC form
        (f"{CAFE_NFD}/a.csv", f"{CAFE_NFC}/a.csv"),
        # Invisible joining characters used in normal writing stay allowed
        (PERSIAN, PERSIAN),
    ],
)
def test_normalize_accepts(name, expected):
    assert file_names.normalize(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        # Missing or empty
        None,
        "",
        # Ends in a folder
        "/",
        "./",
        "//",
        ".",
        "raw/",
        "raw/.",
        "\\",
        "raw\\",
        "raw\\.",
        # Has a '..' part, also behind a backslash
        "..",
        "../image1.tif",
        "raw/../image1.tif",
        "raw/..",
        "..\\image1.tif",
        "raw\\..\\image1.tif",
        # Control characters, unpaired surrogates, line and paragraph separators
        "raw/\x00image1.tif",
        "raw/image1\n.tif",
        "raw\t/image1.tif",
        "raw/image1\x7f.tif",
        "raw/image1\x85.tif",
        "raw/image1\ud800.tif",
        "raw/image1\u2028.tif",
        "raw/image1\u2029.tif",
    ],
)
def test_normalize_refuses(name):
    with pytest.raises(file_names.InvalidFileNameError) as error:
        file_names.normalize(name)
    assert error.value.code == "InvalidFileName"


def test_normalize_limits_each_folder_and_file_name():
    name = "a" * 255 + "/" + "b" * 255
    assert file_names.normalize(name) == name
    for name in ("a" * 256, "a" * 256 + "/b.txt"):
        with pytest.raises(file_names.InvalidFileNameError, match="Each folder and file"):
            file_names.normalize(name)
    with pytest.raises(file_names.InvalidFileNameError, match="Each folder and file"):
        file_names.normalize("क़" * 128)


def test_normalize_limits_the_length_of_the_whole_name():
    name = ("a" * 254 + "/") * 4 + "b" * 4
    assert len(name) == 1024
    assert file_names.normalize(name) == name
    with pytest.raises(file_names.InvalidFileNameError, match="folders included"):
        file_names.normalize(name + "b")
    assert file_names.normalize("//./" + name) == name
    limit = file_names.MAX_SENT_LENGTH
    assert file_names.normalize("/" * (limit - 20) + "a" * 20) == "a" * 20
    for name in ("/" * (limit - 19) + "a" * 20, "/" * 1_000_000 + "a.txt"):
        with pytest.raises(file_names.InvalidFileNameError, match="folders included"):
            file_names.normalize(name)


# ---------------------------------------------------------------------------
# The service: the name in the headers of an upload
# ---------------------------------------------------------------------------

_PART = 'Content-Disposition: form-data; name="file"; '


@pytest.mark.parametrize(
    "headers, name",
    [
        (f'{_PART}filename="a.txt"\r\nContent-Type: text/plain\r\n', "a.txt"),
        # Browsers and curl quote the name, so it may contain ';'
        (f'{_PART}filename="results; final/a.csv"\r\n', "results; final/a.csv"),
        # Backslashes are kept, and a '"' in the name arrives as '%22'
        (f'{_PART}filename="raw\\microscopy\\a.tif"\r\n', "raw\\microscopy\\a.tif"),
        (f'{_PART}filename="say %22hi%22.txt"\r\n', "say %22hi%22.txt"),
        # Go's mime/multipart sends '\"' and '\\' instead
        (f'{_PART}filename="say \\"hi\\".txt"\r\n', 'say "hi".txt'),
        (f'{_PART}filename="raw\\\\microscopy\\\\a.tif"\r\n', "raw\\microscopy\\a.tif"),
        # A browser name that ends in '\' is read as before
        (f'{_PART}filename="abc\\"\r\n', "abc\\"),
        # An unquoted name runs to the next ';' or the end of the line
        (f"{_PART}filename=a.txt; size=5\r\n", "a.txt"),
        (f"{_PART}filename=a.txt\r\nContent-Type: text/plain\r\n", "a.txt"),
        (f'{_PART}filename=""\r\n', ""),
        ('Content-Disposition: form-data; name="file"\r\n', None),
    ],
)
def test_name_from_headers(headers, name):
    assert file_names.name_from_headers(headers) == name


# ---------------------------------------------------------------------------
# The service: clashes between a file and a folder
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, existing_names, clash",
    [
        ("raw/image1.tif", ["raw"], "raw"),
        ("raw/microscopy/image1.tif", ["raw/microscopy"], "raw/microscopy"),
        ("raw", ["raw/image1.tif"], "raw/image1.tif"),
        ("raw", ["notes.txt", "raw/a/b.tif"], "raw/a/b.tif"),
        # Older names are read as the dataset page reads them
        ("raw", ["/raw//image1.tif"], "/raw//image1.tif"),
        ("raw/image1.tif", ["/raw/"], "/raw/"),
        # 'cafe' with a separate accent: the NFD form of 'café'
        ("café/x.csv", ["café"], "café"),
        # No clash: equal names, a shared prefix that is not a folder, no names
        ("raw/image1.tif", ["raw/image1.tif"], None),
        ("raw/image1.tif", ["ra", "raw2", "raw/image1"], None),
        ("rawdata/x.tif", ["raw"], None),
        ("raw", ["rawdata/x.tif"], None),
        ("raw/image1.tif", [None, "notes.txt"], None),
        ("raw/image1.tif", [], None),
    ],
)
def test_clashing_name(name, existing_names, clash):
    assert file_names.clashing_name(name, existing_names) == clash


class _FileList:
    """A dataset's file list, read with dataset_files and added to with insert_file."""

    def __init__(self, names, delay=0.0):
        self.records = [{"name": name} for name in names] + [{"uuid": "a-link-without-a-name"}]
        self.delay = delay
        self.reads = 0
        self.inserted = []

    def dataset_files(self, dataset_uri, account_uuid):
        assert (dataset_uri, account_uuid) == ("dataset:d", "a1")
        self.reads += 1
        records = list(self.records)
        time.sleep(self.delay)
        return records

    def insert_file(self, **kwargs):
        self.inserted.append(kwargs)
        self.records.append({"name": kwargs["name"]})
        return f"file-{len(self.inserted)}"


def _file_list_lock_is_free():
    lock = file_names._locks.locks[LockTypes.FILE_LIST]
    return not lock.locked()


def test_add_file_reads_the_file_list_once():
    db = _FileList(["raw"])
    assert file_names.add_file(db, "dataset:d", "a1", "notes.txt", size=3) == "file-1"
    assert db.reads == 1
    (inserted,) = db.inserted
    assert (inserted["name"], inserted["size"]) == ("notes.txt", 3)
    assert [record.get("name") for record in inserted["existing_files"]] == ["raw", None]
    assert _file_list_lock_is_free()


def test_add_file_refuses_a_file_that_is_also_a_folder():
    db = _FileList(["raw"])
    with pytest.raises(file_names.FileNameConflictError) as error:
        file_names.add_file(db, "dataset:d", "a1", "raw/image1.tif")
    assert error.value.code == "FileNameConflict"
    # The message does not repeat the other file's name
    assert "raw" not in str(error.value)
    assert db.inserted == []
    assert _file_list_lock_is_free()


def test_add_file_adds_a_link_without_a_name():
    db = _FileList(["raw"])
    assert file_names.add_file(db, "dataset:d", "a1", None, is_link_only=True) == "file-1"


def test_add_file_lets_one_of_two_clashing_uploads_at_the_same_moment_pass():
    # Reading the list is slow, so without the lock both uploads would read
    # it before either is added, and both would pass the check
    db = _FileList([], delay=0.2)
    results = []

    def add(name):
        try:
            results.append(file_names.add_file(db, "dataset:d", "a1", name))
        except file_names.FileNameConflictError as error:
            results.append(error.code)

    threads = [threading.Thread(target=add, args=(name,)) for name in ("raw", "raw/x.tif")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["FileNameConflict", "file-1"]
    assert len(db.inserted) == 1


# ---------------------------------------------------------------------------
# The routes, on both stacks
# ---------------------------------------------------------------------------


class _Cache:
    def invalidate_by_prefix(self, prefix):
        pass


class _Db:
    def __init__(self):
        self.cache = _Cache()
        self.inserted = []
        self.existing_names = []

    def account_by_session_token(self, token):
        return {"uuid": "a1", "email": "o@4tu.nl"} if token == "good" else None

    def account_by_uuid(self, uuid):
        return {"uuid": uuid, "email": "o@4tu.nl", "quota": 10**9}

    def account_storage_used(self, account_uuid):
        return 0

    def datasets(self, **kwargs):
        return [dict(DATASET)]

    def dataset_files(self, **kwargs):
        # The clash check must read the files of this dataset, as this account
        assert kwargs["dataset_uri"] == DATASET["uri"]
        assert kwargs["account_uuid"] == DATASET["account_uuid"]
        return [{"name": name} for name in self.existing_names]

    def insert_file(self, **kwargs):
        self.inserted.append(kwargs)
        return FILE_UUID

    def update_file(self, *args, **kwargs):
        return True

    def __getattr__(self, name):
        return lambda *args, **kwargs: []


@pytest.fixture(autouse=True)
def storage(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "storage", str(tmp_path))
    monkeypatch.setattr(config, "base_url", "http://localhost")
    return tmp_path


def _new_client(db):
    client = TestClient(create_app(db))
    client.cookies.set("djehuty_session", "good")
    return client


def _legacy_client(db, monkeypatch):
    monkeypatch.setattr(
        WebServer, "_WebServer__dataset_by_id_or_uri", lambda self, *a, **k: dict(DATASET)
    )
    monkeypatch.setattr(WebServer, "_WebServer__register_file_handle", lambda *a, **k: False)
    server = WebServer()
    server.db = db
    client = Client(server)
    client.set_cookie("djehuty_session", "good", domain="localhost")
    return client


@pytest.fixture(params=["new", "legacy"])
def stack(request, monkeypatch):
    """Yield a function that posts to the stack under test, and its database."""
    db = _Db()
    if request.param == "new":
        client = _new_client(db)

        def post(path, **kwargs):
            return client.post(path, **kwargs)

    else:
        client = _legacy_client(db, monkeypatch)

        def post(path, **kwargs):
            if "content" in kwargs:
                kwargs["data"] = kwargs.pop("content")
            return client.post(path, **kwargs)

    return post, db


def _json(response):
    """Werkzeug offers the JSON body as a property, httpx as a method."""
    return response.json() if callable(response.json) else response.json


def _multipart(filename, content=b"hello\n"):
    """Build an upload body by hand, so the filename is sent exactly as given.

    With FILENAME None, the part has no filename parameter at all.
    """
    disposition = 'form-data; name="file"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    head = (
        f"--{BOUNDARY}\r\n"
        f"Content-Disposition: {disposition}\r\n"
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    return head + content + f"\r\n--{BOUNDARY}--\r\n".encode("utf-8")


def _upload(post, filename):
    return post(
        f"/v3/datasets/{CONTAINER_UUID}/upload",
        content=_multipart(filename),
        headers={
            "Content-Type": f"multipart/form-data; boundary={BOUNDARY}",
            "Accept": "application/json",
        },
    )


@pytest.mark.parametrize(
    "sent, stored",
    [
        ("image1.tif", "image1.tif"),
        ("raw/microscopy/image1.tif", "raw/microscopy/image1.tif"),
        ("/raw//./image1.tif", "raw/image1.tif"),
        ("raw\\microscopy\\image1.tif", "raw/microscopy/image1.tif"),
        (f"{CAFE_NFD}/image1.tif", f"{CAFE_NFC}/image1.tif"),
        ("results; final/a.csv", "results; final/a.csv"),
        ('say \\"hi\\".txt', 'say "hi".txt'),
        ("raw\\\\microscopy\\\\image1.tif", "raw/microscopy/image1.tif"),
        (DEEP_NAME, DEEP_NAME),
    ],
)
def test_upload_stores_the_folders(stack, storage, sent, stored):
    post, db = stack
    response = _upload(post, sent)
    assert response.status_code == 200
    assert [record["name"] for record in db.inserted] == [stored]
    # On disk the file is still named after its UUID, whatever its folders
    assert [path.name for path in storage.iterdir()] == [f"{CONTAINER_UUID}_{FILE_UUID}"]


@pytest.mark.parametrize(
    "sent",
    [
        None,
        "",
        "../image1.tif",
        "raw/../../image1.tif",
        "/",
        "raw/",
        "raw\\..\\x.tif",
        "a" * 256,
        TOO_LONG_NAME,
    ],
)
def test_upload_refuses_a_bad_name(stack, storage, sent):
    post, db = stack
    response = _upload(post, sent)
    assert response.status_code == 400
    assert _json(response)["code"] == "InvalidFileName"
    assert db.inserted == []
    assert list(storage.iterdir()) == []


@pytest.mark.parametrize(
    "existing, sent",
    [
        ("raw", "raw/image1.tif"),
        ("raw/image1.tif", "raw"),
        ("raw", "raw\\image1.tif"),
    ],
)
def test_upload_refuses_a_file_that_is_also_a_folder(stack, storage, existing, sent):
    post, db = stack
    db.existing_names = [existing]
    response = _upload(post, sent)
    assert response.status_code == 400
    assert _json(response)["code"] == "FileNameConflict"
    assert existing not in _json(response)["message"]
    assert db.inserted == []
    assert list(storage.iterdir()) == []


def test_upload_still_allows_an_equal_name(stack):
    post, db = stack
    db.existing_names = ["raw/image1.tif"]
    response = _upload(post, "raw/image1.tif")
    assert response.status_code == 200
    assert [record["name"] for record in db.inserted] == ["raw/image1.tif"]


def test_the_new_upload_adds_the_file_in_a_worker_thread(monkeypatch):
    """add_file can wait for the file list lock, so it must not run on the
    event loop: other requests to the new stack would wait with it.
    """
    loops = []

    def add_file(*args, **kwargs):
        try:
            loops.append(asyncio.get_running_loop())
        except RuntimeError:
            loops.append(None)  # no event loop runs in a worker thread
        return FILE_UUID

    monkeypatch.setattr(file_names, "add_file", add_file)
    response = _upload(_new_client(_Db()).post, "image1.tif")
    assert response.status_code == 200
    assert loops == [None]


def _register(post, name):
    return post(
        f"/v2/account/articles/{CONTAINER_UUID}/files",
        json={"name": name, "size": 6, "md5": "d" * 32},
        headers={"Accept": "application/json"},
    )


@pytest.mark.parametrize(
    "sent, stored",
    [
        ("/raw//microscopy/image1.tif", "raw/microscopy/image1.tif"),
        ("raw\\microscopy\\image1.tif", "raw/microscopy/image1.tif"),
        (DEEP_NAME, DEEP_NAME),
    ],
)
def test_register_stores_the_folders(stack, sent, stored):
    post, db = stack
    response = _register(post, sent)
    assert response.status_code == 201
    assert db.inserted[-1]["name"] == stored


@pytest.mark.parametrize(
    "name", ["", "raw/../image1.tif", "raw/", TOO_LONG_NAME, "a" * 256, "क़" * 128]
)
def test_register_refuses_a_bad_name(stack, name):
    post, db = stack
    response = _register(post, name)
    assert response.status_code == 400
    assert _json(response)["code"] == "InvalidFileName"
    assert db.inserted == []


def test_register_refuses_a_name_sent_far_too_long_before_tidying_it(stack):
    post, db = stack
    limit = file_names.MAX_SENT_LENGTH
    assert _register(post, "/" * (limit - 5) + "a.txt").status_code == 201
    response = _register(post, "/" * (limit - 4) + "a.txt")
    assert response.status_code == 400
    assert _json(response)["code"] == "ValueTooLong"
    assert [record["name"] for record in db.inserted] == ["a.txt"]


def test_register_refuses_a_file_that_is_also_a_folder(stack):
    post, db = stack
    db.existing_names = ["raw"]
    response = _register(post, "raw/image1.tif")
    assert response.status_code == 400
    assert _json(response)["code"] == "FileNameConflict"
    assert db.inserted == []


# ---------------------------------------------------------------------------
# The service: a file's own name, and the folder tree
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [
        ("image1.tif", "image1.tif"),
        ("raw/microscopy/image1.tif", "image1.tif"),
        # Odd names: empty and '.' parts are skipped, and a name without a
        # usable last part comes back unchanged
        ("/raw//./image1.tif", "image1.tif"),
        ("raw/café.txt", "café.txt"),
        ("raw/", "raw"),
        ("raw/..", "raw/.."),
        ("/", "/"),
        ("", ""),
        (None, None),
    ],
)
def test_base_name(name, expected):
    assert file_names.base_name(name) == expected


def test_folder_tree():
    files = [
        {"uuid": "1", "name": "README.md"},
        {"uuid": "2", "name": "Results/microscopy/image1.tif"},
        {"uuid": "3", "name": "data/table.csv"},
        {"uuid": "4", "name": "Results/notes.txt"},
        {"uuid": "5", "name": "Results/microscopy/image2.tif"},
    ]
    top = file_names.folder_tree(files)

    assert top["count"] == 5
    assert [record["base_name"] for record in top["files"]] == ["README.md"]
    # Folders are sorted by name, whatever their case
    assert [folder["name"] for folder in top["folders"]] == ["data", "Results"]
    results = top["folders"][1]
    assert results["count"] == 3
    assert [record["base_name"] for record in results["files"]] == ["notes.txt"]
    (microscopy,) = results["folders"]
    # Files keep the order they were given in
    assert [(record["uuid"], record["base_name"]) for record in microscopy["files"]] == [
        ("2", "image1.tif"),
        ("5", "image2.tif"),
    ]
    # The records are copied with all their fields
    assert microscopy["files"][0]["name"] == "Results/microscopy/image1.tif"
    assert "base_name" not in files[1]


def test_folder_tree_opens_the_top_levels_only(monkeypatch):
    monkeypatch.setattr(file_names, "OPEN_LEVELS", 3)
    top = file_names.folder_tree([{"name": "a/b/c/d/e/deep.txt"}, {"name": "z/top.txt"}])
    a, z = top["folders"]
    (b,) = a["folders"]
    (c,) = b["folders"]
    (d,) = c["folders"]
    (e,) = d["folders"]
    assert [(folder["name"], folder["depth"], folder["open"]) for folder in (a, b, c, d, e, z)] == [
        ("a", 1, True),
        ("b", 2, True),
        ("c", 3, True),
        ("d", 4, False),
        ("e", 5, False),
        ("z", 1, True),
    ]


def test_folder_tree_shows_a_file_and_a_folder_with_the_same_name():
    top = file_names.folder_tree([{"name": "raw"}, {"name": "raw/image1.tif"}])
    assert [record["base_name"] for record in top["files"]] == ["raw"]
    assert [folder["name"] for folder in top["folders"]] == ["raw"]


def test_folder_tree_copes_with_names_stored_before_names_were_checked():
    top = file_names.folder_tree(
        [{"name": "/raw//./image1.tif"}, {"name": ""}, {"name": None}, {"uuid": "no-name"}]
    )
    (raw,) = top["folders"]
    assert (raw["name"], raw["count"]) == ("raw", 1)
    assert [record["base_name"] for record in raw["files"]] == ["image1.tif"]
    assert [record["base_name"] for record in top["files"]] == ["", "", ""]


def test_folder_tree_puts_both_forms_of_a_name_in_one_folder():
    # 'café' in its NFD form, as older names may be stored, and in NFC form
    top = file_names.folder_tree([{"name": "café/a.txt"}, {"name": "café/b.txt"}])
    assert [(folder["name"], folder["count"]) for folder in top["folders"]] == [("café", 2)]


def test_folder_tree_shows_the_deepest_folders_as_one(monkeypatch):
    monkeypatch.setattr(file_names, "NESTED_LEVELS", 2)
    top = file_names.folder_tree([{"name": "a/b/c/d/x.txt"}, {"name": "a/b/y.txt"}])
    (a,) = top["folders"]
    assert [folder["name"] for folder in a["folders"]] == ["b", "b/c/d"]
    (b, deepest) = a["folders"]
    assert [record["base_name"] for record in b["files"]] == ["y.txt"]
    assert [record["base_name"] for record in deepest["files"]] == ["x.txt"]


# ---------------------------------------------------------------------------
# The dataset page: the file list in its folders
# ---------------------------------------------------------------------------


def _file_list(files):
    """Render the dataset page's file list with the legacy stack's own Jinja setup."""
    template = WebServer().jinja.from_string(
        '{% from "file_tree.html" import file_list %}<ul>{{ file_list(tree, "c") }}</ul>'
    )
    return template.render(tree=file_names.folder_tree(files))


def test_the_file_list_shows_files_in_their_folders():
    html = _file_list(
        [
            {"uuid": "1", "name": "README.md", "size": 1200},
            {"uuid": "2", "name": "raw/image1.tif"},
            {"uuid": "3", "name": "raw/image2.tif"},
            {"uuid": "4", "name": "raw/deeper/notes.txt"},
            {"uuid": "5", "name": "docs/manual.pdf"},
        ]
    )
    # A folder opens and closes, and says how many files it holds
    assert '<summary>raw <span class="count">(3 files)</span></summary>' in html
    assert '<summary>docs <span class="count">(1 file)</span></summary>' in html
    # A file shows its own name, and a file in a folder its full name when hovered
    assert 'href="/file/c/2" title="raw/image1.tif">image1.tif</a>' in html
    assert 'href="/file/c/1">README.md</a>' in html
    assert "1,200 bytes" in html
    assert html.index("<summary>docs") < html.index("<summary>raw") < html.index("<summary>deeper")
    assert html.index(">README.md</a>") < html.index("<summary>docs")
    deeper = html.index("<summary>deeper")
    assert html.index(">image2.tif</a>") < deeper < html.index(">notes.txt</a>")


def test_the_file_list_opens_the_top_levels_only(monkeypatch):
    monkeypatch.setattr(file_names, "OPEN_LEVELS", 3)
    html = _file_list([{"uuid": "1", "name": "a/b/c/d/deep.txt"}])
    # 'a', 'b' and 'c' start open, 'd' starts closed
    assert html.count("<details open>") == 3
    assert html.count("<details>") == 1
    assert html.index("<summary>c ") < html.index("<details>") < html.index("<summary>d ")


def test_the_file_list_shows_a_very_deep_name():
    html = _file_list([{"uuid": "1", "name": "a/" * 1000 + "deep.txt"}])
    assert html.count("<summary>") == file_names.NESTED_LEVELS
    assert ">deep.txt</a>" in html


def test_the_file_list_shows_a_file_without_a_name():
    html = _file_list([{"uuid": "no-name"}])
    assert 'href="/file/c/no-name">unnamed file</a>' in html


def test_the_dataset_page_shows_the_file_list():
    """The dataset page passes the tree to the file list, and keeps the ZIP link."""
    files = [{"uuid": "1", "name": "README.md"}, {"uuid": "2", "name": "raw/image1.tif"}]
    jinja = WebServer().jinja.overlay(undefined=jinja2.ChainableUndefined)
    html = jinja.get_template("dataset.html").render(
        item={"container_uuid": "c", "version": 1},
        versions=[{"version": 1}],
        files=files,
        file_tree=file_names.folder_tree(files),
        files_size=12,
        member="other",
        member_url_name="other",
    )
    start = html.index('<div id="files">')
    files_html = html[start : html.index('<div id="download-all-files-message">', start)]
    assert '<summary>raw <span class="count">(1 file)</span></summary>' in files_html
    assert 'href="/file/c/2" title="raw/image1.tif">image1.tif</a>' in files_html
    assert 'href="/file/c/1">README.md</a>' in files_html
    assert 'href="/ndownloader/items/c/versions/1">download all files (zip)</a>' in files_html


def test_the_file_list_shows_names_as_text():
    html = _file_list([{"uuid": "1", "name": "<b>folder<b>/<img src=x onerror=alert(1)>.txt"}])
    assert "<b>" not in html and "<img" not in html
    assert "<summary>&lt;b&gt;folder&lt;b&gt; " in html
    assert "&lt;img src=x onerror=alert(1)&gt;.txt</a>" in html


# ---------------------------------------------------------------------------
# Downloading a single file
# ---------------------------------------------------------------------------


@pytest.fixture
def download(monkeypatch):
    """Yield a function that downloads a file with NAME, stored at PATH, from the legacy stack."""

    def get(name, path):
        record = {"container_uuid": CONTAINER_UUID, "name": name}
        monkeypatch.setattr(
            WebServer,
            "_WebServer__accessible_files_for_dataset",
            lambda self, *args, **kwargs: (dict(DATASET), dict(record)),
        )
        monkeypatch.setattr(WebServer, "_WebServer__filesystem_location", lambda self, info: path)
        monkeypatch.setattr(WebServer, "_WebServer__log_download_event", lambda *args: None)
        server = WebServer()
        server.db = _Db()
        return Client(server).get(f"/file/{CONTAINER_UUID}/{FILE_UUID}")

    return get


def test_a_download_is_saved_under_the_file_s_own_name(download, tmp_path):
    path = tmp_path / "stored"
    path.write_bytes(b"hello\n")
    response = download("raw/microscopy/image1.tif", str(path))
    assert response.status_code == 200
    disposition = parse_options_header(response.headers["Content-Disposition"])
    assert disposition == ("attachment", {"filename": "image1.tif"})
    assert response.get_data() == b"hello\n"


def test_a_download_from_s3_is_saved_under_the_file_s_own_name(download, monkeypatch):
    names = []

    def s3_response(self, request, streamer, name):
        names.append(name)
        return Response("from s3")

    monkeypatch.setattr(WebServer, "_WebServer__s3_download_response", s3_response)
    response = download("raw/microscopy/image1.tif", object.__new__(s3.S3DownloadStreamer))
    assert response.get_data() == b"from s3"
    assert names == ["image1.tif"]
