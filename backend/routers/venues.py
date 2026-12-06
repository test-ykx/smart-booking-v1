from typing import Annotated

from fastapi import APIRouter, Query, Request

from backend.db import connect
from backend.schemas import EmptyInput

router = APIRouter(prefix="/api/venues")


@router.get("")
def list_venues(request: Request, _filters: Annotated[EmptyInput, Query()]):
    with connect(request.app.state.db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, capacity FROM venues ORDER BY id"
        ).fetchall()
    return {"items": [dict(row) for row in rows], "total": len(rows)}
