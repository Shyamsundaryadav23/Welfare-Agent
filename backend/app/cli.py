"""Command-line tools:  python -m app.cli <command> --help"""
import argparse
import getpass
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.core.enums import Role, SourceType
from app.core.security import hash_password
from app.database.session import get_sessionmaker
from app.models import Citizen, Scheme, SchemeSource, User
from app.services import csv_pipeline
from app.services.state_service import create_initial_state
from app.services.demo_fixtures import DEMO_CITIZENS, write_demo_fixtures

def _find_project_root() -> Path:
    """Find the data-bearing project root in both source-tree and Docker layouts.

    Local source tree: <repo>/backend/app/cli.py -> <repo>
    Docker image:      /app/app/cli.py -> /app
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "data" / "raw" / "myscheme_catalogue_raw.csv").is_file():
            return parent
    # Preserve the normal source-tree fallback so the CLI reports a useful
    # missing-data error if the raw export was intentionally omitted.
    return here.parents[2]


ROOT = _find_project_root()
RAW = ROOT / "data" / "raw" / "myscheme_catalogue_raw.csv"
PROCESSED = ROOT / "data" / "processed"
DEMO = ROOT / "data" / "demo"
PFRDA_APY_FAQ_URL = "https://www.pfrda.org.in/w/faqs/atal-pension-yojana"

def _password(env_name: str, prompt: str) -> str:
    pw = os.environ.get(env_name) or getpass.getpass(prompt)
    if len(pw) < 12:
        sys.exit("Password must be at least 12 characters.")
    return pw


def _ensure_user(db, email: str, password: str, role: Role) -> User:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user:
        return user
    user = User(email=email.lower(), hashed_password=hash_password(password), role=role)
    db.add(user)
    db.flush()
    return user


def cmd_create_admin(a) -> None:
    pw = _password("ADMIN_PASSWORD", f"Password for {a.email}: ")
    with get_sessionmaker()() as db:
        if db.scalar(select(User).where(User.email == a.email.lower())):
            sys.exit(f"User {a.email} already exists.")
        _ensure_user(db, a.email, pw, Role.ADMIN)
        db.commit()
    print(f"Created ADMIN {a.email}")


def cmd_build_data(a) -> None:
    rep = csv_pipeline.build_candidates(RAW, PROCESSED)
    print(rep)


def cmd_validate_data(a) -> None:
    d = Path(a.dir) if a.dir else PROCESSED
    rep = csv_pipeline.validate_dataset(d, allow_synthetic=a.allow_synthetic)
    print("counts:", rep.counts)
    for w in rep.warnings[:20]:
        print("WARN ", w)
    for e in rep.errors[:50]:
        print("ERROR", e)
    print(f"{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    sys.exit(0 if rep.ok else 1)


def cmd_import_data(a) -> None:
    d = Path(a.dir) if a.dir else PROCESSED
    rep = csv_pipeline.validate_dataset(d, allow_synthetic=a.allow_synthetic)
    if not rep.ok:
        for e in rep.errors[:20]:
            print("ERROR", e)
        sys.exit("Refusing to import: validation failed.")
    with get_sessionmaker()() as db:
        print(csv_pipeline.import_dataset(db, d))


def cmd_seed_demo(a) -> None:
    """Create synthetic fixtures, demo users and citizens. Requires DEMO_MODE=true and DEMO_PASSWORD."""
    if not get_settings().demo_mode:
        sys.exit("Refusing to seed demo data: set DEMO_MODE=true first.")
    pw = _password("DEMO_PASSWORD", "Password for demo accounts: ")
    write_demo_fixtures(DEMO)
    rep = csv_pipeline.validate_dataset(DEMO, allow_synthetic=True)
    if not rep.ok:
        sys.exit(f"Demo fixtures invalid: {rep.errors[:5]}")
    now = datetime.now(timezone.utc)
    with get_sessionmaker()() as db:
        print("fixtures:", csv_pipeline.import_dataset(db, DEMO))
        _ensure_user(db, "demo.researcher@example.com", pw, Role.RESEARCHER)
        _ensure_user(db, "demo.admin@example.com", pw, Role.ADMIN)
        for ref, name, email, attrs in DEMO_CITIZENS:
            if db.scalar(select(Citizen).where(Citizen.synthetic_ref == ref)):
                continue
            user = _ensure_user(db, email, pw, Role.CITIZEN)
            c = Citizen(synthetic_ref=ref, display_name=name, user_id=user.id, is_synthetic=True)
            db.add(c)
            db.flush()
            create_initial_state(db, c.id, attrs, valid_from=now - timedelta(days=400), recorded_by=None)
        db.commit()
    print("Demo data seeded (all records synthetic).")


def cmd_index_documents(a) -> None:
    """Index stored catalogue text for retrieval (idempotent; never changes verification status)."""
    from app.retrieval.embeddings import EmbeddingUnavailable, get_embedder
    from app.retrieval.store import index_schemes, pgvector_available
    try:
        embedder = get_embedder(get_settings())
    except EmbeddingUnavailable as e:
        sys.exit(f"Embedding backend unavailable: {e}")
    with get_sessionmaker()() as db:
        print(f"embedding model: {embedder.name} | pgvector: {pgvector_available(db)}")
        print(index_schemes(db, embedder, scheme_codes=a.scheme or None, limit=a.limit))


def cmd_fetch_source_documents(a) -> None:
    """Fetch and index stored official HTTPS source URLs; never verifies or approves them."""
    from app.retrieval.embeddings import EmbeddingUnavailable, get_embedder
    from app.retrieval.extract import ExtractionError, extract_text
    from app.retrieval.fetch import SourceFetchError, fetch_official_source
    from app.retrieval.store import ingest_document, pgvector_available

    try:
        embedder = get_embedder(get_settings())
    except EmbeddingUnavailable as e:
        sys.exit(f"Embedding backend unavailable: {e}")

    allowed_types = [SourceType.MYSCHEME_PORTAL, SourceType.CENTRAL_OFFICIAL, SourceType.STATE_OFFICIAL]
    with get_sessionmaker()() as db:
        q = select(SchemeSource).join(Scheme).where(SchemeSource.source_type.in_(allowed_types)).order_by(
            Scheme.scheme_code, SchemeSource.url)
        if a.scheme:
            q = q.where(Scheme.scheme_code.in_(a.scheme))
        if a.limit:
            q = q.limit(a.limit)
        sources = list(db.scalars(q))
        report = {"sources_found": len(sources), "documents_indexed": 0, "chunks_created": 0, "skipped_or_failed": []}
        print(f"embedding model: {embedder.name} | pgvector: {pgvector_available(db)}")
        for source in sources:
            scheme = db.get(Scheme, source.scheme_id)
            try:
                
                fetched = fetch_official_source(source.url)
                doc = extract_text(fetched.content, fetched.media_type)

                # Enable FAQ-aware chunking exclusively for the official PFRDA APY FAQ.
                is_apy_faq = source.url.rstrip("/") == PFRDA_APY_FAQ_URL

                sd, count = ingest_document(
                    db,
                    source,
                    doc,
                    embedder,
                    title=f"{scheme.name} — official source",
                    media_type=fetched.media_type,
                    field="official_source",
                    collected_at=fetched.collected_at,
                    chunking_strategy="faq" if is_apy_faq else "generic",
                    force_reindex=bool(a.force_reindex_faq) and is_apy_faq,
                )

                db.commit()
                report["documents_indexed"] += 1
                report["chunks_created"] += count
                print(f"OK {scheme.scheme_code}: {sd.title} ({count} new chunks; status remains {source.verification_status.value})")
            except (SourceFetchError, ExtractionError) as exc:
                db.rollback()
                report["skipped_or_failed"].append({"scheme_code": scheme.scheme_code, "url": source.url, "reason": str(exc)})
                print(f"SKIP {scheme.scheme_code}: {exc}")
        print(report)


def main() -> None:
    p = argparse.ArgumentParser(prog="app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("create-admin", help="Create an ADMIN (password via ADMIN_PASSWORD env or prompt)")
    s.add_argument("--email", required=True)
    s.set_defaults(fn=cmd_create_admin)
    s = sub.add_parser("build-data", help="Raw catalogue -> candidate CSVs in data/processed")
    s.set_defaults(fn=cmd_build_data)
    for name, fn, h in (("validate-data", cmd_validate_data, "Validate a CSV dataset"),
                        ("import-data", cmd_import_data, "Validate then import a CSV dataset into the DB")):
        s = sub.add_parser(name, help=h)
        s.add_argument("--dir")
        s.add_argument("--allow-synthetic", action="store_true")
        s.set_defaults(fn=fn)
    s = sub.add_parser("seed-demo", help="Seed clearly-labelled synthetic demo data")
    s.set_defaults(fn=cmd_seed_demo)
    s = sub.add_parser("index-documents", help="Index stored catalogue text for evidence retrieval")
    s.add_argument("--scheme", action="append", help="scheme_code (repeatable)")
    s.add_argument("--limit", type=int)
    s.set_defaults(fn=cmd_index_documents)
    s = sub.add_parser(
        "fetch-source-documents",
        help="Fetch stored official HTTPS pages/PDFs and index their text"
    )

    s.add_argument(
        "--scheme",
        action="append",
        help="scheme_code (repeatable; e.g. MYS-apy)"
    )

    s.add_argument(
        "--limit",
        type=int,
        help="maximum number of source URLs to process"
    )

    s.add_argument(
        "--force-reindex-faq",
        action="store_true",
        help="Rebuild chunks for the PFRDA APY FAQ using FAQ-aware chunking"
    )

    s.set_defaults(fn=cmd_fetch_source_documents)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
