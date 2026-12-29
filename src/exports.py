"""CSV and OSCAL exports of crosswalk results."""

import uuid
from datetime import datetime, timezone

import pandas as pd

from crosswalk import CrosswalkResult
from demo import DEMO_CATALOG_TITLE, DEMO_NOTICE, demo_mode_enabled

DEMO_COLUMN = "Demo Notice"

# Spreadsheet apps treat a cell starting with one of these as a formula.
_FORMULA_CHARS = ("=", "+", "-", "@")
_FORMULA_PREFIXES = (*_FORMULA_CHARS, "\t", "\r", "\n")


def _neutralize(value: object) -> object:
    if isinstance(value, str) and (
        value.startswith(_FORMULA_PREFIXES) or value.lstrip().startswith(_FORMULA_CHARS)
    ):
        return "'" + value
    return value


def to_safe_csv(df: pd.DataFrame, demo: bool | None = None) -> bytes:
    """
    CSV bytes with formula injection neutralized.

    Model output and uploaded data are untrusted; a cell such as
    '=HYPERLINK(...)' would run as a formula when the CSV is opened in a
    spreadsheet. Such cells are prefixed with an apostrophe.

    In DEMO_MODE (or with demo=True) every row gets a first "Demo Notice"
    column, so a demo export cannot be mistaken for real output.
    """
    if demo is None:
        demo = demo_mode_enabled()
    safe = df.copy()
    if demo:
        safe.insert(0, DEMO_COLUMN, DEMO_NOTICE)
    for col in safe.columns:
        # pandas 3 stores text as the "str" dtype, not object; check both.
        if pd.api.types.is_object_dtype(safe[col]) or pd.api.types.is_string_dtype(
            safe[col]
        ):
            safe[col] = safe[col].map(_neutralize)
    return safe.to_csv(index=False).encode("utf-8")


# --- OSCAL ----------------------------------------------------------------------

OSCAL_VERSION = "1.2.1"
SCF_HREF = "https://github.com/securecontrolsframework/securecontrolsframework/releases"
SECURITY_HUB_HREF = "https://docs.aws.amazon.com/securityhub/latest/userguide/securityhub-controls-reference.html"

NIST_RELATIONSHIP_TO_OSCAL = {
    "equal": "equal",
    "subset": "subset-of",
    "superset": "superset-of",
    "intersects": "intersects-with",
    "no_relationship": "no-relationship",
}

