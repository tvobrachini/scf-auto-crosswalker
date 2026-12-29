from unittest.mock import patch
import pytest
import requests
from pydantic import ValidationError

from fetch_scf import SCFControl, setup_directories


# --- SCFControl Pydantic schema tests ---


def test_scf_control_valid():
    control = SCFControl(
        control_id="CRY-01",
        domain="Cryptography",
        description="Encrypt all data at rest.",
        weight=5,
    )
    assert control.control_id == "CRY-01"
    assert control.weight == 5


def test_scf_control_sub_control():
    """Control IDs with a decimal sub-number should be accepted."""
    control = SCFControl(control_id="CRY-01.1", description="Sub-control.")
    assert control.control_id == "CRY-01.1"


def test_scf_control_defaults():
    control = SCFControl(control_id="GOV-01", description="Test")
    assert control.domain == ""
    assert control.erl == ""
    assert control.question == ""
    assert control.regulations == {}


def test_scf_control_invalid_id_format():
    with pytest.raises(ValidationError):
        SCFControl(control_id="BADFORMAT", description="Test")


def test_scf_control_weight_too_high():
    with pytest.raises(ValidationError):
        SCFControl(control_id="GOV-01", description="Test", weight=11)


def test_scf_control_weight_too_low():
    with pytest.raises(ValidationError):
        SCFControl(control_id="GOV-01", description="Test", weight=0)


# --- setup_directories ---


def test_setup_directories_creates_dir(tmp_path, monkeypatch):
    target = tmp_path / "data"
    import fetch_scf as fetch_scf_module

    monkeypatch.setattr(fetch_scf_module, "DATA_DIR", str(target))
    setup_directories()
    assert target.exists()


def test_setup_directories_existing_dir(tmp_path, monkeypatch):
    """Should not raise if the directory already exists."""
    import fetch_scf as fetch_scf_module

    monkeypatch.setattr(fetch_scf_module, "DATA_DIR", str(tmp_path))
    setup_directories()  # tmp_path already exists
    assert tmp_path.exists()


# --- download_scf ---


def test_download_scf_skips_when_file_exists(tmp_path, monkeypatch):
    """Returns True immediately if the raw file is already on disk."""
    import fetch_scf as fetch_scf_module

    existing = tmp_path / "scf_raw.xlsx"
    existing.write_bytes(b"fake")
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(existing))

    with patch("fetch_scf.requests.get") as mock_get:
        result = fetch_scf_module.download_scf()

    assert result is True
    mock_get.assert_not_called()


@patch("fetch_scf.requests.get")
def test_download_scf_http_error(mock_get, tmp_path, monkeypatch):
    """Returns False and logs on HTTP errors."""
    import fetch_scf as fetch_scf_module

    monkeypatch.setattr(
        fetch_scf_module, "RAW_SCF_FILE", str(tmp_path / "missing.xlsx")
    )
    mock_get.side_effect = requests.exceptions.HTTPError("404")
    result = fetch_scf_module.download_scf()
    assert result is False


@patch("fetch_scf.requests.get")
def test_download_scf_no_xlsx_asset(mock_get, tmp_path, monkeypatch):
    """Returns False when the GitHub release has no .xlsx asset."""
    import fetch_scf as fetch_scf_module

    monkeypatch.setattr(
        fetch_scf_module, "RAW_SCF_FILE", str(tmp_path / "missing.xlsx")
    )
    mock_response = mock_get.return_value.__enter__.return_value = mock_get.return_value
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {
        "assets": [{"name": "readme.txt", "browser_download_url": "http://x"}]
    }
    result = fetch_scf_module.download_scf()
    assert result is False


# --- download_scf: success, force and partial downloads ---


def _release_response(
    mock_get,
    body_chunks,
    fail_midway=False,
    download_url="https://github.com/securecontrolsframework/securecontrolsframework/releases/download/v2025.4/scf.xlsx",
    headers=None,
):
    """Configure requests.get: first call returns release JSON, second the file."""
    from unittest.mock import MagicMock

    api = MagicMock()
    api.raise_for_status.return_value = None
    api.json.return_value = {
        "assets": [
            {
                "name": "notes.txt",
                "browser_download_url": "https://github.com/securecontrolsframework/securecontrolsframework/releases/download/v2025.4/notes.txt",
            },
            {"name": "scf.xlsx", "browser_download_url": download_url},
        ]
    }

    def chunks(chunk_size):
        for i, c in enumerate(body_chunks):
            if fail_midway and i == 1:
                raise requests.exceptions.ConnectionError("dropped")
            yield c

    download = MagicMock()
    download.__enter__.return_value = download
    download.raise_for_status.return_value = None
    download.headers = headers or {}
    download.iter_content.side_effect = chunks
    mock_get.side_effect = [api, download]


