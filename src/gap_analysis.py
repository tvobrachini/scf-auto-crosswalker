"""Compare an existing control list with the SCF controls mapped to a framework."""

import math
import re
from dataclasses import dataclass, field

import pandas as pd

STATUS_COVERED = "✅ Listed"
STATUS_GAP = "❌ Not listed"
REQ_ADDRESSED = "✅ Has a listed control"
REQ_OPEN = "❌ No listed control"

# One cell of an SCF crosswalk column, or of an uploaded ID column, can hold
# several references ("CC1.1\nCC1.2", "IAC-06; CRY-03").
_MULTI = re.compile(r"[\n;,|]+")
# Roll-ups to the level a framework is assessed at: SOC 2 points of focus
# (CC1.1-POF1) to their criterion, ISO 27001 list items (6.1.1(e)(1)) to their
# clause. Other frameworks keep SCF's references as written.
_POINT_OF_FOCUS = re.compile(r"-POF\d+$", re.IGNORECASE)
# TSC category headings ("P1.0 Privacy criteria related to notice") group
# criteria; they are not criteria themselves.
_TSC_HEADING = re.compile(r"^(?:CC|PI|A|C|P)\d+\.0$", re.IGNORECASE)
_SOC2_COLUMN = re.compile(r"\bsoc ?2\b|\btsc\b")
_LIST_ITEM = re.compile(r"(?:\([a-z0-9]{1,3}\))+$", re.IGNORECASE)

# Status values counted as "in place" by default when the user picks a
# status column: anything mentioning implemented/in place/active/yes, unless
# it is negated ("not implemented") or partial/planned.
_POSITIVE = re.compile(r"\b(implemented|in place|active|operating|effective|yes)\b")
_NEGATIVE = re.compile(
    r"\b(not|no(?!\s+(?:exceptions?|issues?|findings?)(?:\s+(?:noted|found|identified)\b|\s*[,.;:)\]]|\s*$))|partial(ly)?|planned|pending|in progress)\b"
)


@dataclass
class GapReport:
    framework_columns: list[str]
    rows: list[dict]
    id_column: str
    # IDs in the uploaded list that are not SCF control IDs. They cannot match
    # anything, which usually means the list uses its own numbering.
    unknown_ids: list[str] = field(default_factory=list)
    # SCF IDs present in the list but excluded by the status filter.
    excluded_by_status: list[str] = field(default_factory=list)
    # One row per framework requirement SCF cites (see requirement_coverage).
    requirements: list[dict] = field(default_factory=list)

    @property
    def covered(self) -> int:
        return sum(1 for r in self.rows if r["Status"] == STATUS_COVERED)

    @property
    def gaps(self) -> int:
        return len(self.rows) - self.covered

    @property
    def requirements_addressed(self) -> int:
        return sum(1 for r in self.requirements if r["Status"] == REQ_ADDRESSED)


def split_refs(cell: object) -> list[str]:
    """The individual references in one cell, in order, without blanks."""
    if cell is None or (isinstance(cell, float) and math.isnan(cell)):
        return []
    na = pd.isna(cell)
    if isinstance(na, bool) and na:
        return []
    return [part.strip() for part in _MULTI.split(str(cell)) if part.strip()]


def requirement_key(column: str, ref: str) -> str | None:
    """
    The requirement a reference belongs to, at the level the framework is
    assessed: 'CC1.1-POF1' -> 'CC1.1' for SOC 2, '6.1.1(e)(1)' -> '6.1.1' for
    ISO 27001. SOC 2 category headings such as 'P1.0' return None. Other
    references are returned unchanged.
    """
    name = column.lower()
    if _SOC2_COLUMN.search(name):
        if _TSC_HEADING.match(ref):
            return None
        return _POINT_OF_FOCUS.sub("", ref)
    if "iso" in name and "27001" in name:
        return _LIST_ITEM.sub("", ref)
    return ref


def _natural(text: str) -> list:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text)]


def requirement_coverage(
    scf_data: list[dict], columns: list[str], listed_ids: set[str]
) -> list[dict]:
    """
    One row per framework requirement that SCF maps at least one control to,
    with the SCF controls mapped to it and which of them are listed.

    A requirement with a listed control is not met: SCF's mappings vary in
    strength, and one control rarely covers a whole requirement. It is a place
    to start testing, and a requirement with none is a clear gap.
    """
    mapped: dict[tuple[str, str], list[str]] = {}
    for control in scf_data:
        regs = control.get("regulations") or {}
        for col in columns:
            for ref in split_refs(regs.get(col, "")):
                key = requirement_key(col, ref)
                if key is None:
                    continue
                ids = mapped.setdefault((col, key), [])
                if control["control_id"] not in ids:
                    ids.append(control["control_id"])

    rows = []
    for (col, requirement), ids in sorted(
        mapped.items(), key=lambda item: (item[0][0], _natural(item[0][1]))
    ):
        listed = [cid for cid in ids if cid.upper() in listed_ids]
        rows.append(
            {
                "Status": REQ_ADDRESSED if listed else REQ_OPEN,
                "Requirement": requirement
                if len(columns) == 1
                else f"{col}: {requirement}",
                "SCF controls mapped": len(ids),
                "Listed SCF controls": ", ".join(listed),
                "Not listed SCF controls": ", ".join(
                    cid for cid in ids if cid not in listed
                ),
            }
        )
    return rows


