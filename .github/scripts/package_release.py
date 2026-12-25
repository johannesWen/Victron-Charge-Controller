"""Build and validate the HACS release archive."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

INTEGRATION_RELATIVE_PATH = Path("custom_components/victron_charge_control")
MANIFEST_FILENAME = "manifest.json"
CARD_RELATIVE_PATH = PurePosixPath("static/victron-charge-controller-card.js")
DEFAULT_ARCHIVE_FILENAME = "victron_charge_control.zip"
RC_SUFFIX_PATTERN = re.compile(r"-rc\.\d+$")


class ReleasePackageError(RuntimeError):
    """Raised when a release archive fails validation."""


def release_version_from_tag(tag: str) -> str:
    """Return the manifest version expected for a release tag.

    A leading ``v`` is optional. Release-candidate suffixes are removed because
    this repository intentionally uses the base integration version for all
    candidates of a release.

    Args:
        tag: Git tag or release name, such as ``v2.0.2`` or ``v2.0.2-rc.0``.

    Returns:
        The base version that must be present in ``manifest.json``.

    Raises:
        ReleasePackageError: If the tag is empty or only contains ``v``.
    """
    normalized_tag = tag.strip().removeprefix("v")

    version = RC_SUFFIX_PATTERN.sub("", normalized_tag)
    if not version:
        raise ReleasePackageError("Release tag must contain a version")
    return version


def load_manifest_version(manifest_path: Path) -> str:
    """Load and validate the integration version from a manifest.

    Args:
        manifest_path: Path to the Home Assistant integration manifest.

    Returns:
        The non-empty manifest version.

    Raises:
        ReleasePackageError: If the manifest is missing, invalid, or has no
            usable version.
    """
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ReleasePackageError(f"Manifest not found: {manifest_path}") from error
    except json.JSONDecodeError as error:
        raise ReleasePackageError(
            f"Manifest is not valid JSON: {manifest_path}"
        ) from error

    if not isinstance(manifest, dict):
        raise ReleasePackageError(
            f"Manifest must contain a JSON object: {manifest_path}"
        )

    version = manifest.get("version")
    if not isinstance(version, str) or not version.strip():
        raise ReleasePackageError("Manifest version must be a non-empty string")
    return version.strip()


def validate_release_version(tag: str, manifest_version: str) -> None:
    """Require a release tag to match the integration manifest version.

    Args:
        tag: Git tag or release name.
        manifest_version: Version read from the integration manifest.

    Raises:
        ReleasePackageError: If the versions differ.
    """
    expected_version = release_version_from_tag(tag)
    if expected_version != manifest_version:
        raise ReleasePackageError(
            "Release tag and manifest version differ: "
            f"tag {tag!r} expects {expected_version!r}, "
            f"manifest contains {manifest_version!r}"
        )


def require_non_empty_file(path: Path, description: str) -> None:
    """Require a regular file with at least one byte.

    Args:
        path: File to validate.
        description: Human-readable name included in error messages.

    Raises:
        ReleasePackageError: If the file is missing or empty.
    """
    if not path.is_file():
        raise ReleasePackageError(f"{description} not found: {path}")
    if path.stat().st_size == 0:
        raise ReleasePackageError(f"{description} is empty: {path}")


def release_files(integration_dir: Path) -> dict[str, Path]:
    """Only distribute committed sources, never local credentials or bytecode."""
    root = integration_dir.parents[1]
    names = subprocess.check_output(
        ["git", "ls-tree", "-rz", "--name-only", "HEAD", "--", INTEGRATION_RELATIVE_PATH, "LICENSE"],
        cwd=root, text=True,
    )
    required = (MANIFEST_FILENAME, CARD_RELATIVE_PATH.as_posix(), "__init__.py",
                "NOTICE", "LICENSE-APACHE-2.0", "LICENSE")
    files = {}
    for source in names.split("\0"):
        if not source:
            continue
        path = root / source
        name = "LICENSE" if source == "LICENSE" else path.relative_to(integration_dir).as_posix()
        if name == "build.json":
            continue  # Generated for this tag, even if stale metadata was checked in.
        if name not in required and name not in {"services.yaml", "strings.json"} and not re.fullmatch(
            r"(?:victron/)?(?!\w*(?:simulator|emulator))\w+\.py"
            r"|brand/[\w@-]+\.png|translations/[\w-]+\.json",
            name,
        ):
            raise ReleasePackageError(f"Unexpected release file: {name}")
        if path.is_symlink() or name in files:
            raise ReleasePackageError(f"Invalid release source: {source}")
        files[name] = path

    for name in required:
        if name not in files:
            raise ReleasePackageError(f"Missing tracked file: {name}")
    return files


def create_release_archive(
    integration_dir: Path, archive_path: Path, *, build: dict[str, str],
) -> None:
    """Create a ZIP whose root contains the integration files.

    Args:
        integration_dir: Directory containing the integration manifest.
        archive_path: ZIP file to create or replace.
        build: Tag and checkout commit for diagnostics in a packaged release.

    Raises:
        ReleasePackageError: If the integration directory is missing or has no
            files to package.
    """
    if not integration_dir.is_dir():
        raise ReleasePackageError(f"Integration directory not found: {integration_dir}")

    files = release_files(integration_dir)

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.unlink(missing_ok=True)
    with ZipFile(archive_path, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("build.json", json.dumps(build))
        for name, path in files.items():
            archive.write(path, name)


def validate_release_archive(
    archive_path: Path,
    integration_dir: Path,
    manifest_version: str,
    *,
    build: dict[str, str],
) -> None:
    """Validate the contents and embedded version of a release ZIP.

    Args:
        archive_path: Archive to inspect.
        integration_dir: Source integration directory used for comparison.
        manifest_version: Expected integration and frontend version.
        build: Tag and checkout commit expected in the archive.

    Raises:
        ReleasePackageError: If required files, paths, contents, or versions
            are invalid.
    """
    files = release_files(integration_dir)
    try:
        with ZipFile(archive_path) as archive:
            names = archive.namelist()
            for name in (*files, "build.json"):
                if names.count(name) != 1:
                    raise ReleasePackageError(
                        f"Archive must contain {name!r} exactly once at its root"
                    )
                expected = (
                    json.dumps(build).encode() if name == "build.json"
                    else files[name].read_bytes()
                )
                if archive.read(name) != expected:
                    raise ReleasePackageError(f"Archive does not match the source {name}")
            unexpected = set(names) - files.keys() - {"build.json"}
            if unexpected:
                raise ReleasePackageError(f"Unexpected archive entries: {sorted(unexpected)}")

            archived_manifest = archive.read(MANIFEST_FILENAME)
            archived_card = archive.read(CARD_RELATIVE_PATH.as_posix())
    except FileNotFoundError as error:
        raise ReleasePackageError(
            f"Release archive not found: {archive_path}"
        ) from error
    except BadZipFile as error:
        raise ReleasePackageError(
            f"Release archive is not a valid ZIP: {archive_path}"
        ) from error

    archived_version = load_manifest_version_from_bytes(archived_manifest)
    if archived_version != manifest_version:
        raise ReleasePackageError(
            "Archived manifest version differs from the source manifest: "
            f"{archived_version!r} != {manifest_version!r}"
        )
    if manifest_version.encode("utf-8") not in archived_card:
        raise ReleasePackageError(
            f"Bundled Lovelace card does not contain version {manifest_version!r}"
        )


def load_manifest_version_from_bytes(manifest_data: bytes) -> str:
    """Return a validated version from archived manifest bytes.

    Args:
        manifest_data: UTF-8 encoded manifest JSON.

    Returns:
        The non-empty manifest version.

    Raises:
        ReleasePackageError: If the archived manifest is invalid.
    """
    try:
        manifest = json.loads(manifest_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReleasePackageError(
            "Archived manifest is not valid UTF-8 JSON"
        ) from error

    if not isinstance(manifest, dict):
        raise ReleasePackageError("Archived manifest must contain a JSON object")
    version = manifest.get("version")
    if not isinstance(version, str) or not version.strip():
        raise ReleasePackageError(
            "Archived manifest version must be a non-empty string"
        )
    return version.strip()


def package_release(
    repository_root: Path, archive_path: Path, tag: str, *, verify_only: bool = False,
) -> None:
    """Validate a release archive against a checkout, building it by default.

    Args:
        repository_root: Root of the checked-out repository.
        archive_path: ZIP file to create or inspect.
        tag: Release tag whose version must match the manifest.
        verify_only: Validate an existing ZIP without replacing it.
    """
    integration_dir = repository_root / INTEGRATION_RELATIVE_PATH
    manifest_path = integration_dir / MANIFEST_FILENAME
    card_path = integration_dir / Path(CARD_RELATIVE_PATH.as_posix())

    manifest_version = load_manifest_version(manifest_path)
    validate_release_version(tag, manifest_version)
    require_non_empty_file(card_path, "Built Lovelace card")
    for path, markers in (
        (repository_root / "LICENSE", ("MIT License", "Copyright", "THE SOFTWARE IS PROVIDED")),
        (integration_dir / "LICENSE-APACHE-2.0", ("Version 2.0, January 2004", "END OF TERMS AND CONDITIONS")),
        (integration_dir / "NOTICE", ("tomer-w/ha-victron-mqtt/tree/763a71b", "Changes by Victron Charge Control")),
    ):
        require_non_empty_file(path, path.name)
        content = path.read_text(encoding="utf-8")
        if not all(marker in content for marker in markers):
            raise ReleasePackageError(f"Incomplete release notice: {path.name}")

    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=repository_root, text=True,
        ).strip()
        subprocess.run(
            ["git", "diff", "--quiet", commit, "--", INTEGRATION_RELATIVE_PATH, "LICENSE"],
            cwd=repository_root, check=True,
        )
    except subprocess.CalledProcessError as error:
        raise ReleasePackageError("Release checkout must match HEAD") from error
    build = {"tag": tag, "commit": commit}
    if not verify_only:
        create_release_archive(integration_dir, archive_path, build=build)
    validate_release_archive(archive_path, integration_dir, manifest_version, build=build)


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    repository_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Create and validate the Victron Charge Control release ZIP."
    )
    parser.add_argument(
        "--tag", required=True, help="Release tag, for example v2.0.2-rc.0"
    )
    parser.add_argument(
        "--repository-root",
        type=Path,
        default=repository_root,
        help="Repository root; defaults to the checkout containing this script",
    )
    parser.add_argument(
        "--archive",
        type=Path,
        default=repository_root / DEFAULT_ARCHIVE_FILENAME,
        help="ZIP path",
    )
    parser.add_argument(
        "--verify-only", action="store_true", help="Check an existing ZIP without writing it",
    )
    return parser.parse_args()


def main() -> int:
    """Run release packaging and report validation failures to GitHub Actions."""
    args = parse_args()
    try:
        package_release(
            repository_root=args.repository_root.resolve(),
            archive_path=args.archive.resolve(),
            tag=args.tag,
            verify_only=args.verify_only,
        )
    except (OSError, ReleasePackageError, subprocess.CalledProcessError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1

    print(f"Release archive validated: {args.archive.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
