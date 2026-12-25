"""Tests for the GitHub release packaging safeguard."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

BUILD = {"tag": "v2.0.2", "commit": "a" * 40}
ROOT = Path(__file__).parents[1]
SCRIPT_PATH = ROOT / ".github" / "scripts" / "package_release.py"


def _load_package_module() -> ModuleType:
    """Load the release helper from its non-package ``.github`` directory."""
    spec = importlib.util.spec_from_file_location("package_release", SCRIPT_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load release helper from {SCRIPT_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


package_module = _load_package_module()
ReleasePackageError = package_module.ReleasePackageError


def _create_integration(
    tmp_path: Path,
    *,
    version: str = "2.0.2",
    card_content: str | None = None,
) -> Path:
    """Create a minimal integration directory for packaging tests."""
    integration_dir = tmp_path / "custom_components" / "victron_charge_control"
    card_path = integration_dir / "static" / "victron-charge-controller-card.js"
    card_path.parent.mkdir(parents=True)
    manifest = {"domain": "victron_charge_control", "version": version}
    (integration_dir / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    card_path.write_text(
        card_content if card_content is not None else f"console.info('{version}');",
        encoding="utf-8",
    )
    (integration_dir / "__init__.py").write_text("", encoding="utf-8")
    shutil.copy(ROOT / "LICENSE", tmp_path)
    for name in ("NOTICE", "LICENSE-APACHE-2.0"):
        shutil.copy(ROOT / "custom_components/victron_charge_control" / name, integration_dir)
    return integration_dir


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("v2.0.2", "2.0.2"),
        ("2.0.2", "2.0.2"),
        ("v2.0.2-rc.0", "2.0.2"),
        ("v2.0.2-rc.12", "2.0.2"),
    ],
)
def test_release_version_from_tag(tag: str, expected: str) -> None:
    """Stable and RC tags resolve to the intended manifest version."""
    assert package_module.release_version_from_tag(tag) == expected


def test_release_version_from_tag_rejects_empty_version() -> None:
    """An empty tag cannot produce a release version."""
    with pytest.raises(ReleasePackageError, match="must contain a version"):
        package_module.release_version_from_tag("v")


def test_validate_release_version_rejects_mismatch() -> None:
    """A tag cannot publish an archive containing another version."""
    with pytest.raises(ReleasePackageError, match="tag and manifest version differ"):
        package_module.validate_release_version("v2.0.2", "2.0.1")


@pytest.mark.parametrize("card_content", [None, ""])
def test_package_release_rejects_missing_or_empty_card(
    tmp_path: Path, card_content: str | None
) -> None:
    """Packaging fails when the frontend build is absent or empty."""
    integration_dir = _create_integration(
        tmp_path, card_content=card_content or "placeholder"
    )
    card_path = integration_dir / "static" / "victron-charge-controller-card.js"
    if card_content is None:
        card_path.unlink()
    else:
        card_path.write_text("", encoding="utf-8")

    with pytest.raises(ReleasePackageError, match="Built Lovelace card"):
        package_module.package_release(
            repository_root=tmp_path,
            archive_path=tmp_path / "release.zip",
            tag="v2.0.2",
        )


def _commit_checkout(tmp_path: Path) -> None:
    """Supply the release checkout whose revision goes into build.json."""
    subprocess.run(["git", "init"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Build", "-c", "user.email=build@example.org", "commit", "-m", "Build"],
        cwd=tmp_path, check=True,
    )


@pytest.mark.parametrize("tag", ["v3.0.0-rc.0", "v3.0.0-rc.12", "v3.0.0"])
def test_package_release_creates_rooted_valid_archive(tmp_path: Path, tag: str) -> None:
    """The complete safeguard creates the layout expected by HACS."""
    integration_dir = _create_integration(tmp_path, version="3.0.0")
    (integration_dir / "build.json").write_text('{"tag": "stale"}', encoding="utf-8")
    _commit_checkout(tmp_path)
    for extra in ("__pycache__/cached.pyc", "dev/gx/credentials.json", "simulator.py"):
        path = integration_dir / extra
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test-only")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    archive_path = tmp_path / "victron_charge_control.zip"

    subprocess.run(
        [sys.executable, SCRIPT_PATH, "--repository-root", tmp_path,
         "--archive", archive_path, "--tag", tag],
        check=True,
    )

    with ZipFile(archive_path) as archive:
        assert sorted(archive.namelist()) == [
            "LICENSE", "LICENSE-APACHE-2.0", "NOTICE", "__init__.py", "build.json",
            "manifest.json", "static/victron-charge-controller-card.js",
        ]
        assert json.loads(archive.read("build.json")) == {"tag": tag, "commit": commit}
        assert json.loads(archive.read("manifest.json"))["version"] == "3.0.0"
        assert b"3.0.0" in archive.read("static/victron-charge-controller-card.js")
        assert archive.read("LICENSE") == (ROOT / "LICENSE").read_bytes()
        assert b"Version 2.0, January 2004" in archive.read("LICENSE-APACHE-2.0")
        assert b"tomer-w/ha-victron-mqtt/tree/763a71b" in archive.read("NOTICE")
        assert b"Changes by Victron Charge Control" in archive.read("NOTICE")


def test_validate_release_archive_rejects_nested_required_paths(tmp_path: Path) -> None:
    """A ZIP wrapping the integration directory is rejected."""
    integration_dir = _create_integration(tmp_path)
    _commit_checkout(tmp_path)
    archive_path = tmp_path / "nested.zip"
    with ZipFile(archive_path, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.write(tmp_path / "LICENSE", "LICENSE")
        for name in ("NOTICE", "LICENSE-APACHE-2.0", "__init__.py"):
            archive.write(integration_dir / name, name)
        archive.writestr("victron_charge_control/manifest.json", '{"version":"2.0.2"}')
        archive.writestr(
            "victron_charge_control/static/victron-charge-controller-card.js",
            "2.0.2",
        )

    with pytest.raises(ReleasePackageError, match="manifest.json.*exactly once"):
        package_module.validate_release_archive(archive_path, integration_dir, "2.0.2", build=BUILD)


def test_validate_release_archive_rejects_card_without_version(tmp_path: Path) -> None:
    """The built frontend must expose the integration version for diagnostics."""
    integration_dir = _create_integration(
        tmp_path, card_content="console.info('card');"
    )
    archive_path = tmp_path / "missing-version.zip"
    _commit_checkout(tmp_path)
    package_module.create_release_archive(integration_dir, archive_path, build=BUILD)

    with pytest.raises(ReleasePackageError, match="does not contain version"):
        package_module.validate_release_archive(archive_path, integration_dir, "2.0.2", build=BUILD)


@pytest.mark.parametrize(
    ("name", "replacement"),
    [("LICENSE", None), ("LICENSE-APACHE-2.0", ""), ("NOTICE", "MIT License")],
)
def test_incomplete_licensing_blocks_packaging(
    tmp_path: Path, name: str, replacement: str | None,
) -> None:
    """A missing license or placeholder attribution fails the release gate."""
    integration_dir = _create_integration(tmp_path)
    path = (tmp_path if name == "LICENSE" else integration_dir) / name
    if replacement is None:
        path.unlink()
    else:
        path.write_text(replacement)
    _commit_checkout(tmp_path)

    with pytest.raises(ReleasePackageError, match=name):
        package_module.package_release(tmp_path, tmp_path / "release.zip", "v2.0.2")


@pytest.mark.parametrize("extra", ["dev/gx/credentials.json", "simulator.py", "static/debug.env"])
def test_tracked_development_files_block_release(tmp_path: Path, extra: str) -> None:
    """A simulator or development asset committed inside the component fails closed."""
    path = _create_integration(tmp_path) / extra
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("test-only")
    _commit_checkout(tmp_path)
    with pytest.raises(ReleasePackageError, match="Unexpected release file"):
        package_module.package_release(tmp_path, tmp_path / "release.zip", "v2.0.2")


def test_dirty_card_cannot_claim_checkout_commit(tmp_path: Path) -> None:
    """Rebuilding an out-of-date bundle must block a tagged release."""
    integration_dir = _create_integration(tmp_path)
    _commit_checkout(tmp_path)
    card = integration_dir / "static/victron-charge-controller-card.js"
    card.write_text("console.info('2.0.2 with local changes');")
    with pytest.raises(ReleasePackageError, match="checkout"):
        package_module.package_release(tmp_path, tmp_path / "release.zip", "v2.0.2")


@pytest.mark.parametrize(
    ("name", "replacement"),
    [
        ("build.json", b'{"tag":"v2.0.2-rc.3","commit":"stale"}'),
        ("manifest.json", b'{"version":"2.0.1"}'),
        ("NOTICE", b"modified notice"),
        ("LICENSE-APACHE-2.0", None),
        ("dev/gx/credentials.json", b"test-only"),
    ],
)
def test_archive_rejects_tampered_distribution(
    tmp_path: Path, name: str, replacement: bytes | None,
) -> None:
    """The final ZIP must contain the exact build and runtime distribution."""
    integration_dir = _create_integration(tmp_path)
    _commit_checkout(tmp_path)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    archive_path = tmp_path / "release.zip"
    package_module.package_release(tmp_path, archive_path, "v2.0.2")
    with ZipFile(archive_path) as archive:
        files = {path: archive.read(path) for path in archive.namelist()}
    if replacement is None:
        del files[name]
    else:
        files[name] = replacement
    with ZipFile(archive_path, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, data)

    with pytest.raises(ReleasePackageError, match=name):
        package_module.validate_release_archive(
            archive_path, integration_dir, "2.0.2", build={"tag": "v2.0.2", "commit": commit},
        )


def test_untracked_license_cannot_substitute_checkout_files(tmp_path: Path) -> None:
    """Every component of the ZIP must come from the same commit."""
    _create_integration(tmp_path)
    (tmp_path / "LICENSE").unlink()
    _commit_checkout(tmp_path)
    shutil.copy(ROOT / "LICENSE", tmp_path)

    with pytest.raises(ReleasePackageError, match="LICENSE"):
        package_module.package_release(tmp_path, tmp_path / "release.zip", "v2.0.2")


def test_verify_download_checks_exact_tag_and_commit_without_replacing_zip(tmp_path: Path) -> None:
    """A different candidate or a new commit with identical files must fail."""
    _create_integration(tmp_path, version="3.0.0")
    _commit_checkout(tmp_path)
    archive = tmp_path / "download.zip"
    package_module.package_release(tmp_path, archive, "v3.0.0-rc.0")
    with ZipFile(archive, "a") as download:
        download.comment = b"original download"
    original = archive.read_bytes()
    command = [
        sys.executable, SCRIPT_PATH, "--repository-root", tmp_path, "--archive", archive,
        "--verify-only", "--tag",
    ]
    subprocess.run([*command, "v3.0.0-rc.0"], check=True)
    assert archive.read_bytes() == original
    wrong_tag = subprocess.run([*command, "v3.0.0-rc.1"], capture_output=True, text=True)
    assert wrong_tag.returncode and "build.json" in wrong_tag.stderr
    subprocess.run(
        ["git", "-c", "user.name=Build", "-c", "user.email=build@example.org",
         "commit", "--allow-empty", "-m", "New checkout"],
        cwd=tmp_path, check=True,
    )
    wrong_commit = subprocess.run([*command, "v3.0.0-rc.0"], capture_output=True, text=True)
    assert wrong_commit.returncode and "build.json" in wrong_commit.stderr
    assert archive.read_bytes() == original


def test_rehearsal_rejects_another_candidate_before_install(tmp_path: Path) -> None:
    """The upgrade rehearsal verifies the supplied ZIP against the release checkout."""
    _create_integration(tmp_path, version="3.0.0")
    _commit_checkout(tmp_path)
    archive = tmp_path / "download.zip"
    package_module.package_release(tmp_path, archive, "v3.0.0-rc.0")
    original = archive.read_bytes()
    result = subprocess.run(
        [sys.executable, "-m", "dev.gx.rehearse_upgrade", "--repository-root", tmp_path,
         "--archive", archive, "--tag", "v3.0.0-rc.1"],
        cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode and "build.json" in result.stderr
    assert "seed" not in result.stdout
    assert archive.read_bytes() == original