def framework_columns(scf_data: list[dict], framework: str) -> list[str]:
    """
    SCF crosswalk columns whose name contains the framework name.

    Spaces and case are ignored, so "SOC 2" finds "AICPA SOC 2 (2017)". One
    framework can have several columns (e.g. two ISO 27001 editions); callers
    should let the user pick one.
    """
    needle = framework.lower().replace(" ", "")
    found = {
        col
        for control in scf_data
        for col in (control.get("regulations") or {})
        if needle in col.lower().replace(" ", "")
    }
    return sorted(found)


def _words(name: object) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(name).lower())


def detect_id_column(df: pd.DataFrame, known_ids: set[str] | None = None) -> str | None:
    """
    The column most likely to hold control IDs, or None when df has no columns.

    With `known_ids`, the column whose IDs are most often known wins, so a
    list with its own numbering and an "SCF Mapping" column picks the mapping.
    Otherwise (or if no column names any), prefers a column whose words are
    exactly "control id", "scf id" or "scf control id", then any column
    containing the words "control" and "id" (whole words, so "Control
    Provider" does not count), else the first column.
    """
    if df.columns.empty:
        return None
    if known_ids:
        known = {i.upper() for i in known_ids}
        # Rank by the share of a column's IDs that are known, then by count,
        # so own numbering that happens to collide with a few SCF IDs
        # ("NET-01") loses to a mapping column.
        scores = {}
        for col in df.columns:
            refs = [ref.upper() for v in df[col].dropna() for ref in split_refs(v)]
            hits = sum(ref in known for ref in refs)
            scores[str(col)] = (hits / len(refs) if refs else 0.0, hits)
        best = max(scores, key=lambda col: scores[col])
        if scores[best][1]:
            return best
    exact = {("control", "id"), ("scf", "id"), ("scf", "control", "id"), ("id",)}
    for col in df.columns:
        if tuple(_words(col)) in exact:
            return str(col)
    for col in df.columns:
        words = set(_words(col))
        if {"control", "id"} <= words:
            return str(col)
    return str(df.columns[0])


def detect_status_column(df: pd.DataFrame) -> str | None:
    """A column named like "Status" or "Implementation Status", if any."""
    for col in df.columns:
        if "status" in _words(col):
            return str(col)
    return None


def default_in_place_statuses(values: list[str]) -> list[str]:
    """The subset of status values that read as "in place"."""
    return [
        v
        for v in values
        if _POSITIVE.search(v.lower()) and not _NEGATIVE.search(v.lower())
    ]


def analyze_gaps(
    scf_data: list[dict],
    columns: list[str],
    existing: pd.DataFrame,
    id_column: str | None = None,
    status_column: str | None = None,
    in_place_statuses: list[str] | None = None,
) -> GapReport:
    """
    List every SCF control that SCF maps to any of `columns`, and mark it as
    listed when its exact SCF control ID appears in the uploaded list.

    With `status_column`, only rows whose status is in `in_place_statuses`
    count. "Listed" still means only that the ID is present with such a
    status; it does not check that the control is designed or operating
    effectively.
    """
    scf_ids = {c["control_id"].upper() for c in scf_data}
    resolved_id_column = id_column or detect_id_column(existing, scf_ids)

    def ids(frame: pd.DataFrame) -> set[str]:
        if resolved_id_column is None:
            return set()
        # A cell may list several IDs, e.g. a mapping column "IAC-06; CRY-03".
        return {
            ref.upper()
            for v in frame[resolved_id_column].dropna()
            for ref in split_refs(v)
        }

    all_ids = ids(existing)
    counted = existing
    if status_column is not None:
        allowed = {s.strip().lower() for s in (in_place_statuses or [])}
        status = existing[status_column].astype(str).str.strip().str.lower()
        counted = existing[status.isin(allowed)]
    existing_ids = ids(counted)

    rows = []
    for control in scf_data:
        regs = control.get("regulations") or {}
        refs = {col: regs[col] for col in columns if col in regs}
        if not refs:
            continue
        cid = control["control_id"]
        rows.append(
            {
                "Status": STATUS_COVERED if cid.upper() in existing_ids else STATUS_GAP,
                "SCF Control ID": cid,
                "Domain": control.get("domain", ""),
                "Description": control.get("description", ""),
                "Framework References": "; ".join(
                    f"{col}: {ref}" for col, ref in refs.items()
                ),
                "Evidence Request List (ERL)": control.get("erl", ""),
                "Control Question": control.get("question", ""),
            }
        )

    return GapReport(
        framework_columns=list(columns),
        rows=rows,
        id_column=str(resolved_id_column or ""),
        unknown_ids=sorted(all_ids - scf_ids),
        excluded_by_status=sorted((all_ids & scf_ids) - existing_ids),
        requirements=requirement_coverage(scf_data, list(columns), existing_ids),
    )
