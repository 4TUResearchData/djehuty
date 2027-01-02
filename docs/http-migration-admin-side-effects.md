# admin side-effect catalog

A checklist for moving the `/admin/` routes from the legacy `wsgi.py` to the
new FastAPI stack (see "Rules of the road" in `http-migration.md`).

Changes that happen inside a `database.py` method are not listed: the new
stack calls the same methods, so they happen automatically.

Delete this file when the legacy `ui_admin_*` and `api_admin_*` handlers are
removed.

The admin group runs on the new stack when `web-service.groups.admin = new`
(the default). Every admin page lives under `/admin/` (for example
`/admin/dashboard`), so the group takes every path that starts with
`/admin/`. Legacy has no page at `/admin` itself: a request for it still
goes to legacy and gets the same 404 as before. The new stack would
redirect it to `/admin/` instead.

## Rules that apply to every route

- **Login.** Legacy only reads the session from the `djehuty_session` cookie.
  It ignores the `Authorization` header. The API's `require_admin` dependency
  cannot be reused: it also accepts the header (so it lets in requests legacy
  refuses), it always answers with JSON instead of the 403 page, and it runs
  before the "accepts HTML" check.
- **HTTP methods (GET, POST, ...).** The routes in `wsgi.py` do not say which
  methods they allow, so Werkzeug runs the handler for every method. Most
  admin handlers never look at the method: `DELETE /admin/dashboard` shows
  the dashboard, just like `GET`. Only some handlers check it themselves and
  answer `405` (see the table at the end). FastAPI only accepts the methods a
  route lists and answers everything else with its own `405`, so the port
  lists every standard method and lets the handler decide, like legacy.
  (Legacy also answers `CONNECT` and made-up method names; the port gives
  `405` for those, also on the unknown paths below.)
- **Unknown paths.** For a path under `/admin/` that no route has, legacy
  shows its 404 page, or sends `{"message": "This resource does not exist."}`
  to a client that does not ask for HTML. That includes a known path with a
  trailing slash, such as `/admin/dashboard/`. FastAPI would send the API's
  JSON 404 instead, and would redirect a trailing slash to the path without
  it (`307`). So the admin router ends with a route that takes every other
  path under `/admin/` and gives legacy's 404. (Legacy first looks for a
  static page configured for that path; the port does not.)
- **Doubled slashes.** Legacy's URL map merges doubled slashes. When the
  merged path has a route, as for `/admin//dashboard`, legacy redirects there
  with a `308`, for every method and before it looks at the session. The
  `Location` is an absolute URL built from the `Host` header, with the query
  string kept, and the body is Werkzeug's redirect page. Legacy logs it as
  `Unknown error in dispatch_request`. The route for unknown paths does the
  same, and lets Werkzeug build the URL. A path that still has no route, such
  as `/admin//no-such-page`, gets the 404.
- **CORS.** Legacy sends no CORS headers (`Access-Control-*`) on `/admin/`.
  It runs the route for a CORS preflight (an `OPTIONS` request with
  `Access-Control-Request-Method`) like for any other `OPTIONS` request. The
  new stack's CORS middleware is there for the API. On `/admin/` it would add
  `Access-Control-Allow-Origin: *` to the answer to every request with an
  `Origin` header, and it would answer a preflight itself, without running
  the route (`OK`, or `400` for a method or header the API does not allow).
  So it leaves out paths under `/admin/`.

## Routes that only read

These change nothing.

**Pages.** Each one first checks that the client accepts HTML (otherwise
`406`), then the privilege (otherwise `403`), then shows the page.

| Page | Privilege |
|---|---|
| `/admin/dashboard`, `/admin/users`, `/admin/users/merge`, `/admin/exploratory`, `/admin/reports` | `may_administer` |
| `/admin/update-published-dataset` and its pages `/embargos`, `/license`, `/retract`, `/remove-files` | `may_administer` |
| `/admin/quota-requests` | `may_review_quotas` |
| `GET /admin/sparql` (no HTML check) | `may_query` |

**Reports.** `/admin/reports/restricted_datasets` and
`/admin/reports/embargoed_datasets` show a page. With `?export=1&format=csv`
or `format=json` they return the report as a file instead. An empty report,
or an unknown format, gives `400`.

