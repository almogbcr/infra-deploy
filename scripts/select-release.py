"""Resolve a promotion's CI run without changing Git or querying a cluster."""

import json
import os
import re
import subprocess
import sys

RUN_ID = "release.infra-deploy/ci-run-id"
RUN_ATTEMPT = "release.infra-deploy/ci-run-attempt"


def api(path):
    result = subprocess.run(
        ["gh", "api", path], check=True, capture_output=True, text=True
    )
    return json.loads(result.stdout)


def pages(path, field):
    separator = "&" if "?" in path else "?"
    page = 1
    while True:
        items = api(f"{path}{separator}per_page=100&page={page}")[field]
        yield from items
        if len(items) < 100:
            return
        page += 1


def positive_number(value):
    value = str(value)
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise ValueError("CI run ID and attempt must be positive integers.")
    return value


def select_release(repository, environment, override="", previous=None):
    if environment not in {"dev", "staging", "production"}:
        raise ValueError("Unknown target environment.")

    if override:
        run_id = positive_number(override)
        run = api(f"repos/{repository}/actions/runs/{run_id}")
        return run_id, positive_number(run["run_attempt"])

    if environment != "dev":
        annotations = (previous or {}).get("metadata", {}).get("annotations", {}) or {}
        if RUN_ID not in annotations or RUN_ATTEMPT not in annotations:
            raise ValueError(
                "The previous environment has no CI release record. "
                "Promote it with this workflow first, or provide a manual CI run ID."
            )
        return positive_number(annotations[RUN_ID]), positive_number(annotations[RUN_ATTEMPT])

    runs = pages(
        f"repos/{repository}/actions/workflows/ci.yaml/runs?branch=main&status=success",
        "workflow_runs",
    )
    for run in runs:
        if (
            run["head_branch"] != "main"
            or run["event"] not in {"push", "workflow_dispatch"}
            or run["status"] != "completed"
            or run["conclusion"] != "success"
        ):
            continue
        run_id = positive_number(run["id"])
        attempt = positive_number(run["run_attempt"])
        name = f"release-{run_id}-{attempt}"
        artifacts = pages(f"repos/{repository}/actions/runs/{run_id}/artifacts", "artifacts")
        if any(a["name"] == name and not a["expired"] for a in artifacts):
            return run_id, attempt

    raise ValueError("No successful main CI run with an available release artifact was found.")


def main():
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Promotion must run from main.")
    run_id, attempt = select_release(
        os.environ["GITHUB_REPOSITORY"],
        os.environ["TARGET_ENVIRONMENT"],
        os.environ.get("CI_RUN_ID", "").strip(),
        json.loads(os.environ.get("PREVIOUS_APPLICATION", "{}")),
    )
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"ci_run_id={run_id}\nci_run_attempt={attempt}\n")
    print(f"Selected CI run {run_id}, attempt {attempt}.")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        environment = os.environ["TARGET_ENVIRONMENT"]
        source = "Manual CI run override" if os.environ.get("CI_RUN_ID", "").strip() else {
            "dev": "Latest successful available CI release",
            "staging": "Current DEV release",
            "production": "Current Staging release",
        }[environment]
        with open(summary, "a", encoding="utf-8") as output:
            output.write(
                f"### Release selection\n\nEnvironment: {environment}\n\n"
                f"Source: {source}\n\nCI run: {run_id}, attempt {attempt}\n"
            )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"Release selection failed: {error}", file=sys.stderr)
        sys.exit(1)
