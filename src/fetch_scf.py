from contextlib import contextmanager
import json
import logging
import os
import re
import tempfile
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
RAW_SCF_FILE = os.path.join(DATA_DIR, "scf_raw.xlsx")
PARSED_JSON_FILE = os.path.join(DATA_DIR, "scf_parsed.json")
META_JSON_FILE = os.path.join(DATA_DIR, "scf_meta.json")


class SCFControl(BaseModel):
    """Pydantic schema for a parsed SCF control record. Validates structure post-parse."""

    control_id: str = Field(
        ..., description="SCF control ID, e.g. 'GOV-01' or 'CLD-02.1'"
    )
    domain: str = Field(default="", description="SCF Domain name")
    description: str = Field(..., description="Control description text")
    weight: int = Field(
        default=1, ge=1, le=10, description="Relative control weighting 1-10"
    )
    erl: str = Field(default="", description="Evidence Request List")
    question: str = Field(default="", description="SCF control question")
    regulations: dict = Field(
        default_factory=dict, description="Regulatory framework mappings"
    )

    @field_validator("control_id")
    @classmethod
    def validate_control_id_format(cls, v: str) -> str:
        if not re.match(r"^[A-Z]{2,6}-\d{2}(\.\d+)?$", v):
            raise ValueError(f"Invalid SCF control ID format: '{v}'")
        return v


# We use the official GitHub API to dynamically get the latest release
GITHUB_API_URL = "https://api.github.com/repos/securecontrolsframework/securecontrolsframework/releases/latest"
MAX_SCF_BYTES = 100 * 1024 * 1024  # 100 MB


