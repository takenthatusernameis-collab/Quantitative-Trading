## Session 2026-12-16 (117th) — COMPLETED (handoff to next agent)

### Task executed
Extended `TestListStrategyParams.test_every_registered_strategy_can_list_params` in
`tests/test_cli.py` to iterate every strategy key via `strategy_keys()` (primary keys
and aliases), not just primary keys, asserting `list_strategy_params(key)` returns 0
and echoes the strategy's primary key.

### What changed
- `tests/test_cli.py`: rewrote `test_every_registered_strategy_can_list_params` to loop
  `strategy_keys()` (imports `get_registry`, `strategy_keys` from `quant_trading.strategies`);
  for each key it asserts exit code 0 and that `Strategy: <primary_key>:` appears in output,
  resolving the primary key for aliases via `registry.primary_keys()` / `registry.aliases_for()`.
  No library logic changed.
- Working tree: only `tests/test_cli.py` modified.

### Verified (this session, Python 3.14.4)
- `pytest tests/test_cli.py -k ListStrategyParams` — 8 passed (was 7; +1 alias-coverage path).
- `pytest tests/test_cli.py::TestListStrategyParams` — 8 passed.
- `python -m ruff check tests/test_cli.py` — All checks passed.
- `python -m black --check tests/test_cli.py` — 1 file left unchanged.
- `python -m mypy tests/test_cli.py` — Success: no issues found.
- `git status` confirms only `tests/test_cli.py` modified.

### Remains unresolved
- mypy `python_version` pinned to `"3.10"`; bumping to 3.11/3.12 yields 221/226 errors
  (pandas-stubs interplay). Out of scope; do not bump casually.
- README documents `--list-strategy-params` with primary keys only (`ma`,
  `rsi_mean_reversion`) despite the comment "(primary key or alias)". Alias invocation is
  now exhaustively unit-tested but not covered by the README command end-to-end suite
  (`tests/test_readme_cli_commands.py` extracts commands from README bash blocks).

### Next task (one, bounded)
Add an alias example to README.md's `--list-strategy-params` section, e.g.
`quant-trading --list-strategy-params ma_crossover`, so the README end-to-end suite
(`tests/test_readme_cli_commands.py`) covers alias invocation matching the exhaustive
alias coverage now in `tests/test_cli.py`. Verify with
`pytest tests/test_readme_cli_commands.py -k list_strategy_params` (or the full
`tests/test_readme_cli_commands.py`), `ruff check`, `black --check`, `git status`
(only README.md modified). Do not commit unless explicitly asked.
