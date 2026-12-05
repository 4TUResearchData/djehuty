"""File names that include folders, such as 'raw/microscopy/image1.tif'.

A file's folders are part of its name: there is no separate folder record.
Both '/' and '\\' separate folders, and names are stored with '/' only.
Each web stack turns ``InvalidFileNameError`` into its own 400 response.
"""

import unicodedata

# Control characters, unpaired surrogates, and line and paragraph separators
_REFUSED_CATEGORIES = {"Cc", "Cs", "Zl", "Zp"}


class InvalidFileNameError(ValueError):
    """Raised for a file name that cannot be stored."""

    code = "InvalidFileName"


class FileNameConflictError(InvalidFileNameError):
    """Raised when a file and a folder in the dataset would share a name."""

    code = "FileNameConflict"


def normalize(name):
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


def clashing_name(name, existing_names):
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
        if existing is not None and (existing in folders or existing.startswith(f"{name}/")):
            return existing
    return None


def check_for_clash(db, dataset_uri, account_uuid, name):
    """Raise FileNameConflictError when NAME clashes with a file of the dataset.

    The message does not repeat the other file's name.
    """
    files = db.dataset_files(dataset_uri=dataset_uri, account_uuid=account_uuid)
    if clashing_name(name, (record.get("name") for record in files)) is not None:
        raise FileNameConflictError(
            "A file and a folder in the same dataset must not share a name."
        )
