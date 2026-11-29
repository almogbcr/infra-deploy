# Infrastructure Deployment - DevOps Assignment

## Overview

DevOps technical assignment - build and deploy Flask application while using modern tools and IaC

### Application

Flask application that runs on port 5050.

App has three endpoints:
 
* /         - Returns the application message, environment, and log level.
* /health   - returns a health status with HTTP 200.
* /version  - returns the version of the app
 
## Technology Stack

* **Python / Flask** - Application development.
* **Gunicorn** - WSGI application server.
* **Docker** - Application containerization.
* **Docker Hub** - Container image registry.
* **GitHub Actions** - CI/CD automation and image promotion.
* **Ruff** - Python code linting.
* **Pytest** - Automated application testing.
* **Kubernetes / Amazon EKS** - Container orchestration.
* **Helm** - Kubernetes application packaging and configuration.
* **Argo CD** - GitOps-based continuous delivery.
* **Terraform** - Infrastructure provisioning using IaC.
* **Terragrunt** - Terraform configuration and dependency management.
* **AWS VPC** - Cloud networking and environment isolation.
* **AWS IAM** - Identity and access management.
* **AWS Load Balancer Controller** - Application ingress and traffic routing.
* **AWS Secrets Manager** - Secure storage of application secrets.
* **External Secrets Operator** - Synchronization of AWS secrets into Kubernetes.
* **Amazon S3** - Remote state storage and state locking.

## Architecture

The infrastructure consists of two isolated Amazon EKS clusters,
each deployed in a separate VPC.

* **DEV Cluster** - Hosts the Development and Staging environments
  in separate Kubernetes namespaces.
* **PROD Cluster** - Hosts the Production environment in a dedicated
  Kubernetes cluster.

This architecture provides infrastructure isolation between
production and non-production environments.

Each cluster uses Argo CD for GitOps-based deployments,
AWS Load Balancer Controller for application ingress, and
External Secrets Operator for secret management.

```mermaid
flowchart TD
    AWS[AWS Cloud - eu-north-1]
    AWS --> DEV[DEV VPC / EKS Cluster]
    AWS --> PROD[PROD VPC / EKS Cluster]
    DEV --> D[Development]
    DEV --> S[Staging]
    PROD --> P[Production]

    classDef cloud fill:#334155,color:#fff,stroke:#64748b
    classDef dev fill:#1d4ed8,color:#fff,stroke:#60a5fa
    classDef staging fill:#92400e,color:#fff,stroke:#f59e0b
    classDef prod fill:#166534,color:#fff,stroke:#4ade80

    class AWS cloud
    class DEV,D dev
    class S staging
    class PROD,P prod
```

## Infrastructure Sizing

The infrastructure uses demonstration sizing to limit resource usage.
EKS, load balancers, NAT gateways and other resources can incur charges;
account credits do not make the infrastructure inherently free.

| Cluster | Instance Type | Worker Nodes | vCPU per Node | RAM per Node |
|---------|---------------|--------------|---------------|--------------|
| DEV | m7i-flex.large | 1 | 2 | 8 GiB |
| PROD | c7i-flex.large | 2 | 2 | 4 GiB |

The DEV cluster uses a single worker node shared by
the Development and Staging environments to reduce costs.

The PROD cluster uses two worker nodes with subnets
in two Availability Zones to improve application availability
and reduce the impact of a single worker node failure.

During testing, the worker nodes were successfully
distributed across two Availability Zones.

The infrastructure is created for testing and validation
and destroyed when it is no longer needed to minimize costs.

## CI/CD

The project uses one long-lived source branch, `main`, and two workflows:

