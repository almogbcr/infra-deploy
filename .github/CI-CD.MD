# CI/CD

The project has one long-lived source branch, `main`, and two workflows:
**CI** and **Promotion**.

## CI: Build a Release

CI runs on pull requests to main, pushes to main and manual dispatch.
It runs Python tests/lint and renders the Helm chart for all environments.

After checks pass on main, changes under `app/`, `tests/`, `helm/webapp/` or
`.github/workflows/ci.yaml` also build an image. Markdown-only changes and
promotion PRs do not rebuild it. A manual CI run on main always builds.

The build starts the container and checks `/health`, then publishes the image
to Docker Hub. Its tag contains the source SHA, CI run ID and attempt.
A `release.json` artifact records the source revision and image digest.
Artifacts are retained for 90 days.

Required settings: repository variable `DOCKERHUB_USERNAME`, Actions secret
`DOCKERHUB_TOKEN`, and permission for Actions to create PRs. Promotion currently
allows the image repository `almogbcr/flask-app`.

## Promotion: Choose an Environment

Open **Actions -> Promotion -> Run workflow**, select `main` and an environment.
There is no run ID to look up or enter.

| Target | Selected release |
|---|---|
| Development | Latest successful CI run with an available release artifact |
| Staging | Release currently recorded in Development on main |
| Production | Release currently recorded in Staging on main |

The workflow uses Bash, `gh` and `jq`; there is no external selection script.
For Development it searches the latest 100 successful main CI runs, skipping
runs without a release artifact. If none qualifies, run CI manually on main.

The workflow opens a PR changing only the selected Application. The PR and
run summary show the version (short commit SHA), image tag and digest.
Review the version, wait for required checks, then merge the PR. Argo CD applies
the selected release. Running Promotion alone does not deploy it.

After checking the environment, repeat for the next one. The image is reused
without rebuilding.

## Checks Kept in the Workflow

* The source is a successful main CI run, including its exact run attempt.
* Release metadata matches that run and the allowed image repository.
* The digest exists in the registry.
* Staging/Production match the preceding environment's source commit and image.

Each Application pins its chart/configuration commit and image digest together.
Two annotations record the CI run ID and attempt for the next promotion.
If the previous environment has no record, promote it with this workflow first.

The order check reads Git, not live cluster health. Verify Argo CD sync/health
and the application before promoting further. Required checks and PR rules
protect all of main. This solo project requires manual merge but no independent
reviewer approval. Root Applications follow main; control-file edits therefore
remain administrative changes that must be reviewed.

## Rollback

Open a PR restoring the affected Application's previous source revision, image
repository/digest and CI annotations together. Review and merge it, then verify
the restored application. Keep the source commits and registry images available.

Rollback uses Git history directly; it does not need the forward-promotion
workflow or an unexpired CI artifact. It does not undo external data changes.
