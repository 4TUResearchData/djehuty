"""DataCite DOI services, lifted AS-IS from the legacy wsgi.py handlers.

Covers reserving DOIs, saving them on datasets/collections, and pushing the
DataCite XML metadata for a publication. Never imports djehuty.web.wsgi.
"""

import base64
import logging
import re
from datetime import date

import requests

from djehuty.services import versioning
from djehuty.utils.convenience import (
    decimal_coords,
    landing_page_url,
    parses_to_int,
    self_or_value_or_none,
    value_or,
    value_or_none,
)
from djehuty.web import validator, xml_formatter
from djehuty.web.config import config

_log = logging.getLogger(__name__)


def standard_doi(container_uuid, version=None, container_doi=None):
    """Standard doi for datasets/collections."""
    if not container_doi:
        container_doi = f"{config.datacite_prefix}/{container_uuid}"
    doi = container_doi
    if version:
        doi += f".v{version}"
    return doi


def datacite_reserve_doi(doi=None):
    """Reserve a DOI at DataCite; returns the API response on success or None."""
    headers = {
        "Accept": "application/vnd.api+json",
        "Content-Type": "application/vnd.api+json",
    }
    attributes = {"doi": doi} if doi else {"prefix": config.datacite_prefix}
    json_data = {"data": {"type": "dois", "attributes": attributes}}

    try:
        response = requests.post(
            f"{config.datacite_url}/dois",
            headers=headers,
            auth=(config.datacite_id, config.datacite_password),
            timeout=60,
            json=json_data,
        )
        if response.status_code in (201, 422):
            return response.json()
        _log.error("DataCite responded with %s (%s)", response.status_code, response.text)
    except requests.exceptions.ConnectionError:
        _log.error("Failed to reserve a DOI due to a connection error.")

    return None


def reserve_and_save_doi(db, account_uuid, item, version=None, item_type="dataset"):
    """Reserve a DOI and store it on the item; returns the DOI or False.

    version = None/<integer> reserves DOI for dataset/container. Trying to
    reserve an already reserved DOI just returns the DOI.
    """
    if item is None or account_uuid is None:
        return False

    container_uuid = item["container_uuid"]
    doi = standard_doi(container_uuid, version, value_or_none(item, "container_doi"))
    if doi.split("/")[0] != config.datacite_prefix:
        _log.error("Doi %s of %s has wrong prefix", doi, container_uuid)
        return False

    data = datacite_reserve_doi(doi)
    if value_or_none(data, "errors"):
        return doi
    if data is None:
        return False

    try:
        doi_type = "doi" if version else "container_doi"
        more_parm = {doi_type: doi, "is_first_online": "timeline_first_online" not in item}
        if item_type == "dataset":
            derived_from = value_or_none(db.derived_from(item["uri"], limit=1), 0)
            if db.update_dataset(
                item["uuid"],
                account_uuid,
                derived_from=derived_from,
                time_coverage=value_or_none(item, "time_coverage"),
                publisher=value_or_none(item, "publisher"),
                mimetype=value_or_none(item, "format"),
                contributors=value_or_none(item, "contributors"),
                geolocation=value_or_none(item, "geolocation"),
                longitude=value_or_none(item, "longitude"),
                latitude=value_or_none(item, "latitude"),
                data_link=value_or_none(item, "data_link"),
                same_as=value_or_none(item, "same_as"),
                organizations=value_or_none(item, "organizations"),
                resource_title=value_or_none(item, "resource_title"),
                resource_doi=value_or_none(item, "resource_doi"),
                embargo_until_date=value_or_none(item, "embargo_until_date"),
                agreed_to_deposit_agreement=value_or(item, "agreed_to_deposit_agreement", False),
                agreed_to_publish=value_or(item, "agreed_to_publish", False),
                is_metadata_record=value_or(item, "is_metadata_record", False),
                is_embargoed=value_or(item, "is_embargoed", False),
                is_restricted=value_or(item, "is_restricted", False),
                categories=None,
                **more_parm,
            ):
                return doi
        else:
            if db.update_collection(item["uuid"], account_uuid, **more_parm):
                return doi
    except KeyError:
        pass

    _log.error(
        "Updating the %s %s for reserving DOI %s failed.",
        item_type,
        item["container_uuid"],
        doi,
    )
    return False


def parse_organizations(text):
    """Obscure procedure to split organizations by semicolon."""
    return [x for x in re.split(r"\s*[;\n]\s*", text) if x != ""]


