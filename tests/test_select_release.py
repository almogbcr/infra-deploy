"""Release selection tests; all GitHub API calls are mocked."""

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

spec = importlib.util.spec_from_file_location(
    "select_release", Path(__file__).parents[1] / "scripts/select-release.py"
)
selection = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selection)


def run(run_id, **changes):
    return {
        "id": run_id,
        "run_attempt": 1,
        "head_branch": "main",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
    } | changes


def test_dev_skips_successful_checks_without_image_artifact():
    responses = [
        {"workflow_runs": [run(300), run(200, run_attempt=2)]},
        {"artifacts": []},
        {"artifacts": [{"name": "release-200-2", "expired": False}]},
    ]
    with patch.object(selection, "api", side_effect=responses):
        assert selection.select_release("owner/repo", "dev") == ("200", "2")


@pytest.mark.parametrize("artifact", [
    {"name": "release-200-1", "expired": True},
    {"name": "release-200-2", "expired": False},
])
def test_dev_rejects_expired_or_wrong_attempt_artifact(artifact):
    with patch.object(selection, "api", side_effect=[
        {"workflow_runs": [run(200)]}, {"artifacts": [artifact]},
    ]):
        with pytest.raises(ValueError, match="No successful"):
            selection.select_release("owner/repo", "dev")


@pytest.mark.parametrize("changes", [
    {"head_branch": "feature"}, {"event": "pull_request"},
    {"status": "in_progress"}, {"conclusion": "failure"},
])
def test_dev_does_not_select_ineligible_run(changes):
    with patch.object(selection, "api", return_value={"workflow_runs": [run(200, **changes)]}):
        with pytest.raises(ValueError):
            selection.select_release("owner/repo", "dev")


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_previous_environment_preserves_exact_attempt(environment):
    previous = {"metadata": {"annotations": {
        selection.RUN_ID: "123", selection.RUN_ATTEMPT: "1",
    }}}
    with patch.object(selection, "api") as api:
        assert selection.select_release("owner/repo", environment, previous=previous) == ("123", "1")
        api.assert_not_called()


def test_missing_previous_release_record_fails_without_selecting_latest():
    with patch.object(selection, "api") as api:
        with pytest.raises(ValueError, match="no CI release record"):
            selection.select_release("owner/repo", "production", previous={})
        api.assert_not_called()


def test_manual_override_selects_current_attempt_for_later_validation():
    with patch.object(selection, "api", return_value={"run_attempt": 3}) as api:
        assert selection.select_release("owner/repo", "staging", "123") == ("123", "3")
        api.assert_called_once_with("repos/owner/repo/actions/runs/123")


@pytest.mark.parametrize("value", ["../123", "123\nkey=value", "0", "-1"])
def test_manual_override_rejects_invalid_run_id(value):
    with patch.object(selection, "api") as api:
        with pytest.raises(ValueError):
            selection.select_release("owner/repo", "dev", value)
        api.assert_not_called()


def test_api_error_stops_selection_instead_of_falling_back():
    with patch.object(selection, "api", side_effect=RuntimeError("API unavailable")):
        with pytest.raises(RuntimeError):
            selection.select_release("owner/repo", "dev")


def test_pagination_reads_beyond_first_page():
    with patch.object(selection, "api", side_effect=[
        {"artifacts": list(range(100))}, {"artifacts": [100]},
    ]) as api:
        assert list(selection.pages("repos/o/r/artifacts", "artifacts")) == list(range(101))
        assert api.call_args_list[1].args[0].endswith("page=2")


def test_main_rejects_feature_branch_before_api_calls(monkeypatch):
    monkeypatch.setenv("GITHUB_REF", "refs/heads/feature")
    with patch.object(selection, "api") as api:
        with pytest.raises(ValueError, match="from main"):
            selection.main()
        api.assert_not_called()
