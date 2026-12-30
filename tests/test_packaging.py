"""Packaging and distribution metadata tests."""

import importlib
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import quant_trading

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    # tomllib is stdlib on Python 3.11+; tomli is the optional backport for
    # older interpreters (environment-conditional import). Mypy understands
    # the version guard, so no ``type: ignore`` is needed on any version.
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent


class TestTypingMarker:
    """PEP 561: package must ship typing information."""

    def test_py_typed_file_exists_in_package(self) -> None:
        pkg_dir = Path(quant_trading.__file__).resolve().parent
        marker = pkg_dir / "py.typed"
        assert marker.exists(), f"Missing PEP 561 marker: {marker}"

    def test_py_typed_configured_in_package_data(self) -> None:
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        assert "py.typed" in pyproject
        assert "package-data" in pyproject

    def test_typing_typed_classifier_present(self) -> None:
        """PEP 561 recommends the Typing :: Typed trove classifier."""
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        assert '"Typing :: Typed"' in pyproject


class TestPackageVersion:
    """Version metadata should stay consistent across package and build config."""

    def test_package_version_matches_pyproject(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert quant_trading.__version__ == pyproject["project"]["version"]

    def test_package_version_is_semver_like(self) -> None:
        """Version should follow a simple MAJOR.MINOR.PATCH numeric form."""
        import re

        assert re.fullmatch(
            r"\d+\.\d+\.\d+", quant_trading.__version__
        ), f"Expected MAJOR.MINOR.PATCH version, got: {quant_trading.__version__!r}"


class TestRequirementsFile:
    """``requirements.txt`` must mirror the declared dependencies.

    The README install path is ``pip install -r requirements.txt``, so a
    dependency added to ``pyproject.toml`` but not to ``requirements.txt``
    (or a loosened specifier such as ``black>=23`` vs ``black>=26,<27``)
    silently gives README users a different environment than the ``dev``
    extra. Pin the two files to the same core+dev specifiers.
    """

    @staticmethod
    def _normalize(spec: str) -> str:
        import re

        name = re.split(r"[<>=!~ ]", spec.strip(), maxsplit=1)[0]
        return name.lower().replace("_", "-")

    def test_requirements_mirror_pyproject_core_and_dev(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        declared = {
            self._normalize(spec): spec.strip()
            for spec in (
                list(pyproject["project"]["dependencies"])
                + list(pyproject["project"]["optional-dependencies"]["dev"])
            )
        }
        from_requirements: dict[str, str] = {}
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            normalized = self._normalize(line)
            assert normalized not in from_requirements, f"duplicate requirement: {line}"
            from_requirements[normalized] = line
        assert from_requirements == declared


class TestOptionalParquetExtra:
    """Parquet support is optional; the extra must declare its engine cleanly.

    ``FileDataProvider`` reads Parquet only when pyarrow/fastparquet is
    installed, but the feature shipped with no install path, so clean
    environments silently skip Parquet tests. Pin the extra so the documented
    install command keeps working and the dependency cannot drift into core.
    """

    def test_parquet_extra_declares_pyarrow(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = pyproject["project"]["optional-dependencies"]
        assert "parquet" in extras, "missing [parquet] extra"
        specs = extras["parquet"]
        assert isinstance(specs, list) and specs, "parquet extra must declare requirements"
        assert any(
            "pyarrow" in spec.lower() for spec in specs
        ), "parquet extra must declare pyarrow; got: " + repr(specs)

    def test_parquet_extra_is_not_core_or_dev(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = pyproject["project"]["optional-dependencies"]
        core = pyproject["project"]["dependencies"]
        dev = extras["dev"]
        assert not any(
            spec.lower().startswith("pyarrow") for spec in core
        ), "pyarrow must stay optional, not a core dependency"
        assert not any(
            spec.lower().startswith("pyarrow") for spec in dev
        ), "pyarrow must stay optional, not a dev dependency"

    def test_readme_documents_parquet_extra(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        assert (
            "quant-trading[parquet]" in readme
        ), "README must document how to install the parquet extra"


class TestOptionalBayesianAndReportingExtras:
    """Bayesian and reporting extras must declare their optional engines.

    ``bayesian`` pulls in ``scikit-optimize`` and ``reporting`` pulls in
    ``matplotlib``. Both are documented install paths and both are also part
    of the ``dev`` extra, but the optional extras themselves must not silently
    disappear or pull their engine into core dependencies. The built-wheel
    test additionally asserts the generated ``Requires-Dist`` metadata.
    """

    def test_bayesian_extra_declares_scikit_optimize(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = pyproject["project"]["optional-dependencies"]
        assert "bayesian" in extras, "missing [bayesian] extra"
        specs = extras["bayesian"]
        assert isinstance(specs, list) and specs, "bayesian extra must declare requirements"
        assert any(
            "scikit-optimize" in spec.lower() for spec in specs
        ), "bayesian extra must declare scikit-optimize; got: " + repr(specs)

    def test_reporting_extra_declares_matplotlib(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = pyproject["project"]["optional-dependencies"]
        assert "reporting" in extras, "missing [reporting] extra"
        specs = extras["reporting"]
        assert isinstance(specs, list) and specs, "reporting extra must declare requirements"
        assert any(
            "matplotlib" in spec.lower() for spec in specs
        ), "reporting extra must declare matplotlib; got: " + repr(specs)

    def test_bayesian_and_reporting_engines_are_not_core(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        core = pyproject["project"]["dependencies"]
        assert not any(
            spec.lower().startswith("scikit-optimize") for spec in core
        ), "scikit-optimize must stay optional, not a core dependency"
        assert not any(
            spec.lower().startswith("matplotlib") for spec in core
        ), "matplotlib must stay optional, not a core dependency"

    def test_readme_documents_bayesian_and_reporting_extras(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        assert "quant-trading[bayesian]" in readme
        assert "quant-trading[reporting]" in readme


class TestCommittedConfigFile:
    """Committed ``config.yaml`` must mirror ``Config().to_dict()`` defaults.

    ``config.yaml`` at the repo root is the file the CLI
    (``--init-config``/``--config config.yaml``) and README examples point
    users at. It is generated-equivalent to ``Config().to_yaml()`` output,
    so drift between the two (e.g. a ``DataConfig`` field such as
    ``tiingo_api_key`` added to the code but not to the committed YAML)
    means users following the shipped example never see the new setting.
    Pin the parsed committed file to the live defaults so the drift fails
    fast instead of shipping silently.
    """

    def test_config_yaml_matches_config_defaults(self) -> None:
        import yaml

        from quant_trading.config.settings import Config

        committed = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
        assert committed == Config().to_dict()


class TestConsoleScript:
    """The documented ``quant-trading`` console script must resolve to the CLI.

    ``[project.scripts]`` is how users launch the tool after
    ``pip install quant-trading``; a renamed ``main`` or a typo in the target
    would only surface at install time. Resolve the declared target here so a
    drift fails fast in the test suite instead.
    """

    def test_console_script_target_is_declared(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        scripts = pyproject["project"]["scripts"]
        assert scripts.get("quant-trading"), "missing quant-trading entry point"

    def test_console_script_target_resolves_to_callable(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        module_path, _, attribute = pyproject["project"]["scripts"]["quant-trading"].partition(":")
        assert module_path and attribute, "entry point must be '<module>:<attr>'"
        entry = getattr(importlib.import_module(module_path), attribute)
        assert callable(entry)


class TestPackageExports:
    """Public API surface declared in __all__ must resolve to attributes."""

    def test_all_exports_resolve(self) -> None:
        import quant_trading

        for name in quant_trading.__all__:
            assert hasattr(quant_trading, name), f"Missing public export: {name}"
            assert getattr(quant_trading, name) is not None, f"Null public export: {name}"

    def test_factory_exports_roundtrip(self) -> None:
        """Factory functions exported at package root should behave as documented."""
        strategies = quant_trading.list_strategies()
        assert isinstance(strategies, dict)
        assert "ma" in strategies

        strategy = quant_trading.create_strategy("ma", fast_period=5, slow_period=20)
        assert isinstance(strategy, quant_trading.BaseStrategy)
        assert strategy.parameters["fast_period"] == 5
        assert strategy.parameters["slow_period"] == 20


class TestSupportedPythonMatrix:
    """The declared Python support range must be consistent and minimal.

    ``requires-python`` and the trove classifiers are the contract users and
    installers rely on. Drift (for example a lower bound above the code's actual
    grammar, or a 3.10 classifier that no longer matches ``requires-python``)
    would mislead installs. The 3.10 grammar guard in
    ``test_repository_integrity.py`` complements this by checking the source
    itself.
    """

    def test_requires_python_and_classifiers_are_consistent(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        requires_python = pyproject["project"]["requires-python"]
        assert (
            ">=3.10" in requires_python
        ), f"requires-python must admit 3.10, got: {requires_python!r}"
        assert (
            "<3.10" not in requires_python
        ), f"requires-python must exclude pre-3.10, got: {requires_python!r}"

        classifiers = pyproject["project"]["classifiers"]
        python_classifiers = [
            c for c in classifiers if c.startswith("Programming Language :: Python :: 3.")
        ]
        for version in ("3.10", "3.11", "3.12"):
            assert (
                f"Programming Language :: Python :: {version}" in python_classifiers
            ), f"missing Python {version} classifier; got: {python_classifiers!r}"


class TestWheelContents:
    """The built wheel must ship everything the console script needs.

    Builds the wheel, asserts its contents (including ``examples/`` and
    ``quant_trading/py.typed``), installs it into a throwaway target
    directory, and runs the console entry point from outside the source
    tree so a broken install or entry point fails here rather than for a
    user. Marked slow because it builds and installs a wheel via ``pip``.
    """

    @pytest.mark.slow
    def test_built_wheel_installs_and_runs_cli_outside_source_tree(self, tmp_path: Path) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        name = pyproject["project"]["name"].replace("-", "_")
        version = pyproject["project"]["version"]
        wheel_name = f"{name}-{version}-py3-none-any.whl"

        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                ".",
                "--no-deps",
                "--no-build-isolation",
                "-w",
                str(tmp_path),
            ],
            check=True,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )

        wheel_path = tmp_path / wheel_name
        assert wheel_path.exists(), f"Wheel not produced: {wheel_path}"

        with zipfile.ZipFile(wheel_path) as wheel:
            names = set(wheel.namelist())
            assert f"{name}/py.typed" in names, "wheel missing quant_trading/py.typed"
            assert "examples/__init__.py" in names, "wheel missing examples package"
            assert "examples/cli.py" in names, "wheel missing examples/cli.py"
            entry_points = wheel.read(f"{name}-{version}.dist-info/entry_points.txt").decode(
                "utf-8"
            )
            assert "quant-trading = examples.cli:main" in entry_points
            metadata = wheel.read(f"{name}-{version}.dist-info/METADATA").decode("utf-8")
            requires_dist = [
                line.split(":", 1)[1].strip()
                for line in metadata.splitlines()
                if line.startswith("Requires-Dist:")
            ]
            pyarrow_requires = [req for req in requires_dist if req.lower().startswith("pyarrow")]
            assert len(pyarrow_requires) == 1, (
                "expected exactly one pyarrow requirement in the wheel metadata, "
                f"got: {pyarrow_requires!r}"
            )
            assert (
                'extra == "parquet"' in pyarrow_requires[0]
            ), f"pyarrow must remain an optional parquet extra, got: {pyarrow_requires[0]!r}"
            scikit_optimize_bayesian = [
                req
                for req in requires_dist
                if req.lower().startswith("scikit-optimize") and 'extra == "bayesian"' in req
            ]
            assert len(scikit_optimize_bayesian) == 1, (
                "expected exactly one scikit-optimize requirement in the bayesian "
                f"extra, got: {scikit_optimize_bayesian!r}"
            )
            matplotlib_reporting = [
                req
                for req in requires_dist
                if req.lower().startswith("matplotlib") and 'extra == "reporting"' in req
            ]
            assert len(matplotlib_reporting) == 1, (
                "expected exactly one matplotlib requirement in the reporting "
                f"extra, got: {matplotlib_reporting!r}"
            )
            for engine in ("scikit-optimize", "matplotlib"):
                core_requires = [
                    req
                    for req in requires_dist
                    if req.lower().startswith(engine) and "extra ==" not in req
                ]
                assert not core_requires, (
                    f"{engine} must stay optional, not a core dependency: " f"{core_requires!r}"
                )

        install_dir = tmp_path / "installed"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-deps",
                "--quiet",
                "--target",
                str(install_dir),
                str(wheel_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        env = dict(os.environ)
        existing_pythonpath = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            str(install_dir)
            if not existing_pythonpath
            else str(install_dir) + os.pathsep + existing_pythonpath
        )

        version_proc = subprocess.run(
            [sys.executable, "-m", "examples.cli", "--version"],
            check=False,
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert version_proc.returncode == 0, (
            "installed wheel CLI failed:\n"
            f"STDOUT:\n{version_proc.stdout}\n"
            f"STDERR:\n{version_proc.stderr}"
        )
        assert f"quant-trading {version}" in version_proc.stdout

        import_path_proc = subprocess.run(
            [sys.executable, "-c", "import quant_trading; print(quant_trading.__file__)"],
            check=False,
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert import_path_proc.returncode == 0, import_path_proc.stderr
        installed_path = Path(import_path_proc.stdout.strip()).resolve()
        assert install_dir.resolve() in installed_path.parents, (
            "installed wheel CLI imported from outside the wheel: " f"{installed_path}"
        )

        backtest_proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "examples.cli",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--strategy",
                "ma",
            ],
            check=False,
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert backtest_proc.returncode == 0, (
            "installed wheel CLI backtest failed:\n"
            f"STDOUT:\n{backtest_proc.stdout}\n"
            f"STDERR:\n{backtest_proc.stderr}"
        )
        assert "Total Trades:" in backtest_proc.stdout
