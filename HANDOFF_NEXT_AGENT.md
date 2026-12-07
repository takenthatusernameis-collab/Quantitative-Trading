## Session 2026-12-07 — COMPLETED (handoff to next agent)

### What changed
Fixed `Config.from_yaml` to use `from_dict` for sub-config construction, enabling support for manually written ISO date strings in YAML config files. Added comprehensive tests for this edge case.

**Changes made:**

1. **quant_trading/config/settings.py:988-995** - Modified `Config.from_yaml` to use `DataConfig.from_dict()`, `BacktestConfig.from_dict()`, `RiskConfig.from_dict()`, and `PortfolioConfig.from_dict()` instead of direct constructor calls. This allows sub-config `from_dict` methods to perform type conversions (e.g., ISO date strings → `datetime` objects).

2. **tests/test_config.py** - Added 5 new tests in `TestDataConfigSyntheticEndDateSerialization`:
   - `test_yaml_accepts_manual_iso_date_strings` (parametrized): Verifies ISO date strings with 'T' separator, space separator, date-only format, and full datetime with time are all parsed correctly.
   - `test_yaml_rejects_invalid_date_string`: Verifies invalid date strings raise a clear `ValueError` with "Invalid isoformat string" message.

3. **tests/test_config.py:6** - Added `from datetime import datetime` import at module level for parametrize decorator.

### Verified
- **All config tests**: 253 passed (5 new tests added)
- **Robustness tests**: 71 passed (`test_config_yaml_update_robustness.py`)
- **From-dict robustness tests**: 45 passed (`test_from_dict_robustness.py`)
- **CLI tests**: 387 passed (`test_cli.py`)
- **Total core tests**: 756 passed, 3 deselected
- **Ruff linting**: All checks passed
- **MyPy type checking**: No issues found in 114 source files

### Behavior change
**Before**: Manually written YAML config files with ISO date strings (e.g., `synthetic_end_date: "2024-06-01T00:00:00"`) failed with `ValueError: invalid synthetic_end_date: must be a datetime or None (got str)`.

**After**: ISO date strings are accepted and converted to `datetime` objects. Supported formats:
- `2024-06-01T00:00:00` (ISO with 'T')
- `2024-06-01 00:00:00` (ISO with space)
- `2024-06-01` (date only)
- `2024-12-31T23:59:59` (full datetime)

Invalid strings (e.g., `not-a-date`) still raise a clear `ValueError`.

### What remains unresolved
- None known for this task. The YAML config validation now comprehensively supports user-friendly date string formats while maintaining strict type safety for all other fields.

### Next task
No blocking issues. The codebase is in a stable, verified state. Consider:
- Running periodic regression tests in CI
- Adding new features or strategies as needed
- Performance profiling for optimization opportunities
- The `Config.update()` method already used `from_dict` for sub-configs, so it was already consistent. This fix brings `from_yaml` in line with that behavior.

(End of file)