* **CI** - Runs Python checks for application/test changes and Helm checks
  for chart changes. Unrelated files skip those jobs after change detection.
  See the [file-to-check table](.github/CI-CD.MD#ci-build-a-release).
  Relevant changes on main, or a manual run on main, also build, smoke-test
  and publish an image to Docker Hub with release metadata.
* **Promotion** - A successful main CI build automatically opens a DEV Pull
  Request for that exact release and enables auto-merge after checks pass.
  DEV deploys without another manual action. Staging and Production are manually
  triggered: Staging uses the current DEV release, and Production uses the
  current Staging release. Each PR updates only the selected Argo CD
  Application. Staging and Production require manual merge.

A release combines a Git commit containing the Helm chart and configuration
with an immutable image digest. Promotion reuses that image across
Development, Staging and Production without rebuilding it.

Each environment tracks its own pinned Git commit. Root Applications track
main to pick up merged promotion changes. Editing Helm files on main alone
does not update an environment until its pinned revision is promoted.

Staging requires the same release to be recorded in Development first;
Production requires it in Staging first. Review and merge the promotion PR
after checking the previous environment's health. The workflow checks Git
configuration, not live cluster health. Required reviewer approval must be
enforced separately through GitHub repository rules.

See [CI/CD](.github/CI-CD.MD) for promotion and rollback instructions.

## Deployment

The infrastructure is provisioned using Terraform and Terragrunt.

### Prerequisites

Run commands from the repository root on a machine with:

* Git, Bash, curl, AWS CLI, Terraform, Terragrunt and kubectl.
* Terraform with S3 `use_lockfile` support and Terragrunt supporting
  `backend bootstrap` and `run --all`.
* AWS credentials with permission to provision the VPC, EKS, IAM, S3,
  Secrets Manager and related resources in `eu-north-1`.
* Network access to AWS APIs, GitHub, Helm repositories and Docker Hub.
* Helm, Docker, Python, pytest and Ruff for local application/chart tests.
* GitHub CLI (`gh`) if opening pull requests from the terminal.

The deployment scripts use the current AWS identity, configure region
`eu-north-1`, detect the machine's public IP for EKS API access, and derive
the state bucket name as `infra-deploy-state-<account-id>-eu-north-1`.
Review the account and the inputs under `terragrunt/dev` and `terragrunt/prod`
before running them. A changed public IP may require updating the EKS API
allowlist before Kubernetes commands work again.

### Set Up and Run

```bash
git clone https://github.com/almogbcr/infra-deploy.git
cd infra-deploy
aws sts get-caller-identity
bash scripts/deploy.sh
```

The deploy script creates both clusters and their add-ons after confirmation
with `DEPLOY`. It initializes missing demo secret values outside Terraform,
applies the root Applications and waits for the three child Applications.
It deploys the revisions already recorded in Git; it does not build an image.
The referenced Git commits and Docker Hub digests must remain available.

Set up the GitHub variables, secrets and auto-merge settings described in
[CI/CD](.github/CI-CD.MD#one-time-github-settings) before using the pipeline.
No AWS credentials are needed by the GitHub image/promotion workflows.

The deployment process includes:

* Provisioning AWS networking and EKS clusters.
* Installing Kubernetes add-ons.
* Setting up Argo CD and its applications.
* Deploying the application using GitOps.
* Verifying application availability.

Infrastructure cleanup is managed through Terragrunt,
followed by AWS resource verification.

Run [the verification checklist](tests/README.md) after deployment. Use
[the scripts guide](scripts/script.md) for cleanup; `destroy.sh` removes
both clusters and their application namespaces after `DESTROY` confirmation.

## Design Decisions and Demo Limitations

* Terraform modules are reused through Terragrunt. DEV and Staging share a
  cluster to reduce resource usage; Production has its own cluster and VPC.
* DEV and Staging use internal ALBs. HTTP access requires a network path into
  their VPC, or a temporary local port-forward for testing.
* Application secrets are read through ESO using EKS Pod Identity. Its IAM
  policy is limited to the secrets configured for that cluster. Terraform
  creates secret metadata, not secret values. The deploy script's initial
  values are predictable demo placeholders, not production credentials.
* DEV has one worker node and each VPC has one NAT gateway. Production uses
  two workers and two application replicas, but this is not a full HA setup.
  HPA, PodDisruptionBudget and automated application rollback are not configured.
* Application TLS is documented below but not enabled. Argo CD management
  access uses local HTTPS port-forwarding rather than a public Ingress.
* All Argo CD Applications use the default AppProject. Root Applications
  follow main, so administrative changes to roots or child definitions must
  be reviewed. Release pinning does not restrict an administrator's access.
* Forward promotion checks the preceding environment's Git release, not live
  health. Check the application before promoting to Staging or Production.
* Release metadata artifacts expire after 90 days, and `PROMOTION_TOKEN`
  needs renewal before its expiration. Keep source revisions and registry
  images for rollback. Secret environment-variable changes need a Pod restart.
* Cleanup retains the S3 state bucket. Application secrets have a zero-day
  deletion recovery window in this demo. Cleanup verification can also report
  unrelated resources in the AWS region.

## Assessment Coverage

| Requirement | Implementation and documentation |
|---|---|
| Modular Terraform/Terragrunt and two EKS clusters | [Terraform](terraform/terraform.md), [Terragrunt](terragrunt/terragrunt.md) |
| Argo CD, App of Apps and access control | [Argo CD](argocd/argo.md), cluster Helm values in `argocd/` |
| ALB routing and TLS strategy | [Helm](helm/webapp/helm.md#ingress-configuration), TLS strategy below |
| ESO and working ExternalSecret | [Helm](helm/webapp/helm.md#external-secrets), [verification](tests/README.md) |
| Namespace isolation, quotas, NetworkPolicy and RBAC | Environment values under `helm/webapp/`, [verification](tests/README.md) |
| Image test/build/publish and dev-to-production promotion | [CI/CD](.github/CI-CD.MD) |
| Generic chart and environment overrides | [Helm](helm/webapp/helm.md) |
| Git rollback and cleanup | [CI/CD rollback](.github/CI-CD.MD#rollback), [scripts](scripts/script.md) |


## TLS Strategy

The demo uses HTTP. For HTTPS, we would terminate TLS at the ALB using an
ACM certificate and redirect HTTP to HTTPS. The ALB would forward traffic
to the Pods over HTTP.

See [Helm](helm/webapp/helm.md#tls-termination-strategy) for the planned setup.

## Documentation

| Component | Documentation |
|-----------|---------------|
| Application & Docker | [README](app/README.MD) |
| GitHub Actions | [README](.github/CI-CD.MD) |
| Helm | [README](helm/webapp/helm.md) |
| Argo CD | [README](argocd/argo.md) |
| Terraform | [README](terraform/terraform.md) |
| Terragrunt | [README](terragrunt/terragrunt.md) |
| Deployment Scripts | [README](scripts/script.md) |
| Tests and Verification | [README](tests/README.md) |
