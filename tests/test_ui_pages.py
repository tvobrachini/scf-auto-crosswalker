"""Offline behavioral tests for sidebar and Streamlit UI pages (AppTest)."""

import json
import os
import sys

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import SCF_SAMPLE, FakeEmbeddingModel
from tests.test_pipeline import FakeLLM

ROOT = os.path.dirname(os.path.dirname(__file__))
APP = os.path.join(ROOT, "app.py")
SRC = os.path.join(ROOT, "src")

TOOLS = {
    "crosswalker": "🔍 SCF Auto-Crosswalker",
    "gap": "📉 Compliance Gap Analyzer",
    "scope": "🎯 Audit Scope Analyzer",
}


@pytest.fixture
def scf_db(tmp_path, monkeypatch):
    """Point the app's `mapper` module at a small fixture SCF database."""
    if SRC not in sys.path:
        sys.path.insert(0, SRC)
    import mapper

    db = tmp_path / "scf_parsed.json"
    db.write_text(json.dumps(SCF_SAMPLE), encoding="utf-8")
    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(db))
    mapper.clear_scf_cache()
    yield db
    mapper.clear_scf_cache()


@pytest.fixture
def fake_model(scf_db, monkeypatch, tmp_path):
    """Fake OpenRouter LLM and local embeddings on the app's `mapper` module."""
    import mapper

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(mapper, "_get_embedding_model", lambda: FakeEmbeddingModel())
    monkeypatch.setattr(
        mapper, "EMBEDDINGS_CACHE_FILE", str(tmp_path / "emb" / "scf_embeddings.npz")
    )
    monkeypatch.setattr(mapper, "_embeddings_memo", {})
    llm = FakeLLM(
        {
            "mappings": [
                {"control_id": "CRY-03", "confidence": 90, "justification": "TLS."}
            ],
            "recommended_domains": ["Cryptographic Protections"],
            "recommended_control_ids": ["CRY-01"],
            "reasoning": "Encryption is in scope.",
        }
    )
    monkeypatch.setattr(mapper, "_get_llm", lambda: llm)
    return llm


