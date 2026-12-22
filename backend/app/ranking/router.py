from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.deps import require_user
from app.database import get_db
from app.models import User
from app.ranking.engine import RANKING_PRESETS, recalculate_user_ranking
from app.schemas import (
    RankingConfigOut,
    RankingConfigUpdateIn,
    RankingWeights,
    RecalculateResultOut,
    UserStreamingProvidersUpdateIn,
)
from app.security_middleware import enforce_ranking_recalc_cooldown
from app.seed import ensure_default_ranking_config

router = APIRouter(prefix="/api/ranking", tags=["ranking"])


def _normalize_providers(providers: list[str] | None) -> list[str]:
    if not providers:
        return []
    return list(dict.fromkeys(p.strip() for p in providers if p and p.strip()))


def _serialize_config(cfg) -> RankingConfigOut:
    return RankingConfigOut(
        preset_name=cfg.preset_name,
        weights=RankingWeights.model_validate(cfg.weights_json or {}),
        min_votes_filter=cfg.min_votes_filter,
        streaming_providers=list(cfg.streaming_providers_json or []),
        updated_at=cfg.updated_at,
    )


@router.get("/presets")
def get_ranking_presets(_user: User = Depends(require_user)):
    return [
        {
            "key": key,
            "label": data["label"],
            "description": data["description"],
            "min_votes_filter": data["min_votes_filter"],
            "weights": data["weights"],
        }
        for key, data in RANKING_PRESETS.items()
    ]


@router.get("/config", response_model=RankingConfigOut)
def get_my_ranking_config(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    cfg = ensure_default_ranking_config(db, user)
    db.commit()
    return _serialize_config(cfg)


@router.put("/config", response_model=RecalculateResultOut)
def update_my_ranking_config(
    payload: RankingConfigUpdateIn,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    enforce_ranking_recalc_cooldown(user.id)
    cfg = ensure_default_ranking_config(db, user)
    cfg.preset_name = payload.preset_name
    cfg.weights_json = payload.weights.model_dump()
    cfg.min_votes_filter = payload.min_votes_filter
    if payload.streaming_providers is not None:
        cfg.streaming_providers_json = _normalize_providers(payload.streaming_providers)
    db.commit()
    db.refresh(cfg)

    titles_ranked, duration_ms = recalculate_user_ranking(db, user)

    return RecalculateResultOut(
        titles_ranked=titles_ranked,
        duration_ms=duration_ms,
        config=_serialize_config(cfg),
    )


@router.put("/streaming-providers", response_model=RankingConfigOut)
def update_my_streaming_providers(
    payload: UserStreamingProvidersUpdateIn,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Atualiza rapidamente apenas as plataformas de streaming do usuário sem recalcular o ranking."""
    cfg = ensure_default_ranking_config(db, user)
    cfg.streaming_providers_json = _normalize_providers(payload.streaming_providers)
    db.commit()
    db.refresh(cfg)
    return _serialize_config(cfg)


@router.post("/recalculate", response_model=RecalculateResultOut)
def trigger_my_recalculation(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    enforce_ranking_recalc_cooldown(user.id)
    cfg = ensure_default_ranking_config(db, user)
    db.commit()
    titles_ranked, duration_ms = recalculate_user_ranking(db, user)
    return RecalculateResultOut(
        titles_ranked=titles_ranked,
        duration_ms=duration_ms,
        config=_serialize_config(cfg),
    )
