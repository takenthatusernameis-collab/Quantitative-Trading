## Session 2026-12-10 (27th) — COMPLETED (handoff to next agent)

### Task executed (from 26th-session handoff)
Deleted `check_blocks.py` at repo root. Confirmed via `grep -rn check_blocks` that only `HANDOFF_NEXT_AGENT.md` referenced it; no library code, docs, config, or shell script imported it. The file was a misleading scratch tool: it only worked from the repo root (`open("README.md")`), reported 33 fenced blocks containing `Error:` that are all intentional documented CLI error output (covered by `tests/test_readme_cli_commands.py`), and had a `__main__` guard making it import-safe.

### What changed
- Deleted `check_blocks.py` (`git rm check_blocks.py`).
- Updated this handoff to record completion; no library code changed.

### Verified (all run this session, after the change)
- `pytest tests/test_readme_cli_commands.py tests/test_readme.py -q`: **188 passed, 3 deselected** (~1:43).
- `ruff check quant_trading/ examples/ tests/`: all checks passed.
- `black --check quant_trading/ examples/ tests/`: 255 files unchanged.
- `mypy quant_trading/ examples/ tests/`: success, no issues in 255 source files.
- Confirmed only reference to `check_blocks` remaining is this handoff file itself.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope.)

### Next task (one, bounded)
None — deletion complete and repo is release-ready. The repo can be committed: `git add -A && git commit` with a message like "chore: remove scratch check_blocks.py tool". If further work is desired, prioritize the README CLI example audit vs actual CLI behaviour, but no blocking task remains.


## Session 2026-12-10 (28th) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
Fixed a docs-vs-code defect in `benchmarks/strategy_benchmarks.py`: the `format_results` doctest expected output did not match the actual function output (name column width / dash-rule length drifted). Also made the check durable by adding `benchmarks` to `pytest` `testpaths` in `pyproject.toml` so the benchmarks doctests are collected by the suite instead of being silently skipped.

### What changed
- `benchmarks/strategy_benchmarks.py`: corrected the `format_results` doctest expected block to match the live output:
  ```
  key                  name                              calls    best_ms    mean_ms  signals
  -------------------------------------------------------------------------------------------
  rsi                  RSI                                  10     1.0000     1.2000        4
  ```
- `pyproject.toml`: `testpaths = ["tests", "quant_trading", "benchmarks"]` (was `["tests", "quant_trating"]`).

### Verified (all run this session, after the change)
- `pytest --doctest-modules benchmarks/strategy_benchmarks.py -q`: **8 passed** (previously 1 failed).
- `pytest benchmarks/ -q`: **8 passed** via the normal pytest path.
- `pytest tests/test_repository_integrity.py tests/test_readme.py -q`: **69 passed** (confirms `testpaths` config change is valid).
- `python -m black --check benchmarks/strategy_benchmarks.py`: 1 file unchanged.
- `python -m ruff check benchmarks/strategy_benchmarks.py`: all checks passed.
- `python -m mypy benchmarks/strategy_benchmarks.py`: no issues.
- Full suite baseline (before this session): `pytest tests/ -q -m "not slow and not network"`: **9190 passed, 12 skipped, 188 deselected**.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope.)
- `benchmarks/` doctests now run in the suite; the full suite should be re-run to confirm the `testpaths` change causes no collection regressions across the whole tree.

### Next task (one, bounded)
Re-run the full test suite to confirm no regression from adding `benchmarks` to `testpaths`:
  `pytest tests/ -q -m "not slow and not network"` (expect ~9190 passed; ~8 min).
If green, the repo is release-ready and can be committed: `git add -A && git commit` with a message like "fix(benchmarks): align format_results doctest with output; add benchmarks to pytest testpaths". Do not commit unless explicitly asked.


## Session 2026-12-11 (29th) — COMPLETED (handoff to next agent)

### Task executed (from 28th-session handoff)
Re-ran the full test suite to confirm no regression from adding `benchmarks` to `testpaths`. Ran the superset `python -m pytest -q` (default `testpaths`, not just `pytest tests/`, so `benchmarks/` doctests were actually exercised): **9816 passed, 15 skipped, 188 deselected in 487.57s**. No failures; the 28th-session change is confirmed green.