def _app(tool: str | None = None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    if tool is not None:
        at.sidebar.radio[0].set_value(tool).run()
    return at


def _warnings(at: AppTest) -> list[str]:
    return [w.value for w in at.warning]


def _errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def _successes(at: AppTest) -> list[str]:
    return [s.value for s in at.success]


def _infos(at: AppTest) -> list[str]:
    return [i.value for i in at.info]


def _captions(at: AppTest) -> list[str]:
    return [c.value for c in at.caption]


def _markdown(at: AppTest) -> list[str]:
    return [m.value for m in at.markdown]


# --- TH-01: sidebar.py -------------------------------------------------------


def test_sidebar_status_release_ready_and_skipped_warning(scf_db, monkeypatch):
    from ui.components import sidebar

    monkeypatch.setattr(sidebar, "PARSED_JSON_FILE", str(scf_db))
    monkeypatch.setattr(sidebar, "read_scf_release", lambda: "2025.1")
    monkeypatch.setattr(sidebar, "read_scf_skipped", lambda: 4)

    at = _app()
    assert not at.exception
    sb_md = " ".join(m.value for m in at.sidebar.markdown)
    assert "🟢 2025.1" in sb_md
    assert any("4 SCF row(s) failed validation" in w.value for w in at.sidebar.warning)

    # Blank release falls back to 'Ready', and 0 skipped emits no warning.
    monkeypatch.setattr(sidebar, "read_scf_release", lambda: "")
    monkeypatch.setattr(sidebar, "read_scf_skipped", lambda: 0)
    at = _app()
    sb_md = " ".join(m.value for m in at.sidebar.markdown)
    assert "🟢 Ready" in sb_md
    assert not at.sidebar.warning


def test_sidebar_download_success_runs_pipeline_and_reruns(
    scf_db, tmp_path, monkeypatch
):
    from ui.components import sidebar

    calls: list[object] = []
    monkeypatch.setattr(sidebar, "PARSED_JSON_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(
        sidebar, "setup_directories", lambda: calls.append("setup_directories")
    )
    monkeypatch.setattr(
        sidebar,
        "download_scf",
        lambda force=False: calls.append(("download_scf", force)) or True,
    )
    monkeypatch.setattr(sidebar, "parse_scf", lambda: calls.append("parse_scf") or True)
    monkeypatch.setattr(
        sidebar, "clear_scf_cache", lambda: calls.append("clear_scf_cache")
    )
    monkeypatch.setattr(sidebar.st, "rerun", lambda: calls.append("rerun"))

    at = _app()
    assert any("🔴 Not downloaded" in m.value for m in at.sidebar.markdown)
    at.sidebar.button[0].click().run()

    assert not at.exception
    assert calls == [
        "setup_directories",
        ("download_scf", True),
        "parse_scf",
        "clear_scf_cache",
        "rerun",
    ]
    assert any(
        "Downloaded and parsed the latest SCF release." in s.value
        for s in at.sidebar.success
    )
    assert not at.sidebar.error


def test_sidebar_parse_failure_shows_error_without_clearing_cache(
    scf_db, tmp_path, monkeypatch
):
    from ui.components import sidebar

    calls: list[object] = []
    monkeypatch.setattr(sidebar, "PARSED_JSON_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(
        sidebar, "setup_directories", lambda: calls.append("setup_directories")
    )
    monkeypatch.setattr(
        sidebar,
        "download_scf",
        lambda force=False: calls.append(("download_scf", force)) or True,
    )
    monkeypatch.setattr(
        sidebar, "parse_scf", lambda: calls.append("parse_scf") or False
    )
    monkeypatch.setattr(
        sidebar, "clear_scf_cache", lambda: calls.append("clear_scf_cache")
    )
    monkeypatch.setattr(sidebar.st, "rerun", lambda: calls.append("rerun"))

    at = _app()
    at.sidebar.button[0].click().run()

    assert not at.exception
    assert calls == ["setup_directories", ("download_scf", True), "parse_scf"]
    assert any(
        "Failed to parse the SCF Excel file." in e.value for e in at.sidebar.error
    )
    assert not at.sidebar.success


def test_sidebar_download_failure_shows_error_without_parsing(
    scf_db, tmp_path, monkeypatch
):
    from ui.components import sidebar

    calls: list[object] = []
    monkeypatch.setattr(sidebar, "PARSED_JSON_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(
        sidebar, "setup_directories", lambda: calls.append("setup_directories")
    )
    monkeypatch.setattr(
        sidebar,
        "download_scf",
        lambda force=False: calls.append(("download_scf", force)) or False,
    )
    monkeypatch.setattr(sidebar, "parse_scf", lambda: calls.append("parse_scf") or True)
    monkeypatch.setattr(
        sidebar, "clear_scf_cache", lambda: calls.append("clear_scf_cache")
    )

    at = _app()
    at.sidebar.button[0].click().run()

    assert not at.exception
    assert calls == ["setup_directories", ("download_scf", True)]
    assert any("Failed to download the SCF." in e.value for e in at.sidebar.error)


# --- TH-02: crosswalker.py uploads + CF-10 -----------------------------------


def test_crosswalker_pdf_upload_uppercase_and_page_cap(scf_db, monkeypatch):
    from ui.common import MAX_PDF_PAGES
    from ui.pages import crosswalker

    monkeypatch.setattr(
        crosswalker,
        "extract_pdf_text",
        lambda _f: ("Encrypt data in transit.", MAX_PDF_PAGES, True),
    )
    at = _app(TOOLS["crosswalker"])
    at.file_uploader(key="cw_up").set_value(
        ("POLICY.PDF", b"%PDF-1.4", "application/pdf")
    ).run()

    assert not at.exception
    assert any(
        f"Extracted text from {MAX_PDF_PAGES} PDF pages." in s for s in _successes(at)
    )
    assert any(
        f"Only the first {MAX_PDF_PAGES} pages are used." in w for w in _warnings(at)
    )


def test_crosswalker_json_uploads_batch_and_single_uppercase(scf_db):
    at = _app(TOOLS["crosswalker"])

    batch_payload = {
        "Findings": [
            {"Title": "S3.1", "Description": "Block public access"},
            {"Title": "IAM.1", "Description": "Require MFA"},
        ]
    }
    at.file_uploader(key="cw_up").set_value(
        ("BATCH.JSON", json.dumps(batch_payload).encode("utf-8"), "application/json")
    ).run()
    assert not at.exception
    assert any(
        "Batch mode: loaded 2 Security Hub findings." in s for s in _successes(at)
    )

    single_payload = {
        "Title": "CloudFront.3",
        "Description": "Require HTTPS",
        "Compliance": {"SecurityControlId": "CloudFront.3"},
    }
    at.file_uploader(key="cw_up").set_value(
        ("SINGLE.JSON", json.dumps(single_payload).encode("utf-8"), "application/json")
    ).run()
    assert not at.exception
    assert any("Loaded a single JSON finding." in s for s in _successes(at))


def test_crosswalker_txt_upload_valid_and_invalid_utf8(scf_db):
    at = _app(TOOLS["crosswalker"])

    at.file_uploader(key="cw_up").set_value(
        ("policy.txt", "Encrypt all data — café".encode("utf-8"), "text/plain")
    ).run()
    assert not at.exception
    assert any("Loaded the text file." in s for s in _successes(at))

    at.file_uploader(key="cw_up").set_value(
        ("bad.txt", b"\xff\xfe\x00invalid", "text/plain")
    ).run()
    assert not at.exception
    assert any(
        "File encoding not supported. Please upload a UTF-8 encoded file." in e
        for e in _errors(at)
    )


def test_crosswalker_malformed_json_and_pdf_escape_error_messages(scf_db, monkeypatch):
    from ui.pages import crosswalker

    at = _app(TOOLS["crosswalker"])
    at.file_uploader(key="cw_up").set_value(
        ("broken.json", b"{not valid json", "application/json")
    ).run()
    assert not at.exception
    assert any("Error reading file:" in e for e in _errors(at))

    def boom(_f):
        raise ValueError("corrupt ![x](https://evil.example) *pdf*")

    monkeypatch.setattr(crosswalker, "extract_pdf_text", boom)
    at.file_uploader(key="cw_up").set_value(
        ("broken.pdf", b"%PDF", "application/pdf")
    ).run()
    assert not at.exception
    errs = " ".join(_errors(at))
    assert "Error reading file:" in errs
    assert "\\!\\[x\\]\\(https\\://evil\\.example\\)" in errs
    assert "![x](" not in errs


def test_crosswalker_upload_wins_over_pasted_text_and_lab_sample(scf_db):
    at = _app(TOOLS["crosswalker"])
    at.text_area[0].set_value("Require HTTPS encrypt in transit")
    at.selectbox(key="cw_lab").set_value("sample_endpoint_policy.txt")
    at.file_uploader(key="cw_up").set_value(
        ("uploaded_policy.txt", b"Uploaded policy text", "text/plain")
    ).run()

    assert not at.exception
    notes = " ".join(_warnings(at))
    assert "More than one input is set" in notes
    assert "Using **uploaded\\_policy\\.txt**" in notes
    assert "pasted text" in notes
    assert "sample\\_endpoint\\_policy\\.txt" in notes

    # Upload also names an ignored lab batch cleanly.
    at2 = _app(TOOLS["crosswalker"])
    at2.selectbox(key="cw_lab").set_value("aws_securityhub_finding.json")
    at2.file_uploader(key="cw_up").set_value(
        ("uploaded_policy.txt", b"Uploaded policy text", "text/plain")
    ).run()
    notes2 = " ".join(_warnings(at2))
    assert "Using **uploaded\\_policy\\.txt**" in notes2
    assert "the lab batch" in notes2


# --- TH-03: crosswalker.py guards & states -----------------------------------


def test_crosswalker_missing_api_key_error(scf_db, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    at = _app(TOOLS["crosswalker"])
    at.text_area[0].set_value("Require HTTPS encrypt in transit").run()
    at.button(key="cw_btn").click().run()

    assert not at.exception
    assert any("No OPENROUTER_API_KEY found in .env." in e for e in _errors(at))


def test_crosswalker_missing_and_empty_scf_db_errors(tmp_path, monkeypatch):
    import mapper

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(tmp_path / "missing.json"))
    mapper.clear_scf_cache()

    at = _app(TOOLS["crosswalker"])
    at.text_area[0].set_value("Require HTTPS").run()
    at.button(key="cw_btn").click().run()
    assert any("SCF database not found" in e for e in _errors(at))

    empty = tmp_path / "empty.json"
    empty.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(empty))
    mapper.clear_scf_cache()

    at2 = _app(TOOLS["crosswalker"])
    at2.text_area[0].set_value("Require HTTPS").run()
    at2.button(key="cw_btn").click().run()
    assert any("SCF database is empty" in e for e in _errors(at2))


