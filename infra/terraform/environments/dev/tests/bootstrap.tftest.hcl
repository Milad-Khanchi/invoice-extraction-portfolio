mock_provider "google" {}

run "bootstrap_off_by_default" {
  command = plan
  variables {
    bootstrap_phase = "off"
  }
  assert {
    condition = (
      length(google_cloud_run_v2_job.bootstrap) == 0 &&
      length(google_service_account.bootstrap) == 0 &&
      length(google_secret_manager_secret.bootstrap) == 0 &&
      length(google_secret_manager_secret_iam_member.bootstrap) == 0
    )
    error_message = "No temporary access should remain when setup is off."
  }
}

run "temporary_database_setup" {
  command = plan
  variables {
    bootstrap_phase = "prepare"
  }
  override_resource {
    target          = google_service_account.bootstrap[0]
    override_during = plan
    values = {
      member = "serviceAccount:invoice-bootstrap@example-invoice-dev.iam.gserviceaccount.com"
    }
  }
  assert {
    condition = (
      length(google_cloud_run_v2_job.bootstrap) == 0 &&
      one(google_service_account.bootstrap).account_id == "invoice-bootstrap" &&
      one(one(one(one(google_secret_manager_secret.bootstrap).replication).user_managed).replicas).location == "us-central1" &&
      toset(keys(google_secret_manager_secret_iam_member.bootstrap)) == toset([
        "DATABASE_URL", "MIGRATION_DATABASE_URL", "SQL_BOOTSTRAP_PASSWORD"
      ]) &&
      alltrue([for name, grant in google_secret_manager_secret_iam_member.bootstrap :
        grant.project == "example-invoice-dev" && grant.secret_id == name &&
        grant.role == "roles/secretmanager.secretAccessor" &&
        grant.member == "serviceAccount:invoice-bootstrap@example-invoice-dev.iam.gserviceaccount.com"
      ])
    )
    error_message = "Scope the temporary identity to the three setup secrets."
  }
}

run "single_private_setup_task" {
  command = plan
  variables {
    bootstrap_phase = "run"
  }
  override_resource {
    target          = google_service_account.bootstrap[0]
    override_during = plan
    values = {
      email  = "invoice-bootstrap@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-bootstrap@example-invoice-dev.iam.gserviceaccount.com"
    }
  }
  assert {
    condition = (
      google_cloud_run_v2_job.bootstrap[0].template[0].task_count == 1 &&
      google_cloud_run_v2_job.bootstrap[0].template[0].template[0].max_retries == 0 &&
      google_cloud_run_v2_job.bootstrap[0].template[0].template[0].service_account == "invoice-bootstrap@example-invoice-dev.iam.gserviceaccount.com" &&
      google_cloud_run_v2_job.bootstrap[0].template[0].template[0].vpc_access[0].egress == "PRIVATE_RANGES_ONLY" &&
      length(google_cloud_run_v2_job.bootstrap[0].template[0].template[0].containers[0].env) == 3
    )
    error_message = "Run setup once with private routing and the dedicated identity."
  }
}
