# Argo CD

## Overview

Argo CD is a GitOps tool that manages application deployments
by synchronizing the configuration from Git to Kubernetes.

In our project, Argo CD deploys the application using
a Helm Chart with separate values files for each environment.

## App of Apps Architecture

We use the App of Apps approach, where a parent application
manages multiple child applications.

Each EKS cluster has its own root application.

- DEV Cluster - Manages Development and Staging applications.
- PROD Cluster - Manages the Production application.

## Repository Access

Argo CD reads the public GitHub repository over HTTPS.

## Application Configuration

Each application tracks a full Git commit SHA containing its Helm chart
and environment configuration. Its image repository and digest are supplied
as Helm parameters in the Application manifest.

| Environment | Git Revision | Values File | Namespace |
|-------------|--------------|-------------|-----------|
| Development | Pinned commit SHA | values-dev.yaml | dev |
| Staging | Pinned commit SHA | values-staging.yaml | staging |
| Production | Pinned commit SHA | values-prod.yaml | production |

Root Applications track main and synchronize the child Application manifests.
Promotion automatically opens a DEV Pull Request after a successful main CI
build and auto-merges it after required checks pass. Staging and Production
promotions and PR merges remain manual. Each PR updates the selected child's
revision and image parameters. Chart and configuration changes on main reach
an environment only after its pinned revision is updated.

Each promoted Application records the CI run ID and attempt in
`release.infra-deploy/ci-run-id` and `release.infra-deploy/ci-run-attempt`
annotations. These let Staging select the current DEV release and Production
select the current Staging release without requiring manual run ID lookup.

Root and child Application manifests are administrative configuration:
changes to them can change what is deployed. Protect these paths and main
through repository review rules. All Applications currently use the default
Argo CD project; separate project restrictions are not implemented.

Automatic synchronization is enabled in all environments.

Self-heal is enabled to restore the desired configuration
if manual changes are made inside Kubernetes.

Namespaces are created automatically by Argo CD.

ALB Pod Readiness Gates are enabled using namespace labels
to improve application availability during rolling updates.

## Access Control

Each cluster's `helm-values.yaml` defines a local Argo CD `developer` account
and its permissions. On DEV it can view and sync `webapp-dev`, and view
`webapp-staging`. On PROD it can only view `webapp-production`. It cannot
update Application definitions or synchronize the root Applications through
these policies. Local account credentials must be managed by an administrator;
the account declaration alone does not configure a password or external SSO.

Kubernetes RBAC is separate: the chart binds the `developers` group to a
namespace Role. It grants workload/log visibility, permits Pod deletion only
in DEV, and does not grant Secret reads. Terraform creates a developer IAM
role and EKS access entry for each cluster, mapping that role to `developers`.
Users must authenticate through the intended role; the RoleBinding alone
does not create users or grant AWS role-assumption permission. See the
[verification guide](../tests/README.md).


## Management Access

Argo CD has no management Ingress configured. Access requires Kubernetes
API connectivity and appropriate permissions. For browser access from the
administrator's machine:

```bash
kubectl --context dev-eks -n argocd port-forward svc/argocd-server 8080:443 --address 127.0.0.1
```

Open `https://localhost:8080`. Use `prod-eks` for the production cluster.
Keep the command running during the session. The default server certificate
may produce a browser warning. No public management endpoint is created.

## Rollback

Open a PR restoring the affected Application's previous `targetRevision`,
`app.image.imageRepo`, `app.image.imageDigest` and CI run annotations together.
Merge it after review; automated synchronization applies the previous release.

Keep the referenced Git commit and image digest available. Database or
external-service changes, if introduced later, require their own rollback
strategy.