MAPPING_DESCRIPTION = (
    "Suggestions from SCF Auto-Crosswalker: embedding retrieval over the SCF, "
    "language-model mapping with NIST IR 8477 set-theory relationship classification "
    "(equal, subset-of, superset-of, intersects-with, no-relationship), dual-clause quote extraction "
    "from input requirement and SCF control, and validation that each target is one of the "
    "retrieved SCF controls. Confidence scores are the model's own and are not calibrated. "
    "A person must review every map before relying on it."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def oscal_mapping_collection(
    results: list[CrosswalkResult],
    title: str = "SCF Auto-Crosswalker suggestions",
    scf_version: str | None = None,
    last_modified: str | None = None,
    demo: bool | None = None,
) -> dict:
    """
    Build an OSCAL mapping-collection (OSCAL 1.2 mapping model) from crosswalk
    results, as a JSON-ready dict. Callers should only export results that
    have at least one mapping.

    Inputs with a Security Hub control ID become `control` sources in a
    mapping whose source resource is the Security Hub controls reference.
    Other inputs (policy text, documents) become `statement` sources in a
    second mapping. Targets are SCF controls. Duplicate (source, target)
    pairs are merged, keeping the highest confidence.

    In DEMO_MODE (or with demo=True) the title, remarks, mapping description
    and target resource say that the data is synthetic demo output.
    """
    if demo is None:
        demo = demo_mode_enabled()
    groups: dict[str, dict[tuple[str, str], dict]] = {"control": {}, "statement": {}}
    for index, r in enumerate(results, start=1):
        if r.input.source_id:
            kind, source_ref = "control", r.input.source_id
        else:
            kind, source_ref = "statement", f"input-{index}"
        for m in r.mappings:
            key = (source_ref, m.control_id)
            current = groups[kind].get(key)
            is_positive = m.relationship != "no_relationship"
            cur_positive = (
                current is not None and current["relationship"] != "no_relationship"
            )
            if (
                current is None
                or (is_positive and not cur_positive)
                or (
                    is_positive == cur_positive and m.confidence > current["confidence"]
                )
            ):
                groups[kind][key] = {
                    "confidence": m.confidence,
                    "relationship": m.relationship,
                    "source_quote": m.source_quote,
                    "control_quote": m.control_quote,
                    "justification": m.justification,
                    "label": r.input.label,
                }

    # Neither the SCF nor the Security Hub controls reference is published as
    # an OSCAL catalog, so the source and target resources are typed with
    # their own tokens and point, by UUID, to back-matter resources that link
    # to where each is published.
    if demo:
        scf_resource = {
            "uuid": str(uuid.uuid4()),
            "title": DEMO_CATALOG_TITLE,
            "description": "Synthetic controls written for DEMO_MODE (src/demo.py). "
            + DEMO_NOTICE,
        }
    else:
        scf_resource = {
            "uuid": str(uuid.uuid4()),
            "title": "Secure Controls Framework (SCF)"
            + (f", {scf_version}" if scf_version else ""),
            "description": "SCF control catalog workbook, as published on GitHub.",
            "rlinks": [{"href": SCF_HREF}],
        }
    hub_resource = {
        "uuid": str(uuid.uuid4()),
        "title": "AWS Security Hub controls reference",
        "rlinks": [{"href": SECURITY_HUB_HREF}],
    }
    statement_labels = [
        f"input-{index}: {r.input.label}"
        for index, r in enumerate(results, start=1)
        if not r.input.source_id and r.mappings
    ]
    inputs_resource = {
        "uuid": str(uuid.uuid4()),
        "title": "Crosswalk inputs",
        "description": "Text inputs mapped by SCF Auto-Crosswalker, by statement ID: "
        + "; ".join(statement_labels),
    }

    resources = {
        "control": ("aws-security-hub-controls", hub_resource),
        "statement": ("input-document", inputs_resource),
    }
    used = [scf_resource]

    mappings = []
    for kind, pairs in groups.items():
        if not pairs:
            continue
        maps = []
        for (source_ref, target_id), info in pairs.items():
            oscal_rel = NIST_RELATIONSHIP_TO_OSCAL.get(
                info.get("relationship", "intersects"), "intersects-with"
            )
            remarks_parts = [f"{info['label']}: {info['justification']}"]
            if info.get("source_quote"):
                remarks_parts.append(f'Source clause: "{info["source_quote"]}"')
            if info.get("control_quote"):
                remarks_parts.append(f'Control clause: "{info["control_quote"]}"')

            maps.append(
                {
                    "uuid": str(uuid.uuid4()),
                    "relationship": oscal_rel,
                    "sources": [{"type": kind, "id-ref": source_ref}],
                    "targets": [{"type": "control", "id-ref": target_id}],
                    "confidence-score": {"percentage": info["confidence"] / 100},
                    "remarks": " | ".join(remarks_parts),
                }
            )
        source_type, source_resource = resources[kind]
        used.append(source_resource)
        mappings.append(
            {
                "uuid": str(uuid.uuid4()),
                "source-resource": {
                    "type": source_type,
                    "href": f"#{source_resource['uuid']}",
                },
                "target-resource": {
                    "type": "control-framework",
                    "href": f"#{scf_resource['uuid']}",
                },
                "maps": maps,
            }
        )

    remarks = "SCF release: " + (scf_version or "not recorded")
    description = MAPPING_DESCRIPTION
    if demo:
        title = f"[DEMO DATA] {title}"
        remarks = f"{DEMO_NOTICE} Catalog: {DEMO_CATALOG_TITLE}."
        description = f"{DEMO_NOTICE} {MAPPING_DESCRIPTION}"
    return {
        "mapping-collection": {
            "uuid": str(uuid.uuid4()),
            "metadata": {
                "title": title,
                "last-modified": last_modified or _now(),
                "version": "1.0",
                "oscal-version": OSCAL_VERSION,
                "remarks": remarks,
            },
            "provenance": {
                "method": "automation",
                "matching-rationale": "semantic",
                "status": "draft",
                "mapping-description": description,
            },
            "mappings": mappings,
            "back-matter": {"resources": used},
        }
    }