def test_crosswalker_per_input_error_is_escaped(scf_db, monkeypatch):
    from ui.pages import crosswalker

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def boom(_text, top_k=3):
        raise RuntimeError("boom ![x](https://evil.example)")

    monkeypatch.setattr(crosswalker, "map_text_to_scf", boom)

    at = _app(TOOLS["crosswalker"])
    at.file_uploader(key="cw_up").set_value(
        ("bad_[1].txt", b"Encrypt data", "text/plain")
    ).run()
    at.button(key="cw_btn").click().run()

    assert not at.exception
    errs = " ".join(_errors(at))
    assert "bad\\_\\[1\\]\\.txt" in errs
    assert "\\!\\[x\\]\\(https\\://evil\\.example\\)" in errs
    assert "![x](" not in errs
    assert not any("no valid SCF controls" in w for w in _warnings(at))


def test_crosswalker_partial_and_total_batch_failure(scf_db, monkeypatch):
    from mapper import MappedControl, MappingResult
    from ui.pages import crosswalker

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    batch = {
        "Findings": [
            {"Title": "F1", "Description": "Encrypt in transit"},
            {"Title": "F2", "Description": "Fail this finding"},
        ]
    }

    def partial_map(text, top_k=3):
        if "Fail this finding" in text:
            raise RuntimeError("upstream timeout")
        return MappingResult(
            mappings=[
                MappedControl(
                    control_id="CRY-03",
                    domain="Cryptographic Protections",
                    confidence=90,
                    relationship="equal",
                    justification="Matches TLS.",
                    description="Mechanisms exist to encrypt data in transit.",
                )
            ]
        )

    monkeypatch.setattr(crosswalker, "map_text_to_scf", partial_map)
    at = _app(TOOLS["crosswalker"])
    at.file_uploader(key="cw_up").set_value(
        ("batch.json", json.dumps(batch).encode("utf-8"), "application/json")
    ).run()
    at.button(key="cw_btn").click().run()

    assert not at.exception
    assert any(
        "Batch mapping completed with 1 of 2 finding(s) failing." in w
        for w in _warnings(at)
    )
    assert any("Finding 2\\: F2" in e and "upstream timeout" in e for e in _errors(at))
    assert any("CRY-03" in e.label for e in at.expander)

    # Total batch failure
    def total_fail(_text, top_k=3):
        raise RuntimeError("all down")

    monkeypatch.setattr(crosswalker, "map_text_to_scf", total_fail)
    at2 = _app(TOOLS["crosswalker"])
    at2.file_uploader(key="cw_up").set_value(
        ("batch.json", json.dumps(batch).encode("utf-8"), "application/json")
    ).run()
    at2.button(key="cw_btn").click().run()

    assert not at2.exception
    assert any("Batch mapping failed for all 2 finding(s)." in e for e in _errors(at2))
    assert not any("Batch mapping complete" in s for s in _successes(at2))
    assert not any("Suggested Controls" in m for m in _markdown(at2))


