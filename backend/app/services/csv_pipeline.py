"""Controlled dataset pipeline: raw catalogue -> candidate CSVs -> validation -> database.

Design rules
* Catalogue rows are imported as CANDIDATE only. Nothing is verified or approved automatically.
* Free-text eligibility is preserved verbatim as evidence; it is never converted into rules here.
* Structured rules/dependencies come only from hand-curated CSV rows.
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.core.attributes import ATTRIBUTES
from app.core.enums import (
    DataOrigin, DependencyType, GovernmentLevel, GroupOperator, Operator, ReviewStatus, SourceType, ValueType,
)
from app.engine.conditions import check_condition
from app.engine.rule_model import ConditionSpec, GroupSpec, RuleSpec, SourceRef, iter_conditions

csv.field_size_limit(10_000_000)

SCHEME_COLS = ["scheme_code", "slug", "name", "government_level", "state", "category", "categories",
               "applicability", "details", "benefits", "eligibility_text", "application_process",
               "documents_text", "tags", "data_origin", "review_status"]
SOURCE_COLS = ["scheme_code", "url", "source_type", "verification_status", "supporting_passage", "retrieved_at"]
RULE_VERSION_COLS = ["scheme_code", "rule_version", "rule_status", "effective_from", "effective_to"]
RULE_GROUP_COLS = ["scheme_code", "rule_version", "group_id", "parent_group_id", "operator", "ordinal", "label"]
RULE_COLS = ["scheme_code", "rule_version", "group_id", "ordinal", "attribute", "operator", "value_type", "value_json",
             "unit", "valid_from", "valid_to", "condition_status", "condition_description", "source_url"]
DEP_COLS = ["scheme_code", "dependency_type", "attribute", "depends_on_scheme_code", "status", "note"]
FILES = {"schemes.csv": SCHEME_COLS, "sources.csv": SOURCE_COLS, "rule_versions.csv": RULE_VERSION_COLS,
         "rule_groups.csv": RULE_GROUP_COLS, "eligibility_rules.csv": RULE_COLS, "dependencies.csv": DEP_COLS}
CURATED = ("rule_versions.csv", "rule_groups.csv", "eligibility_rules.csv", "dependencies.csv")
LIST_SEP = "|"
MYSCHEME_URL = "https://www.myscheme.gov.in/schemes/{slug}"
_JUNK_CHARS = dict.fromkeys(map(ord, "\ufeff\u200b\u200c\u200d\u2060"), None)


def _clean(text: str) -> str:
    return text.translate(_JUNK_CHARS).strip()


def _split_list(text: str, sep: str) -> list[str]:
    return [p.strip() for p in text.split(sep) if p.strip()]


# --------------------------------------------------------------------------- build
def build_candidates(raw_csv: Path, out_dir: Path) -> dict:
    """Convert the raw catalogue export into candidate-status CSVs. Returns a build report."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with raw_csv.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    required = {"scheme_name", "slug", "details", "benefits", "eligibility", "application", "documents",
                "level", "schemeCategory", "tags"}
    missing = required - set(rows[0].keys())
    if missing:
        raise ValueError(f"Raw CSV is missing columns: {sorted(missing)}")

    # The selected 50 are a research cohort within the larger catalogue, not a
    # separate set of invented schemes. When the cohort file is present beside
    # the raw catalogue, validate its joins and mark those catalogue rows so the
    # API/UI can filter them. This does NOT create or approve eligibility rules.
    selected_path = raw_csv.parent / "selected_50_schemes.csv"
    selected_by_slug: dict[str, dict] = {}
    if selected_path.exists():
        with selected_path.open(newline="", encoding="utf-8-sig") as cohort_fh:
            cohort_reader = csv.DictReader(cohort_fh)
            cohort_required = {"scheme_id", "slug", "scheme_name", "eligibility_text"}
            cohort_missing = cohort_required - set(cohort_reader.fieldnames or [])
            if cohort_missing:
                raise ValueError(f"Selected cohort CSV is missing columns: {sorted(cohort_missing)}")
            for line_no, selected in enumerate(cohort_reader, start=2):
                slug = _clean(selected.get("slug") or "")
                scheme_id = _clean(selected.get("scheme_id") or "")
                if not slug or not scheme_id:
                    raise ValueError(f"{selected_path}:{line_no}: scheme_id and slug are required")
                if slug in selected_by_slug:
                    raise ValueError(f"{selected_path}:{line_no}: duplicate selected slug '{slug}'")
                selected_by_slug[slug] = selected

    seen: dict[str, dict] = {}
    report = Counter()
    conflicts: list[str] = []
    for r in rows:
        slug = _clean(r["slug"])
        if not slug:
            report["skipped_blank_slug"] += 1
            continue
        if slug in seen:
            # identical duplicates are dropped; differing ones are surfaced, never silently merged
            if {k: _clean(v or "") for k, v in r.items() if k in required} != seen[slug]["_raw"]:
                conflicts.append(slug)
            report["dropped_duplicate_rows"] += 1
            continue
        seen[slug] = {"_raw": {k: _clean(v or "") for k, v in r.items() if k in required}, "row": r}
    if conflicts:
        raise ValueError(f"Duplicate slugs with DIFFERENT content need manual review: {conflicts}")

    # A selected row must join to exactly one raw catalogue row and its scheme
    # name / eligibility evidence must match after whitespace normalization.
    missing_selected = sorted(set(selected_by_slug) - set(seen))
    if missing_selected:
        raise ValueError(f"Selected cohort slugs missing from raw catalogue: {missing_selected}")
    for slug, selected in selected_by_slug.items():
        raw = seen[slug]["_raw"]
        norm = lambda value: re.sub(r"\s+", " ", _clean(value or "")).casefold()
        if norm(selected.get("scheme_name")) != norm(raw.get("scheme_name")):
            raise ValueError(f"Selected cohort name mismatch for slug '{slug}'")
        if norm(selected.get("eligibility_text")) != norm(raw.get("eligibility")):
            raise ValueError(f"Selected cohort eligibility-text mismatch for slug '{slug}'")

    schemes, sources = [], []
    for slug, item in seen.items():
        r = {k: _clean(v or "") for k, v in item["row"].items() if k in required}
        level = {"central": GovernmentLevel.CENTRAL, "state": GovernmentLevel.STATE}.get(r["level"].lower())
        if level is None:
            report["skipped_unknown_level"] += 1
            continue
        cats = _split_list(r["schemeCategory"], ",") or ["Uncategorised"]
        applic = ("Central Government scheme; check source for any state-specific limits."
                  if level is GovernmentLevel.CENTRAL else
                  "State/UT scheme; the issuing state is not identified in the catalogue export.")
        code = f"MYS-{slug}"
        tags = _split_list(r["tags"], ",")
        if slug in selected_by_slug:
            tags.append("research_cohort_50")
            tags.append(f"research_selection_{_clean(selected_by_slug[slug].get('scheme_id') or '')}")
        schemes.append({
            "scheme_code": code, "slug": slug, "name": r["scheme_name"], "government_level": level.value,
            "state": "", "category": cats[0], "categories": LIST_SEP.join(cats), "applicability": applic,
            "details": r["details"], "benefits": r["benefits"], "eligibility_text": r["eligibility"],
            "application_process": r["application"], "documents_text": r["documents"],
            "tags": LIST_SEP.join(tags), "data_origin": DataOrigin.MYSCHEME_IMPORT.value,
            "review_status": ReviewStatus.CANDIDATE.value,
        })
        sources.append({
            "scheme_code": code, "url": MYSCHEME_URL.format(slug=slug),
            "source_type": SourceType.MYSCHEME_PORTAL.value,
            "verification_status": ReviewStatus.CANDIDATE.value,
            "supporting_passage": r["eligibility"], "retrieved_at": "",
        })

    _write(out_dir / "schemes.csv", SCHEME_COLS, schemes)
    _write(out_dir / "sources.csv", SOURCE_COLS, sources)
    # Rules and dependencies are curated by hand; the build never fabricates them.
    for name in CURATED:
        p = out_dir / name
        if not p.exists():
            _write(p, FILES[name], [])
    rep = {"raw_rows": len(rows), "schemes_written": len(schemes),
           "selected_research_cohort": len(selected_by_slug),
           "selected_cohort_tag": "research_cohort_50" if selected_by_slug else None,
           **report, "built_at": datetime.now(timezone.utc).isoformat(),
           "note": "All records are CANDIDATE. No eligibility rules were derived from free text."}
    (out_dir / "build_report.json").write_text(json.dumps(rep, indent=2))
    return rep


