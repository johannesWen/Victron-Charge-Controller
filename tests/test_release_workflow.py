"""Rehearse the upload command with no credentials or network access."""

import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/release-drafter.yml"


@pytest.mark.parametrize("tag", ["v3.0.0-rc.0", "v3.0.0-rc.12", "v3.0.0"])
def test_upload_targets_only_the_triggering_tag(tmp_path: Path, tag: str) -> None:
    """An unrelated draft must never receive the asset for a pushed tag."""
    stub = tmp_path / "gh"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$GITHUB_WORKSPACE/upload.log"\n')
    stub.chmod(0o755)
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    for job in jobs.values():
        for step in job["steps"]:
            command = step.get("run", "")
            if "gh release upload" not in command:
                continue
            command = command.replace("${{ github.workspace }}", str(tmp_path))
            command = command.replace("${{ steps.release_drafter.outputs.tag_name }}", "v4.0.0")
            subprocess.run(
                ["/bin/bash", "-ec", command],
                env={"PATH": str(tmp_path), "GITHUB_WORKSPACE": str(tmp_path), "GITHUB_REF_NAME": tag},
                check=True,
            )

    assert (tmp_path / "upload.log").read_text().splitlines() == [
        "release", "upload", tag, str(tmp_path / "victron_charge_control.zip"), "--clobber",
    ]
