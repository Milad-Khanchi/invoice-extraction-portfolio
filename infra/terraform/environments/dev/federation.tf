# Prepare the Google APIs separately from GitHub trust and registry permissions.
resource "google_project_service" "federation" {
  for_each = toset([
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
  ])

  project            = local.project
  service            = each.key
  disable_on_destroy = false
}

resource "google_iam_workload_identity_pool" "promotion" {
  project                   = local.project
  workload_identity_pool_id = "invoice-promotion"
  display_name              = "Invoice image promotion"

  depends_on = [google_project_service.federation]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = local.project
  workload_identity_pool_id          = google_iam_workload_identity_pool.promotion.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  display_name                       = "GitHub Actions promotion"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }

  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
  }

  attribute_condition = join(" && ", [
    "assertion.repository_owner_id == '${var.github_owner_id}'",
    "assertion.repository_id == '${var.github_repository_id}'",
    "assertion.repository_visibility == 'private'",
    "assertion.ref == 'refs/heads/main'",
    "assertion.event_name == 'workflow_dispatch'",
    "assertion.workflow_ref == '${var.github_repository}/.github/workflows/promote.yml@refs/heads/main'",
  ])
}

# Keep the pool dedicated to this provider. Attribute grants span the whole pool.
resource "google_artifact_registry_repository_iam_member" "promotion" {
  project    = google_artifact_registry_repository.images.project
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.writer"
  member     = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.promotion.name}/attribute.repository_id/${var.github_repository_id}"

  depends_on = [google_iam_workload_identity_pool_provider.github]
}
