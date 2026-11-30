"""On-demand credential copying through the existing signed-in OS session."""
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse

import shared_credentials as credentials

HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
}


def actor(request):
    import files_upload_api as files

    # Accounts & Access is available to all signed-in accounts. Credential
    # permissions are checked independently for the specific service below.
    user = files._request_user(request, required_page="accounts_access")
    if user.get("id") == "legacy-master-admin":
        user = {**user, "legacy": True}
    return user


def failure(error):
    import files_upload_api as files

    denied = isinstance(error, (PermissionError, files.FilesUploadError))
    return JSONResponse(
        {"error": "Credential access is not approved. Sign in again or ask an administrator."
         if denied else "Credential unavailable. Please retry shortly."},
        status_code=403 if denied else 503,
        headers=HEADERS,
    )


async def page(request):
    try:
        user = await run_in_threadpool(actor, request)
        spec = credentials.credential_spec(request.path_params["service"])
        if not await run_in_threadpool(credentials.can_access_credential, user, spec.key, fresh=True):
            raise credentials.CredentialAccessDenied()
        html = (Path(__file__).parent / "components/credential_copy/index.html").read_text(encoding="utf-8")
        return HTMLResponse(html, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def value(request):
    try:
        import files_upload_api as files

        if not request.headers.get("origin") or not files._same_origin(request):
            raise PermissionError()
        user = await run_in_threadpool(actor, request)
        spec = credentials.credential_spec(request.path_params["service"])
        field = request.path_params["field"]
        actions = {
            credentials.FIELD_USERNAME: credentials.ACTION_USERNAME_COPIED,
            credentials.FIELD_PASSWORD: credentials.ACTION_PASSWORD_COPIED,
        }
        if field not in actions:
            return JSONResponse({"error": "Unknown credential field."}, status_code=400, headers=HEADERS)
        text = await run_in_threadpool(
            credentials.read_credential_for_action, user, spec.key, field, actions[field]
        )
        if not text:
            return JSONResponse({"error": "Not configured in Render"}, status_code=404, headers=HEADERS)
        return JSONResponse({"value": text}, headers=HEADERS)
    except Exception as error:
        return failure(error)


ROUTES = (
    ("/api/os/credentials/{service}/copy", page, ("GET",)),
    ("/api/os/credentials/{service}/copy/{field}", value, ("POST",)),
)