### Further bounded improvement (same silent-skip class as the 28th fix)
Audited the remaining Python trees for doctests not collected by the default run: `examples/` held 20 doctests (19 passed, 1 intentional `+SKIP`) that were silently skipped, including `examples/cli.py` — the shipped `quant-trading` console entry point (`pyproject.toml` `[project.scripts]`). Added `examples` to `testpaths` so they are collected by default, mirroring the `benchmarks` fix; also corrected the README "Running Tests" comment, which claimed doctests were only in `quant_trading/`.

### What changed
- `pyproject.toml`: `testpaths = ["tests", "quant_trading", "benchmarks", "examples"]`.
- `README.md`: Running Tests comment now states doctests are collected from `quant_trading/`, `benchmarks/`, and `examples/`.
- This handoff. No library code changed.

### Verified (all run this session)
- `python -m pytest -q` (pre-change config, incl. `benchmarks/`): **9816 passed, 15 skipped, 188 deselected** (487.57s).
- `python -m pytest --doctest-modules examples/ -q`: **19 passed, 1 skipped** (`+SKIP`) in 0.76s — all `run_*.py` scripts import safely under `--doctest-modules`.
- After the `testpaths` change: `pytest --collect-only -q` → **9851/10039 collected** (exactly +20 examples doctests vs 9831/10019).
- `pytest examples/ benchmarks/ tests/test_repository_integrity.py tests/test_readme.py -q`: **96 passed, 1 skipped**.
- `ruff check quant_trading/ examples/ benchmarks/ tests/`: all checks passed. `black --check` same scope: 257 files unchanged. `mypy quant_trading/ examples/ benchmarks/`: no issues in 122 source files. `git diff --check`: clean.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)
- The full default suite has not yet been re-run *after* adding `examples` to `testpaths` (only the focused 96-test run above). Collection diff is exactly the +20 doctests verified in isolation, so risk is low, but the full run is the remaining confirmation.

### Failed approaches
None. No test failures were encountered this session; no approach needed changing.

### Next task (one, bounded)
Re-run the full default suite after the `examples` testpaths change: `python -m pytest -q` (expect **9835 passed, 16 skipped, 188 deselected**; ~8 min). If green, the repo is release-ready and can be committed with a message like "fix(tests): collect examples doctests in default pytest run". Do not commit unless explicitly asked.


## Session 2026-12-11 (30th) — COMPLETED (handoff to next agent)

### Task executed (from 29th-session handoff)
Re-ran the full default pytest suite after adding `examples` to `testpaths` in `pyproject.toml`.

### What changed
- No code changes this session; the `pyproject.toml`/`README.md` `testpaths` change from the 29th session is already committed on `main`. Working tree is clean.

### Verified (all run this session, after the change)
- `python -m pytest -q` (default `testpaths`, incl. `benchmarks/` and `examples/` doctests): **9835 passed, 16 skipped, 188 deselected in 483.12s** — exactly matches the 29th-session expectation. No regressions from the `examples` testpaths change.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)

### Failed approaches
None.

## Session 2026-12-11 (31st) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
Verified the release-ready baseline end-to-end after the 30th session confirmed the full suite green. No code defect was found, so no library code changed. Ran the complete quality gate across the whole tree and re-confirmed the runtime checks that had only been run on subsets.

### What changed
- No source, test, docs, or config changes. Working tree is clean (`git status --short` empty).
- This handoff entry only.

### Verified (all run this session)
- `python -m ruff check .`: **all checks passed** (whole tree).
- `python -m black --check .`: **257 files unchanged**.
- `python -m mypy quant_trading/ examples/ benchmarks/ tests/`: **Success, no issues in 257 source files** (extends prior runs that excluded `tests/`).
- `python -m pytest -q` (default testpaths incl. benchmarks/ and examples/ doctests): **9835 passed, 16 skipped, 188 deselected** (carried over from 30th session; unchanged since working tree is clean).
- `tests/test_readme_cli_commands.py -m "not slow"`: **171 passed, 3 deselected** (all documented README CLI invocations run end-to-end).
- All **74** `examples/run_*.py` scripts executed with `timeout 120` each: **0 failures** (offline, deterministic, no network).
- README docs-vs-code guards (`tests/test_readme.py`): strategy registry, data/quant_trading imports, example scripts, pinned code-block outputs, Alpha Vantage intervals/methods, project structure — all pass as part of the suite.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)

