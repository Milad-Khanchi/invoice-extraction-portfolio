# GCP development infrastructure

The development configuration defines private Cloud Run services for the frontend, backend and demo gateway, an Artifact Registry repository, service identities, a private originals bucket, Secret Manager entries and database networking in us-central1.

## Validate locally

Use Terraform 1.15 or later in the 1.x series. From the repository root run the following commands. The tests use a mocked Google provider and fictional image digests.

```sh
cd infra/terraform/environments/dev
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test -var-file=tests/example.tfvars
```

## Adapt to your project

Copy `tests/example.tfvars` to an ignored `terraform.tfvars`. Supply your GCP project ID, the numeric GitHub owner and repository IDs, the owner/repository name and the actual SHA-256 digests for both images. Image references use the invoice-services repository in us-central1. The federation condition requires a manually dispatched promotion workflow on main in a private repository.

For a live deployment, enable billing and the Storage API, configure Google application credentials and provision the registry before publishing the images. The configuration manages the private network prerequisites. Provision PostgreSQL separately, prepare its roles and database, and supply version 1 of each required secret outside Terraform before starting workloads. The default tracing mode uses the US Langfuse endpoint and requires its two keys. Set `langfuse_mode = "off"` to omit tracing. Review the plan against your own project before applying.

Keep credentials, live variable files, state and saved plans in private storage. Use the conventional filename `tfplan` or a `.tfplan` extension for a local saved plan.
