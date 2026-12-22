"""Evaluation token endpoint matching the exact Round 2 challenge contract."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.session import get_db
from app.routers.deps import get_app_settings
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.services.auth_service import create_eval_user_and_token

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/token", response_model=EvalTokenResponse)
def issue_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> EvalTokenResponse:
    token = create_eval_user_and_token(db, payload, settings)
    return EvalTokenResponse(token=token)