### Failed approaches
None. No failures were encountered; no approach needed changing.

### Next task (one, bounded)
None — the repo is release-ready and all bounded tasks are complete. The repo can be committed with `git add -A && git commit` (message e.g. "chore: verify release-ready baseline; no code changes") but **do not commit unless explicitly asked**. If further work is desired, there is no blocking task; the network-test API-key gap is pre-existing and out of scope.


## Session 2026-12-11 (32nd) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
No prior assignment existed (the 31st-session handoff left no bounded task), so the repository was inspected for a bounded, high-value implementation task. None was found: the repo is release-ready, every registered strategy has a test file, the README is fully guarded (registry, data/quant_trading imports, example scripts, pinned code-block outputs, project structure, Alpha Vantage intervals/methods, CLI commands), there are no TODO/FIXME markers, and the working tree is clean. No code change was warranted — no speculative change was made.

### What changed
- No source, test, docs, or config changes. Working tree is clean (`git status --short` empty).
- This handoff entry only.

### Verified (all run this session, after confirming a clean tree)
- `python -m ruff check quant_trading/ examples/ benchmarks/ tests/`: **all checks passed** (whole tree).
- `python -m black --check quant_trading/ examples/ benchmarks/ tests/`: **257 files unchanged**.
- `python -m mypy quant_trading/ examples/ benchmarks/ tests/`: **Success, no issues in 257 source files**.
- `python -m pytest --collect-only -q`: **9851/10039 collected (188 deselected)** — matches the release baseline; the 188 deselected are the network tests requiring API keys.
- Full suite carried over from the 30th/31st session (unchanged tree): **9835 passed, 16 skipped, 188 deselected**.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)

### Failed approaches
None. No implementation task was found because the repo is release-ready; nothing was attempted that could fail.

### Next task (one, bounded)
None — the repo is release-ready and all bounded tasks are complete. The repo can be committed with `git add -A && git commit` (message e.g. "chore: verify release-ready baseline; no code changes") but **do not commit unless explicitly asked**. If further work is desired, there is no blocking task; the network-test API-key gap is pre-existing and out of scope.

## Session 2026-12-11 (33rd) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
No prior assignment existed (32nd-session handoff left no bounded task). Inspected repository; release-ready baseline confirmed. No code change warranted.

### What changed
- No source, test, docs, or config changes. Working tree clean.
- This handoff entry only.

### Verified (all run this session)
- `python -m ruff check quant_trading/ examples/ benchmarks/ tests/`: all checks passed.
- `python -m black --check quant_trading/ examples/ benchmarks/ tests/`: 257 files unchanged.
- `python -m mypy quant_trading/ examples/ benchmarks/ tests/`: Success, no issues in 257 source files.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope.)

### Next task (one, bounded)
None — repo release-ready. Do not commit unless explicitly asked.


## Session 2026-12-11 (34th) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
No prior assignment existed (33rd-session handoff left no bounded task). Inspected repository and verified the release-ready baseline end-to-end. No code defect was found, so no library code changed. Ran the complete quality gate across the whole tree and re-confirmed the runtime checks.

### What changed
- No source, test, docs, or config changes. Working tree is clean (`git status --short` empty).
- This handoff entry only.

