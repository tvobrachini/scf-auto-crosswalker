# Architecture Decision Records: SCF Auto-Crosswalker

This file records the design decisions as the code implements them today. Each record says what the code does, and what that does and does not give you. Where the repository history or a code comment explains a choice, the record cites it. Where it does not, the record does not guess at motive.

---

## ADR-001: Anchor every mapping to the Secure Controls Framework

**Status:** Accepted

**Decision.** All three tools output SCF control IDs. Links to other frameworks (SOC 2, ISO 27001, NIST CSF, NIST 800-53, GDPR, CCPA, HIPAA, PCI DSS) are read from the crosswalk columns SCF publishes in its workbook (`parse_scf` in `src/fetch_scf.py`). The tool never produces them itself.

**Consequences.**
- One mapping target instead of eight. A finding mapped to an SCF control inherits SCF's published references.
- Those references are only as good as SCF's crosswalk. The UI labels them "from the SCF crosswalk".
- `parse_scf` keeps only the columns whose names contain one of the eight framework keywords (compared with spaces and line breaks removed, so "NIST SP 800-53 R5" and "NIST\n800-53\nrev5" both match), so any other framework in the workbook is dropped.

---

## ADR-002: Do not host SCF data; download and derive it at runtime

**Status:** Accepted

**Decision.** `download_scf` fetches the `.xlsx` asset from the latest release of the official `securecontrolsframework/securecontrolsframework` GitHub repository. `parse_scf` derives `data/scf_parsed.json` from it. `data/` is git-ignored and is a named volume under Docker. The history of this decision is in commit `1bd4a5f` ("stop hosting SCF data").

**Consequences.**
- The repository does not redistribute a modified copy of the SCF, which CC BY-ND 4.0 does not allow.
- The first run needs network access to GitHub.
- The download is trusted on the basis of its source and HTTPS only; SCF publishes no checksum to verify against.
- The download goes to `scf_raw.xlsx.part` and is renamed into place only when it is complete, so an interrupted download never leaves a truncated workbook that later runs would accept. **Download / Update SCF Data** passes `force=True`, so it always fetches the current release.
- `scf_parsed.json` is also written to a temp file and renamed, so a crash mid-write never leaves truncated JSON. A parse that keeps no valid records returns an error and leaves the previous database in place.
- The sheet name of the parsed release (e.g. "SCF 2025.4") is recorded in `data/scf_meta.json`, shown in the sidebar, and written into OSCAL exports.
- The count of rows that failed Pydantic validation is stored as `skipped` in `data/scf_meta.json` (`_write_meta` in `src/fetch_scf.py:108`, called at lines 329-331) and read by `read_scf_skipped` (`src/fetch_scf.py:116-123`). When `skipped` is greater than 0, the sidebar displays a warning because missing controls can cause false gaps in gap analysis (`src/ui/components/sidebar.py:63-69`).
- `load_scf_database` caches the parsed file keyed on its modification time and never caches a missing or unreadable file, so a database rebuilt from the sidebar or from `python src/fetch_scf.py` is picked up without a restart.

---

## ADR-003: Retrieve candidates with embeddings, then make one LLM call

**Status:** Accepted

**Decision.** `_semantic_filter` (`src/mapper.py`) embeds the input with `all-MiniLM-L6-v2` and ranks every SCF control by cosine similarity. The Crosswalker sends the top 50 candidates to the LLM and the Scope Analyzer the top 60. The Scope Analyzer also sends the full list of SCF domains with their ID prefixes, so its domain suggestions can cover the whole framework. The retrieval step replaced keyword matching in commit `5ed1f81`.

**Consequences.**
- The prompt stays small enough for free-tier token limits (the original constraint with Groq, ADR-005) instead of carrying all 1,591 controls (SCF 2026.3).
- The model can only pick a control that retrieval found: validation (ADR-004) accepts only candidate IDs. A retrieval miss is an answer miss, which is why the evaluation (ADR-009) measures retrieval on its own.
- The embedding model truncates at 256 word pieces. The input is therefore embedded in 150-word chunks, and each control keeps its best chunk score (`_chunk_words`). Security Hub findings are first reduced to their descriptive fields (`src/findings.py`), because roughly the first 700 characters of a raw finding are ARNs, IDs and timestamps.
- Control embeddings are cached in `data/scf_embeddings.npz` together with a SHA-256 fingerprint of the embedding model name and every control text. A cache whose fingerprint or row count does not match the current database is rebuilt, so row *i* always belongs to control *i*.
- The cache is written to a temp file and renamed, and any cache that cannot be read (for example, truncated by a crash or by two sessions building it at once) is rebuilt rather than failing every request. The last embeddings are also kept in memory, so a batch does not re-read the file for each finding.

