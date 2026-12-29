"""Turn AWS Security Hub (ASFF) findings into text worth mapping."""

import json
import re


def _as_dict(value: object) -> dict:
    """Return `value` when it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def is_securityhub_export(data: object) -> bool:
    """True for a Security Hub export: a JSON object with a "Findings" list."""
    return (
        isinstance(data, dict)
        and "Findings" in data
        and isinstance(data["Findings"], list)
    )


def finding_to_text(finding: dict) -> str:
    """
    Keep the parts of an ASFF finding that describe the control problem.

    A raw finding starts with several hundred characters of ARNs, IDs and
    timestamps. The embedding model reads only the first 256 word pieces, and
    those fields say nothing about which control failed, so the title,
    description, remediation text, resource types and compliance status are
    extracted instead. Anything that is not a recognizable finding is
    returned as JSON unchanged.
    """
    if not isinstance(finding, dict) or not (
        finding.get("Title") or finding.get("Description")
    ):
        return json.dumps(finding, indent=2)

    lines = []
    if finding.get("Title"):
        lines.append(f"Title: {finding['Title']}")
    if finding.get("Description"):
        lines.append(f"Description: {finding['Description']}")

    remediation = _as_dict(_as_dict(finding.get("Remediation")).get("Recommendation"))
    if remediation.get("Text"):
        lines.append(f"Remediation: {remediation['Text']}")

    resources = finding.get("Resources")
    resource_list = resources if isinstance(resources, list) else []
    resource_types = sorted(
        {
            r["Type"]
            for r in resource_list
            if isinstance(r, dict) and isinstance(r.get("Type"), str) and r["Type"]
        }
    )
    if resource_types:
        lines.append(f"Resource types: {', '.join(resource_types)}")

    severity = _as_dict(finding.get("Severity")).get("Label")
    if severity:
        lines.append(f"Severity: {severity}")

    status = _as_dict(finding.get("Compliance")).get("Status")
    if status:
        lines.append(f"Compliance status: {status}")

    return "\n".join(lines)


# Security Hub control IDs look like "CloudFront.3" or "IAM.6". Requiring a
# leading letter keeps CIS rule numbers ("1.4", from GeneratorIds such as
# ".../cis-aws-foundations-benchmark/v/1.2.0/rule/1.4") from being read as one.
_CONTROL_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]*\.\d+$")


def finding_control_id(finding: object) -> str | None:
    """
    The Security Hub control a finding belongs to (e.g. "CloudFront.3"), if any.

    Checked in order: Compliance.SecurityControlId (consolidated control
    findings), ProductFields.ControlId, and the last segment of GeneratorId
    (standard-specific findings, ".../v/1.0.0/CloudFront.3").
    """
    if not isinstance(finding, dict):
        return None
    candidates = [
        _as_dict(finding.get("Compliance")).get("SecurityControlId"),
        _as_dict(finding.get("ProductFields")).get("ControlId"),
        str(finding.get("GeneratorId") or "").rsplit("/", 1)[-1],
    ]
    for value in candidates:
        if isinstance(value, str) and _CONTROL_ID.match(value.strip()):
            return value.strip()
    return None
