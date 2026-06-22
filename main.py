import shutil
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

_THIS_DIR = Path(__file__).resolve().parent
_BASE = _THIS_DIR.parents[0]
_PROJECT = _BASE / "load-files-project"

for p in [_PROJECT, _BASE]:
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

load_dotenv(_THIS_DIR / ".env")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from upload_api.dependencies import get_api_settings
from upload_api.limiter import limiter
from upload_api.routers import auth as auth_router
from upload_api.routers import upload as upload_router
from upload_api.routers import ws as ws_router


def _cleanup_stale_temp(temp_dir: str, max_age_hours: int = 1) -> None:
    now = time.time()
    path = Path(temp_dir)
    if not path.exists():
        return
    max_age = max_age_hours * 3600
    for entry in path.iterdir():
        if entry.is_dir():
            age = now - entry.stat().st_mtime
            if age > max_age:
                shutil.rmtree(entry, ignore_errors=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_api_settings()
    _cleanup_stale_temp(settings.temp_dir, settings.temp_max_age_hours)
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Upload API",
        description="Decoupled file upload API powered by solid modules",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_router.router)
    app.include_router(upload_router.router)
    app.include_router(ws_router.router)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()


if __name__ == "__main__":
    settings = get_api_settings()
    uvicorn.run(
        "upload_api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=True,
    )