**JSON lookups** used by the admin JavaScript:
`/admin/users/merge/preview`, `/admin/update-published-dataset/search`,
`/admin/update-published-dataset/remove-files/versions` and
`/admin/update-published-dataset/remove-files/files`.

## Routes that change something

### Quota requests

`/admin/approve-quota-request/<uuid>`

- Marks the request as approved: `update_quota_request(uuid,
  status="approved")`. If that fails: `500`.
- E-mails the requester: template `quota_approved`, subject
  `Quota request approved`. The e-mail has the requester's first name, the
  requested size in gigabytes, a link to `config.base_url` + `/feedback`,
  and `config.support_email_address`. If the e-mail cannot be prepared, the
  error is logged and the request still succeeds.
- Redirects (`302`) to `/admin/quota-requests`.
- Does not check that the request exists: an unknown UUID changes nothing
  and also redirects.
- An invalid UUID gives `400` with the error code
  `InvalidQuotaRequestUUIError` (the typo is part of the contract).

`/admin/deny-quota-request/<uuid>`: the same, with `status="denied"` and no
e-mail.

### Merging accounts

`/admin/users/merge/execute`

- Moves all datasets and collections of one account to the other:
  `merge_account_ownership(from, to)`. If that fails: `500`.
- Then clears the whole cache: `cache.invalidate_all()`.

### Changing published datasets

`/admin/update-published-dataset/embargos/update`

- Changes the embargo end date: `admin_update_embargo(dataset_uuid, date)`.
- Always answers `204`, even if the database call fails (legacy ignores the
  result). It does not check that the dataset exists, nor that the date is a
  date (only that it has at most 10 characters).

`/admin/update-published-dataset/license/update`

- The new licence must be one of `licenses()`; otherwise `400` with the code
  `UnknownLicense`.
- Looks up the latest published version of the container, not from the
  cache (`datasets(dataset_uuid=..., container_uuid=..., is_published=True,
  is_latest=True, use_cache=False, limit=1)`); none gives `404`.
- Changes the licence: `admin_update_license(container_uuid, dataset_uuid,
  url, admin_uuid, owner_account_uuid=...)`. The database uses the owner's
  UUID, if the request sends one, to clear that account's cache. If that
  fails: `500`.
- Only in production (and not in preproduction), it then updates DataCite:
  first the container DOI (`update_item_doi(..., version=None,
  from_draft=False, doi=<container DOI>)`, only if the dataset has one), then
  the version DOI (`update_item_doi(..., version=<n>, from_draft=False)`).
- If DataCite refuses one, it undoes the change: it writes the previous
  licence back (`None` clears it), then sends the records DataCite already
  accepted again, so they state the old licence. It logs an audit line and
  answers `502` with the JSON error code `DoiUpdateFailed`.
- If the undo itself fails (the previous licence cannot be written back, or
  DataCite refuses a record when it is sent again), the database and
  DataCite now state different licences: `500`, with an audit line that
  says so.

`/admin/update-published-dataset/remove-files/execute`

- Removes the selected files from one published version:
  `admin_remove_files_from_version(container_uuid, dataset_uuid, file_uuids,
  admin_uuid, owner_account_uuid=...)`. The database uses the owner's UUID,
  if the request sends one, to clear that account's cache.
- If it stops halfway, it writes an audit log entry and answers `500` with
  the JSON error code `PartialRemoval`.

`/admin/update-published-dataset/retract/execute`

- Only retracts a dataset with at most one published version: it counts the
  container's versions with `dataset_versions(container_uri=...)`, and more
  than one gives `400` with the code `MultipleVersions`. If that query
  fails, the database gives an empty list, so the retraction goes ahead.
- Retracts the version: `admin_retract_dataset(container_uuid, dataset_uuid,
  admin_uuid, owner_account_uuid=...)`. The database uses the owner's UUID,
  if the request sends one, to clear that account's cache. If that fails:
  `500`.
- Unlike `remove-files/execute`, it does not look the dataset up. It only
  checks that `confirm_doi` and `expected_doi` are the same, not that they
  are the dataset's DOI, and it does not check that the dataset exists or
  belongs to the container. An unknown dataset changes nothing and still
  gives `204`. A real dataset sent with another container is not retracted
  either, but the database still deletes its reviews (it finds them by the
  dataset alone), and the answer is also `204`.

### SPARQL

`POST /admin/sparql`

- Runs the query from the request body: `run_query(query, token)`. An update
  query changes the database.