def test_crosswalker_capped_quotes_and_inline_unverified_caption(fake_model):
    fake_model.payload = {
        "mappings": [
            {
                "control_id": "CRY-03",
                "confidence": 95,
                "source_quote": "HTTPS encrypt in transit",
                "control_quote": "fabricated control quote",
                "justification": "Matches TLS.",
            },
            {
                "control_id": "CRY-01",
                "confidence": 85,
                "source_quote": "fabricated source quote",
                "justification": "Encryption.",
            },
            {"control_id": "IAC-06", "confidence": 75, "justification": "MFA."},
            {"control_id": "GOV-01", "confidence": 65, "justification": "Gov."},
        ]
    }
    at = _app(TOOLS["crosswalker"])
    at.text_area[0].set_value("Require HTTPS encrypt in transit").run()
    at.button(key="cw_btn").click().run()

    assert not at.exception
    captions = _captions(at)
    assert any(
        "GOV\\-01" in c and "beyond the top 3; not shown." in c for c in captions
    )
    assert any(
        '**Source Clause:** *"HTTPS encrypt in transit"*' in m for m in _markdown(at)
    )
    # Inline expander captions for removed unverified quotes (UI-12)
    exp0_captions = [c.value for c in at.expander[0].caption]
    exp1_captions = [c.value for c in at.expander[1].caption]
    assert any(
        "Removed unverified control quote(s) not found verbatim in the text." in c
        for c in exp0_captions
    )
    assert any(
        "Removed unverified source quote(s) not found verbatim in the text." in c
        for c in exp1_captions
    )