def parse_contributors(text):
    """Procedure to split contributors by semicolon."""
    contributors = []
    for contributor in text.split(";\n"):
        if contributor:
            parts = contributor.split(" [orcid:", 1)
            contr_dict = {"name": parts[0]}
            if parts[1:]:
                contr_dict["orcid"] = parts[1][:-1]
            contributors.append(contr_dict)
    return contributors


def metadata_export_parameters(db, item_id, version=None, item_type="dataset", from_draft=False):
    """Collect parameters for various export formats."""
    container_uuid = item_id
    if parses_to_int(item_id):
        container_uuid = db.container_uuid_by_id(item_id)
    elif not validator.is_valid_uuid(item_id):
        return None

    is_dataset = item_type == "dataset"
    items_function = db.collections
    if is_dataset:
        items_function = db.datasets
    container = db.container(container_uuid, item_type=item_type, use_cache=False)
    current_version = version
    if not version:
        if from_draft:
            current_version = versioning.next_version(db, container_uuid)
        else:
            current_version = value_or(container, "latest_published_version_number", 0)

    item = None
    published_date = None
    if from_draft:
        try:
            item = items_function(container_uuid=container_uuid, is_published=False)[0]
            item["version"] = current_version
        except IndexError:
            _log.warning("No draft for %s.", item_id)
        published_date = date.today().isoformat()
    else:
        try:
            item = items_function(
                container_uuid=container_uuid, version=current_version, is_published=True
            )[0]
            if item is not None and "published_date" in item:
                published_date = item["published_date"][:10]
        except IndexError:
            _log.warning("Nothing found for %s %s version %s.", item_type, item_id, current_version)

    if item is None:
        return None

    item_uuid = item["uuid"]
    item_uri = f"{item_type}:{item_uuid}"
    lat = self_or_value_or_none(item, "latitude")
    lon = self_or_value_or_none(item, "longitude")
    lat_valid, lon_valid = decimal_coords(lat, lon)
    coordinates = {"lat_valid": lat_valid, "lon_valid": lon_valid}

    doi = value_or_none(item, "doi")
    if not bool(doi):
        doi = standard_doi(container_uuid, version, value_or_none(container, "doi"))
        _log.info("Using predicted DOI (%s) for %s.", doi, item_uri)

    parameters = {
        "item": item,
        "container_doi": value_or_none(container, "doi"),
        "doi": doi,
        "authors": db.authors(item_uri=item_uri, item_type=item_type),
        "categories": db.categories(item_uri=item_uri, limit=None),
        "tags": [tag["tag"] for tag in db.tags(item_uri=item_uri)],
        "published_year": published_date[:4] if published_date is not None else None,
        "published_date": published_date,
        "organizations": parse_organizations(value_or(item, "organizations", "")),
        "contributors": parse_contributors(value_or(item, "contributors", "")),
        "references": db.references(item_uri=item_uri, limit=None),
        "coordinates": coordinates,
        "highest_version": db.highest_version(container_uuid),
    }
    if is_dataset:
        parameters["fundings"] = db.fundings(item_uri=item_uri)
    return parameters


def is_enabled():
    """Whether changes may be sent to DataCite."""
    return config.in_production and not config.in_preproduction


def encoded_xml(parameters):
    """PARAMETERS as the base64 DataCite XML that the API expects."""
    xml = str(xml_formatter.datacite(parameters, indent=False), encoding="utf-8")
    xml = '<?xml version="1.0" encoding="UTF-8"?>' + xml.split("?>", 1)[1]
    return str(base64.b64encode(xml.encode("utf-8")), "utf-8")


def put_doi(doi, attributes):
    """Update a DOI at DataCite.  Returns True on success."""
    headers = {
        "Accept": "application/vnd.api+json",
        "Content-Type": "application/vnd.api+json",
    }

    try:
        response = requests.put(
            f"{config.datacite_url}/dois/{doi}",
            headers=headers,
            auth=(config.datacite_id, config.datacite_password),
            timeout=60,
            json={"data": {"attributes": attributes}},
        )
        if response.status_code == 201:
            return True
        if response.status_code == 200:
            _log.info("Doi %s already active, updated", doi)
            return True
        _log.error(
            "DataCite responded with %s for %s (%s)", response.status_code, doi, response.text
        )
    except requests.exceptions.RequestException as error:
        _log.error("Failed to update DOI %s: %s", doi, error)

    return False


