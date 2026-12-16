"""File names that include folders, such as 'raw/microscopy/image1.tif'.

A file's folders are part of its name: there is no separate folder record.
Both '/' and '\\' separate folders, and names are stored with '/' only.
Each web stack turns ``InvalidFileNameError`` into its own 400 response.
"""

import re
import unicodedata
from collections.abc import Iterable
from typing import TypedDict

from djehuty.web.locks import Locks, LockTypes

# Control characters, unpaired surrogates, and line and paragraph separators
_REFUSED_CATEGORIES = {"Cc", "Cs", "Zl", "Zp"}

# A quoted name with '\' escapes, a quoted name without, or an unquoted one
_FILENAME_IN_HEADERS = re.compile(
    r'filename=(?:"((?:[^"\\\r\n]|\\[^\r\n])*)"|"([^"\r\n]*)"|([^;\r\n]*))'
)
_ESCAPED = re.compile(r'\\([\\"])')

MAX_PART_LENGTH = 255  # each folder, and the file itself
MAX_NAME_LENGTH = 1024  # the whole name, folders included
MAX_SENT_LENGTH = 4 * MAX_NAME_LENGTH
_PART_TOO_LONG = f"Each folder and file name must be at most {MAX_PART_LENGTH} characters long."
_TOO_LONG = f"A file name, folders included, must be at most {MAX_NAME_LENGTH} characters long."
OPEN_LEVELS = 3
NESTED_LEVELS = 20

_locks = Locks()


class InvalidFileNameError(ValueError):
    """Raised for a file name that cannot be stored."""

    code = "InvalidFileName"


class FileNameConflictError(InvalidFileNameError):
    """Raised when a file and a folder in the dataset would share a name."""

    code = "FileNameConflict"


class Folder(TypedDict):
    """A folder of the dataset page's file list, as folder_tree gives it."""

    name: str | None  # None for the top folder
    depth: int  # 0 for the top folder
    open: bool  # starts open on the dataset page
    count: int  # the files inside it, at any depth
    files: list[dict]  # in the order given, each with a 'base_name'
    folders: list["Folder"]  # sorted by name


def name_from_headers(part_headers: str) -> str | None:
    """Return the file name in the headers of a multipart upload, or None."""
    match = _FILENAME_IN_HEADERS.search(part_headers)
    if match is None:
        return None
    escaped, quoted, unquoted = match.groups()
    if escaped is not None:
        return _ESCAPED.sub(r"\1", escaped)
    return quoted if quoted is not None else unquoted