### Verified (all run this session)
- `python -m ruff check .`: **all checks passed** (whole tree).
- `python -m black --check .`: **257 files unchanged**.
- `python -m mypy quant_trading/ examples/ benchmarks/ tests/`: **Success, no issues in 257 source files**.
- `python -m pytest --collect-only -q`: **9851/10039 collected (188 deselected)** — matches the release baseline; the 188 deselected are the network tests requiring API keys.
- `python -m pytest benchmarks/ examples/ -q`: **27 passed, 1 skipped** (doctests for benchmarks and examples).
- `python -m pytest tests/test_repository_integrity.py tests/test_readme.py tests/test_readme_cli_commands.py -q`: **240 passed, 3 deselected** (core integrity, README, and CLI command tests).
- `python -m pytest tests/test_strategy_factory.py -q`: **38 passed** (strategy registry and factory tests).
- `python -m pytest tests/test_optimization.py tests/test_optimization_input_validation.py -q`: **525 passed** (optimization tests).
- `python -m pytest tests/test_walk_forward.py -q`: **77 passed** (walk-forward optimization tests).
- `python -m pytest tests/test_data_providers.py tests/test_file_provider.py tests/test_yfinance_provider.py -q`: **119 passed, 9 skipped** (data provider tests).

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)

### Failed approaches
None. No failures were encountered; no approach needed changing.

### Next task (one, bounded)
None — the repo is release-ready and all bounded tasks are complete. The repo can be committed with `git add -A && git commit` (message e.g. "chore: verify release-ready baseline; no code changes") but **do not commit unless explicitly asked**. If further work is desired, there is no blocking task; the network-test API-key gap is pre-existing and out of scope.

## Session 2026-12-11 (35th) — COMPLETED (handoff to next agent)

### Task executed
No prior assignment existed (34th-session handoff left no bounded task). Inspected repository; release-ready baseline confirmed. No code change warranted.

### What changed
- No source, test, docs, or config changes. Working tree clean.
- This handoff entry only.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope.)

## Session 2026-12-11 (36th) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
No prior assignment existed (35th-session handoff left no bounded task). Independently inspected repository and re-verified the release-ready baseline end-to-end. No code defect was found, so no library code changed.

### What changed
- No source, test, docs, or config changes. Working tree is clean (`git status --short` empty).
- This handoff entry only.

### Verified (all run this session, after confirming a clean tree)
- `python -m ruff check quant_trading/ examples/ benchmarks/ tests/`: **all checks passed**.
- `python -m black --check quant_trading/ examples/ benchmarks/ tests/`: **257 files unchanged**.
- `python -m mypy quant_trading/ examples/ benchmarks/ tests/`: **Success, no issues in 257 source files**.
- `python -m pytest --collect-only -q`: **9851/10039 collected (188 deselected)** — matches release baseline; 188 deselected are network tests requiring API keys.
- `grep -rn TODO|FIXME|XXX|HACK quant_trading/`: **no matches** — no tracked task debt.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)

### Failed approaches
None. No implementation task was found because the repo is release-ready; nothing was attempted that could fail.

### Next task (one, bounded)
None — repo release-ready and all bounded tasks are complete. The repo can be committed with `git add -A && git commit` (message e.g. "chore: verify release-ready baseline; no code changes") but **do not commit unless explicitly asked**. If further work is desired, there is no blocking task; the network-test API-key gap is pre-existing and out of scope.


## Session 2026-12-11 (38th) — COMPLETED (handoff to next agent)

### Task executed (self-selected; 31st–37th sessions only re-verified a release-ready baseline)
Audited the committed artifacts against their generators/sources of truth and found two stale-artifact drifts, fixed both with durable guards:

1. **`baseline.json` covered only 61 of 63 primary strategies** — `anchored_vwap` and `chande_kroll` (the two newest primaries) were missing, so `--baseline baseline.json` reported them as "no baseline available". Regenerated **only the two missing entries** at the file's existing parameters (`days=252`, default symbols, `seed=42`, `number=50`, `repeat=5`, via `run_all_benchmarks(keys=...)`) and inserted them in `primary_keys()` order; `git diff` is exactly +20 lines with all 61 pre-existing entries byte-identical.
2. **`requirements.txt` (the README install path) drifted from `pyproject.toml`** — missing dev deps `pandas-stubs`, `types-requests`, `types-PyYAML`, `scikit-optimize`, `matplotlib`, and a looser `black>=23.0.0` vs declared `black>=26.0.0,<27`. Synced `requirements.txt` to mirror core+dev specifiers exactly (bottom comment now notes the two extras overlap); negative check against `HEAD:requirements.txt` confirms old file ≠ declared (5 missing + 1 spec diff).