@contextmanager
def _atomic_write(path: str, mode: str = "w", encoding: str | None = "utf-8"):
    """Write to a temp file in the target directory and atomically replace on success."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent, suffix=".part")
    try:
        try:
            f = os.fdopen(fd, mode, encoding=None if "b" in mode else encoding)
        except BaseException:
            os.close(fd)
            raise
        with f:
            yield f
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _is_allowed_download_url(url: object) -> bool:
    """Allow only HTTPS URLs hosted on GitHub or githubusercontent.com."""
    if not isinstance(url, str):
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and not parsed.username
        and not parsed.password
        and (host == "github.com" or host.endswith(".githubusercontent.com"))
    )


def setup_directories():
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR)


def download_scf(force: bool = False):
    """
    Fetch the latest SCF Excel file from GitHub releases.

    With force=False an existing download is reused. The file is written to a
    temporary path and renamed into place only once it is complete, so an
    interrupted download never leaves a truncated workbook that later runs
    would treat as valid.
    """
    if os.path.exists(RAW_SCF_FILE) and not force:
        logger.info("Found existing SCF file at %s", RAW_SCF_FILE)
        return True

    logger.info("Fetching latest SCF release info from GitHub...")
    try:
        headers = {"Accept": "application/vnd.github.v3+json"}
        response = requests.get(GITHUB_API_URL, headers=headers, timeout=10)
        response.raise_for_status()

        release_data = response.json()
        download_url = None

        for asset in release_data.get("assets", []):
            if asset["name"].endswith(".xlsx"):
                download_url = asset["browser_download_url"]
                logger.info("Found latest release file: %s", asset["name"])
                break

        if not download_url:
            logger.error("Could not find an .xlsx file in the latest GitHub release.")
            return False

        if not _is_allowed_download_url(download_url):
            logger.error("Refusing unexpected SCF download URL: %s", download_url)
            return False

        logger.info("Downloading from %s...", download_url)
        current_url = download_url
        max_redirects = 5
        file_response = None
        for _ in range(max_redirects + 1):
            resp = requests.get(
                current_url, stream=True, timeout=10, allow_redirects=False
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location")
                resp.close()
                if not location:
                    logger.error("SCF download redirect missing Location header.")
                    return False
                next_url = urljoin(current_url, location)
                if not _is_allowed_download_url(next_url):
                    logger.error("Refusing unexpected SCF redirect URL: %s", next_url)
                    return False
                current_url = next_url
                continue
            file_response = resp
            break
        if file_response is None:
            logger.error("SCF download exceeded %d redirects.", max_redirects)
            return False

        with file_response:
            file_response.raise_for_status()
            content_length = file_response.headers.get("Content-Length")
            if (
                isinstance(content_length, str)
                and content_length.isdigit()
                and int(content_length) > MAX_SCF_BYTES
            ):
                logger.error(
                    "SCF download Content-Length (%s bytes) exceeds %d byte limit.",
                    content_length,
                    MAX_SCF_BYTES,
                )
                return False

            total_bytes = 0
            with _atomic_write(RAW_SCF_FILE, mode="wb") as f:
                for chunk in file_response.iter_content(chunk_size=8192):
                    if not chunk:
                        continue
                    total_bytes += len(chunk)
                    if total_bytes > MAX_SCF_BYTES:
                        raise ValueError(
                            f"SCF download exceeds {MAX_SCF_BYTES} byte limit"
                        )
                    f.write(chunk)

        logger.info("Successfully downloaded latest SCF Excel file.")
        return True
    except requests.exceptions.HTTPError as e:
        logger.error("HTTP Error fetching SCF: %s", e)
        return False
    except Exception as e:
        logger.error("Error downloading SCF: %s", e)
        return False


def _write_meta(meta: dict) -> None:
    try:
        with _atomic_write(META_JSON_FILE, mode="w", encoding="utf-8") as f:
            json.dump(meta, f)
    except OSError as e:
        logger.warning("Could not record SCF release metadata: %s", e)


def read_scf_skipped(meta_file: str | None = None) -> int:
    """How many SCF rows the last parse dropped for failing validation (0 if unknown)."""
    try:
        with open(meta_file or META_JSON_FILE, "r", encoding="utf-8") as f:
            skipped = json.load(f).get("skipped", 0)
    except (OSError, ValueError, AttributeError):
        return 0
    if isinstance(skipped, bool) or not isinstance(skipped, int) or skipped <= 0:
        return 0
    return skipped


def read_scf_release(meta_file: str | None = None) -> str | None:
    """The SCF release the local database was parsed from (its sheet name, e.g. "SCF 2025.4")."""
    try:
        with open(meta_file or META_JSON_FILE, "r", encoding="utf-8") as f:
            release = json.load(f).get("release")
    except (OSError, ValueError, AttributeError):
        return None
    return release if isinstance(release, str) else None


def parse_scf():
    """Parses the massive Excel file into a lightweight JSON database for the AI."""
    logger.info("Parsing SCF Excel file...")
    try:
        with pd.ExcelFile(RAW_SCF_FILE) as xls:
            # Find the correct main sheet, usually named "SCF 2025.4" or similar
            target_sheet = None
            for sheet in xls.sheet_names:
                if sheet.startswith("SCF ") and "Domains & Principles" not in sheet:
                    target_sheet = sheet
                    break

            if not target_sheet:
                logger.error(
                    "Could not find the main SCF sheet. Available sheets: %s",
                    xls.sheet_names,
                )
                return False

            logger.info("Found main sheet: %s", target_sheet)
            df = pd.read_excel(
                xls, sheet_name=target_sheet
            )  # headers usually start on row 0 now

        # We only want to keep essential columns for the AI context to save tokens
        id_col = next((col for col in df.columns if "scf #" in str(col).lower()), None)
        domain_col = next(
            (
                col
                for col in df.columns
                if "domain" in str(col).lower() and "scf" in str(col).lower()
            ),
            None,
        )
        desc_col = next(
            (
                col
                for col in df.columns
                if "description" in str(col).lower() and "control" in str(col).lower()
            ),
            None,
        )
        weight_col = next(
            (
                col
                for col in df.columns
                if "relative control weighting" in str(col).lower()
            ),
            None,
        )
        erl_col = next(
            (col for col in df.columns if "evidence request list" in str(col).lower()),
            None,
        )
        question_col = next(
            (col for col in df.columns if "scf control question" in str(col).lower()),
            None,
        )

        if not id_col or not desc_col:
            logger.error(
                "Could not find required columns in the Excel file. Available: %s",
                df.columns.tolist()[:10],
            )
            return False

        logger.info(
            "Found columns: ID='%s', Domain='%s', Description='%s', Weight='%s'",
            id_col,
            domain_col,
            desc_col,
            weight_col,
        )

        # Identify key regulatory columns (ISO, NIST, SOC 2, GDPR, CCPA, HIPAA, PCI)
        # We search the column names for these keywords to dynamically find them
        # Compared with spaces and line breaks removed, so "NIST SP 800-53 R5",
        # "NIST\n800-53\nrev5" and "AICPA\nSOC 2 (2017)" all match.
        framework_keywords = [
            "soc2",
            "iso27001",
            "nistcsf",
            "800-53",
            "gdpr",
            "ccpa",
            "hipaa",
            "pcidss",
        ]
        reg_cols = []
        for col in df.columns:
            compact = re.sub(r"\s+", "", str(col).lower())
            if any(kw in compact for kw in framework_keywords):
                reg_cols.append(col)

        logger.info(
            "Extracting mappings for %d key frameworks/regulations...", len(reg_cols)
        )

        # Filter and clean
        cols_to_keep = [id_col, desc_col] + reg_cols
        if domain_col:
            cols_to_keep.append(domain_col)
        if weight_col:
            cols_to_keep.append(weight_col)
        if erl_col:
            cols_to_keep.append(erl_col)
        if question_col:
            cols_to_keep.append(question_col)

        cleaned_df = df[cols_to_keep].copy()
        cleaned_df = cleaned_df.dropna(subset=[id_col, desc_col])

        # Convert to dictionary format
        records = []
        skipped = 0
        for _, row in cleaned_df.iterrows():
            weight_val = (
                row[weight_col] if weight_col and pd.notna(row[weight_col]) else 1
            )
            # SCF usually has weights from 1 to 10
            try:
                weight_val = int(weight_val)
            except (TypeError, ValueError, OverflowError):
                weight_val = 1
            # Keep the control even if its weight is out of range.
            weight_val = max(1, min(10, weight_val))

            erl_val = row[erl_col] if erl_col and pd.notna(row[erl_col]) else ""
            question_val = (
                row[question_col]
                if question_col and pd.notna(row[question_col])
                else ""
            )

            domain_val = (
                row[domain_col] if domain_col and pd.notna(row[domain_col]) else ""
            )
            record = {
                "control_id": str(row[id_col]).strip(),
                "domain": str(domain_val).strip(),
                "description": str(row[desc_col]).strip(),
                "weight": weight_val,
                "erl": str(erl_val).strip(),
                "question": str(question_val).strip(),
                "regulations": {},
            }
            # Add regulations if they are not NaN
            for r_col in reg_cols:
                val = row[r_col]
                if pd.notna(val) and str(val).strip() != "":
                    # Clean up the column name for the JSON key (remove newlines)
                    clean_name = str(r_col).replace("\n", " ").strip()
                    record["regulations"][clean_name] = str(val).strip()

            # Validate record shape with Pydantic before storing
            try:
                SCFControl(**record)
            except Exception as validation_err:
                logger.warning(
                    "Skipping control '%s' — failed schema validation: %s",
                    record.get("control_id", "UNKNOWN"),
                    validation_err,
                )
                skipped += 1
                continue

            records.append(record)

        if not records:
            logger.error(
                "No controls passed validation; keeping the existing database."
            )
            return False

        # Write to a temp file and rename, so a crash never leaves a truncated
        # database behind.
        with _atomic_write(PARSED_JSON_FILE, mode="w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False)

        logger.info("Successfully parsed %d controls.", len(records))
        logger.info("Saved lightweight AI database to %s", PARSED_JSON_FILE)
        if skipped:
            logger.warning(
                "%d control(s) were skipped; the database has %d.",
                skipped,
                len(records),
            )
        _write_meta(
            {"release": target_sheet, "controls": len(records), "skipped": skipped}
        )
        return True

    except Exception as e:
        logger.error("Error parsing Excel file: %s", e)
        return False


def main():
    logging.basicConfig(level=logging.INFO)
    setup_directories()
    if download_scf():
        parse_scf()


if __name__ == "__main__":
    main()