---

## ADR-004: The model picks IDs; the database supplies everything else

**Status:** Accepted

**Decision.** The LLM-facing schemas (`_LLMMappedControl` in `src/mapper.py:104`, `ScopeRecommendation`) ask only for control IDs, a NIST IR 8477 relationship (`equal`, `subset`, `superset`, `intersects`, or `no_relationship` in `VALID_RELATIONSHIPS`, `src/mapper.py:76-78`), a confidence score, dual-clause verbatim quotes (`source_quote` and `control_quote`), and a justification (for scope: domains, control IDs, and reasoning). Before calling the model, `_untrusted` (`src/mapper.py:584`) checks input length against `MAX_INPUT_CHARS = 60_000` (`src/mapper.py:51`) and raises `InputTooLongError` for longer input. It then removes any `<untrusted_input>` or `</untrusted_input>` tags inside the text (including whitespace after `<`, with `_UNTRUSTED_TAG` at `src/mapper.py:581`) and wraps the text in `<untrusted_input>` tags that the system prompt marks as data. After the call:

- `_validate_mapping_result` (`src/mapper.py:449`) and `_validate_scope_recommendation` normalize each ID (trim, strip brackets, uppercase), drop IDs that were not among the retrieved candidates, drop duplicates, and keep at most top k (3 per Crosswalker input, 10 per scope). The dropped IDs are returned in `rejected_control_ids` and shown in the UI.
- `_normalize_relationship` (`src/mapper.py:81`) normalizes the relationship string to one of `VALID_RELATIONSHIPS`, falling back to `intersects`.
- `_quote_in` (`src/mapper.py:440`) checks that each non-empty `source_quote` is a case-insensitive, collapsed-whitespace substring of the input text and that each non-empty `control_quote` is a substring of the SCF control description. Quotes that fail are blanked and recorded as `<control_id>:source` or `<control_id>:control` in `MappingResult.unverified_quotes` (`src/mapper.py:209`). `render_unverified_quotes` (`src/ui/common.py:163`) warns in the Crosswalker UI for both single and batch runs (`src/ui/pages/crosswalker.py:236, 279`, using `all_unverified` from `src/crosswalk.py:157`).
- Scope domain names must match an SCF domain name (case-insensitive); others are returned in `rejected_domains`.
- Confidence is clamped to 0 to 100. A fraction such as 0.85 is read as 85%.
- `domain`, `description` and `regulations` are copied from the database record.

**Consequences.**
- Every control shown to the user exists in the downloaded SCF release, was among the candidates the model saw, and its text is SCF's own text.
- Validating against the candidates rather than the whole SCF gives up any correct control the model knows from pretraining but retrieval missed. In exchange, the documented contract ("the model picks from the shortlist") is enforced, and retrieval quality can be measured separately.
- Model text that is displayed (justifications, reasoning) is Markdown-escaped, so a prompt-injected input cannot make the page render a link or load an external image. CSV exports neutralize cells that would start a spreadsheet formula.
- ID validation was added to the Scope Analyzer after its sample output (`lab_data/sample_outputs/audit_scope_analysis_result.json`) turned out to contain only NIST SP 800-53 IDs. Before that, only the Crosswalker validated IDs, and both tools displayed control descriptions written by the model.
- Validation shows that an ID exists. It does not show that the control fits the input.
- The confidence score is the model's own number and is not calibrated. The UI and CSV label it "model confidence".

---

## ADR-005: Groq with Llama 3.1 8B by default

**Status:** Superseded by ADR-012. Kept as written at the time: the app now calls OpenRouter, and this record describes the Groq setup it replaced.

**Decision.** `_get_llm` builds `ChatGroq(temperature=0)` with the model from `GROQ_MODEL`, defaulting to `llama-3.1-8b-instant`. Structured output goes through LangChain's `with_structured_output`.