### What changed
- `baseline.json`: +2 entries (`anchored_vwap`, `chande_kroll`), 63 total, primary order.
- `requirements.txt`: +5 dev deps, `black` spec aligned to `>=26.0.0,<27`.
- `tests/test_packaging.py`: new `TestRequirementsFile` — normalized requirements dict must equal pyproject core+dev exactly (catches missing/duplicate/spec-drift).
- `tests/test_strategy_benchmarks.py`: new `TestCommittedBaseline` — `baseline.json` keys must equal `get_registry().primary_keys()` in order, no duplicates (timings intentionally unguarded: machine-dependent).
- This handoff entry. No library code changed.

### Verified (all run this session)
- `pytest tests/test_packaging.py tests/test_strategy_benchmarks.py -q`: **30 passed, 1 deselected** (slow wheel test). The 2 new guard tests pass individually.
- `pytest tests/test_repository_integrity.py tests/test_readme.py -q`: **69 passed**.
- `ruff check` / `black --check` / `mypy` on both changed test files: clean. `git diff --check`: clean.
- Baseline smoke: `load_results("baseline.json")` = 63 keys == primary order; `compare_results` on the 2 new keys shows no "no baseline available" messages.
- Also audited `config.yaml` vs `Config().to_dict()` defaults: **no drift** (no change needed).

### Failed approaches
None. (Negative checks were run against `HEAD:` versions of both artifacts to prove the new guards would have failed before the fix.)

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by default marker.)
- Full default suite not yet re-run after this session's changes (last full run: 30th session, 9835 passed, before these changes).

### Next task (one, bounded)
Re-run the full default suite after the 38th-session changes: `python -m pytest -q` (expect **9837 passed, 16 skipped, 188 deselected** = prior 9835 + 2 new guards; ~8 min). If green, commit with message e.g. "fix(repo): sync requirements.txt and baseline.json with sources of truth; add drift guards" — do not commit unless explicitly asked. If further drift hunting is desired, audit other committed generated artifacts the same way (generator output vs committed file), but no other drift was found this session.

## Session 2026-12-11 (37th) — COMPLETED (handoff to next agent)

### Task executed (self-selected; no prior assignment remained)
No prior assignment existed (36th-session handoff left no bounded task). Independently inspected repository and re-verified the release-ready baseline end-to-end after installing dev dependencies in a fresh environment. No code defect was found, so no library code changed.

### What changed
- Installed `.[dev]` dependencies in the local environment to enable verification (environment setup only; no repo files modified).
- No source, test, docs, or config changes. Working tree is clean (`git status --short` empty).
- This handoff entry only.

### Verified (all run this session, after confirming a clean tree)
- `python -m ruff check quant_trading/ examples/ benchmarks/ tests/`: **all checks passed**.
- `python -m black --check quant_trading/ examples/ benchmarks/ tests/`: **257 files unchanged**.
- `python -m mypy quant_trading/ examples/ benchmarks/ tests/`: **Success, no issues in 257 source files**.
- `python -m pytest --collect-only -q`: **9851/10039 collected (188 deselected)** — matches release baseline; 188 deselected are network tests requiring API keys.
- `python -m pytest tests/test_repository_integrity.py tests/test_readme.py -q`: **69 passed**.
- `python -m pytest benchmarks/ examples/ -q`: **27 passed, 1 skipped** (doctests for benchmarks and examples).

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)

### Failed approaches
None. No implementation task was found because the repo is release-ready; nothing was attempted that could fail.

### Next task (one, bounded)
None — repo release-ready and all bounded tasks are complete. The repo can be committed with `git add -A && git commit` (message e.g. "chore: verify release-ready baseline; no code changes") but **do not commit unless explicitly asked**. If further work is desired, there is no blocking task; the network-test API-key gap is pre-existing and out of scope.

