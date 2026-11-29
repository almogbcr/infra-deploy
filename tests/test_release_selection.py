"""Exercise the workflow's Bash selector with a fake gh command; no network calls."""

import json
import os
from pathlib import Path
import subprocess
import textwrap

import pytest

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/promotion.yaml"
PREFIX = "repos/owner/repo/actions"


def workflow_script(step):
    section = WORKFLOW.read_text().split(f"      - name: {step}\n", 1)[1]
    section = section.split("      - name:", 1)[0]
    lines = []
    for line in section.split("        run: |\n", 1)[1].splitlines():
        if line.strip() and not line.startswith("          "):
            break
        lines.append(line)
    return textwrap.dedent("\n".join(lines))


def run_record(run_id=200, **changes):
    return {
        "id": run_id, "run_attempt": 1, "head_branch": "main",
        "event": "push", "status": "completed", "conclusion": "success",
    } | changes


@pytest.fixture
def select(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    gh = binary / "gh"
    gh.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args[:2] == ['pr', 'merge']:
    assert args == ['pr', 'merge', '42', '--repo', 'owner/repo',
                    '--auto', '--squash', '--match-head-commit', 'b' * 40], args
    with open(os.environ['MOCK_CALLS'], 'a') as calls:
        calls.write('auto-merge requested\\n')
    sys.exit(0)
if args[:2] == ['run', 'download']:
    assert args[2] == '200', args
    assert args[args.index('--name') + 1] == 'release-200-1', args
    destination = Path(args[args.index('--dir') + 1])
    destination.mkdir()
    (destination / 'release.json').write_text('{}')
    with open(os.environ['MOCK_CALLS'], 'a') as calls:
        calls.write('artifact downloaded\\n')
    sys.exit(0)
assert args[0] == 'api', args
path = next(a for a in args[1:] if not a.startswith('--'))
with open(os.environ['MOCK_CALLS'], 'a') as calls:
    calls.write(path + '\\n')
with open(os.environ['MOCK_RESPONSES']) as source:
    responses = json.load(source)
assert path in responses, path
if responses[path] is None:
    sys.exit(3)
print(json.dumps(responses[path]))
''')
    gh.chmod(0o755)

    def invoke(responses=None, target="dev", previous=None, ref="refs/heads/main", step="Select CI release", event="workflow_run", trigger_id="200", trigger_attempt="1", promotion_token=""):
        responses_file = tmp_path / "responses.json"
        responses_file.write_text(json.dumps(responses or {}))
        output = tmp_path / "output"
        calls = tmp_path / "calls"
        env = dict(
            os.environ, PATH=str(binary) + os.pathsep + os.environ["PATH"],
            GITHUB_REF=ref, GITHUB_REPOSITORY="owner/repo", TARGET_ENVIRONMENT=target,
            GITHUB_EVENT_NAME=event, TRIGGER_RUN_ID=trigger_id, TRIGGER_RUN_ATTEMPT=trigger_attempt,
            PROMOTION_TOKEN=promotion_token, PR_NUMBER="42", PR_HEAD_SHA="b" * 40,
            PREVIOUS_APPLICATION=json.dumps(previous or {}), CI_RUN_ID="200", CI_RUN_ATTEMPT="1",
            RUNNER_TEMP=str(tmp_path), GITHUB_OUTPUT=str(output),
            MOCK_RESPONSES=str(responses_file), MOCK_CALLS=str(calls),
        )
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", workflow_script(step)],
            env=env, capture_output=True, text=True, timeout=10,
        )
        values = dict(line.split("=", 1) for line in output.read_text().splitlines()) if output.exists() else {}
        return result, values, calls.read_text() if calls.exists() else ""

    return invoke


def test_dev_selects_exact_triggering_run_and_attempt(select):
    result, values, calls = select(trigger_id="123", trigger_attempt="2")
    assert result.returncode == 0, result.stderr
    assert values["ci_run_id"] == "123"
    assert values["ci_run_attempt"] == "2"
    assert calls == ""


@pytest.mark.parametrize("artifact,available", [
    (None, "false"),
    ({"name": "release-200-1", "expired": False}, "true"),
    ({"name": "release-200-1", "expired": True}, "false"),
    ({"name": "release-200-2", "expired": False}, "false"),
])
def test_auto_promotion_only_for_matching_release_artifact(select, artifact, available):
    result, values, _ = select({
        PREFIX + "/runs/200/artifacts?per_page=100": [
            {"artifacts": []}, {"artifacts": [artifact] if artifact else []},
        ],
    }, step="Check release artifact")
    assert result.returncode == 0, result.stderr
    assert values["available"] == available


def test_manual_promotion_does_not_need_trigger_artifact(select):
    result, values, calls = select(step="Check release artifact", event="workflow_dispatch")
    assert result.returncode == 0, result.stderr
    assert values["available"] == "true"
    assert calls == ""


def test_dev_missing_trigger_does_not_fall_back_to_latest(select):
    result, values, calls = select(trigger_id="", trigger_attempt="")
    assert result.returncode != 0
    assert values == {}
    assert calls == ""


@pytest.mark.parametrize("target", ["staging", "production"])
def test_previous_environment_keeps_original_attempt(select, target):
    previous = {"metadata": {"annotations": {
        "release.infra-deploy/ci-run-id": "123",
        "release.infra-deploy/ci-run-attempt": "1",
    }}}
    result, values, calls = select(target=target, previous=previous)
    assert result.returncode == 0, result.stderr
    assert values["ci_run_id"] == "123"
    assert values["ci_run_attempt"] == "1"
    assert calls == ""


def test_missing_previous_record_does_not_fall_back_to_latest(select):
    result, values, calls = select(target="production")
    assert result.returncode != 0
    assert values == {}
    assert calls == ""


def test_artifact_api_error_fails_closed(select):
    result, values, _ = select({
        PREFIX + "/runs/200/artifacts?per_page=100": None,
    }, step="Check release artifact")
    assert result.returncode != 0
    assert values == {}


def test_feature_branch_is_rejected_before_api_access(select):
    result, values, calls = select(ref="refs/heads/feature")
    assert result.returncode != 0
    assert values == {}
    assert calls == ""


@pytest.mark.parametrize("change", [None, "digest", "repository", "attempt"])
def test_release_metadata_validation_and_visible_version(tmp_path, change):
    revision = "b" * 40
    ci = {"id": 123, "run_attempt": 2, "head_sha": revision}
    release = {
        "schemaVersion": 1, "sourceRevision": revision,
        "runId": "123", "runAttempt": "2", "imageRepository": "almogbcr/flask-app",
        "imageDigest": "sha256:" + "a" * 64, "imageTag": revision + "-123-2",
    }
    if change == "digest":
        release["imageDigest"] = "invalid"
    elif change == "repository":
        release["imageRepository"] = "wrong/app"
    elif change == "attempt":
        release["runAttempt"] = "1"
    (tmp_path / "ci-run.json").write_text(json.dumps(ci))
    folder = tmp_path / "release-metadata"
    folder.mkdir()
    (folder / "release.json").write_text(json.dumps(release))
    output = tmp_path / "output"
    env = dict(os.environ, RUNNER_TEMP=str(tmp_path), GITHUB_OUTPUT=str(output),
               EXPECTED_IMAGE_REPOSITORY="almogbcr/flask-app")
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", workflow_script("Validate release metadata")],
        env=env, capture_output=True, text=True,
    )
    assert (result.returncode == 0) == (change is None)
    if change is None:
        values = dict(line.split("=", 1) for line in output.read_text().splitlines())
        assert values["short_revision"] == "b" * 7
        assert values["image_tag"] == release["imageTag"]
        assert values["image_digest"] == release["imageDigest"]
    else:
        assert not output.exists()


@pytest.mark.parametrize("target", ["dev", "staging", "production"])
def test_summary_shows_selected_version_tag_and_digest(tmp_path, target):
    summary = tmp_path / "summary.md"
    env = dict(
        os.environ, TARGET_ENVIRONMENT=target, RELEASE_SOURCE="Current DEV release",
        SOURCE_REVISION="b" * 40, SHORT_REVISION="b" * 7,
        IMAGE_REPOSITORY="almogbcr/flask-app", IMAGE_TAG="b" * 40 + "-123-2",
        IMAGE_DIGEST="sha256:" + "a" * 64, CI_RUN_ID="123", CI_RUN_ATTEMPT="2",
        GITHUB_REPOSITORY="owner/repo", GITHUB_STEP_SUMMARY=str(summary),
    )
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", workflow_script("Show selected release")],
        env=env, capture_output=True, text=True, check=True,
    )
    text = summary.read_text()
    for value in [target, "Current DEV release", "b" * 7,
                  env["IMAGE_TAG"], env["IMAGE_DIGEST"]]:
        assert value in text
    assert ("Review and merge" in text) == (target != "dev")
    assert ("DEV deploys automatically" in text) == (target == "dev")


@pytest.mark.parametrize("changes", [
    {}, {"conclusion": "failure"}, {"head_branch": "feature"},
    {"path": ".github/workflows/other.yaml"}, {"event": "pull_request"},
    {"status": "in_progress"},
])
def test_only_eligible_ci_attempt_downloads_metadata(select, changes):
    run = run_record() | {"path": ".github/workflows/ci.yaml"} | changes
    result, _, calls = select(
        {PREFIX + "/runs/200/attempts/1": run},
        step="Validate and download CI release",
    )
    assert (result.returncode == 0) == (not changes), result.stderr
    assert ("artifact downloaded" in calls) == (not changes)


@pytest.mark.parametrize("target", ["dev", "staging", "production"])
def test_missing_promotion_token_fails_before_api_access(select, target):
    result, _, calls = select(target=target, step="Check automation settings")
    assert result.returncode != 0
    assert "PROMOTION_TOKEN" in result.stderr
    assert calls == ""


@pytest.mark.parametrize("enabled", [True, False])
def test_dev_requires_repository_auto_merge(select, enabled):
    result, _, _ = select(
        {"repos/owner/repo": enabled}, step="Check automation settings",
        promotion_token="fake-test-token",
    )
    assert (result.returncode == 0) == enabled


def test_staging_does_not_require_auto_merge(select):
    result, _, calls = select(target="staging", step="Check automation settings",
                              promotion_token="fake-test-token")
    assert result.returncode == 0, result.stderr
    assert calls == ""


def test_dev_auto_merge_matches_exact_head_without_bypass(select):
    result, _, calls = select(step="Auto-merge DEV promotion")
    assert result.returncode == 0, result.stderr
    assert "auto-merge requested" in calls
