"""Umbrella FastAPI app for the new HTTP stack.

Each group PR mounts its router here and registers its RouteGroup. Mounting is
not going live: the dispatcher in djehuty.web.ui picks new vs legacy per request.
"""

import importlib.metadata
import json

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.types import Receive, Scope, Send

from djehuty.api.exceptions import register_exception_handlers
from djehuty.api.v2.router import router as v2_router
from djehuty.api.v3.router import router as v3_router
from djehuty.views.admin import router as admin_router
from djehuty.views.rendering import register_views_exception_handlers
from djehuty.views.review import router as review_router
from djehuty.web.config import config

# Paths where legacy sends no CORS headers, so _ApiCORSMiddleware leaves them out.
_NO_CORS_PREFIXES = ("/admin/",)


class _ApiCORSMiddleware(CORSMiddleware):
    """The API's CORS policy, left out for the paths in _NO_CORS_PREFIXES.

    On those paths legacy adds no CORS headers, and it runs the route for every
    OPTIONS request, also a CORS preflight. CORSMiddleware would add its
    headers, and answer a preflight itself without running the route.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            # The path as the dispatcher and the routes see it (PATH_INFO).
            path = scope["path"].removeprefix(scope.get("root_path", ""))
            if path.startswith(_NO_CORS_PREFIXES):
                await self.app(scope, receive, send)
                return
        await super().__call__(scope, receive, send)


# The API versions served here, oldest first. This single list drives the docs
# selector, the per-version docs pages, and the per-version schemas. Adding a
# version (or retiring one) is a one-line change here plus its router include.
API_VERSIONS = ["v2", "v3"]

_SWAGGER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>Djehuty API</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css"/>
  <link rel="shortcut icon" href="https://data.4tu.nl/static/favicon.ico"/>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-standalone-preset.js"></script>
  <script>
    window.ui = SwaggerUIBundle({
      urls: __URLS__,
      "urls.primaryName": "__PRIMARY__",
      dom_id: "#swagger-ui",
      deepLinking: true,
      presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
      layout: "StandaloneLayout",__SUBMIT__
    });
  </script>
</body>
</html>"""


def swagger_html(urls: list, primary: str, allow_submit: bool = True) -> str:
    """Render the Swagger UI page for the given schema URLs.

    With allow_submit False the page drops "Try it out". A copy of these docs
    published away from a running instance has no API to send requests to, so
    the button would fail on every endpoint.
    """
    submit = "" if allow_submit else "\n      supportedSubmitMethods: [],"
    return (
        _SWAGGER_HTML.replace("__URLS__", json.dumps(urls))
        .replace("__PRIMARY__", primary)
        .replace("__SUBMIT__", submit)
    )


def version_schema(app: FastAPI, prefix: str, label: str) -> dict:
    """Return the OpenAPI schema filtered to paths under a version prefix."""
    full = app.openapi()
    schema = dict(full)
    schema["info"] = {**full["info"], "title": f"{full['info']['title']} ({label})"}
    schema["paths"] = {
        path: item for path, item in full["paths"].items() if path.startswith(prefix)
    }
    return schema


def _register_version_docs(app: FastAPI, version: str) -> None:
    """Register a version's filtered schema and its bookmarkable docs page."""

    # No endpoint parameters: each handler closes over `version` from this call.
    # A `version=version` default would make FastAPI expose it as a query
    # parameter and reflect it into the page (XSS, py/reflective-xss).
    @app.get(f"/api/openapi/{version}.json", include_in_schema=False)
    def version_schema_endpoint() -> JSONResponse:
        return JSONResponse(version_schema(app, f"/{version}", version))

    @app.get(f"/api/docs/{version}", include_in_schema=False)
    def version_docs() -> HTMLResponse:
        return HTMLResponse(
            swagger_html([{"url": f"/api/openapi/{version}.json", "name": version}], version)
        )


_DESCRIPTION = """\
Public data needs no token. For example, listing datasets:

```
curl {base_url}/v2/articles
```

## Authentication

Protected endpoints in both **v2** and **v3** need an API token in the
`Authorization` header. Both of these forms are accepted:

```
Authorization: token YOUR_TOKEN
Authorization: YOUR_TOKEN
```

### Getting a token

Tokens come from your account on the repository (deployed djehuty), not from this page: sign in,
open your dashboard, and under **Sessions and API tokens** create one. The
session token issued when you sign in works too, and stays valid until you sign
out.

### Using it

Send the token in the `Authorization` header on every request:

```
curl -H "Authorization: token YOUR_TOKEN" {base_url}/v2/account
curl -H "Authorization: token YOUR_TOKEN" {base_url}/v3/profile
```

When this reference is opened on a running instance, the **Authorize** button
(the lock) also lets you paste a token and try requests from the page directly.
"""

_BAD_REQUEST_RESPONSE = {
    "description": "Bad Request",
    "content": {
        "application/json": {
            "schema": {
                "type": "object",
                "properties": {
                    "message": {"type": "string"},
                    "code": {"type": "string"},
                },
            }
        }
    },
}


def _install_openapi_override(app: FastAPI) -> None:
    """Document the 400 a RequestValidationError becomes, not FastAPI's 422.

    register_exception_handlers turns every RequestValidationError into a 400, so
    the auto-generated 422 can never occur. Swap it for the 400 that does, so the
    published schema matches the responses clients actually receive.
    """
    base_openapi = app.openapi

    def openapi():
        schema = base_openapi()
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                responses = operation.get("responses") if isinstance(operation, dict) else None
                if isinstance(responses, dict) and responses.pop("422", None) is not None:
                    responses.setdefault("400", _BAD_REQUEST_RESPONSE)
        return schema

    app.openapi = openapi


def create_app(db, email=None, base_url=None) -> FastAPI:
    # The example URLs in the docs default to this instance's configured address;
    # example.com stands in when nothing is configured (the generic reference
    # built in CI). An explicit base_url (the exporter's --server-url) wins.
    resolved_base_url = base_url or config.base_url or "https://example.com"
    app = FastAPI(
        title="Djehuty",
        summary="Djehuty",
        description=_DESCRIPTION.replace("{base_url}", resolved_base_url),
        version=importlib.metadata.version("djehuty"),
        docs_url=None,
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )
    app.state.db = db
    app.state.email = email

    # Combined docs at /api/docs with a version selector (latest first, plus
    # "all"); bookmarkable per-version docs at /api/docs/<version>.
    @app.get("/api/docs", include_in_schema=False)
    def swagger_ui() -> HTMLResponse:
        urls = [{"url": f"/api/openapi/{v}.json", "name": v} for v in reversed(API_VERSIONS)]
        urls.append({"url": "/api/openapi.json", "name": "all"})
        return HTMLResponse(swagger_html(urls, API_VERSIONS[-1]))

    for _version in API_VERSIONS:
        _register_version_docs(app, _version)

    app.add_middleware(
        _ApiCORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
        expose_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(v2_router)
    app.include_router(v3_router)
    app.include_router(review_router)
    app.include_router(admin_router)
    register_views_exception_handlers(app)
    _install_openapi_override(app)
    return app