**Consequences.**
- It is free to try and has low latency, which matters in batch mode, where each finding is a separate call.
- An 8B model makes weaker choices than larger models; the committed samples include weak matches. Any Groq model can be set through `GROQ_MODEL`.
- Temperature 0 lowers variance but does not make the output deterministic.
- `_invoke_chain` retries only rate limits, timeouts, connection errors and 5xx responses (at most 3 attempts, exponential backoff). The Groq client's own retries are turned off (`max_retries=0`), so this is the only retry layer. Authentication and bad-request errors fail at once instead of retrying for each finding in a batch.
- In batch mode, identical finding texts are sent once (`src/crosswalk.py`), at most 50 distinct findings are mapped per batch, and an error on one finding is reported on that finding without stopping the batch. The ranking sums model confidences over distinct findings, so a control failing on many resources counts once.
- The submitted text is sent to Groq. The UI and SECURITY.md say so.

---

## ADR-006: The Gap Analyzer is deterministic and compares IDs only

**Status:** Accepted

**Decision.** `analyze_gaps` (`src/gap_analysis.py`) lists every SCF control with an entry in the chosen crosswalk column and marks it *Listed* when its SCF ID appears in the uploaded CSV. The user picks one crosswalk column, for example one ISO 27001 edition, rather than all columns whose names match. IDs in the CSV that are not SCF IDs are reported. If the CSV has a status column, the user can count only rows with an in-place status; "Not Implemented", "Partially implemented" and "Planned" are excluded by default.

**Consequences.**
- There is no LLM in the loop, so the same input always gives the same result.
- The column compared must hold SCF IDs. A list with its own numbering matches nothing on its ID column, which is why unknown IDs are surfaced rather than silently counted as gaps; ADR-011 adds mapping columns for such lists.
- *Listed* means only that the ID is present. The tool does not compare control names or check design or operating effectiveness, and the UI says this next to the metrics.

---

## ADR-007: Offline tests with fakes at the model boundaries

**Status:** Accepted

**Decision.** The tests replace `_get_llm` with a fake chat model built from a LangChain `RunnableLambda`, and `_get_embedding_model` with a bag-of-words encoder (`tests/conftest.py`, `tests/test_pipeline.py`). The UI is exercised with Streamlit's `AppTest` against a fixture database (`tests/test_app.py`). CI requires 85% line coverage of `src/`.

**Consequences.**
- CI needs no API keys and no network access to OpenRouter, Hugging Face or GitHub, and runs in seconds.
- The tests cover the code around the model: prompts, validation, enrichment, caching, retries, parsing, exports and the UI's success paths. They say nothing about how good the model's choices are; that is what the evaluation (ADR-009) is for.
- Tests import modules the way the app does (`src/` on `sys.path`), so the app and the tests share one copy of each module.

---

## ADR-008: Export OSCAL mapping-collections as drafts

**Status:** Accepted

**Decision.** `oscal_mapping_collection` (`src/exports.py`) turns crosswalk results into an OSCAL 1.2 `mapping-collection`:

- **Provenance:** method `automation`, matching rationale `semantic`, status `draft`, and a mapping description that says the maps are unreviewed model suggestions.
- **Sources:** Security Hub control IDs (such as `CloudFront.3`, from `Compliance.SecurityControlId`, `ProductFields.ControlId` or the last `GeneratorId` segment, which must start with a letter so CIS rule numbers such as `1.4` are not mistaken for one) are `control` items. Pasted text and documents are `statement` items (`input-N`), listed by label in a back-matter resource.
- **Targets:** SCF controls.
- **Resources:** neither the SCF workbook nor the Security Hub controls reference is an OSCAL catalog, so the source and target resources use their own type tokens (`aws-security-hub-controls`, `input-document`, `control-framework`) and point by `#uuid` to back-matter resources whose `rlinks` give the published locations.
- **Maps:** `NIST_RELATIONSHIP_TO_OSCAL` (`src/exports.py:54-60`) translates the model's NIST IR 8477 relationship (`equal`, `subset`, `superset`, `intersects`, `no_relationship`) to the OSCAL tokens `equal`, `subset-of`, `superset-of`, `intersects-with`, and `no-relationship`. Unknown values default to `intersects-with` (`src/exports.py:166`). Each map carries `confidence-score.percentage` and pipe-separated `remarks` containing the input label, justification, and any kept `Source clause: "..."` and `Control clause: "..."` quotes (`src/exports.py:169-182`). Duplicate source-target pairs are merged, keeping the highest confidence.
- `provenance.status` stays `draft` (`src/exports.py:221`), so every map requires human review.
- The SCF release is recorded in the metadata remarks.