@patch("fetch_scf.requests.get")
def test_download_scf_writes_file(mock_get, tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    expected_url = "https://github.com/securecontrolsframework/securecontrolsframework/releases/download/v2025.4/scf.xlsx"
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    _release_response(mock_get, [b"abc", b"def"], download_url=expected_url)

    assert fetch_scf_module.download_scf() is True
    assert target.read_bytes() == b"abcdef"
    assert mock_get.call_args_list[1].args[0] == expected_url
    assert list(tmp_path.glob("*.part")) == []


@patch("fetch_scf.requests.get")
def test_download_scf_force_replaces_existing(mock_get, tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    target.write_bytes(b"old")
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    _release_response(mock_get, [b"new"])

    assert fetch_scf_module.download_scf(force=True) is True
    assert target.read_bytes() == b"new"


@patch("fetch_scf.requests.get")
def test_download_scf_interrupted_keeps_previous_file(mock_get, tmp_path, monkeypatch):
    """A dropped connection must not leave a truncated workbook behind."""
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    target.write_bytes(b"old")
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    _release_response(mock_get, [b"ne", b"w"], fail_midway=True)

    assert fetch_scf_module.download_scf(force=True) is False
    assert target.read_bytes() == b"old"
    assert list(tmp_path.glob("*.part")) == []


@patch("fetch_scf.requests.get")
def test_download_scf_rejects_disallowed_redirect(mock_get, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))

    api = MagicMock()
    api.raise_for_status.return_value = None
    api.json.return_value = {
        "assets": [
            {
                "name": "scf.xlsx",
                "browser_download_url": "https://github.com/org/repo/releases/download/v1/scf.xlsx",
            }
        ]
    }
    redir = MagicMock()
    redir.status_code = 302
    redir.headers = {"Location": "http://evil.example.com/scf.xlsx"}
    mock_get.side_effect = [api, redir]

    assert fetch_scf_module.download_scf() is False
    assert not target.exists()
    redir.close.assert_called_once()


@patch("fetch_scf.requests.get")
def test_download_scf_follows_allowed_redirect(mock_get, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))

    api = MagicMock()
    api.raise_for_status.return_value = None
    api.json.return_value = {
        "assets": [
            {
                "name": "scf.xlsx",
                "browser_download_url": "https://github.com/org/repo/releases/download/v1/scf.xlsx",
            }
        ]
    }
    redir = MagicMock()
    redir.status_code = 302
    redir.headers = {"Location": "https://objects.githubusercontent.com/scf.xlsx"}
    final = MagicMock()
    final.status_code = 200
    final.headers = {}
    final.__enter__.return_value = final
    final.raise_for_status.return_value = None
    final.iter_content.return_value = iter([b"ok"])
    mock_get.side_effect = [api, redir, final]

    assert fetch_scf_module.download_scf() is True
    assert target.read_bytes() == b"ok"
    redir.close.assert_called_once()
    assert (
        mock_get.call_args_list[2].args[0]
        == "https://objects.githubusercontent.com/scf.xlsx"
    )


# --- parse_scf on a small synthetic workbook ---


def _write_workbook(path, rows, columns, sheets=("SCF 2025.4",)):
    import pandas as pd

    with pd.ExcelWriter(path) as writer:
        pd.DataFrame({"x": [1]}).to_excel(
            writer, sheet_name="SCF Domains & Principles", index=False
        )
        for sheet in sheets:
            pd.DataFrame(rows, columns=columns).to_excel(
                writer, sheet_name=sheet, index=False
            )


COLUMNS = [
    "SCF Domain",
    "SCF #",
    "Secure Controls Framework (SCF)\nControl Description",
    "Relative Control Weighting",
    "Evidence Request List (ERL) #",
    "SCF Control Question",
    "AICPA\nSOC 2 (2017)",
    "EMEA\nEU\nGDPR",
    "Unrelated Column",
]


