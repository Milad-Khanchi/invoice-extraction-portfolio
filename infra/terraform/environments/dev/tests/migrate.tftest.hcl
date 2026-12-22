mock_provider "google" {}

run "private_migration_job" {
  command = plan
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
      google_cloud_run_v2_job.migrate.template[0].task_count == 1 &&
      google_cloud_run_v2_job.migrate.template[0].template[0].max_retries == 0 &&
      google_cloud_run_v2_job.migrate.template[0].template[0].service_account == "invoice-migrator@example-invoice-dev.iam.gserviceaccount.com" &&
      google_cloud_run_v2_job.migrate.template[0].template[0].vpc_access[0].egress == "PRIVATE_RANGES_ONLY" &&
      one(google_cloud_run_v2_job.migrate.template[0].template[0].vpc_access[0].network_interfaces).subnetwork == "invoice-run"
    )
    error_message = "Run a single migration task inside the invoice subnet with the migration account."
  }
  assert {
    condition = alltrue([for container in google_cloud_run_v2_job.migrate.template[0].template[0].containers :
      container.image == google_cloud_run_v2_service.backend.template[0].containers[0].image &&
      one(container.env).name == "DATABASE_URL" &&
      one(container.env).value_source[0].secret_key_ref[0].secret == "MIGRATION_DATABASE_URL" &&
      one(container.env).value_source[0].secret_key_ref[0].version == "1"
    ])
    error_message = "Use the deployed image and only the pinned migration URL."
  }
}
