import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import admin, ai_detection, api_auth, auth_stub, dashboard, monitoring
from .database import Base, SessionLocal, engine
from .seed import seed

BASE_DIR = Path(__file__).resolve().parent
_DB_INIT_LOCK = Lock()
_DB_INITIALIZED = False


def ensure_db_ready() -> None:
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _DB_INIT_LOCK:
        if _DB_INITIALIZED:
            return
        Base.metadata.create_all(engine)
        with SessionLocal() as db:
            seed(db)
        _DB_INITIALIZED = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_db_ready()
    yield


app = FastAPI(title="Network Anomaly Platform - Dashboard", lifespan=lifespan)

_cors_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(auth_stub.router)
app.include_router(api_auth.router)
app.include_router(dashboard.router)
app.include_router(admin.router)
app.include_router(monitoring.router)
app.include_router(ai_detection.router)


@app.middleware("http")
async def _init_db_middleware(request: Request, call_next):
    if not _DB_INITIALIZED and request.url.path != "/api/health":
        ensure_db_ready()
    return await call_next(request)


@app.get("/api/health", tags=["health"])
def health_check():
    try:
        ensure_db_ready()
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        return JSONResponse(
            {"status": "error", "database": "unavailable", "detail": str(exc)},
            status_code=503,
        )


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    # Browser pages bounce to login; API callers get clean JSON (no stack traces).
    if exc.status_code == 401 and not request.url.path.startswith("/api"):
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/dashboard")