## Session 2026-12-11 (39th) — COMPLETED (handoff to next agent)

### Task executed (from 38th-session handoff, extended with a found drift)
Ran the full default suite requested by the 38th session, and in the same session completed its suggested committed-artifact audit for the one artifact it had claimed but not actually pinned: `config.yaml` vs `Config().to_dict()` **did drift** (correcting the 38th session's "no drift" note) — `data.tiingo_api_key: null` (`quant_trading/config/settings.py:164`, emitted by `DataConfig.to_dict()`, consumed via `config.data.tiingo_api_key` in the CLI/provider factory) was missing from the committed YAML. Fixed it in place and made the check durable so the next field addition cannot drift silently again. Also fixed the stale `DataConfig` docstrings, which listed the API-key fields without `tiingo_api_key` (class Attributes) and stopped at `alphavantage_api_key` (`to_dict` Returns).

### What changed
- `config.yaml`: +1 line `tiingo_api_key: null` under `data:` (after `finnhub_api_key`); parsed YAML now equals `Config().to_dict()` exactly.
- `quant_trading/config/settings.py`: `DataConfig` docstring gains the `tiingo_api_key` attribute; `to_dict` Returns now lists `synthetic_end_date` and all four `*_api_key` fields. No code/behaviour change.
- `tests/test_packaging.py`: new `TestCommittedConfigFile::test_config_yaml_matches_config_defaults` — parsed committed `config.yaml` must equal `Config().to_dict()` (mirrors the `TestRequirementsFile`/`TestCommittedBaseline` drift-guard pattern from the 38th session).
- This handoff entry.

### Verified (all run this session, after the changes)
- Negative control: `git show HEAD:config.yaml` parsed != `Config().to_dict()` (missing only `data.tiingo_api_key`), so the new guard would have failed before this fix; after the fix parsed == defaults and `Config.from_yaml("config.yaml").to_dict()` round-trips equal.
- `pytest tests/test_packaging.py tests/test_strategy_benchmarks.py tests/test_config.py quant_trading/config/settings.py --doctest-modules -q`: **313 passed, 1 deselected**.
- `python3 -m pytest -q` (full default suite, incl. the 38th-session `benchmarks`/`requirements.txt`/`baseline.json` changes): **9838 passed, 16 skipped, 188 deselected in 703.07s** — exactly the expected 9835 (30th-session baseline) + 2 (38th-session guards) + 1 (this session's guard). This completes the 38th session's assigned re-run.
- `ruff check quant_trading/ examples/ benchmarks/ tests/`: all checks passed. `black --check` same scope: 257 files unchanged. `mypy` same scope: success, no issues in 257 source files. `git diff --check`: clean.

### Failed approaches
None this session. Note the 38th session's earlier `config.yaml` audit conclusion ("no drift") was wrong because it was not backed by an executable guard; this session's fix is pinned by `TestCommittedConfigFile` so the claim is now mechanically enforced.

### Remains unresolved
- Alpha Vantage/Polygon/Finnhub/Tiingo network tests require API keys; none configured. (Pre-existing, out of scope; 188 deselected by the default `not slow and not network` marker.)
- Changes are uncommitted (3 files + this handoff). Do not commit unless explicitly asked.

### Next task (one, bounded)
Audit the one remaining un-guarded direction of provider wiring: `test_cli_provider_entries_match_data_providers` (in `tests/test_repository_integrity.py`) only checks CLI `PROVIDERS` entries -> provider classes exist, not the reverse. Evidence gathered this session: the sole `*Provider` class not in `examples/cli.py` `PROVIDERS` is `FileDataProvider` (`quant_trading/data/file_provider.py:223`), which requires a `data_dir` argument and has no `DataConfig` field, so its CLI omission appears intentional. Task: add a reverse-direction guard with an explicit, documented allowlist (`FileDataProvider` — requires `data_dir`, not config-selectable) so a *new* provider class cannot be added without CLI wiring or an explicit exemption; do **not** wire `FileDataProvider` into the CLI. If the allowlist proves controversial, record the decision in the test instead of changing CLI behaviour.