- Methods other than `GET` and `POST`, including `HEAD`, give `500`.

### Impersonation

`/admin/impersonate/<uuid>`

- Creates a login session for the other account:
  `insert_session(uuid, name="Impersonation", override_mfa=True)`.
- For an account that does not exist, `insert_session` writes nothing and
  returns no token, and legacy crashes while setting the cookie: `500`, no
  cookies. The port crashes the same way, because it writes the cookies with
  Werkzeug (see below).
- Redirects (`302`) to `/my/dashboard`.
- Sets three cookies, in this order: `impersonator_djehuty_session` (the
  admin's own token), `redirect_to` = `/admin/users`, and `djehuty_session`
  (the new token).
- The cookies get Werkzeug's default settings: sent on every page (path
  `/`), readable by JavaScript (not `HttpOnly`), no `SameSite`, and only sent
  over HTTPS in production (`secure=config.in_production`). The port writes
  the cookies with Werkzeug's `dump_cookie`, as legacy does. Starlette's
  `set_cookie` (the one FastAPI uses) would add `SameSite=lax`, put quotes
  around `/admin/users`, and write `Secure` after `Path`.
- An invalid UUID gives `404`.

### Maintenance buttons

All require `may_administer`.

| Route | What it changes | Answer |
|---|---|---|
| `/admin/maintenance/clear-cache` | Clears the whole cache: `cache.invalidate_all()`. | `204` |
| `/admin/maintenance/clear-sessions` | Logs everyone out, the admin too: `delete_all_sessions()`. | `302` to `/` |
| `/admin/maintenance/remove-website-sessions` | Deletes website logins older than two days: `delete_sessions_older_than(<date>, "Website login")`. | `204`, or `500` on failure |
| `/admin/maintenance/recalculate-statistics` | Recounts views and downloads: `update_view_and_download_counts()`. Also needs `may_recalculate_statistics`. | `204`, or `500` on failure |
| `/admin/maintenance/repair-doi-registrations` | See below. | `204`, or `500` if any item failed |

**Repair DOI registrations** goes through every item from `missing_dois()`:

1. It sends the metadata to DataCite: `update_item_doi(..., from_draft=False)`.
   This also happens outside production. If it fails, the item is skipped.
2. It saves the DOI: `update_doi_after_publishing(uuid, item_type, doi)`. The
   DOI comes from `standard_doi(container_uuid, version)` *without* the
   container DOI, so it can differ from the item's real DOI. If saving fails,
   it is only logged.
3. It clears that item's cache: `invalidate_by_prefix("<item_type>s_<uuid>")`.

If no item failed, it also clears the `datasets` and `collections` caches.

The port uses `standard_doi` and `update_item_doi` from
`djehuty.services.datacite`. The quota service, `djehuty.services.quotas`,
sends its e-mail with `send_templated_email` from `djehuty.services.email`.
These helpers match legacy's. `update_item_doi` also has the change #401
made to legacy's `__update_item_doi`: the `doi=` argument, which the
licence update needs to send the container's DOI record to DataCite.

## Log lines

For admin actions, the log is the only record of who did what, so the port
keeps these lines:

- The access line. Legacy writes `<address> requested <method> <path>?<query>.`
  at the `ACCESS` level for every request, before it looks for the route.
  The `?` is there even without a query (`GET /admin/dashboard?.`).
  `<address>` is the client's address, or the `X-Forwarded-For` header when
  `use-x-forwarded-for` is set; a request without that header gets
  `Missing X-Forwarded-For header.` instead. The routes never write this
  line, so the dispatcher (`djehuty/dispatch.py`) writes it for every request
  it sends to the new stack under `/admin/`. The other groups on the new
  stack do not get it yet.
- `merge/execute` logs
  `Admin <admin uuid> merged <n> containers from account <from> to account <to>. Moved containers: <uuids>.`
  (`(none)` when nothing moved), or `Account merge from <from> to <to> failed.`
- `license/update` logs
  `Updating DOI record <record> failed; reverting the licence change for <dataset uuid>.`
  and, after a successful undo, the audit line
  `Undid the licence change for <dataset uuid> because DOI record <record> could not be updated.`
  (`<record>` is the container DOI, or `version <n>`.) When the undo fails,
  the audit line of the `500` is
  `Reverting the licence for <dataset uuid> ALSO failed; the licence and the DOI records are now out of step.`
  or
  `The licence for <dataset uuid> was reverted, but DOI record <record> still states the new licence; they are now out of step.`