def normalize(name: str | None) -> str:
    """Return NAME tidied up, or raise InvalidFileNameError.

    The name is first put in Unicode NFC form, so the checks below see
    exactly what is stored. A '\\' separates folders just like '/', so a
    Windows path such as 'raw\\image1.tif' keeps its folder: it is stored
    as 'raw/image1.tif'. Empty and '.' parts are dropped, so
    '/raw//./image1.tif' becomes 'raw/image1.tif'. In the tidied name, each
    folder and the file can be at most MAX_PART_LENGTH characters long, and
    the whole name at most MAX_NAME_LENGTH.
    """
    if not name:
        raise InvalidFileNameError("A file name must not be empty.")

    if len(name) > MAX_SENT_LENGTH:
        raise InvalidFileNameError(_TOO_LONG)

    name = unicodedata.normalize("NFC", name)

    if any(unicodedata.category(character) in _REFUSED_CATEGORIES for character in name):
        raise InvalidFileNameError(
            "A file name must not contain control characters, such as a line break or a tab."
        )

    name = name.replace("\\", "/")
    if name.rsplit("/", 1)[-1] in ("", "."):
        raise InvalidFileNameError("A file name must end with a file, not a folder.")

    parts = [part for part in name.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise InvalidFileNameError("A file name must not contain '..' as a folder or file name.")
    if any(len(part) > MAX_PART_LENGTH for part in parts):
        raise InvalidFileNameError(_PART_TOO_LONG)

    name = "/".join(parts)
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidFileNameError(_TOO_LONG)
    return name


def clashing_name(name: str, existing_names: Iterable[str | None]) -> str | None:
    """Return the first of EXISTING_NAMES that NAME clashes with, or None.

    Two names clash when one of them is a folder in the other, because a
    ZIP of both cannot be extracted:

        'data' and 'data/raw.csv'        clash
        'data/a.csv' and 'data/b.csv'    no clash: they share a folder
        'data' and 'data'                no clash: duplicates are allowed
    """
    folders = set()
    folder = name
    while "/" in folder:
        folder = folder.rsplit("/", 1)[0]
        folders.add(folder)

    for existing in existing_names:
        stored = "/".join(_parts(existing))
        if stored in folders or stored.startswith(f"{name}/"):
            return existing
    return None


def add_file(
    db, dataset_uri: str, account_uuid: str, name: str | None, **fields: object
) -> str | None:
    """Add a file named NAME to the dataset, and return its UUID, or None.

    NAME comes from normalize, or is None for a link. Raises
    FileNameConflictError when NAME clashes with a file of the dataset.
    The file list is locked while it is read, checked and added to, so two
    uploads at the same moment cannot both pass the check, and it is read
    only once. The lock covers the threads of one process, or all
    processes under uWSGI. FIELDS go to the database's insert_file.
    """
    _locks.lock(LockTypes.FILE_LIST)
    try:
        files = db.dataset_files(dataset_uri=dataset_uri, account_uuid=account_uuid)
        if name is not None and clashing_name(name, (f.get("name") for f in files)) is not None:
            raise FileNameConflictError(
                "A file and a folder in the same dataset must not share a name."
            )
        return db.insert_file(
            dataset_uri=dataset_uri,
            account_uuid=account_uuid,
            name=name,
            existing_files=files,
            **fields,
        )
    finally:
        _locks.unlock(LockTypes.FILE_LIST)


def _parts(name: str | None) -> list[str]:
    """Return the folders and the file's own name in NAME, as a list.

    Empty and '.' parts are left out, so names stored before names were
    checked, such as '/raw//image1.tif', still give 'raw' and 'image1.tif'.
    Such names are put in Unicode NFC form too, as new names are.
    """
    name = unicodedata.normalize("NFC", name or "")
    return [part for part in name.split("/") if part not in ("", ".")]


def base_name(name: str | None) -> str | None:
    """Return the file's own name: NAME without its folders.

    'raw/microscopy/image1.tif' gives 'image1.tif'. A name without a usable
    last part, such as '/', is returned unchanged.
    """
    parts = _parts(name)
    if not parts or parts[-1] == "..":
        return name
    return parts[-1]


def _new_folder(name: str | None, depth: int) -> Folder:
    return {
        "name": name,
        "depth": depth,
        "open": depth <= OPEN_LEVELS,
        "count": 0,
        "files": [],
        "folders": [],
    }


def folder_tree(files: Iterable[dict]) -> Folder:
    """Arrange FILES, records with a 'name', in their folders, for display.

    Returns the top folder.

    - Folders deeper than NESTED_LEVELS are merged into one, named by path.
    - A file and a folder may share a name (older data): both are shown.
    """
    top = _new_folder(None, 0)
    folders: dict[tuple[str, ...], Folder] = {(): top}
    for record in files:
        *folder_names, own_name = _parts(record.get("name")) or [record.get("name") or ""]
        if len(folder_names) > NESTED_LEVELS:
            deepest = "/".join(folder_names[NESTED_LEVELS - 1 :])
            folder_names = [*folder_names[: NESTED_LEVELS - 1], deepest]
        folder = top
        folder["count"] += 1
        path: tuple[str, ...] = ()
        for folder_name in folder_names:
            path = (*path, folder_name)
            if path not in folders:
                folders[path] = _new_folder(folder_name, len(path))
                folder["folders"].append(folders[path])
            folder = folders[path]
            folder["count"] += 1
        folder["files"].append({**record, "base_name": own_name})

    for folder in folders.values():
        folder["folders"].sort(key=lambda sub: ((sub["name"] or "").lower(), sub["name"] or ""))
    return top