**Consequences.**
- The output parses as an OSCAL mapping-collection: `tests/test_exports.py` validates it with compliance-trestle's OSCAL models (a dev-only dependency) and checks that every `#uuid` reference resolves to a back-matter resource. Tools that resolve the sources and targets as OSCAL catalogs cannot, because none exists for either side.
- The model assigns a NIST IR 8477 relationship and quotes, and quote verification checks only verbatim presence in the source or SCF text. Neither check confirms that the relationship classification is substantively right, so the export keeps `status: "draft"` and requires a human reviewer to verify every map.
- OSCAL's mapping model is designed for control-to-control mappings. Policy text and documents are not controls, so they are modeled as `statement` sources under a local `#inputs` resource; the text itself is not embedded in the export.

---

## ADR-009: Evaluate against published mappings, not hand labels

**Status:** Accepted

**Decision.** `src/evaluation.py` and `scripts/run_eval.py` build a gold set from two published mappings: AWS's mapping of each Security Hub control to NIST SP 800-53 rev 5 (`RelatedRequirements` from `describe-standards-controls`), and SCF's crosswalk from its controls to NIST SP 800-53. A Security Hub control's gold SCF controls are the SCF controls that SCF maps to any of its 800-53 requirements. The script reports retrieval hit rate, mean recall and MRR at k = 1, 3, 5, 10, 20 and 50, with a random and a TF-IDF baseline, and, with `--llm`, the precision and hit rate of the pipeline's suggestions.

**Consequences.**
- Anyone with read-only AWS access and the SCF download can reproduce the numbers; no labeling effort is needed, and the retrieval score needs no API key.
- The labels are transitive and coarse: one 800-53 requirement often maps to several SCF controls, and "shares an 800-53 requirement" is weaker than a reviewer's judgment. The numbers measure consistency with AWS's and SCF's mappings, not ground-truth accuracy, and the README says so.
- The inputs are Security Hub control titles and descriptions, so the score says nothing direct about policy text or scope documents.
- The two mappings spell 800-53 IDs differently (SCF 2026.3 zero-pads: `AC-02(01)`; AWS: `AC-2(1)`). The join normalizes both; without it, the first run kept 107 of 221 cases and 334 of 1,866 gold links, and nothing flagged the loss. `tests/test_evaluation.py` pins the normalization.
- A hit rate is only meaningful next to what chance would score, because gold sets are large (median 7, up to 28 controls). The report therefore includes the exact random-ranking expectation, a TF-IDF baseline over the same control texts, MRR, and the subset of cases with at most 10 gold controls.
- Where an AWS account or Hugging Face is out of reach, the inputs can come from the archived public AWS user guide sources (`scripts/import_awsdocs_controls.py`, which records the commit) and the embedding model from its ONNX export (`src/onnx_encoder.py`, `--onnx-model`). Both substitutions are documented with the results. onnxruntime is not a project dependency: it is used only for this path, through `uv run --with onnxruntime`, so the app's lockfile and image stay unchanged.
- First results (2026-09-27, retrieval only, in `eval/README.md`): at k = 50, 62.0% hit rate against 46.2% for TF-IDF and 22.8% for random ranking; 38% of cases have no linked control among the model's candidates. The model step is not yet scored; that needs an OpenRouter key (`--llm`).

---

## ADR-010: A demo mode with a synthetic catalog and a canned model

**Status:** Accepted

**Context.** Trying the model-backed tools needed an LLM provider key (Groq at the time, OpenRouter since ADR-012), a Hugging Face download and the SCF download. SCF data is CC BY-ND 4.0 and is not hosted here (ADR-002), so a demo cannot ship real SCF controls either.

**Decision.** `DEMO_MODE=1` (also `true`, `yes`, `on`) swaps the two external services and the SCF data for local stand-ins, in `src/demo.py`, behind a narrow seam in `src/mapper.py`:

