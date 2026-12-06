import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from backend.errors import install_handlers
from backend.routers import bookings, flags, venues
from backend.seed import initialize
from backend.timeutil import Clock, current_time, fixed_clock, local_today

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


def create_app(db_path: Path | None = None, clock: Clock | None = None) -> FastAPI:
    database = Path(
        db_path
        or os.getenv("SMART_BOOKING_DB_PATH", ROOT / "artifacts/tmp/demo.sqlite3")
    )
    fixed_now = os.getenv("SMART_BOOKING_FIXED_NOW")
    booking_clock = clock or (fixed_clock(fixed_now) if fixed_now else current_time)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        initialize(database, local_today(booking_clock))
        yield

    app = FastAPI(
        title="校园场地预约",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.db_path = database
    install_handlers(app)
    app.include_router(venues.router)
    app.include_router(bookings.router)
    app.include_router(flags.router)

    @app.get("/", response_class=HTMLResponse)
    def home():
        page = (FRONTEND / "index.html").read_text(encoding="utf-8")
        return page.replace(
            'data-today=""', f'data-today="{local_today(booking_clock).isoformat()}"', 1
        )

    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
    return app


app = create_app()
