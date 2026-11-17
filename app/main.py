from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware
import sentry_sdk

from app.api.main import api_router
from app.core.config import settings
from app.core.logging import LoggingMiddleware, APILogger
import logging


if settings.ENVIRONMENT != "local" and "SECRET_KEY" not in settings.model_fields_set:
    # The default key is random per process, which would silently log everyone out on every
    # restart and break multi-process deployments.
    raise RuntimeError("SECRET_KEY must be set explicitly when ENVIRONMENT is not 'local'")


def custom_generate_unique_id(route: APIRoute) -> str:
    tag = route.tags[0] if route.tags else "untagged"
    return f"{tag}-{route.name}"

docs_url = None if settings.ENVIRONMENT == "production" else "/docs"
redoc_url = None if settings.ENVIRONMENT == "production" else "/redoc"

# Initialize API logger with configuration from settings
api_logger = APILogger(
    log_request_body=settings.LOG_REQUEST_BODY,
    log_response_body=settings.LOG_RESPONSE_BODY,
    max_body_size=settings.LOG_MAX_BODY_SIZE
)

# Set logging level
logging.getLogger(f"{settings.PROJECT_NAME}_api").setLevel(getattr(logging, settings.LOG_LEVEL.upper()))

sentry_sdk.init(
    dsn=settings.SENTRY_DSN,
    send_default_pii=True,
)

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_PREFIX}/openapi.json" if settings.ENVIRONMENT != "production" else None,
    docs_url=docs_url,
    redoc_url=redoc_url,
    generate_unique_id_function=custom_generate_unique_id,
)

# Todo: uncomment this to enable admin panel in case db is initialized
# from .admin import create_admin
# if settings.ENABLE_ADMIN_PANEL:
#     admin = create_admin(app)

if settings.all_cors_origins or settings.BACKEND_CORS_ORIGIN_REGEX:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.all_cors_origins,
        allow_origin_regex=settings.BACKEND_CORS_ORIGIN_REGEX or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )


# --- Error envelope: every error looks like {success:false, message, data} ---
def _err(status_code: int, message: str, data=None, headers=None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"success": False, "message": message, "data": data},
        headers=headers,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exc_handler(request: Request, exc: StarletteHTTPException):
    return _err(exc.status_code, str(exc.detail), headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_exc_handler(request: Request, exc: RequestValidationError):
    errors = [
        {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
        for e in exc.errors()
    ]
    first = errors[0] if errors else None
    msg = f"{first['field']}: {first['message']}" if first and first["field"] else "Invalid request"
    return _err(422, msg, errors)


@app.exception_handler(Exception)
async def unhandled_exc_handler(request: Request, exc: Exception):
    logging.getLogger(__name__).exception("Unhandled error on %s %s", request.method, request.url.path)
    return _err(500, "Something went wrong on our side. Please try again.")


# Add comprehensive logging middleware
app.add_middleware(LoggingMiddleware, logger_instance=api_logger)

app.include_router(api_router, prefix=settings.API_PREFIX)

@app.get("/", tags=["root"])
async def root():
    return {"success": True, "message": f"{settings.PROJECT_NAME} API is running", "data": None}


@app.get("/health", tags=["root"])
@app.head("/health", include_in_schema=False)
async def health():
    """Liveness probe for uptime pingers."""
    return {"success": True, "message": "ok", "data": None}


@app.get("/health/deep", tags=["root"])
async def health_deep():
    """Checks Postgres (and Redis) are reachable."""
    from app.core.db import engine
    from app.core.redis import get_redis, use_redis

    checks = {}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("select 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
    try:
        await get_redis().ping()
        checks["redis" if use_redis() else "kv_store"] = "ok"
    except Exception as exc:
        checks["redis" if use_redis() else "kv_store"] = f"error: {type(exc).__name__}"
    healthy = checks["database"] == "ok"
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"success": healthy, "message": "ok" if healthy else "degraded", "data": checks},
    )