- `load_scf_database()` returns `DEMO_CATALOG`: 19 synthetic controls written for this project, with no SCF text and no SCF IDs. IDs use made-up prefixes that start with `D` (`DCRY-01`, `DIAM-02`) so they pass the `SCFControl` ID check, and domains are named "Demo …". The crosswalk columns name real frameworks (NIST SP 800-53, ISO 27001, SOC 2, PCI DSS, GDPR, …) with illustrative references, which are facts about those frameworks, not SCF content.
- `_get_embedding_model()` returns a hashed bag-of-words encoder (CRC32 buckets of crudely stemmed words). The demo catalog is embedded directly, so the on-disk embedding cache of the real SCF is never touched.
- `_get_llm()` returns `CannedChatModel` (`src/demo.py:357`), a canned model with the same `with_structured_output(schema)` interface as the real chat model, built on a LangChain `RunnableLambda`. It reads the candidate list from the rendered prompt and returns the top three candidates, in retrieval order, with fixed confidences (82, 64, 47), NIST IR 8477 relationships cycled from `("subset", "intersects", "equal", "superset")`, placeholder `source_quote` (`"DEMO: Requirement clause from input"`) and `control_quote` (`"DEMO: Control clause from <ID>"`) strings, and justifications that say they are demo output (`src/demo.py:381-413`). Quote verification still runs on these outputs, so placeholder quotes that do not appear verbatim in the input or demo control text are blanked and listed in `unverified_quotes`. For a scope, it returns the top six and their domains. It also returns `AC-2`, a NIST SP 800-53 ID, on every call (with relationship `intersects` and placeholder quotes), deliberately, so the demo shows validation rejecting an ID that was not among the candidates.

Everything else is the production code on demo data: the prompts, candidate retrieval and ranking, validation, enrichment, batch deduplication and Priority Score ranking, the gap analysis, and the exports. Demo mode never activates silently: every page and the sidebar carry a "DEMO MODE — synthetic catalog, canned model" badge, the sidebar hides the SCF download button, labels name the synthetic catalog, and exports are stamped (a "Demo Notice" column on every CSV row; `[DEMO DATA]` in the OSCAL title, and a notice in the metadata remarks, the mapping description and the target resource). It is off by default and refused when `ENVIRONMENT` is `production` or `staging`. `scripts/run_eval.py` and `scripts/generate_mock_output.py` refuse to run in demo mode, so demo output can never be recorded as an evaluation result or a sample of real output.

**Consequences.**
- Anyone can run all three tools in two minutes with no keys, and the screenshots in the README come from a reproducible demo run (`scripts/capture_screenshots.mjs`).
- Demo output says nothing about the accuracy of the real pipeline. The catalog is not the SCF, the embedder only matches shared words, and the canned model makes no judgment; its picks are whatever the toy retrieval ranks first, which is sometimes a weak match. The evaluation (ADR-009) is the place for accuracy.
- The embedding cache, the model-call retry behaviour and the SCF download are not exercised in demo mode; the offline tests (ADR-007) cover them.
- `tests/test_demo.py` runs all three tools in `AppTest` with demo mode on and checks the badge, the rejected ID and the export stamps, so the seam cannot drift silently.

---

## ADR-011: Report gap coverage per framework requirement

**Status:** Accepted (extends ADR-006)

**Context.** The first Gap Analyzer counted SCF controls. On SCF 2026.3, 407 SCF controls map to SOC 2, so a list that names two of them showed "405 not listed". A SOC 2 assessment is organised by Trust Services Criteria, of which SCF cites 61, and a reviewer reading "405 gaps" would overstate the work by several times. Real control inventories also rarely use SCF IDs as their own numbering; when they are mapped to the SCF, the mapping sits in a separate column, often with several SCF IDs per control.

**Decision.**
- `requirement_coverage` (`src/gap_analysis.py`) inverts the crosswalk column: for each framework reference SCF cites, it lists the SCF controls mapped to it and which of them are listed. The Gap Analyzer UI displays three tabs (`src/ui/pages/gap_analyzer.py:242-248`): **By requirement**, **Controls not listed**, and **Full Checklist**. Each tab provides its own CSV download (`requirements_<framework>.csv`, `gaps_<framework>.csv`, and `checklist_<framework>.csv`).
- References are rolled up only where the framework's own structure makes the level unambiguous: SOC 2 points of focus (`CC1.1-POF1`) to their criterion (category headings such as `P1.0` are dropped, as they are not criteria), ISO 27001 lettered list items (`6.1.1(e)(1)`) to their clause. Other frameworks keep SCF's references as written (PCI DSS `12.1.1`, NIST CSF `GV.SC-01`, HIPAA `164.308(a)(5)`), since rolling those up would merge requirements that are assessed separately.
- The ID column is detected by the share of its values that are SCF IDs (then by their count), so own numbering that happens to collide with a few SCF IDs loses to a mapping column, falling back to the header rules, and a cell may hold several IDs separated by `;`, `,`, `|` or new lines. A list with its own numbering and an SCF mapping column therefore works without reformatting.