def update_item_doi(db, item_id, version=None, item_type="dataset", from_draft=True):
    """Procedure to modify metadata of an existing doi."""
    parameters = metadata_export_parameters(
        db, item_id, version, item_type=item_type, from_draft=from_draft
    )
    return put_doi(
        parameters["doi"],
        {
            "event": "publish",
            "url": landing_page_url(
                item_id, version, item_type=item_type, base_url=config.base_url
            ),
            "xml": encoded_xml(parameters),
        },
    )


def retract_snapshot(db, container_uuid, plan):
    """Collect the metadata DataCite needs for the versions the plan is about to retract.

    Return {version number: metadata}, where the metadata is the result of
    metadata_export_parameters (DOI, title, authors, dates and so on), or None
    for a version that cannot be read.  Skip versions without a DOI.

    This is called before retract, which strips the metadata that the datacite XML is built from.
    """
    snapshot = {}
    for version in plan["selected"]:
        parameters = metadata_export_parameters(db, container_uuid, version=version["version"])
        if parameters is None or value_or_none(parameters["item"], "doi"):
            snapshot[version["version"]] = parameters

    return snapshot


def _retract_doi(doi, parameters, container_uuid, version):
    """Hides DOI, points it at the tombstone and records the withdrawal date."""
    withdrawn = {"date": date.today().isoformat(), "reason": "Retracted."}
    url = landing_page_url(container_uuid, version, base_url=config.base_url)
    attributes = {
        "event": "hide",
        "url": url,
        "xml": encoded_xml(dict(parameters, doi=doi, withdrawn=withdrawn)),
    }
    if put_doi(doi, attributes):
        return True

    _log.error("DataCite retract failed, replay by hand: doi=%s event=hide url=%s", doi, url)
    return False


def sync_after_retract(db, container_uuid, snapshot, plan):
    """Brings DataCite in line with a finished retract.  Returns warning strings."""
    warnings = []
    container_doi = value_or_none(db.container(container_uuid, use_cache=False), "doi")

    for number, parameters in snapshot.items():
        if parameters is None:
            warnings.append(f"Version {number} DOI was not hidden: version could not be read")
        elif not _retract_doi(parameters["doi"], parameters, container_uuid, number):
            warnings.append(f"{parameters['doi']} was not hidden: DataCite update failed")

    if not container_doi:
        warnings.append("DataCite was not updated: no container DOI")
        return warnings

    if plan["remaining"]:
        parameters = metadata_export_parameters(db, container_uuid)
        refreshed = parameters is not None and put_doi(
            container_doi,
            {
                "event": "publish",
                "url": landing_page_url(container_uuid, base_url=config.base_url),
                "xml": encoded_xml(dict(parameters, doi=container_doi)),
            },
        )
        if not refreshed:
            warnings.append(f"{container_doi} was not updated: DataCite update failed")
    else:
        readable = [number for number, parameters in snapshot.items() if parameters is not None]
        if not readable or not _retract_doi(
            container_doi, snapshot[max(readable)], container_uuid, None
        ):
            warnings.append(f"{container_doi} was not hidden: DataCite update failed")

    return warnings


def igsn_credentials():
    """Return (api_url, repository_id, password, prefix) for the IGSN repository.

    Physical samples are registered through the IGSN repository; datasets and
    collections through the regular DataCite one (see ``standard_doi``).
    """
    return (config.igsn_url, config.igsn_id, config.igsn_password, config.igsn_prefix)


def igsn_reserve_doi(doi=None):
    """Reserve an IGSN at DataCite; returns the API response on success or None."""
    api_url, repository_id, password, prefix = igsn_credentials()
    headers = {
        "Accept": "application/vnd.api+json",
        "Content-Type": "application/vnd.api+json",
    }
    attributes = {"doi": doi} if doi else {"prefix": prefix}
    json_data = {"data": {"type": "dois", "attributes": attributes}}

    try:
        response = requests.post(
            f"{api_url}/dois",
            headers=headers,
            auth=(repository_id, password),
            timeout=60,
            json=json_data,
        )
        if response.status_code in (201, 422):  # 422: already reserved
            return response.json()
        _log.error("DataCite responded with %s (%s)", response.status_code, response.text)
    except requests.exceptions.ConnectionError:
        _log.error("Failed to reserve an IGSN due to a connection error.")

    return None


