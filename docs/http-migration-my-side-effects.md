# my side-effect catalog

What each `/my/*` handler does besides returning a response.
No route sends e-mail, and cache invalidations happen inside the listed `db` methods. On top of the
tables, every `error_500` and every failed depositor or collaborator permission check writes an
audit log entry.

## Dashboard

No side effects: `/my/dashboard`.

## Datasets

| Route | Legacy handler | Side effects |
|---|---|---|
| `/my/datasets/new` | `ui_new_dataset` | `insert_dataset`, `update_item_list` (authors) |
| `/my/datasets/<id>/edit` | `ui_edit_dataset` | `update_dataset_git_uuid` if the dataset has no Git UUID. Audit log if there is no draft or a collaborator lacks `metadata_read` |
| `/my/datasets/<id>/delete` | `ui_delete_dataset` | `soft_delete_dataset_draft`. Audit log if there is no draft or a collaborator lacks `metadata_remove` |
| `/my/datasets/<id>/restore` | `ui_restore_dataset` | `restore_dataset_draft` on POST. Audit log if there is no soft-deleted draft or a collaborator lacks `metadata_remove` |
| `/my/datasets/<id>/delete-permanently` | `ui_delete_dataset_permanently` | `delete_dataset_draft` on POST with `confirm=yes`. Audit log if there is no soft-deleted draft or a collaborator lacks `metadata_remove` |
| `/my/datasets/<id>/new-version-draft` | `ui_new_version_draft_dataset` | `create_draft_from_published_dataset` if there is no draft. Audit log if there is no published dataset |
| `/my/datasets/<uuid>/private_links` | `ui_dataset_private_links` | Audit log if the dataset is not found |
| `/my/datasets/<uuid>/private_link/new` | `ui_dataset_new_private_link` | `insert_private_link` on POST, under the `PRIVATE_LINKS` lock. Audit log if the dataset is not found |
| `/my/datasets/<uuid>/private_link/<link_id>/delete` | `ui_dataset_delete_private_link` | `delete_private_links`, under the `PRIVATE_LINKS` lock |

No side effects: `/my/datasets`, `/my/datasets/submitted-for-review`.

## Collections

| Route | Legacy handler | Side effects |
|---|---|---|
| `/my/collections/new` | `ui_new_collection` | `insert_collection`, `update_item_list` (authors) |
| `/my/collections/<id>/edit` | `ui_edit_collection` | Audit log if there is no draft |
| `/my/collections/<id>/delete` | `ui_delete_collection` | `delete_collection_draft`. Audit log if there is no draft |
| `/my/collections/<id>/new-version-draft` | `ui_new_version_draft_collection` | `create_draft_from_published_collection` if there is no draft. Audit log if there is no published collection |
| `/my/collections/<uuid>/private_links` | `ui_collection_private_links` | Audit log if the collection is not found |
| `/my/collections/<uuid>/private_link/new` | `ui_collection_new_private_link` | `insert_private_link`, under the `PRIVATE_LINKS` lock |
| `/my/collections/<uuid>/private_link/<link_id>/delete` | `ui_collection_delete_private_link` | `delete_private_links`, under the `PRIVATE_LINKS` lock |

No side effects: `/my/collections`, `/my/collections/published/<id>`.

## Physical samples

| Route | Legacy handler | Side effects |
|---|---|---|
| `/my/physical-samples/new` | `ui_new_physical_sample` | `insert_physical_sample`, `update_item_list` (creators) |
| `/my/physical-samples/<uuid>/edit` | `ui_edit_physical_sample` | `create_draft_from_published_physical_sample` if there is no draft |
| `/my/physical-samples/<uuid>/delete` | `ui_delete_physical_sample` | `delete_physical_sample` |

No side effects: `/my/physical-samples`, `/my/physical-samples/submitted-for-review`.

## Sessions

| Route | Legacy handler | Side effects |
|---|---|---|
| `/my/sessions/new` | `ui_new_session` | `insert_session(name="Untitled", editable=True, override_mfa=True)` |
| `/my/sessions/<uuid>/edit` | `ui_edit_session` | `update_session(name)` on PUT. Audit log if the session is unknown or not editable |
| `/my/sessions/<uuid>/delete` | `ui_delete_session` | `delete_session_by_uuid` |
| `/my/sessions/<uuid>/activate` | `ui_activate_session` | On POST: `update_session(active=True)` on success. On a failed 2FA check: `delete_inactive_session_by_uuid`, an access log entry and an audit log entry |

## Profile

| Route | Legacy handler | Side effects |
|---|---|---|
| `/my/profile/connect-with-orcid` | `ui_profile_connect_with_orcid` | `POST {orcid_endpoint}/token`, `update_orcid_for_account`. `insert_author` is meant for accounts without an author record, but an empty result does not trigger it. Audit log if there is no ORCID iD in the response or no session |

No side effects: `/my/profile`.