**Consequences.**
- On SCF 2026.3 with `lab_data/sample_controls_with_scf_mapping.csv` (in-place rows only), 8 of 61 SOC 2 criteria have a listed control, which is the number an assessor would start from. 33 of the 61 are the Security (common) criteria; a report scoped to Security alone should read those rows.
- A requirement with a listed control is not a requirement met. SCF's mappings vary in strength (its STRM relationships are not in the crosswalk columns), and one control rarely satisfies a whole criterion. The UI says so under the metrics; a requirement with none is still a clear gap.
- The requirement list is what SCF cites, not the framework's full list. A requirement SCF maps nothing to does not appear, and the count can include references at more than one level (NIST CSF cites functions, categories and subcategories).

---

## ADR-012: Switch the LLM provider from Groq to OpenRouter

**Status:** Accepted (supersedes ADR-005)

**Context.** ADR-005 bound the model-backed tools to Groq through `langchain-groq`. That tied the app, the evaluation (`scripts/run_eval.py --llm`) and the sample-output script to a single vendor's model catalogue, although the evaluation needs to compare models, including ones Groq does not serve.

**Decision.** `_get_llm` (`src/mapper.py`) builds LangChain's `ChatOpenAI(temperature=0, max_retries=0, max_tokens=MAX_OUTPUT_TOKENS)` pointed at OpenRouter's OpenAI-compatible endpoint (`https://openrouter.ai/api/v1`), with the key from `OPENROUTER_API_KEY` and the model from `OPENROUTER_MODEL`, defaulting to `meta-llama/llama-3.1-8b-instruct`, the same Llama 3.1 8B family as before. `MAX_OUTPUT_TOKENS = 2048` (`src/mapper.py:546`, passed at line 573). Structured output still goes through `with_structured_output`. `langchain-groq` and `groq` are removed from the dependencies.

**Consequences.**
- Any model OpenRouter serves can be set through `OPENROUTER_MODEL` without code changes, so the evaluation can score several models on the same gold set.
- Without `max_tokens`, OpenRouter reserves the model's full remaining context for the reply (about 115k tokens for Llama 3.1 8B) and returns HTTP 402 when the account balance cannot cover that reservation. Setting `MAX_OUTPUT_TOKENS = 2048` leaves headroom above the longest expected output (a scope analysis with at most `SCOPE_MAX_CONTROLS` = 10 control IDs).
- The retry policy from ADR-005 is unchanged: the client's own retries stay off and `_invoke_chain` is the only retry layer.
- The submitted text now goes to OpenRouter, which forwards it to the model's upstream provider. The UI, README and SECURITY.md name OpenRouter; which upstream provider serves a request, and its data policy, depend on OpenRouter's routing for the chosen model.
- The committed sample outputs in `lab_data/sample_outputs/` predate this switch and came from Groq's `llama-3.1-8b-instant`; they are not regenerated.
- The Gap Analyzer and `DEMO_MODE` are unaffected: neither calls a model.

---

## ADR-013: Route Linux and Windows PyTorch installs to CPU-only wheels

**Status:** Accepted

**Context.** `sentence-transformers` depends on `torch`. On Linux and Windows, the default PyPI wheel for `torch` pulls in CUDA runtime libraries, NVIDIA packages, and Triton even though this app and its CI Docker image run embeddings on CPU only.

**Decision.** `pyproject.toml` defines an explicit uv index named `pytorch-cpu` at `https://download.pytorch.org/whl/cpu` (`explicit = true`, lines 68-71) and declares `torch>=2.2` directly under `[project].dependencies` (line 26) so `[tool.uv.sources]` (lines 73-76) routes `torch` to `pytorch-cpu` when `sys_platform == 'linux' or sys_platform == 'win32'`. Because `explicit = true`, no other package resolves from that index.

**Consequences.**
- Linux and Windows lock to `torch 2.16.0+cpu` from `pytorch-cpu`. macOS (and other platforms outside Linux and Windows, such as Emscripten) remain on PyPI (`torch 2.16.0`).
- Removing the CUDA dependency chain drops 19 packages from `uv.lock`: 3 `cuda-*` packages (`cuda-bindings`, `cuda-pathfinder`, `cuda-toolkit`), 15 `nvidia-*` packages, and `triton`. None remain in `uv.lock`.
- The CI Docker `build` job runtime dropped from 3m58s to 1m36s.
- `torch>=2.2` is listed directly even though `sentence-transformers` already requires it, because uv needs a direct declaration to apply `[tool.uv.sources]` routing cleanly.
- GPU acceleration is not installed by default on Linux or Windows. Users who need CUDA wheels must change the index configuration locally.