def physical_sample_datacite_parameters(db, sample, doi):
    """Collect the parameters needed to render a physical sample's DataCite
    (IGSN) metadata."""
    container_uuid = sample["container_uuid"]
    sample_uri = f"physical-sample:{sample['sample_uuid']}"

    creators = db.physical_sample_creators(container_uuid, None, sample_uri=sample_uri)
    categories = db.categories(item_uri=sample_uri, limit=None)
    tags = [tag["tag"] for tag in db.tags(item_uri=sample_uri, limit=None)]
    dates = db.physical_sample_dates(container_uuid, None, sample_uri=sample_uri)
    related = db.physical_sample_related_resources(container_uuid, None, sample_uri=sample_uri)

    lat = self_or_value_or_none(sample, "latitude")
    lon = self_or_value_or_none(sample, "longitude")
    lat_valid, lon_valid = decimal_coords(lat, lon)

    # A physical sample is published once and keeps that publication date. Use
    # the Issued date recorded at first publication so re-publishing a
    # correction does not overwrite the IGSN's publicationYear/Issued with the
    # current date. Fall back to today only when it is somehow missing.
    issued_date = next(
        (
            value_or(entry, "date", None)
            for entry in dates
            if value_or(entry, "date_type", "") == "Issued"
        ),
        None,
    )
    published_date = issued_date or date.today().isoformat()

    sample["publisher"] = value_or(sample, "publisher", config.site_name)

    return {
        "item": sample,
        "doi": doi,
        "creators": creators,
        "categories": categories,
        "tags": tags,
        "dates": dates,
        "related_resources": related,
        "organizations": parse_organizations(value_or(sample, "organizations", "")),
        "published_date": published_date,
        "published_year": published_date[:4],
        "coordinates": {"lat_valid": lat_valid, "lon_valid": lon_valid},
    }


def register_physical_sample_doi(db, sample, account_uuid):
    """Reserve and register the IGSN for a physical sample at DataCite.

    Physical samples are not versioned, so there is a single IGSN per
    container. Returns True on success, False otherwise.
    """
    container_uuid = sample["container_uuid"]
    if config.igsn_prefix is None or config.igsn_url is None:
        _log.error("IGSN is not configured; cannot register sample %s.", container_uuid)
        return False

    doi = f"{config.igsn_prefix}/{container_uuid}"

    # Reserve the DOI. An 'errors' payload means it was already reserved,
    # harmless when (re)publishing.
    data = igsn_reserve_doi(doi)
    if data is None:
        return False

    parameters = physical_sample_datacite_parameters(db, sample, doi)
    xml = str(xml_formatter.datacite_physical_sample(parameters, indent=False), encoding="utf-8")
    # DataCite is very choosy about the XML prolog.
    xml = '<?xml version="1.0" encoding="UTF-8"?>' + xml.split("?>", 1)[1]
    encoded_bytes = base64.b64encode(xml.encode("utf-8"))

    api_url, repository_id, password, _ = igsn_credentials()
    headers = {
        "Accept": "application/vnd.api+json",
        "Content-Type": "application/vnd.api+json",
    }
    json_data = {
        "data": {
            "attributes": {
                "event": "publish",  # does no harm when already published
                "url": f"{config.base_url}/physical_sample/{container_uuid}",
                "xml": str(encoded_bytes, "utf-8"),
            }
        }
    }

    try:
        response = requests.put(
            f"{api_url}/dois/{doi}",
            headers=headers,
            auth=(repository_id, password),
            timeout=60,
            json=json_data,
        )
        if response.status_code in (200, 201):
            if response.status_code == 200:
                _log.warning("IGSN %s already active, updated", doi)
            # Persist the IGSN on the draft only once DataCite accepted it, so a
            # failed registration doesn't leave a draft carrying an IGSN.
            if not db.update_doi_after_publishing(sample["sample_uuid"], "physical-sample", doi):
                _log.error("Saving IGSN %s on sample %s failed.", doi, container_uuid)
                return False
            db.cache.invalidate_by_prefix(f"physical-samples_{account_uuid}")
            db.cache.invalidate_by_prefix("physical-samples")
            return True
        _log.error("DataCite responded with %s (%s)", response.status_code, response.text)
    except requests.exceptions.RequestException as error:
        _log.error("Failed to register IGSN %s: %s", doi, error)

    return False