def test_crosswalker_empty_valid_mappings_warning(fake_model):
    fake_model.payload = {"mappings": []}
    at = _app(TOOLS["crosswalker"])
    at.text_area[0].set_value("Require HTTPS encrypt in transit").run()
    at.button(key="cw_btn").click().run()

    assert not at.exception
    assert any("The model returned no valid SCF controls." in w for w in _warnings(at))
    assert not any("Suggestions ready." in s for s in _successes(at))


# --- TH-06: crosswalker.py lab JSON ------------------------------------------


def test_crosswalker_lab_single_finding_json_and_expander(
    scf_db, tmp_path, monkeypatch
):
    from ui.pages import crosswalker

    single = tmp_path / "single_finding.json"
    single.write_text(
        json.dumps(
            {
                "Title": "S3.8 Block public access",
                "Description": "S3 buckets should block public access.",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        crosswalker, "load_lab_files", lambda *a, **k: ["single_finding.json"]
    )
    monkeypatch.setattr(crosswalker, "resolve_lab_file", lambda _d, _n: str(single))

    at = _app(TOOLS["crosswalker"])
    at.selectbox(key="cw_lab").set_value("single_finding.json").run()

    assert not at.exception
    assert any("Loaded Lab File: single\\_finding\\.json" in i for i in _infos(at))
    exp = next(e for e in at.expander if e.label == "View Lab File Contents")
    assert "Title: S3.8 Block public access" in exp.code[0].value


def test_crosswalker_lab_corrupt_json_and_invalid_selection(
    scf_db, tmp_path, monkeypatch
):
    from ui.pages import crosswalker

    bad = tmp_path / "bad_[lab].json"
    bad.write_text("{corrupt json", encoding="utf-8")
    monkeypatch.setattr(
        crosswalker,
        "load_lab_files",
        lambda *a, **k: ["bad_[lab].json", "escape.txt"],
    )

    def resolve(_d, name):
        if name == "bad_[lab].json":
            return str(bad)
        return None

    monkeypatch.setattr(crosswalker, "resolve_lab_file", resolve)

    at = _app(TOOLS["crosswalker"])
    at.selectbox(key="cw_lab").set_value("bad_[lab].json").run()
    assert not at.exception
    assert any(
        "Could not load lab file bad\\_\\[lab\\]\\.json" in e for e in _errors(at)
    )

    at.selectbox(key="cw_lab").set_value("escape.txt").run()
    assert not at.exception
    assert any(e == "Invalid file selection." for e in _errors(at))


# --- TH-04: scope_analyzer.py + UI-03 + UI-05 --------------------------------


def test_scope_analyzer_missing_db_exits_early(tmp_path, monkeypatch):
    import mapper

    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(tmp_path / "missing.json"))
    mapper.clear_scf_cache()

    at = _app(TOOLS["scope"])
    assert not at.exception
    assert any("SCF database not found" in e for e in _errors(at))
    assert not any(b.key == "scope_btn" for b in at.button)
    assert not at.text_area


def test_scope_analyzer_invalid_lab_selection_error(scf_db, monkeypatch):
    from ui.pages import scope_analyzer

    monkeypatch.setattr(scope_analyzer, "resolve_lab_file", lambda _d, _n: None)
    at = _app(TOOLS["scope"])
    at.selectbox(key="scope_lab").set_value("sample_audit_scope.txt").run()

    assert not at.exception
    assert any(e == "Invalid file selection." for e in _errors(at))


def test_scope_analyzer_uploads_pdf_txt_bad_utf8_and_exception(scf_db, monkeypatch):
    from ui.common import MAX_PDF_PAGES
    from ui.pages import scope_analyzer

    monkeypatch.setattr(
        scope_analyzer,
        "extract_pdf_text",
        lambda _f: ("Extracted PDF scope", MAX_PDF_PAGES, True),
    )
    at = _app(TOOLS["scope"])
    at.file_uploader(key="scope_up").set_value(
        ("SCOPE.PDF", b"%PDF", "application/pdf")
    ).run()
    assert not at.exception
    assert any("Loaded: SCOPE\\.PDF" in s for s in _successes(at))
    assert any(
        f"Only the first {MAX_PDF_PAGES} pages are used." in w for w in _warnings(at)
    )

    at.file_uploader(key="scope_up").set_value(
        ("scope.txt", "Verify encryption — café".encode("utf-8"), "text/plain")
    ).run()
    assert any("Loaded: scope\\.txt" in s for s in _successes(at))

    at.file_uploader(key="scope_up").set_value(
        ("bad.txt", b"\xff\xfe\x00bad", "text/plain")
    ).run()
    assert any(
        "File encoding not supported. Please upload a UTF-8 file." in e
        for e in _errors(at)
    )

    def boom(_f):
        raise RuntimeError("broken ![x](https://evil.example)")

    monkeypatch.setattr(scope_analyzer, "extract_pdf_text", boom)
    at.file_uploader(key="scope_up").set_value(
        ("bad.pdf", b"%PDF", "application/pdf")
    ).run()
    errs = " ".join(_errors(at))
    assert "Error reading file:" in errs
    assert "\\!\\[x\\]\\(https\\://evil\\.example\\)" in errs


def test_scope_analyzer_input_collision_warning(scf_db):
    at = _app(TOOLS["scope"])
    at.text_area[0].set_value("Pasted scope narrative")
    at.selectbox(key="scope_lab").set_value("sample_audit_scope.txt")
    at.file_uploader(key="scope_up").set_value(
        ("uploaded_scope.txt", b"Uploaded scope text", "text/plain")
    ).run()

    assert not at.exception
    notes = " ".join(_warnings(at))
    assert "More than one input is set" in notes
    assert "Using **uploaded\\_scope\\.txt**" in notes
    assert "pasted text" in notes
    assert "sample\\_audit\\_scope\\.txt" in notes


def test_scope_analyzer_blank_scope_missing_key_and_exception(scf_db, monkeypatch):
    from ui.pages import scope_analyzer

    at = _app(TOOLS["scope"])
    at.button(key="scope_btn").click().run()
    assert any(
        "Please paste or upload an audit scope document." in w for w in _warnings(at)
    )

    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    at.text_area[0].set_value("Verify encryption controls.").run()
    at.button(key="scope_btn").click().run()
    assert any("No OPENROUTER_API_KEY found in .env." in e for e in _errors(at))

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def boom(_text):
        raise RuntimeError("API error [link](https://evil.example)")

    monkeypatch.setattr(scope_analyzer, "analyze_audit_scope", boom)
    at.button(key="scope_btn").click().run()
    errs = " ".join(_errors(at))
    assert "Error analyzing scope:" in errs
    assert "\\[link\\]\\(https\\://evil\\.example\\)" in errs


def test_scope_analyzer_capped_ids_empty_ids_and_full_details(tmp_path, monkeypatch):
    import mapper

    # Build a 12-control DB so real capping at 10 triggers without mocking internals.
    twelve_controls = [
        {
            "control_id": f"CRY-{i:02d}",
            "domain": "Cryptographic Protections",
            "description": f"Encryption control {i}.",
            "weight": 8,
            "erl": f"E-CRY-{i:02d}" if i == 1 else "",
            "question": f"Is control {i} operating?" if i == 1 else "",
            "regulations": {"AICPA SOC 2 (2017)": "CC6.1"},
        }
        for i in range(1, 13)
    ]
    db = tmp_path / "scf_12.json"
    db.write_text(json.dumps(twelve_controls), encoding="utf-8")
    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(db))
    mapper.clear_scf_cache()

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(mapper, "_get_embedding_model", lambda: FakeEmbeddingModel())
    monkeypatch.setattr(
        mapper, "EMBEDDINGS_CACHE_FILE", str(tmp_path / "emb" / "scf_embeddings.npz")
    )
    monkeypatch.setattr(mapper, "_embeddings_memo", {})

    llm = FakeLLM(
        {
            "recommended_domains": ["Cryptographic Protections"],
            "recommended_control_ids": [f"CRY-{i:02d}" for i in range(1, 13)],
            "reasoning": "All encryption controls.",
        }
    )
    monkeypatch.setattr(mapper, "_get_llm", lambda: llm)

    at = _app(TOOLS["scope"])
    at.text_area[0].set_value("Verify encryption controls.").run()
    at.button(key="scope_btn").click().run()

    assert not at.exception
    assert any("Suggestions ready." in s for s in _successes(at))
    assert any(
        "beyond the 10-control limit; not shown." in c
        and "CRY\\-11" in c
        and "CRY\\-12" in c
        for c in _captions(at)
    )
    md = " ".join(_markdown(at))
    assert "`CRY-01`" in md
    assert "Encryption control 1\\." in md
    assert "**Control Question:** Is control 1 operating?" in md
    assert "**Evidence Request List:** E\\-CRY\\-01" in md

    # Empty valid recommended_control_ids: warning shown, no 'Suggestions ready.'
    llm.payload = {
        "recommended_domains": ["Cryptographic Protections"],
        "recommended_control_ids": ["NONEXISTENT-99"],
        "reasoning": "None matched.",
    }
    at2 = _app(TOOLS["scope"])
    at2.text_area[0].set_value("Verify encryption controls.").run()
    at2.button(key="scope_btn").click().run()

    assert not at2.exception
    assert any(
        "The model returned no valid SCF control IDs." in w for w in _warnings(at2)
    )
    assert not any("Suggestions ready." in s for s in _successes(at2))


