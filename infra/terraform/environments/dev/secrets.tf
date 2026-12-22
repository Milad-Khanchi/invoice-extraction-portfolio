resource "google_project_service" "secrets" {
  project            = local.project
  service            = "secretmanager.googleapis.com"
  disable_on_destroy = false
}

# Manage metadata only. Add values as versions outside Terraform.
resource "google_secret_manager_secret" "backend" {
  for_each = toset(["OPENROUTER_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"])

  project   = local.project
  secret_id = each.key

  replication {
    user_managed {
      replicas {
        location = local.region
      }
    }
  }

  depends_on = [google_project_service.secrets]
}

resource "google_secret_manager_secret_iam_member" "backend" {
  for_each = google_secret_manager_secret.backend

  project   = each.value.project
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.runtime["backend"].member
}