def _parse(tmp_path, monkeypatch, rows, columns=COLUMNS):
    import json

    import fetch_scf as fetch_scf_module

    raw = tmp_path / "scf_raw.xlsx"
    parsed = tmp_path / "scf_parsed.json"
    _write_workbook(raw, rows, columns)
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(raw))
    monkeypatch.setattr(fetch_scf_module, "PARSED_JSON_FILE", str(parsed))
    if fetch_scf_module.META_JSON_FILE.startswith(fetch_scf_module.DATA_DIR):
        monkeypatch.setattr(
            fetch_scf_module, "META_JSON_FILE", str(tmp_path / "scf_meta.json")
        )
    ok = fetch_scf_module.parse_scf()
    records = json.loads(parsed.read_text()) if parsed.exists() else None
    return ok, records


def test_parse_scf_records_how_many_controls_it_skipped(tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    rows = [
        ["Governance", "GOV-01", "Run a program.", 1, None, None, None, None, None],
        ["Governance", "BAD ID", "Invalid id.", 5, None, None, None, None, None],
    ]
    ok, records = _parse(tmp_path, monkeypatch, rows)
    assert ok is True and len(records) == 1
    meta = str(tmp_path / "scf_meta.json")
    assert fetch_scf_module.read_scf_skipped(meta) == 1
    assert fetch_scf_module.read_scf_skipped(str(tmp_path / "nope.json")) == 0


def test_parse_scf_extracts_records(tmp_path, monkeypatch):
    rows = [
        [
            "Cryptographic Protections",
            " CRY-01 ",
            "Use encryption.",
            10,
            "E-1",
            "Q?",
            "CC6.1",
            "Art 32",
            "zzz",
        ],
        ["Governance", "GOV-01", "Run a program.", None, None, None, None, None, None],
        ["Governance", "BAD ID", "Invalid id.", 5, None, None, None, None, None],
        ["Governance", None, "No id.", 5, None, None, None, None, None],
    ]
    ok, records = _parse(tmp_path, monkeypatch, rows)
    assert ok is True
    assert [r["control_id"] for r in records] == ["CRY-01", "GOV-01"]
    cry = records[0]
    assert cry["domain"] == "Cryptographic Protections"
    assert cry["weight"] == 10
    assert cry["erl"] == "E-1"
    assert cry["regulations"] == {
        "AICPA SOC 2 (2017)": "CC6.1",
        "EMEA EU GDPR": "Art 32",
    }
    gov = records[1]
    assert gov["weight"] == 1
    assert gov["regulations"] == {}


def test_parse_scf_without_domain_column(tmp_path, monkeypatch):
    columns = [c for c in COLUMNS if c != "SCF Domain"]
    rows = [["CRY-01", "Use encryption.", 3, None, None, None, None, None]]
    ok, records = _parse(tmp_path, monkeypatch, rows, columns)
    assert ok is True
    assert records[0]["domain"] == ""


def test_parse_scf_refuses_to_write_empty_database(tmp_path, monkeypatch):
    rows = [["Governance", "not-an-id", "x", 1, None, None, None, None, None]]
    ok, records = _parse(tmp_path, monkeypatch, rows)
    assert ok is False
    assert records is None


def test_parse_scf_missing_required_columns(tmp_path, monkeypatch):
    ok, records = _parse(tmp_path, monkeypatch, [["a", "b"]], ["Foo", "Bar"])
    assert ok is False
    assert records is None


def test_parse_scf_clamps_out_of_range_weight(tmp_path, monkeypatch):
    rows = [
        ["Governance", "GOV-01", "Run a program.", 15, None, None, None, None, None]
    ]
    ok, records = _parse(tmp_path, monkeypatch, rows)
    assert ok is True
    assert records[0]["weight"] == 10


def test_parse_scf_writes_atomically_and_records_release(tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    meta = tmp_path / "scf_meta.json"
    monkeypatch.setattr(fetch_scf_module, "META_JSON_FILE", str(meta))
    rows = [["Governance", "GOV-01", "Run a program.", 5, None, None, None, None, None]]
    ok, _ = _parse(tmp_path, monkeypatch, rows)
    assert ok is True
    assert not list(tmp_path.glob("*.part"))
    assert fetch_scf_module.read_scf_release(str(meta)) == "SCF 2025.4"


def test_read_scf_release_missing(tmp_path):
    import fetch_scf as fetch_scf_module

    assert fetch_scf_module.read_scf_release(str(tmp_path / "nope.json")) is None


def test_parse_scf_matches_framework_columns_regardless_of_spacing(
    tmp_path, monkeypatch
):
    columns = [
        "SCF Domain",
        "SCF #",
        "Secure Controls Framework (SCF)\nControl Description",
        "NIST\nSP 800-53\nR5",
        "NIST\nCSF\n2.0",
        "PCI\nDSS\nv4.0",
        "ISO\n27001\nv2022",
        "Unrelated",
    ]
    rows = [
        [
            "Crypto",
            "CRY-03",
            "Encrypt in transit.",
            "SC-8",
            "PR.DS-02",
            "4.2.1",
            "8.24",
            "z",
        ]
    ]
    ok, records = _parse(tmp_path, monkeypatch, rows, columns)
    assert ok is True
    assert records[0]["regulations"] == {
        "NIST SP 800-53 R5": "SC-8",
        "NIST CSF 2.0": "PR.DS-02",
        "PCI DSS v4.0": "4.2.1",
        "ISO 27001 v2022": "8.24",
    }


# --- CF-07 & CF-11 regression tests ---


def test_atomic_write_creates_parent_dir_and_cleans_up_on_error(tmp_path):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "nested" / "out.txt"
    with fetch_scf_module._atomic_write(str(target), mode="w", encoding="utf-8") as f:
        f.write("original")
    assert target.read_text(encoding="utf-8") == "original"

    with pytest.raises(RuntimeError):
        with fetch_scf_module._atomic_write(
            str(target), mode="w", encoding="utf-8"
        ) as f:
            f.write("partial")
            raise RuntimeError("boom")

    assert target.read_text(encoding="utf-8") == "original"
    assert not list((tmp_path / "nested").glob("*.part"))


def test_write_meta_atomic_creates_parent_dir(tmp_path, monkeypatch):
    import json
    import fetch_scf as fetch_scf_module

    meta = tmp_path / "meta_dir" / "scf_meta.json"
    monkeypatch.setattr(fetch_scf_module, "META_JSON_FILE", str(meta))
    fetch_scf_module._write_meta({"release": "SCF 2025.4", "skipped": 0})
    assert json.loads(meta.read_text(encoding="utf-8"))["release"] == "SCF 2025.4"
    assert not list((tmp_path / "meta_dir").glob("*.part"))


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://github.com/org/repo/releases/download/v1/scf.xlsx",
        "https://evil.example.com/scf.xlsx",
        "https://notgithub.com/scf.xlsx",
        "https://github.com.evil.com/scf.xlsx",
        "https://evilgithubusercontent.com/scf.xlsx",
        "https://user@github.com/org/repo/releases/download/v1/scf.xlsx",
    ],
)
@patch("fetch_scf.requests.get")
def test_download_scf_rejects_untrusted_urls(mock_get, tmp_path, monkeypatch, bad_url):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    _release_response(mock_get, [b"evil"], download_url=bad_url)

    assert fetch_scf_module.download_scf() is False
    assert mock_get.call_count == 1
    assert not target.exists()