# --- TH-05: gap_analyzer.py + UI-04 + UI-08 ----------------------------------


def test_gap_analyzer_missing_db_error(tmp_path, monkeypatch):
    import mapper

    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(tmp_path / "missing.json"))
    mapper.clear_scf_cache()

    at = _app(TOOLS["gap"])
    assert not at.exception
    assert any("SCF database not found" in e for e in _errors(at))
    assert not any(b.key == "gap_btn" for b in at.button)


def test_gap_analyzer_unavailable_framework_warns_and_blocks_run(scf_db):
    at = _app(TOOLS["gap"])
    at.selectbox[0].set_value("HIPAA").run()

    assert any(
        "The SCF data has no crosswalk column for HIPAA." in w for w in _warnings(at)
    )

    at.file_uploader(key="gap_up").set_value(
        ("controls.csv", b"Control ID\nCRY-01\n", "text/csv")
    ).run()
    at.button(key="gap_btn").click().run()

    assert not at.exception
    assert any(
        "Pick a framework that the SCF data has a column for." in w
        for w in _warnings(at)
    )
    assert "gap_report" not in at.session_state


def test_gap_analyzer_csv_upload_100_percent_and_collision_and_invalid_lab(
    scf_db, monkeypatch
):
    from ui.pages import gap_analyzer

    # 100% coverage on AICPA SOC 2 (2017): SCF_SAMPLE maps CRY-01 and IAC-06.
    at = _app(TOOLS["gap"])
    at.file_uploader(key="gap_up").set_value(
        ("covered.csv", b"Control ID\nCRY-01\nIAC-06\n", "text/csv")
    ).run()
    at.button(key="gap_btn").click().run()

    assert not at.exception
    assert any(
        "Every SCF control mapped to this framework is listed in your controls." in s
        for s in _successes(at)
    )

    # Collision warning when upload + lab CSV are both set (UI-08)
    at.selectbox(key="gap_lab").set_value("sample_existing_controls.csv").run()
    notes = " ".join(_warnings(at))
    assert "More than one input is set" in notes
    assert "Using **covered\\.csv**" in notes
    assert "ignoring sample\\_existing\\_controls\\.csv" in notes

    # Invalid lab path error
    monkeypatch.setattr(gap_analyzer, "resolve_lab_file", lambda _d, _n: None)
    at2 = _app(TOOLS["gap"])
    at2.selectbox(key="gap_lab").set_value("sample_existing_controls.csv").run()
    assert any(e == "Invalid file selection." for e in _errors(at2))


