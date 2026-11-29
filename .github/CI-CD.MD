# CI/CD

The project has one long-lived source branch, `main`, and two workflows:
**CI** and **Promotion**.

## Daily Use

1. Start a temporary feature branch from current main and make your changes.
2. Commit and push the branch. On GitHub, select **Compare & pull request**
   and create a PR to main. This first PR is not created automatically.
3. Wait for `tests` and `helm`, then select **Squash and merge**.
4. For a release change, CI builds the image and DEV updates automatically.
   Check DEV in Argo CD and verify the application.
5. To release further, run **Actions -> Promotion -> Run workflow**, select
   Staging or Production and manually merge the resulting PR after checks.

GitHub can remove merged remote branches with **Settings -> General ->
Pull Requests -> Automatically delete head branches**. Local branches are
separate. For the next change, create a fresh branch from updated main rather
than continuing an old squash-merged branch; this avoids duplicate history
and unnecessary merge conflicts.

## CI: Build a Release

CI runs on pull requests to main, pushes to main and manual dispatch.
Each job runs only for files it actually checks:

| Changed files | Python tests/lint | Helm lint/render |
|---|---|---|
| `app/**`, `tests/**` (except Markdown) | Run | Skip |
| `scripts/select-release.py` | Run (imported by tests) | Skip |
| `.github/workflows/promotion.yaml` | Run (workflow scripts are tested) | Skip |
| `helm/webapp/**` (except Markdown) | Skip | Run |
| `.github/workflows/ci.yaml` | Run | Run |
| Markdown, Terraform, Terragrunt, Argo CD manifests, shell scripts, `.gitignore` | Skip | Skip |
| Manual CI dispatch | Run | Run |

Skipped jobs do not install tools or run tests. Their existing required-check
names remain unchanged, so main protection does not wait indefinitely for a
missing status. Change detection still runs; if it fails, required jobs fail.
This is a scope map for Python and application Helm checks, not a claim that
Terraform, shell scripts or Argo CD manifests have their own CI validators.

Image building can proceed when an unrelated check is skipped, but never
when a required relevant check fails. The release build filters below remain
unchanged.

After checks pass on main, changes under `app/`, `tests/`, `helm/webapp/` or
`.github/workflows/ci.yaml` also build an image. Markdown-only changes and
promotion PRs do not rebuild it. A manual CI run on main always builds.

The build starts the container and checks `/health`, then publishes the image
to Docker Hub. Its tag contains the source SHA, CI run ID and attempt.
A `release.json` artifact records the source revision and image digest.
Artifacts are retained for 90 days.

Required settings: repository variable `DOCKERHUB_USERNAME`, Actions secrets
`DOCKERHUB_TOKEN` and `PROMOTION_TOKEN`, and repository auto-merge enabled.
Promotion currently allows the image repository `almogbcr/flask-app`.

## Promotion: DEV Automatically, Staging and Production Manually

After a successful main CI build, Promotion automatically opens a DEV PR
using that exact CI run and attempt. It enables auto-merge for this PR:
when the required checks pass, GitHub merges it and Argo CD updates DEV.
No manual DEV promotion, workflow approval or PR merge is needed.
A CI run without a release artifact (including promotion-only changes) is
skipped, preventing a loop. A manual CI build on main also opens a DEV PR.

For Staging or Production, open **Actions -> Promotion -> Run workflow**,
select `main` and the target environment. There is no run ID to enter.

| Target | Trigger | Selected release |
|---|---|---|
| Development | Successful main CI build | Release from that exact CI run |
| Staging | Manual Promotion | Release currently recorded in Development on main |
| Production | Manual Promotion | Release currently recorded in Staging on main |

The workflow uses Bash, `gh` and `jq`; there is no external selection script.

The workflow opens a PR changing only the selected Application. The PR and
run summary show the version (short commit SHA), image tag and digest.
DEV PRs merge automatically after required checks pass. For Staging and
Production, review the version, wait for checks, then merge manually.
Argo CD applies the selected release only after its PR is merged.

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
protect all of main. This solo project requires manual merge for Staging and
Production but no independent reviewer approval. DEV uses auto-merge after
required checks pass. Root Applications follow main; control-file edits
therefore remain administrative changes that must be reviewed.

## One-Time GitHub Settings

1. Under **Settings -> General -> Pull Requests**, enable **Allow auto-merge**.
2. Create a fine-grained personal access token owned by a user with write
   access, limited to this repository. Grant **Contents: Read and write**
   and **Pull requests: Read and write**. Set an expiration date.
3. Add it as the repository Actions secret `PROMOTION_TOKEN` under
   **Settings -> Secrets and variables -> Actions**. Never put the token
   in Git or documentation. Renew this secret when the token expires.

The token creates promotion branches and PRs so their normal PR checks run
without the manual approval required for PRs created with `GITHUB_TOKEN`.
Only DEV PRs receive auto-merge. Staging and Production still require manual
merge. The token has no ruleset bypass; required checks still apply.
A missing token or disabled auto-merge produces a clear workflow error.

Keep the main ruleset enabled with pull requests required, `tests` and `helm`
as required GitHub Actions checks, branches up to date before merge, and
force pushes and branch deletion blocked. No bypass actor is needed.
This solo assignment uses zero required approving reviews. Raising this count
would also require reviewer approval for DEV, because the ruleset covers main.
Keep default workflow permissions read-only.

If main advances while a promotion PR is open, GitHub may require its branch
to be updated before checks can pass and auto-merge can complete. Resolve
any conflict and rerun checks; never bypass the ruleset.

Official references: [GitHub token workflow behavior](https://docs.github.com/en/actions/concepts/security/github_token),
[auto-merge settings](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-auto-merge-for-pull-requests-in-your-repository).

## Rollback

Open a PR restoring the affected Application's previous source revision, image
repository/digest and CI annotations together. Review and merge it, then verify
the restored application. Keep the source commits and registry images available.

Rollback uses Git history directly; it does not need the forward-promotion
workflow or an unexpired CI artifact. It does not undo external data changes.
