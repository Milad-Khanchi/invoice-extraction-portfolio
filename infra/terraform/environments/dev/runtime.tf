resource "google_project_service" "run" {
  project            = local.project
  service            = "run.googleapis.com"
  disable_on_destroy = false
}

# Runtime identities are separate from the GitHub image publisher.
resource "google_service_account" "runtime" {
  for_each = toset(["backend", "frontend"])

  project      = local.project
  account_id   = "invoice-${each.key}"
  display_name = "Invoice ${each.key} runtime"

  depends_on = [google_project_service.federation["iam.googleapis.com"]]
}