def _write(path: Path, cols: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------- read
def read_dataset(directory: Path) -> dict[str, list[dict]]:
    data = {}
    for name in FILES:
        with (directory / name).open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != FILES[name]:
                raise ValueError(f"{name}: header mismatch.\n expected {FILES[name]}\n got      {reader.fieldnames}")
            data[name] = list(reader)
    return data


# --------------------------------------------------------------------------- validate
@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    counts: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _enum_ok(value: str, enum_cls) -> bool:
    return value in {m.value for m in enum_cls}


def validate_dataset(directory: Path, allow_synthetic: bool = False) -> ValidationReport:
    rep = ValidationReport()
    try:
        data = read_dataset(directory)
    except (ValueError, FileNotFoundError) as e:
        rep.errors.append(str(e))
        return rep
    err = rep.errors.append

    codes: dict[str, dict] = {}
    slugs: set[str] = set()
    for i, s in enumerate(data["schemes.csv"], start=2):
        where = f"schemes.csv:{i}"
        for col in ("scheme_code", "slug", "name", "government_level", "category", "applicability",
                    "data_origin", "review_status"):
            if not s[col].strip():
                err(f"{where}: '{col}' is empty")
        if s["scheme_code"] in codes:
            err(f"{where}: duplicate scheme_code {s['scheme_code']}")
        if s["slug"] in slugs:
            err(f"{where}: duplicate slug {s['slug']}")
        codes[s["scheme_code"]] = s
        slugs.add(s["slug"])
        for col, enum_cls in (("government_level", GovernmentLevel), ("data_origin", DataOrigin),
                              ("review_status", ReviewStatus)):
            if s[col] and not _enum_ok(s[col], enum_cls):
                err(f"{where}: invalid {col} '{s[col]}'")
        if s["data_origin"] == DataOrigin.SYNTHETIC_FIXTURE.value and not allow_synthetic:
            err(f"{where}: synthetic fixture in the research dataset (use data/demo instead)")

    # sources
    verified_sources: dict[str, int] = defaultdict(int)
    seen_src: set[tuple] = set()
    src_by_url: dict[tuple, dict] = {}
    for i, s in enumerate(data["sources.csv"], start=2):
        where = f"sources.csv:{i}"
        if s["scheme_code"] not in codes:
            err(f"{where}: unknown scheme_code {s['scheme_code']}")
            continue
        if not s["url"].strip():
            err(f"{where}: url is empty")
        if not _enum_ok(s["source_type"], SourceType):
            err(f"{where}: invalid source_type '{s['source_type']}'")
        if not _enum_ok(s["verification_status"], ReviewStatus):
            err(f"{where}: invalid verification_status '{s['verification_status']}'")
        key = (s["scheme_code"], s["url"])
        if key in seen_src:
            err(f"{where}: duplicate source for {s['scheme_code']}")
        seen_src.add(key)
        src_by_url[key] = s
        if s["verification_status"] in (ReviewStatus.VERIFIED.value, ReviewStatus.APPROVED.value):
            verified_sources[s["scheme_code"]] += 1
            if not s["supporting_passage"].strip():
                err(f"{where}: a verified source must preserve a supporting passage")

    # status gate: verified/approved schemes need a verified source
    for code, s in codes.items():
        if s["review_status"] in (ReviewStatus.VERIFIED.value, ReviewStatus.APPROVED.value) \
                and verified_sources[code] == 0:
            err(f"schemes.csv: {code} is '{s['review_status']}' but has no verified source")

    # rules: versions -> groups -> conditions, validated with the SAME checks the engine uses at run time
    spec_map, rule_errors = build_rule_specs(data, src_by_url)
    for e in rule_errors:
        err(e)
    for (code, ver), spec in spec_map.items():
        for g in _walk_groups(spec.root):
            if g.operator is GroupOperator.NOT and len(g.children) != 1:
                err(f"rule_groups.csv: {code} v{ver} group {g.id}: NOT must have exactly one child")
            if not g.children:
                err(f"rule_groups.csv: {code} v{ver} group {g.id}: group has no children")
        for c in iter_conditions(spec.root):
            bad = check_condition(c)
            if bad is not None:
                err(f"eligibility_rules.csv: {code} v{ver} condition {c.id} ({c.attribute} {c.operator.value}): {bad.value}")
        if spec.status in (ReviewStatus.VERIFIED, ReviewStatus.APPROVED):
            if verified_sources[code] == 0:
                err(f"rule_versions.csv: {code} v{ver} is '{spec.status.value}' but the scheme has no verified source")
            for c in iter_conditions(spec.root):
                if c.source is None:
                    err(f"eligibility_rules.csv: {code} v{ver} condition {c.id}: a {spec.status.value} rule must cite a source_url")
                if spec.status is ReviewStatus.APPROVED and c.status is not ReviewStatus.APPROVED:
                    err(f"eligibility_rules.csv: {code} v{ver} condition {c.id}: approved rule has non-approved condition")
    rule_groups = {k[0] for k in spec_map}

    # dependencies
    prereq: dict[str, set[str]] = defaultdict(set)
    seen_dep: set[tuple] = set()
    for i, d in enumerate(data["dependencies.csv"], start=2):
        where = f"dependencies.csv:{i}"
        if d["scheme_code"] not in codes:
            err(f"{where}: unknown scheme_code {d['scheme_code']}")
            continue
        if not _enum_ok(d["dependency_type"], DependencyType):
            err(f"{where}: invalid dependency_type '{d['dependency_type']}'")
        if not _enum_ok(d["status"], ReviewStatus):
            err(f"{where}: invalid status '{d['status']}'")
        if not d["attribute"] and not d["depends_on_scheme_code"]:
            err(f"{where}: needs an attribute or depends_on_scheme_code")
        if d["attribute"] and d["attribute"] not in ATTRIBUTES:
            err(f"{where}: attribute '{d['attribute']}' is not in the controlled vocabulary")
        if d["depends_on_scheme_code"]:
            if d["depends_on_scheme_code"] not in codes:
                err(f"{where}: unknown depends_on_scheme_code {d['depends_on_scheme_code']}")
            if d["depends_on_scheme_code"] == d["scheme_code"]:
                err(f"{where}: scheme cannot depend on itself")
            if d["dependency_type"] == DependencyType.PREREQUISITE.value:
                prereq[d["scheme_code"]].add(d["depends_on_scheme_code"])
        key = (d["scheme_code"], d["dependency_type"], d["attribute"], d["depends_on_scheme_code"])
        if key in seen_dep:
            err(f"{where}: duplicate dependency")
        seen_dep.add(key)
    approved_inputs: dict[str, set[str]] = defaultdict(set)
    for d in data["dependencies.csv"]:
        if d["status"] == ReviewStatus.APPROVED.value and d["dependency_type"] in (
                DependencyType.RULE_INPUT.value, DependencyType.EXCLUSION.value) and d["attribute"]:
            approved_inputs[d["scheme_code"]].add(d["attribute"])
    for (code, ver), spec in spec_map.items():
        if spec.status is ReviewStatus.APPROVED:
            missing = {c.attribute for c in iter_conditions(spec.root)} - approved_inputs[code]
            if missing:
                err(f"dependencies.csv: approved rule {code} v{ver} uses {sorted(missing)} with no approved dependency record")
    cyc = _find_cycle(prereq)
    if cyc:
        err(f"dependencies.csv: prerequisite cycle: {' -> '.join(cyc)}")

    # warnings + counts
    for code, s in codes.items():
        if s["review_status"] == ReviewStatus.APPROVED.value and not any(
                k[0] == code for k in spec_map):
            rep.warnings.append(f"{code} is approved but has no structured rule (will evaluate UNKNOWN)")
    rep.counts = {
        "schemes": len(codes), "sources": len(data["sources.csv"]),
        "rule_conditions": len(data["eligibility_rules.csv"]), "rule_versions": len(spec_map),
        "dependencies": len(data["dependencies.csv"]),
        "by_review_status": dict(Counter(s["review_status"] for s in codes.values())),
        "by_level": dict(Counter(s["government_level"] for s in codes.values())),
    }
    return rep


def _walk_groups(node):
    if isinstance(node, GroupSpec):
        yield node
        for ch in node.children:
            yield from _walk_groups(ch)


def _parse_dt(text: str):
    return datetime.fromisoformat(text) if text else None


def build_rule_specs(data: dict[str, list[dict]], sources: dict[tuple, dict] | None = None):
    """CSV rows -> engine RuleSpec objects. Returns ({(scheme_code, version): RuleSpec}, [error strings])."""
    errors: list[str] = []
    sources = sources or {}
    versions: dict[tuple, dict] = {}
    for i, r in enumerate(data["rule_versions.csv"], start=2):
        key = (r["scheme_code"], r["rule_version"])
        if not r["rule_version"].isdigit() or int(r["rule_version"]) < 1:
            errors.append(f"rule_versions.csv:{i}: rule_version must be a positive integer")
        if not _enum_ok(r["rule_status"], ReviewStatus):
            errors.append(f"rule_versions.csv:{i}: invalid rule_status '{r['rule_status']}'")
        if key in versions:
            errors.append(f"rule_versions.csv:{i}: duplicate rule version {key}")
        versions[key] = r
    groups: dict[tuple, dict[str, dict]] = defaultdict(dict)
    for i, g in enumerate(data["rule_groups.csv"], start=2):
        key = (g["scheme_code"], g["rule_version"])
        if key not in versions:
            errors.append(f"rule_groups.csv:{i}: no rule_versions row for {key}")
            continue
        if not _enum_ok(g["operator"], GroupOperator):
            errors.append(f"rule_groups.csv:{i}: invalid operator '{g['operator']}'")
        if g["group_id"] in groups[key]:
            errors.append(f"rule_groups.csv:{i}: duplicate group_id {g['group_id']}")
        groups[key][g["group_id"]] = g
    conds: dict[tuple, list[dict]] = defaultdict(list)
    for i, c in enumerate(data["eligibility_rules.csv"], start=2):
        key = (c["scheme_code"], c["rule_version"])
        if key not in versions:
            errors.append(f"eligibility_rules.csv:{i}: no rule_versions row for {key}")
            continue
        if c["group_id"] not in groups[key]:
            errors.append(f"eligibility_rules.csv:{i}: group_id '{c['group_id']}' not defined in rule_groups.csv")
            continue
        for col, enum_cls in (("operator", Operator), ("value_type", ValueType), ("condition_status", ReviewStatus)):
            if not _enum_ok(c[col], enum_cls):
                errors.append(f"eligibility_rules.csv:{i}: invalid {col} '{c[col]}'")
        conds[key].append({**c, "_line": i})

    specs: dict[tuple, RuleSpec] = {}
    for key, v in versions.items():
        gs = groups.get(key, {})
        roots = [g for g in gs.values() if not g["parent_group_id"]]
        if len(roots) != 1:
            errors.append(f"rule_groups.csv: {key} must have exactly one root group (found {len(roots)})")
            continue
        try:
            def build_group(gid: str, trail: tuple = ()) -> GroupSpec:
                if gid in trail:
                    raise ValueError(f"group cycle at {gid}")
                g = gs[gid]
                kids: list[tuple[int, object]] = []
                for cg in gs.values():
                    if cg["parent_group_id"] == gid:
                        kids.append((int(cg["ordinal"]), build_group(cg["group_id"], trail + (gid,))))
                for c in conds.get(key, []):
                    if c["group_id"] == gid:
                        src = sources.get((c["scheme_code"], c["source_url"])) if c["source_url"] else None
                        if c["source_url"] and src is None:
                            errors.append(f"eligibility_rules.csv:{c['_line']}: source_url not found in sources.csv")
                        try:
                            value = json.loads(c["value_json"])
                        except (json.JSONDecodeError, TypeError):
                            errors.append(f"eligibility_rules.csv:{c['_line']}: value_json is not valid JSON")
                            value = None
                        try:
                            spec = ConditionSpec(
                                id=f"{c['scheme_code']}:v{c['rule_version']}:{c['group_id']}:{c['ordinal']}",
                                attribute=c["attribute"], operator=Operator(c["operator"]), value=value,
                                value_type=ValueType(c["value_type"]), unit=c["unit"] or None,
                                source=SourceRef(source_id=None, url=src["url"], verification_status=src["verification_status"],
                                                 has_passage=bool(src["supporting_passage"].strip())) if src else None,
                                status=ReviewStatus(c["condition_status"]), valid_from=_parse_dt(c["valid_from"]),
                                valid_to=_parse_dt(c["valid_to"]), description=c["condition_description"] or None)
                        except ValueError as e:
                            errors.append(f"eligibility_rules.csv:{c['_line']}: {e}")
                            continue
                        kids.append((int(c["ordinal"]), spec))
                kids.sort(key=lambda kv: kv[0])
                return GroupSpec(id=gid, operator=GroupOperator(g["operator"]), children=tuple(k for _, k in kids),
                                 label=g["label"] or None)
            root = build_group(roots[0]["group_id"])
            reachable = {g.id for g in _walk_groups(root)}
            for gid in set(gs) - reachable:
                errors.append(f"rule_groups.csv: {key} group '{gid}' is not connected to the root")
            specs[key] = RuleSpec(rule_id=f"{key[0]}:v{key[1]}", scheme_code=key[0], version=int(key[1]),
                                  status=ReviewStatus(v["rule_status"]), root=root,
                                  effective_from=_parse_dt(v["effective_from"]), effective_to=_parse_dt(v["effective_to"]))
        except (KeyError, ValueError) as e:
            errors.append(f"rule_groups.csv: {key}: {e}")
    return specs, errors


def _find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    WHITE, GREY, BLACK = 0, 1, 2
    color: dict[str, int] = defaultdict(int)
    stack: list[str] = []

    def visit(n: str) -> list[str] | None:
        color[n] = GREY
        stack.append(n)
        for m in graph.get(n, ()):
            if color[m] == GREY:
                return stack[stack.index(m):] + [m]
            if color[m] == WHITE and (c := visit(m)):
                return c
        stack.pop()
        color[n] = BLACK
        return None

    for node in list(graph):
        if color[node] == WHITE and (c := visit(node)):
            return c
    return None


# --------------------------------------------------------------------------- import
def import_dataset(db, directory: Path) -> dict:
    """Idempotent upsert of a *validated* dataset. Re-running updates content, never duplicates."""
    from sqlalchemy import select

    from app.models import (
        EligibilityRule, RuleCondition, Scheme, SchemeDependency, SchemeSource,
    )

    data = read_dataset(directory)
    stats = Counter()
    existing = {s.scheme_code: s for s in db.scalars(select(Scheme))}
    by_code: dict[str, Scheme] = {}
    for row in data["schemes.csv"]:
        scheme = existing.get(row["scheme_code"])
        fields = dict(
            slug=row["slug"], name=row["name"], government_level=GovernmentLevel(row["government_level"]),
            state=row["state"] or None, category=row["category"],
            categories=_split_list(row["categories"], LIST_SEP), applicability=row["applicability"],
            details=row["details"] or None, benefits=row["benefits"] or None,
            eligibility_text=row["eligibility_text"] or None,
            application_process=row["application_process"] or None,
            documents_text=row["documents_text"] or None, tags=_split_list(row["tags"], LIST_SEP),
            data_origin=DataOrigin(row["data_origin"]),
        )
        if scheme is None:
            scheme = Scheme(scheme_code=row["scheme_code"], review_status=ReviewStatus(row["review_status"]),
                            **fields)
            db.add(scheme)
            stats["schemes_created"] += 1
        else:
            for k, v in fields.items():
                setattr(scheme, k, v)  # content refresh; review_status is NOT overwritten by re-import
            stats["schemes_updated"] += 1
        by_code[row["scheme_code"]] = scheme
    db.flush()

    existing_src = {(s.scheme_id, s.url): s for s in db.scalars(select(SchemeSource))}
    src_lookup: dict[tuple, SchemeSource] = {}
    for row in data["sources.csv"]:
        scheme = by_code[row["scheme_code"]]
        src = existing_src.get((scheme.id, row["url"]))
        retrieved = datetime.fromisoformat(row["retrieved_at"]) if row["retrieved_at"] else None
        if src is None:
            src = SchemeSource(scheme_id=scheme.id, url=row["url"], source_type=SourceType(row["source_type"]),
                               verification_status=ReviewStatus(row["verification_status"]),
                               supporting_passage=row["supporting_passage"] or None, retrieved_at=retrieved)
            db.add(src)
            stats["sources_created"] += 1
        else:
            src.supporting_passage = row["supporting_passage"] or None  # status kept as reviewed in DB
            stats["sources_updated"] += 1
        src_lookup[(row["scheme_code"], row["url"])] = src
    db.flush()

    from app.models import RuleGroup
    group_rows: dict[tuple, list[dict]] = defaultdict(list)
    for g in data["rule_groups.csv"]:
        group_rows[(g["scheme_code"], int(g["rule_version"]))].append(g)
    cond_rows: dict[tuple, list[dict]] = defaultdict(list)
    for c in data["eligibility_rules.csv"]:
        cond_rows[(c["scheme_code"], int(c["rule_version"]))].append(c)
    for v in data["rule_versions.csv"]:
        code, version = v["scheme_code"], int(v["rule_version"])
        scheme = by_code[code]
        if db.scalar(select(EligibilityRule.id).where(EligibilityRule.scheme_id == scheme.id,
                                                      EligibilityRule.version == version)):
            stats["rule_versions_skipped_existing"] += 1  # versions are immutable; publish a new version instead
            continue
        rule = EligibilityRule(scheme_id=scheme.id, version=version, status=ReviewStatus(v["rule_status"]),
                               effective_from=_parse_dt(v["effective_from"]), effective_to=_parse_dt(v["effective_to"]))
        db.add(rule)
        db.flush()
        orm_groups: dict[str, RuleGroup] = {}
        pending = list(group_rows[(code, version)])
        while pending:  # parents before children
            progressed = False
            for g in list(pending):
                if g["parent_group_id"] and g["parent_group_id"] not in orm_groups:
                    continue
                grp = RuleGroup(rule_id=rule.id, parent_group_id=orm_groups[g["parent_group_id"]].id if g["parent_group_id"] else None,
                                operator=GroupOperator(g["operator"]), ordinal=int(g["ordinal"]), label=g["label"] or None)
                db.add(grp)
                db.flush()
                orm_groups[g["group_id"]] = grp
                pending.remove(g)
                progressed = True
            if not progressed:
                raise ValueError(f"unresolvable group parents for {code} v{version}")
        for c in cond_rows[(code, version)]:
            src = src_lookup.get((code, c["source_url"])) if c["source_url"] else None
            db.add(RuleCondition(
                rule_id=rule.id, group_id=orm_groups[c["group_id"]].id, ordinal=int(c["ordinal"]),
                attribute=c["attribute"], operator=Operator(c["operator"]), value=json.loads(c["value_json"]),
                value_type=ValueType(c["value_type"]), unit=c["unit"] or None,
                status=ReviewStatus(c["condition_status"]), valid_from=_parse_dt(c["valid_from"]),
                valid_to=_parse_dt(c["valid_to"]), description=c["condition_description"] or None,
                source_id=src.id if src else None))
        stats["rule_versions_created"] += 1

    existing_dep = {(d.scheme_id, d.dependency_type, d.attribute, d.depends_on_scheme_id)
                    for d in db.scalars(select(SchemeDependency))}
    for d in data["dependencies.csv"]:
        scheme = by_code[d["scheme_code"]]
        target = by_code[d["depends_on_scheme_code"]].id if d["depends_on_scheme_code"] else None
        key = (scheme.id, DependencyType(d["dependency_type"]), d["attribute"] or None, target)
        if key in existing_dep:
            stats["dependencies_skipped_existing"] += 1
            continue
        db.add(SchemeDependency(scheme_id=scheme.id, dependency_type=key[1], attribute=key[2],
                                depends_on_scheme_id=target, status=ReviewStatus(d["status"]),
                                note=d["note"] or None))
        stats["dependencies_created"] += 1
    db.commit()
    return dict(stats)
