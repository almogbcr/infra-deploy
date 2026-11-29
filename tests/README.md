# Tests and Verification

Run commands from the repository root. Local tests do not provision AWS
resources. Cluster checks require valid AWS credentials and EKS API access.

## Local Tests

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r app/requirements.txt pytest ruff
.venv/bin/python -m pytest -q tests/
.venv/bin/ruff check --select F --ignore F401 app/ tests/
git diff --check
```

The suite covers Flask responses, release selection, metadata validation,
artifact availability and DEV auto-merge commands with a fake GitHub CLI.
It does not replace a real GitHub Actions and Kubernetes deployment test.

Validate the chart using a rendering-only digest:

```bash
for environment in dev staging prod; do
  namespace="$environment"
  [ "$environment" != prod ] || namespace=production
  helm lint helm/webapp -f "helm/webapp/values-$environment.yaml" \
    --set-string app.image.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
  helm template webapp helm/webapp --namespace "$namespace" \
    -f "helm/webapp/values-$environment.yaml" \
    --set-string app.image.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
    > "/tmp/webapp-$environment.yaml"
done
```

Expected: lint/render succeed and rendered manifests include Deployment,
Service, Ingress, ConfigMap and ExternalSecret. This fixture digest is not
an actual image and must not be deployed.

## Cluster and Argo CD Health

```bash
aws sts get-caller-identity
kubectl --context dev-eks get nodes
kubectl --context prod-eks get nodes
kubectl --context dev-eks -n argocd get applications
kubectl --context prod-eks -n argocd get applications
kubectl --context dev-eks -n dev rollout status deployment/webapp --timeout=180s
kubectl --context dev-eks -n staging rollout status deployment/webapp --timeout=180s
kubectl --context prod-eks -n production rollout status deployment/webapp --timeout=180s
```

Expected: nodes are Ready, rollouts complete, and all three child Applications
are Synced and Healthy. Also compare each child's `spec.source.targetRevision`
with `status.sync.revision`; Healthy alone does not prove a new release arrived.
Argo CD polls Git, so a merged change may take a few minutes to be observed.

## Secrets, Quotas and NetworkPolicy

```bash
for namespace in dev staging production; do
  context=dev-eks
  [ "$namespace" != production ] || context=prod-eks
  kubectl --context "$context" -n "$namespace" get secretstore,externalsecret
  kubectl --context "$context" -n "$namespace" get secret webapp-secret \
    -o custom-columns=NAME:.metadata.name,TYPE:.type
  kubectl --context "$context" -n "$namespace" get resourcequota,networkpolicy
done
```

Expected: each SecretStore and ExternalSecret is Ready, `webapp-secret`
exists, and quotas/policies are present. These commands do not print secret
values. Listing a NetworkPolicy proves its presence, not traffic enforcement.
If ESO fails, inspect its status/events and Pod Identity permissions without
dumping the Kubernetes Secret or AWS secret value.

An administrator with impersonation permission can verify the developer role:

```bash
kubectl --context dev-eks -n dev auth can-i delete pods --as=rbac-check --as-group=developers
kubectl --context dev-eks -n staging auth can-i delete pods --as=rbac-check --as-group=developers
kubectl --context prod-eks -n production auth can-i delete pods --as=rbac-check --as-group=developers
kubectl --context dev-eks -n dev auth can-i get secrets --as=rbac-check --as-group=developers
```

Expected responses in order: yes, no, no, no. A `no` response exits nonzero.
Repeat the secret-read check in Staging and Production; both should deny it.

## Application Smoke Test

DEV and Staging ALBs are internal. Test their Ingress from a host with a
network path into the VPC. Get the DNS name using:

```bash
kubectl --context dev-eks -n dev get ingress
kubectl --context dev-eks -n staging get ingress
kubectl --context prod-eks -n production get ingress
```

From a suitable client, request `http://<ALB-DNS>/health`, `/` and `/version`.
Expected: HTTP 200, healthy status, the intended environment and release.

For a simple DEV application check, after rollout completes, run:

```bash
kubectl --context dev-eks -n dev port-forward service/webapp 15050:5050 --address 127.0.0.1
```

In another terminal:

```bash
curl --fail http://127.0.0.1:15050/health
curl --fail http://127.0.0.1:15050/
curl --fail http://127.0.0.1:15050/version
```

Stop port-forward with Ctrl+C. This checks the Service/application path;
it does not validate ALB routing or NetworkPolicy enforcement. A rollout can
replace the forwarded Pod; reconnect if the port-forward disconnects.

## End-to-End Promotion Test

1. Create a feature branch from current main, change the demo `/version`
   response in `app/app.py`, commit and push it. Open a PR to main.
2. Wait for `tests` and `helm`, then squash-merge the code PR. Opening this
   first PR is manual; a push alone does not create it.
3. Observe the successful main CI build and published release artifact.
4. Observe a DEV promotion PR created and auto-merged after checks pass.
   Do not manually merge that PR during this test.
5. Confirm DEV is Synced/Healthy at the code merge SHA. Compare its Deployment
   image digest with `release.json`, then check `/version`.
6. Confirm Staging and Production revisions did not change. CI on the merged
   DEV pointer must skip image building, and no additional DEV PR should appear.
7. When intentionally testing the full promotion chain, manually run Promotion
   for Staging, merge its PR and check health. Repeat for Production only when
   a production release is intended. The same source SHA and digest must be
   carried forward without rebuilding.

The real DEV test completed on 2026-11-29: [code PR #51](https://github.com/almogbcr/infra-deploy/pull/51)
was merged, main CI built the release, and DEV promotion ran automatically.
Argo CD became Synced/Healthy at `754e624d54ec96e0670031c62024d827fb5151b1`,
and `/version` returned `6`. Staging and Production remained at
`c456fe3f596391107bd344640b8c32f8746275b0`. This is a recorded test result,
not a statement that every later commit or full deployment/cleanup is tested.

## Rollback and Cleanup

Use the [Git rollback instructions](../.github/CI-CD.MD#rollback) to restore
the complete release pointer and verify health again. Do not move main
backward or change only the image while keeping a different chart revision.

Follow [cleanup instructions](../scripts/script.md#destroy) when intentionally
removing both clusters. `verify-cleanup.sh` is a read-only AWS inventory check,
but assumes a cleanup context: running it while the environment exists should
report resources. Do not destroy infrastructure just to validate documentation.