@patch("fetch_scf.requests.get")
def test_download_scf_allows_githubusercontent_host(mock_get, tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    cdn_url = (
        "https://objects.githubusercontent.com/github-production-release-asset/scf.xlsx"
    )
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    _release_response(mock_get, [b"xlsxdata"], download_url=cdn_url)

    assert fetch_scf_module.download_scf() is True
    assert target.read_bytes() == b"xlsxdata"


@patch("fetch_scf.requests.get")
def test_download_scf_rejects_oversized_stream(mock_get, tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    target.write_bytes(b"old")
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    monkeypatch.setattr(fetch_scf_module, "MAX_SCF_BYTES", 10)
    _release_response(mock_get, [b"123456", b"78901"])

    assert fetch_scf_module.download_scf(force=True) is False
    assert target.read_bytes() == b"old"
    assert not list(tmp_path.glob("*.part"))


@patch("fetch_scf.requests.get")
def test_download_scf_rejects_oversized_content_length(mock_get, tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    target = tmp_path / "scf_raw.xlsx"
    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(target))
    monkeypatch.setattr(fetch_scf_module, "MAX_SCF_BYTES", 10)
    _release_response(mock_get, [b"small"], headers={"Content-Length": "100"})

    assert fetch_scf_module.download_scf() is False
    assert not target.exists()


def test_parse_scf_handles_infinite_weight(tmp_path, monkeypatch):
    rows = [
        [
            "Governance",
            "GOV-01",
            "Run a program.",
            float("inf"),
            None,
            None,
            None,
            None,
            None,
        ]
    ]
    ok, records = _parse(tmp_path, monkeypatch, rows)
    assert ok is True
    assert records[0]["weight"] == 1


def test_read_scf_skipped_rejects_boolean(tmp_path):
    import json
    import fetch_scf as fetch_scf_module

    meta = tmp_path / "scf_meta.json"
    meta.write_text(json.dumps({"skipped": True}), encoding="utf-8")
    assert fetch_scf_module.read_scf_skipped(str(meta)) == 0
    meta.write_text(json.dumps({"skipped": False}), encoding="utf-8")
    assert fetch_scf_module.read_scf_skipped(str(meta)) == 0


def test_parse_scf_without_main_scf_sheet_returns_false(tmp_path, monkeypatch):
    import pandas as pd
    import fetch_scf as fetch_scf_module

    raw = tmp_path / "scf_raw.xlsx"
    parsed = tmp_path / "scf_parsed.json"
    with pd.ExcelWriter(raw) as writer:
        pd.DataFrame({"x": [1]}).to_excel(
            writer, sheet_name="SCF Domains & Principles", index=False
        )
        pd.DataFrame(
            [["GOV-01", "Run a program."]],
            columns=["SCF #", "Control Description"],
        ).to_excel(writer, sheet_name="Summary", index=False)

    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(raw))
    monkeypatch.setattr(fetch_scf_module, "PARSED_JSON_FILE", str(parsed))

    assert fetch_scf_module.parse_scf() is False
    assert not parsed.exists()


def test_parse_scf_non_numeric_weight_falls_back_to_one(tmp_path, monkeypatch):
    rows = [
        ["Governance", "GOV-01", "Run a program.", "N/A", None, None, None, None, None]
    ]
    ok, records = _parse(tmp_path, monkeypatch, rows)
    assert ok is True
    assert records[0]["weight"] == 1


def test_parse_scf_warns_when_meta_write_fails(tmp_path, monkeypatch, caplog):
    import fetch_scf as fetch_scf_module

    blocker = tmp_path / "not_a_directory"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setattr(
        fetch_scf_module, "META_JSON_FILE", str(blocker / "scf_meta.json")
    )
    rows = [["Governance", "GOV-01", "Run a program.", 5, None, None, None, None, None]]

    with caplog.at_level("WARNING", logger=fetch_scf_module.logger.name):
        ok, records = _parse(tmp_path, monkeypatch, rows)

    assert ok is True
    assert len(records) == 1
    assert "Could not record SCF release metadata" in caplog.text


def test_parse_scf_cleans_temp_file_when_replace_fails(tmp_path, monkeypatch):
    import fetch_scf as fetch_scf_module

    raw = tmp_path / "scf_raw.xlsx"
    parsed = tmp_path / "scf_parsed.json"
    parsed.write_text('[{"control_id": "OLD-01"}]', encoding="utf-8")
    rows = [["Governance", "GOV-01", "Run a program.", 5, None, None, None, None, None]]
    _write_workbook(raw, rows, COLUMNS)

    monkeypatch.setattr(fetch_scf_module, "RAW_SCF_FILE", str(raw))
    monkeypatch.setattr(fetch_scf_module, "PARSED_JSON_FILE", str(parsed))
    monkeypatch.setattr(
        fetch_scf_module, "META_JSON_FILE", str(tmp_path / "scf_meta.json")
    )

    def fail_replace(_src, _dst):
        raise OSError("rename failed")

    monkeypatch.setattr(fetch_scf_module.os, "replace", fail_replace)

    assert fetch_scf_module.parse_scf() is False
    assert list(tmp_path.glob("*.part")) == []
    assert parsed.read_text(encoding="utf-8") == '[{"control_id": "OLD-01"}]'


@pytest.mark.parametrize("downloaded", [True, False])
def test_main_runs_parse_only_when_download_succeeds(monkeypatch, downloaded):
    import fetch_scf as fetch_scf_module

    calls = []

    monkeypatch.setattr(
        fetch_scf_module, "setup_directories", lambda: calls.append("setup")
    )
    monkeypatch.setattr(
        fetch_scf_module,
        "download_scf",
        lambda: calls.append("download") or downloaded,
    )
    monkeypatch.setattr(fetch_scf_module, "parse_scf", lambda: calls.append("parse"))

    fetch_scf_module.main()

    expected = ["setup", "download", "parse"] if downloaded else ["setup", "download"]
    assert calls == expected
