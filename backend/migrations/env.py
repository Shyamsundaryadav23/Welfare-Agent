from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  (register all tables)
from app.core.config import get_settings
from app.database.base import Base

config = context.config
target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    # `embedding_vec` (pgvector) and its index are created by raw SQL in migration 0003 and are intentionally unmapped.
    if type_ == "column" and name == "embedding_vec":
        return False
    if type_ == "index" and name == "ix_document_chunks_embedding_vec":
        return False
    return True


def _url() -> str:
    # Allow tests/scripts to inject a URL via -x url=...; otherwise use app settings.
    x = context.get_x_argument(as_dictionary=True)
    return x.get("url") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True, include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, compare_type=True, include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