def test_gap_analyzer_empty_in_place_and_preview_id_truncation(tmp_path, monkeypatch):
    import mapper

    # 18 SCF controls so excluded_by_status can exceed 15 items too.
    eighteen_controls = [
        {
            "control_id": f"CRY-{i:02d}",
            "domain": "Cryptographic Protections",
            "description": f"Control {i}.",
            "weight": 5,
            "erl": "",
            "question": "",
            "regulations": {"AICPA SOC 2 (2017)": "CC6.1"},
        }
        for i in range(1, 19)
    ]
    db = tmp_path / "scf_18.json"
    db.write_text(json.dumps(eighteen_controls), encoding="utf-8")
    monkeypatch.setattr(mapper, "PARSED_JSON_FILE", str(db))
    mapper.clear_scf_cache()

    rows = ["Control ID,Status"]
    rows += [f"CRY-{i:02d},Planned" for i in range(1, 19)]
    rows += [f"UNK-{i:02d},Planned" for i in range(1, 19)]
    csv_bytes = ("\n".join(rows) + "\n").encode("utf-8")

    at = _app(TOOLS["gap"])
    at.file_uploader(key="gap_up").set_value(("many.csv", csv_bytes, "text/csv")).run()

    assert not at.exception
    assert any(
        "No in-place statuses are selected, so no controls in your list will be counted as listed."
        in w
        for w in _warnings(at)
    )

    at.button(key="gap_btn").click().run()
    assert not at.exception
    assert any("(+3 more)" in w for w in _warnings(at))
    assert any("(+3 more)" in i for i in _infos(at))


def test_gap_analyzer_empty_run_clears_stale_report_and_empty_rows_error(
    scf_db, monkeypatch
):
    from gap_analysis import GapReport
    from ui.pages import gap_analyzer

    at = _app(TOOLS["gap"])
    at.selectbox(key="gap_lab").set_value("sample_existing_controls.csv").run()
    at.button(key="gap_btn").click().run()
    assert "gap_report" in at.session_state

    # Clearing input and clicking Run warns and removes stale gap_report.
    at.selectbox(key="gap_lab").set_value("None").run()
    at.button(key="gap_btn").click().run()
    assert any("Please upload your existing controls list." in w for w in _warnings(at))
    assert "gap_report" not in at.session_state

    # Empty report.rows displays error.
    monkeypatch.setattr(
        gap_analyzer,
        "analyze_gaps",
        lambda *a, **k: GapReport(
            framework_columns=["AICPA SOC 2 (2017)"],
            rows=[],
            id_column="Control ID",
        ),
    )
    at.selectbox(key="gap_lab").set_value("sample_existing_controls.csv").run()
    at.button(key="gap_btn").click().run()
    assert any(
        "No SCF controls map to AICPA SOC 2 \\(2017\\) in the SCF data." in e
        for e in _errors(at)
    )
