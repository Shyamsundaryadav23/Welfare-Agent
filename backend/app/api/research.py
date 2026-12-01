"""Authenticated research experiment API backed by persisted experiment records."""
from __future__ import annotations
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.enums import Role
from app.database.session import get_db
from app.models import ExperimentConfig, ExperimentResult, User
from app.evaluation.research import generate_dataset, run_experiment

router = APIRouter(prefix="/api/research", tags=["research"], dependencies=[Depends(require_roles(Role.RESEARCHER, Role.ADMIN))])


class ExperimentRequest(BaseModel):
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    profiles: int = Field(default=10, ge=1, le=100)
    schemes: int = Field(default=50, ge=1, le=100)
    events_per_profile: int = Field(default=3, ge=1, le=20)
    dependency_coverage: float = Field(default=1.0, ge=0.0, le=1.0)
    runs: int = Field(default=1, ge=1, le=3)


def _result_out(row: ExperimentResult) -> dict[str, Any]:
    return {"metric_name": row.metric_name, "metric_value": row.metric_value, "details": row.details or {},
            "run_label": row.run_label, "is_synthetic_data": row.is_synthetic_data}


@router.post("/experiments", status_code=201)
def create_experiment(body: ExperimentRequest, user: User = Depends(require_roles(Role.RESEARCHER, Role.ADMIN)),
                     db: Session = Depends(get_db)) -> dict:
    """Run deterministic synthetic baselines and persist every reported metric value."""
    params = body.model_dump()
    dataset = generate_dataset(seed=body.seed, profiles=body.profiles, schemes=body.schemes,
                               events_per_profile=body.events_per_profile, dependency_coverage=body.dependency_coverage)
    result = run_experiment(dataset, runs=body.runs)
    config = ExperimentConfig(name=f"synthetic-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}",
        description="Synthetic static/full/dependency-aware comparison; not real government eligibility data.",
        config={"parameters": params, "dataset_version": result["dataset_version"], "experiment_version": result["experiment_version"],
                "counts": result["counts"], "metric_notes": result["metric_notes"], "rule_snapshot_sha256": result["rule_snapshot_sha256"]}, created_by_id=user.id)
    db.add(config); db.flush()
    metrics = result["metrics"]
    flattened: dict[str, tuple[float, dict]] = {}
    for name, value in metrics.items():
        if isinstance(value, dict):
            for subname, subvalue in value.items():
                if isinstance(subvalue, (int, float)):
                    flattened[f"{name}.{subname}"] = (float(subvalue), {"parent_metric": name})
        elif isinstance(value, (int, float)):
            flattened[name] = (float(value), {})
    for metric_name, (value, detail) in flattened.items():
        db.add(ExperimentResult(config_id=config.id, run_label="aggregate", metric_name=metric_name, metric_value=value,
            details={**detail, "counts": result["counts"], "metric_notes": result["metric_notes"]}, is_synthetic_data=True))
    db.commit()
    return {"experiment_id": str(config.id), "name": config.name, "config": config.config,
            "metrics": [{"metric_name": name, "metric_value": value, "details": detail} for name, (value, detail) in flattened.items()]}


@router.get("/experiments")
def list_experiments(db: Session = Depends(get_db)) -> list[dict]:
    rows = list(db.scalars(select(ExperimentConfig).order_by(ExperimentConfig.created_at.desc()).limit(100)))
    return [{"experiment_id": str(row.id), "name": row.name, "description": row.description,
             "created_at": row.created_at.isoformat(), "config": row.config} for row in rows]


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    config = db.get(ExperimentConfig, experiment_id)
    if config is None:
        raise HTTPException(404, "Experiment not found")
    rows = list(db.scalars(select(ExperimentResult).where(ExperimentResult.config_id == config.id)
                           .order_by(ExperimentResult.metric_name)))
    return {"experiment_id": str(config.id), "name": config.name, "description": config.description,
            "created_at": config.created_at.isoformat(), "config": config.config, "metrics": [_result_out(row) for row in rows]}
