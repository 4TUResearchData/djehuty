"""File names that include folders, such as 'raw/microscopy/image1.tif'.

A file's folders are part of its name: there is no separate folder record.
Both '/' and '\\' separate folders, and names are stored with '/' only.
Each web stack turns ``InvalidFileNameError`` into its own 400 response.
"""

import unicodedata
from collections.abc import Iterable

# Control characters, unpaired surrogates, and line and paragraph separators
_REFUSED_CATEGORIES = {"Cc", "Cs", "Zl", "Zp"}

OPEN_LEVELS = 3

# The dataset page nests folders this deep at most. The folders below are
# shown together as one folder, so a very deep name stays readable and
# cannot break the page.
NESTED_LEVELS = 20


class InvalidFileNameError(ValueError):
    """Raised for a file name that cannot be stored."""

    code = "InvalidFileName"


class FileNameConflictError(InvalidFileNameError):
    """Raised when a file and a folder in the dataset would share a name."""

    code = "FileNameConflict"


def normalize(name: str | None) -> str:
    """Return NAME tidied up, or raise InvalidFileNameError.

    The name is first put in Unicode NFC form, so the checks below see
    exactly what is stored. A '\\' separates folders just like '/', so a
    Windows path such as 'raw\\image1.tif' keeps its folder: it is stored
    as 'raw/image1.tif'. Empty and '.' parts are dropped, so
    '/raw//./image1.tif' becomes 'raw/image1.tif'.
    """
    if not name:
        raise InvalidFileNameError("A file name must not be empty.")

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

    return "/".join(parts)


def clashing_name(name: str, existing_names: Iterable[str | None]) -> str | None:
    """Return the first of EXISTING_NAMES that NAME clashes with, or None.

    Two names clash when the whole of one name is a folder in the other,
    such as a file named just 'data' and a file 'data/raw_data.csv': 'data'
    would be both a file and a folder, so a ZIP of both cannot be extracted.
    Equal names do not clash.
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


def check_for_clash(db, dataset_uri: str, account_uuid: str, name: str) -> None:
    """Raise FileNameConflictError when NAME clashes with a file of the dataset.

    The message does not repeat the other file's name.
    """
    files = db.dataset_files(dataset_uri=dataset_uri, account_uuid=account_uuid)
    if clashing_name(name, (record.get("name") for record in files)) is not None:
        raise FileNameConflictError(
            "A file and a folder in the same dataset must not share a name."
        )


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


def _new_folder(name: str | None, depth: int) -> dict:
    return {
        "name": name,
        "depth": depth,
        "open": depth <= OPEN_LEVELS,
        "count": 0,
        "files": [],
        "folders": {},
    }


def _sorted_folders(folder: dict) -> dict:
    """Turn the sub-folders of FOLDER into a list sorted by name, at every depth."""
    by_name = sorted(folder["folders"].items(), key=lambda item: (item[0].lower(), item[0]))
    folder["folders"] = [_sorted_folders(sub) for _, sub in by_name]
    return folder


def folder_tree(files: Iterable[dict]) -> dict:
    """Arrange FILES, records with a 'name', in their folders, for display.

    Returns the top folder. A folder is a dictionary with its 'files', in
    the order given, and its sub-'folders', sorted by name. Every folder
    has a 'count' of the files inside it, at any depth. A sub-folder also
    has its 'name', its 'depth' (1 for a folder at the top) and whether
    it starts 'open': it does when it is at most OPEN_LEVELS deep. Each
    file record is copied with a 'base_name': its own name without its
    folders. A file and a folder can share a name if they were stored
    before such clashes were refused: both are shown. Folders deeper than
    NESTED_LEVELS are shown as one folder named with their path.
    """
    top = _new_folder(None, 0)
    for record in files:
        *folder_names, own_name = _parts(record.get("name")) or [record.get("name") or ""]
        if len(folder_names) > NESTED_LEVELS:
            deepest = "/".join(folder_names[NESTED_LEVELS - 1 :])
            folder_names = [*folder_names[: NESTED_LEVELS - 1], deepest]
        folder = top
        folder["count"] += 1
        for folder_name in folder_names:
            if folder_name not in folder["folders"]:
                folder["folders"][folder_name] = _new_folder(folder_name, folder["depth"] + 1)
            folder = folder["folders"][folder_name]
            folder["count"] += 1
        folder["files"].append({**record, "base_name": own_name})
    return _sorted_folders(top)
