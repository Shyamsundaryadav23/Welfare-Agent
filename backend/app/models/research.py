import uuid
from datetime import datetime
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, created_at_col, uuid_pk


class ExperimentConfig(Base):
    __tablename__ = "experiment_configs"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSONB)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_col()


class ExperimentResult(Base):
    __tablename__ = "experiment_results"
    __table_args__ = (UniqueConstraint("config_id", "run_label", "metric_name"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    config_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiment_configs.id", ondelete="CASCADE"), index=True)
    run_label: Mapped[str] = mapped_column(String(100))
    metric_name: Mapped[str] = mapped_column(String(100))
    metric_value: Mapped[float]
    details: Mapped[dict | None] = mapped_column(JSONB)
    is_synthetic_data: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created_at_col()
