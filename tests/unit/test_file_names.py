"""File names may include folders, such as 'raw/microscopy/image1.tif'.

Covers the file_names service that checks such names, and the routes that
store them: the v3 upload and the v2 file registration, on the new and the
legacy stack.
"""

import logging

import pytest
from fastapi.testclient import TestClient
from werkzeug.test import Client

from djehuty.application import create_app
from djehuty.services import file_names
from djehuty.utils import convenience
from djehuty.web.config import config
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


def test_check_for_clash_reads_the_dataset_files():
    class _Files:
        def dataset_files(self, dataset_uri, account_uuid):
            assert (dataset_uri, account_uuid) == ("dataset:d", "a1")
            return [{"name": "raw"}, {"uuid": "a-link-without-a-name"}]

    file_names.check_for_clash(_Files(), "dataset:d", "a1", "notes.txt")
    with pytest.raises(file_names.FileNameConflictError) as error:
        file_names.check_for_clash(_Files(), "dataset:d", "a1", "raw/image1.tif")
    assert error.value.code == "FileNameConflict"
    # The message does not repeat the other file's name
    assert "raw" not in str(error.value)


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
    "sent", [None, "", "../image1.tif", "raw/../../image1.tif", "/", "raw/", "raw\\..\\x.tif"]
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


def _register(post, name):
    return post(
        f"/v2/account/articles/{CONTAINER_UUID}/files",
        json={"name": name, "size": 6, "md5": "d" * 32},
        headers={"Accept": "application/json"},
    )


@pytest.mark.parametrize("sent", ["/raw//microscopy/image1.tif", "raw\\microscopy\\image1.tif"])
def test_register_stores_the_folders(stack, sent):
    post, db = stack
    response = _register(post, sent)
    assert response.status_code == 201
    assert db.inserted[-1]["name"] == "raw/microscopy/image1.tif"


@pytest.mark.parametrize("name", ["", "raw/../image1.tif", "raw/"])
def test_register_refuses_a_bad_name(stack, name):
    post, db = stack
    response = _register(post, name)
    assert response.status_code == 400
    assert _json(response)["code"] == "InvalidFileName"
    assert db.inserted == []


def test_register_refuses_a_file_that_is_also_a_folder(stack):
    post, db = stack
    db.existing_names = ["raw"]
    response = _register(post, "raw/image1.tif")
    assert response.status_code == 400
    assert _json(response)["code"] == "FileNameConflict"
    assert db.inserted == []
