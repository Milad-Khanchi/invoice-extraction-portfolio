# Keep schema privileges separate from the request-serving identity.
resource "google_service_account" "migrator" {
  project      = local.project
  account_id   = "invoice-migrator"
  display_name = "Invoice schema migrations"

  depends_on = [google_project_service.federation["iam.googleapis.com"]]
}

# Values are seeded outside Terraform. Each workload reads only its own URL.
resource "google_secret_manager_secret" "database" {
  for_each = toset(["DATABASE_URL", "MIGRATION_DATABASE_URL"])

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

resource "google_secret_manager_secret_iam_member" "database" {
  for_each = {
    DATABASE_URL           = google_service_account.runtime["backend"].member
    MIGRATION_DATABASE_URL = google_service_account.migrator.member
  }

  project   = local.project
  secret_id = google_secret_manager_secret.database[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = each.value
}
