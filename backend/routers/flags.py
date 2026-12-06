from typing import Annotated

from fastapi import APIRouter, Query, Request

from backend.db import connect, write_transaction
from backend.schemas import EmptyInput, FlagInput
from backend.services import feature_flags

router = APIRouter(prefix="/api/feature-flags")


@router.get("")
def get_flags(request: Request, _filters: Annotated[EmptyInput, Query()]):
    with connect(request.app.state.db_path) as conn:
        return {feature_flags.FLAG_NAME: feature_flags.get_mode(conn)}


@router.post("")
def set_flags(request: Request, payload: FlagInput):
    with write_transaction(request.app.state.db_path) as conn:
        return {
            feature_flags.FLAG_NAME: feature_flags.set_mode(
                conn, payload.ENABLE_URGENT_PREEMPT
            )
        }
