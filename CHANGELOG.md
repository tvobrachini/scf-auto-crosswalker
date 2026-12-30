# Changelog

Notable changes. Dates are UTC.

## [Unreleased]

### Security
- Updated `pyarrow` from 23.0.1 to 26.0.1 to fix CVE-2026-111497.
- Updated `langsmith` from 0.14.17 to 0.18.4. It uses `meteorjson` in place of `orjson`, which has three advisories and no patched release. `orjson` is now only a development dependency, through `compliance-trestle`.

## [0.2.1] - 2026-12-30

Documentation only. The code is the same as in 0.2.0.

### Fixed
- The README and changelog described PRs #56, #57 and #58 as unmerged. They are part of 0.2.0 (#60).
- The README test table now lists `tests/test_ui_pages.py` (#60).

## [0.2.0] - 2026-12-29

This release covers `main` through PR #59, including PR #55 (CPU-only PyTorch and dependency updates), PR #56 (core security and bug fixes), PR #57 (UI polish and accessibility), and PR #58 (test coverage). The demo screenshots in `docs/screenshots/` were captured from the PR #56 and #57 branches before they were merged.

### Added
- Gap Analyzer reports coverage per framework requirement (for example, 8 of 61 SOC 2 criteria with a listed control) across three tabs (**By requirement**, **Controls not listed**, and **Full Checklist**), each with its own CSV download. SOC 2 points of focus roll up to their criterion and ISO 27001 list items to their clause (ADR-011).
- Control lists with their own numbering work through an SCF mapping column. The ID column is detected by the share of its values that are SCF IDs, and a cell can hold several IDs. Added `lab_data/sample_controls_with_scf_mapping.csv`.
- NIST IR 8477 relationship classification (`equal`, `subset`, `superset`, `intersects`, `no_relationship`) and dual-clause quote extraction (`source_quote`, `control_quote`) across prompts, validation, CSV exports, OSCAL 1.2 exports (`NIST_RELATIONSHIP_TO_OSCAL` and `Source clause` and `Control clause` remarks, still `status: draft`), Crosswalker UI, and `CannedChatModel` (#25; ADR-004, ADR-008, ADR-010).
- Quote verification (`_quote_in`) checks that each model quote is a case-insensitive, collapsed-whitespace substring of the input or SCF description, blanks unverified quotes, records them in `MappingResult.unverified_quotes`, and warns in the Crosswalker UI for single and batch runs (#27, #41; ADR-004).
- Prompt delimiting wraps user text in `<untrusted_input>` tags (stripping those tags inside the input, including whitespace after `<`) and refuses input over `MAX_INPUT_CHARS = 60_000` with `InputTooLongError` (#31, #42; ADR-004).
- `scripts/compare_retrievers.py` and `eval/retriever_comparison.md` compare `all-MiniLM-L6-v2` against `bge-small-en-v1.5`, `bge-base-en-v1.5`, TF-IDF, and RRF hybrids with exact McNemar tests. The app keeps `all-MiniLM-L6-v2`. Confirmed PyTorch retrieval matches the earlier ONNX run across every table and per-case rank (#19).
- Unit tests for shared UI helpers in `src/ui/common.py` (`tests/test_ui_common.py`, #32) and NIST IR 8477 behavior (`tests/test_nist_ir_8477.py`, #25).
- `CONTRIBUTING.md` and `.agents/check` local quality gate script (#46).
- Explicit `pytorch-cpu` uv index and direct `torch>=2.2` dependency in `pyproject.toml` so Linux and Windows install CPU-only `torch 2.16.0+cpu` while macOS remains on PyPI `torch 2.16.0` (#55; ADR-013).

### Changed
- `app.py` split into one module per page under `src/ui/pages/`.
- README intro states the retrieval result as a ceiling for the model, not an accuracy figure.
- LLM provider switched from Groq to OpenRouter (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, default `meta-llama/llama-3.1-8b-instruct`) through LangChain's OpenAI-compatible client, and `MAX_OUTPUT_TOKENS = 2048` caps replies to avoid HTTP 402 context reservations (#19; ADR-012, supersedes ADR-005). `scripts/run_eval.py --llm` accepts any OpenRouter model and runs through the app's own client with a single retry layer.
- `scripts/run_eval.py` records failure causes, counts rejected IDs, writes `eval/per_case_model.csv`, marks `eval/results.md` when any call fails, and exits 1 if any call fails or if `OPENROUTER_API_KEY` is unset with `--llm` (#19, #30).
- CI installs Python `3.12` instead of the `3.12.3` pin for Ubuntu 26.04 compatibility while keeping the `unit-tests (py3.12.3)` check name (#40).
- Pinned `[tool.ruff.lint]` rules (`select = ["E4", "E7", "E9", "F"]`) in `pyproject.toml` (#46) and aligned `ruff-pre-commit` `rev` in `.pre-commit-config.yaml` to `v0.17.8` (#55).
- CPU-only PyTorch routing removes 19 CUDA, NVIDIA, and Triton packages from `uv.lock`; CI Docker `build` job runtime dropped from 3m58s to 1m36s (#55; ADR-013).
- Updated dependencies and GitHub Actions: `openpyxl` 3.1.2 to 3.1.5 (#20), `ruff` 0.15.5 to 0.16.9 (#21) and 0.17.8 (#55), `pandas` 2.3.3 to 3.1.1 (#22), `pytest-cov` 7.0.0 to 7.1.0 (#23), `numpy` 1.26.4 to 2.4.6 (#24), `urllib3` to 2.8.0 (#25), `fsspec` to 2026.9.0 (#34), `actions/setup-python` 7.0.0 to 7.1.0 (#37), `astral-sh/setup-uv` 10.2.0 to 10.3.3 (#39) and 10.4.2 (#52, via #55), `langchain-core` 1.6.5 to 1.7.6 (#43), `requests` 2.33.0 to 2.34.2 (#44), `python-dotenv` 1.2.3 to 1.2.4 (#45), `actions/dependency-review-action` 5.0.0 to 5.0.1 (#47, via #55), `scikit-learn` 1.8.0 to 1.9.1 (capped `<1.10` for Python 3.11 compatibility), `pdfplumber` 0.11.9 to 0.11.11, `sentence-transformers` 6.1.0 to 6.3.0, and `huggingface-hub` 1.6.0 to 2.8.0 (#55).

### Fixed
- `to_safe_csv` neutralizes spreadsheet formula prefixes in pandas 3 `string` dtype columns as well as `object` dtype columns (#26).
- `parse_scf` records the `skipped` row count in `data/scf_meta.json`, and the sidebar warns when rows failed validation (#29; ADR-002).
- Crosswalker enforces one active input (upload over lab sample over pasted text) and warns which inputs were ignored (#28).
- Corrupt or empty SCF databases report unreadable or empty errors rather than missing (`scf_database_problem`), computed per call instead of shared module state, and failed embeddings-cache writes no longer abort mapping (#30, #42).

### Security
- Resolved 64 `pip-audit` vulnerabilities across `certifi`, `dnspython`, `filelock`, `msgpack`, `pillow`, `setuptools`, and `virtualenv` (#40).
- Resolved 31 of 38 remaining `pip-audit` findings by upgrading `filelock` (4.2.9 to 4.7.0, 30 advisories) and `transformers` (5.10.4 to 5.27.1, 1 advisory, `CVE-2026-145808`) (#55).
- Added 4 documented `--ignore-vuln` flags in `.github/workflows/ci.yml` for upstream advisories with no PyPI fix yet as of 2026-12-29: `PYSEC-2026-4403`, `PYSEC-2026-4405`, and `PYSEC-2026-4406` (`orjson`, transitive dependency of `langsmith` and `compliance-trestle`), and `CVE-2026-137940` (`pillow`, unused `PIL.ImageMath`) (#55).

### Removed
- `langchain-groq` and `groq` dependencies.

## [0.1.0] - 2026-09-27

The state of `main` at commit `9531561`.

### Added
- Three tools: SCF Auto-Crosswalker (policy text, documents and Security Hub findings), Compliance Gap Analyzer, Audit Scope Analyzer.
- Retrieval with `all-MiniLM-L6-v2`, one structured Groq call, and validation that only accepts retrieved SCF IDs, with control content copied from the SCF database.
- CSV exports and OSCAL 1.2 `mapping-collection` export (`draft`, `intersects-with`), validated with compliance-trestle in the tests.
- `DEMO_MODE` with a synthetic catalog and a canned model, for running all three tools without keys or downloads.
- Evaluation harness against AWS's and SCF's published NIST SP 800-53 mappings, with random and TF-IDF baselines. First results (retrieval only): 62.0% hit rate at k = 50 on 221 Security Hub controls.
- CI: pre-commit (detect-secrets, ruff, bandit), pyright, tests on Python 3.11–3.13 with an 85% coverage floor, pip-audit, dependency review, Docker build; actions pinned by SHA.