- `remove-files/execute` writes the audit line
  `Removed <n> of <total> file(s), then failed on <file>. The removed files are detached; the rest were left in place.`
  when it stops halfway (`<file>` is the file's name, or its UUID when it has
  no name). The answer has the same message.
- Every legacy `500` writes an audit line: the message passed to
  `error_500` (for example `Failed to merge accounts.`), or
  `An unexpected error has occurred (HTTP 500).` The new stack's `error_500`
  in `views/rendering.py` does the same.
- The maintenance buttons and the quota e-mail log what happened, for
  example `Invalidating caches.` or
  `Unable to send e-mail for quota request <uuid>.`

The log also shows which logger wrote each line: `djehuty.web.wsgi` in
legacy, and `djehuty.views.admin` in the port (`djehuty.views.rendering` for
the `error_500` lines, `djehuty.dispatch` for the access line,
`djehuty.services.quotas` for the quota e-mail line,
`djehuty.services.account_merge` for the merge lines,
`djehuty.services.published_datasets` for the lines of a licence undo and of a
partial file removal, `djehuty.services.doi_repair` for the lines of the DOI
repair and `djehuty.services.reports` for the line about an unknown report
format).

## Legacy behaviour that is easy to get wrong

**The order of the checks differs per route.** A request that fails two
checks gets the error of the first one. In the port, the method, Accept and
privilege checks are guards in the route's decorator, in the order of the
table below. The guards are in `djehuty.views.dependencies`, apart from the
UUID check of `/admin/impersonate/<uuid>` (`_valid_account_uuid` in
`djehuty.views.admin`): it comes before the privilege, so it is a guard too.
The checks after the guards are in the handler, or in the service it calls:
the UUID of a quota request, the method of `/admin/sparql` (`GET` shows the
page, `POST` runs the query, any other method gives `500`) and the body. The
merge routes read the JSON body in the handler and check its fields in
`djehuty.services.account_merge`. The routes under
`/admin/update-published-dataset/` read the values from the JSON body in the
handler and check them in `djehuty.services.published_datasets`. The ones that
change a dataset look up the administrator before those checks; legacy does it
after them. That is one extra read: the answers and the writes are the same.

| Routes | Order |
|---|---|
| Pages and reports | accepts HTML, privilege |
| `/admin/sparql` | privilege, method |
| Approve and deny quota request | privilege, valid UUID |
| `/admin/impersonate/<uuid>` | accepts HTML, valid UUID, privilege |
| Maintenance buttons | privilege only |
| `merge/preview`, `merge/execute` | method, privilege, body |
| `search`, `remove-files/versions`, `remove-files/files` | method, accepts JSON, privilege, body |
| `embargos/update`, `license/update`, `remove-files/execute`, `retract/execute` | privilege, method, accepts JSON, body |

**`405` responses** are plain text, for example
`Acceptable methods: ['PUT']` (the Python list is printed as it is).

**Request bodies** are read with Werkzeug's `get_json()`:

- Malformed JSON gives `400`. The merge routes answer `Invalid JSON body.`;
  the other routes answer with Werkzeug's error description.
- A body without a JSON `Content-Type` gives Werkzeug's `415` error page, in
  every JSON route. FastAPI does not do this by itself.
- The update-published-dataset routes read the fields with
  `djehuty.web.validator`, before any other check of the body. A field of the
  wrong type gives `400` with the code `WrongValueType`, a value that is too
  long `ValueTooLong`, and HTML that is not allowed `DisallowedPattern`.
  Allowed HTML is removed from the fields, except from `search_for`. In
  `remove-files/execute`, a missing `file_uuids` is therefore reported before
  the other missing fields.

**Some `400` responses use the number `400` as the error code** instead of a
name: the merge routes and the report exports.

**The `Server` header.** Legacy adds `Server: <site name>` to every response
it builds itself (pages, JSON, errors, `204`). Werkzeug's own error pages
(`415`) and the redirects do not get it. FastAPI does not add it by itself.

**Redirects.** Legacy builds them with Werkzeug's `redirect()`, which adds a
short HTML page as the body. The port uses `RedirectResponse`, as the review
port does: the same status and `Location`, but no body and no `Content-Type`.
