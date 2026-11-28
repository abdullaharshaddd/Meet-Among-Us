import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.core.exceptions import AppError
from app.routers.account import router as account_router
from app.routers.auth import router as auth_router
from app.routers.enrollment import router as enrollment_router
from app.routers.invites import invites_router, workspace_invites_router
from app.routers.join_page import router as join_page_router
from app.routers.meetings import router as meetings_router
from app.routers.projects import router as projects_router
from app.routers.recording import router as recording_router
from app.routers.workspaces import router as workspaces_router
from app.schemas.health import HealthResponse
from app.startup import keep_purging_expired_tokens, run_startup_checks


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_startup_checks()
    purge_task = asyncio.create_task(keep_purging_expired_tokens())

    yield

    purge_task.cancel()


app = FastAPI(title="AI Meeting Intelligence Agent", lifespan=lifespan)

ALLOWED_ORIGINS = ["*"]

# Expo web runs on a different origin (localhost:8081) than the API
# (localhost:8001), so the browser blocks the request without this.
# allow_origins=["*"] is dev-only — tighten to the real mobile/web origin(s)
# before shipping.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(account_router)
app.include_router(enrollment_router)
app.include_router(workspaces_router)
app.include_router(workspace_invites_router)
app.include_router(invites_router)
app.include_router(join_page_router)
app.include_router(meetings_router)
app.include_router(projects_router)
app.include_router(recording_router)

if settings.dev_tools_enabled:
    # /dev/enroll only exists on a developer's own machine — see
    # docs/adr/0015-dev-enrollment-harness.md. The import lives inside this
    # branch, not just the mount, so a prod deploy that leaves the flag unset
    # never defines these routes at all, rather than merely hiding them.
    from app.routers.dev_enroll import router as dev_enroll_router
    from app.routers.dev_transcribe import router as dev_transcribe_router

    app.include_router(dev_enroll_router)
    app.include_router(dev_transcribe_router)


@app.exception_handler(AppError)
def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    # Single translation point from typed domain exceptions to HTTP — see
    # CLAUDE.md's "Errors: raise typed domain exceptions, translate to HTTP in one
    # exception handler." Routers and services never build an HTTPException by hand.
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, **exc.extra})


@app.exception_handler(Exception)
def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # An unhandled error is answered outside CORSMiddleware, so without these headers a browser hides it behind
    # "Failed to fetch". The traceback is still logged by the server. The message gives no detail on purpose.
    origin = request.headers.get("origin")
    headers = {}

    if origin and ("*" in ALLOWED_ORIGINS or origin in ALLOWED_ORIGINS):
        headers = {"access-control-allow-origin": origin, "access-control-allow-credentials": "true", "vary": "Origin"}

    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong on the server. Try again, and tell a developer if it keeps happening."},
        headers=headers,
    )


@app.get("/health", response_model=HealthResponse)
def health(db: Session = Depends(get_db)) -> HealthResponse:
    # A bare 200 proves uvicorn is up, not that the pooler connection works.
    # SELECT 1 is what actually exercises DATABASE_URL end to end.
    try:
        db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as exc:  # noqa: BLE001 — surface any DB failure reason in the response
        db_status = f"error: {exc}"
    return HealthResponse(status="ok", db=db_status)
