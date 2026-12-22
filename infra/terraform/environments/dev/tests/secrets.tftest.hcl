mock_provider "google" {}

run "backend_secret_access" {
  command = plan

  override_resource {
    target          = google_service_account.runtime["backend"]
    override_during = plan
    values = {
      email  = "invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  assert {
    condition = (
      google_project_service.secrets.service == "secretmanager.googleapis.com" &&
      google_project_service.secrets.project == "example-invoice-dev" &&
      toset(keys(google_secret_manager_secret.backend)) == toset([
        "OPENROUTER_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"
      ]) &&
      alltrue([for name, secret in google_secret_manager_secret.backend :
        secret.project == "example-invoice-dev" && secret.secret_id == name &&
        one(one(one(secret.replication).user_managed).replicas).location == "us-central1"
      ])
    )
    error_message = "Keep the three application secrets in Iowa in the development project."
  }

  assert {
    condition = (
      keys(google_secret_manager_secret_iam_member.backend) == keys(google_secret_manager_secret.backend) &&
      alltrue([for name, grant in google_secret_manager_secret_iam_member.backend :
        grant.project == "example-invoice-dev" && grant.secret_id == name &&
        grant.role == "roles/secretmanager.secretAccessor" &&
        grant.member == "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
      ])
    )
    error_message = "Grant the backend runtime identity read access separately on each secret."
  }
}

run "database_credentials_are_separate" {
  command = plan

  override_resource {
    target          = google_service_account.runtime["backend"]
    override_during = plan
    values = {
      email  = "invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  override_resource {
    target          = google_service_account.migrator
    override_during = plan
    values = {
      email  = "invoice-migrator@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-migrator@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  assert {
    condition = (
      google_service_account.migrator.account_id == "invoice-migrator" &&
      google_service_account.migrator.project == "example-invoice-dev" &&
      toset(keys(google_secret_manager_secret.database)) == toset(["DATABASE_URL", "MIGRATION_DATABASE_URL"]) &&
      alltrue([for name, secret in google_secret_manager_secret.database :
        secret.project == "example-invoice-dev" && secret.secret_id == name &&
        one(one(one(secret.replication).user_managed).replicas).location == "us-central1"
      ])
    )
    error_message = "Keep both database secrets and the migration identity in the development project with Iowa replication."
  }

  assert {
    condition = (
      keys(google_secret_manager_secret_iam_member.database) == keys(google_secret_manager_secret.database) &&
      alltrue([for name, grant in google_secret_manager_secret_iam_member.database :
        grant.project == "example-invoice-dev" && grant.secret_id == name &&
        grant.role == "roles/secretmanager.secretAccessor"
      ]) &&
      google_secret_manager_secret_iam_member.database["DATABASE_URL"].member == "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com" &&
      google_secret_manager_secret_iam_member.database["MIGRATION_DATABASE_URL"].member == "serviceAccount:invoice-migrator@example-invoice-dev.iam.gserviceaccount.com"
    )
    error_message = "Grant each database URL only to its intended workload."
  }
}
