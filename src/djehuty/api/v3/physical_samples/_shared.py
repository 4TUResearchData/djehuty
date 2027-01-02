"""Shared helpers for the v3 physical-samples sub-resources."""

from typing import Annotated

from fastapi import Path

# Physical samples are not versioned: the "container" is the sample's identity.
# container_uuid is that version-independent id — the public
# /physical_sample/<id> URL and the IGSN both use it.
PhysicalSampleId = Annotated[
    str,
    Path(
        description=(
            "The physical sample's version-independent container UUID — the "
            "public /physical_sample/<id> URL and the IGSN use it."
        )
    ),
]

# Sub-resource path parameters. Each is the identifier returned by the matching
# list endpoint; naming the source stops callers from guessing.
CreatorId = Annotated[str, Path(description="The creator's `uuid` from `GET .../creators`.")]
DateId = Annotated[str, Path(description="The date's `uuid` from `GET .../dates`.")]
ResourceId = Annotated[
    str,
    Path(description="The related resource's `uuid` from `GET .../related-resources`."),
]
LinkId = Annotated[str, Path(description="The private link `id` from `GET .../private_links`.")]
ReviewerId = Annotated[str, Path(description="UUID of the reviewer account to assign.")]

# Error-response example bodies, matching what the exception handlers actually
# return (see djehuty/api/exceptions.py). A single-field validation error is an
# object; a multi-field one is a bare array of {field_name, message} entries.
ERR_NOT_FOUND = {"message": "This resource does not exist."}
ERR_FORBIDDEN = {"message": "Not allowed."}
ERR_SESSION = {"message": "Invalid or unknown session token", "code": "InvalidSessionToken"}
ERR_VALIDATION = {"message": "Invalid or missing field.", "code": "ValidationError"}
ERR_VALIDATION_LIST = [{"field_name": "field", "message": "Invalid or missing value."}]


def _resolve_physical_sample(
    db,
    container_uuid,
    account_uuid=None,
    is_published=False,
    is_latest=False,
    is_under_review=None,
    version=None,
):
    """Resolve a physical sample by container UUID, injecting ``uri``/``uuid``.

    Faithful to the legacy ``__physical_sample_by_id_or_uri``: returns None
    unless ``container_uuid`` is a valid UUID, reads the first matching record,
    and injects ``uri`` ("physical-sample:<sample_uuid>") and ``uuid`` (the
    sample_uuid). Returns None on an empty result.
    """
    from djehuty.utils.convenience import parses_to_int
    from djehuty.web import validator

    try:
        if version is not None and not parses_to_int(version):
            return None
        if not validator.is_valid_uuid(container_uuid):
            return None
        sample = db.physical_samples(
            container_uuid=container_uuid,
            is_published=is_published,
            is_latest=is_latest,
            is_under_review=is_under_review,
            account_uuid=account_uuid,
        )[0]
        sample["uri"] = f"physical-sample:{sample['sample_uuid']}"
        sample["uuid"] = sample["sample_uuid"]
        return sample
    except IndexError:
        return None


def _category_list_from_request_input(db, parameters):
    """Return ``(categories, errors)`` from a request body's ``categories``.

    Faithful to the legacy ``__category_list_from_request_input``: accepts
    numeric ids or UUIDs, verifies each exists, and normalises each to
    ``{"uuid": ...}``. ``errors`` is None on success.
    """
    from djehuty.utils.convenience import parses_to_int
    from djehuty.web import validator

    errors: list = []
    records = validator.array_value(parameters, "categories", error_list=errors)
    if errors:
        return None, errors
    if records is None:
        return [], None

    for index, record in enumerate(records):
        if parses_to_int(record):
            category = db.category_by_id(category_id=record)
            if not category:
                return None, [
                    {"field_name": "categories", "message": f"No such category '{record}'."}
                ]
            records[index] = {"uuid": category["uuid"]}
        elif validator.is_valid_uuid(record):
            if not db.category_by_id(category_uuid=record):
                return None, [
                    {"field_name": "categories", "message": f"No such category '{record}'."}
                ]
            records[index] = {"uuid": record}

    return records, None
