mock_provider "google" {}

run "account_disabled" {
  command = plan
  variables { account_phase = "off" }
  assert {
    condition     = length(google_secret_manager_secret.account) == 0 && length(google_secret_manager_secret_iam_member.account) == 0 && length(google_cloud_run_v2_job.account) == 0
    error_message = "No setup resources when account setup is off."
  }
}

run "prepare_only" {
  command = plan
  variables { account_phase = "prepare" }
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
      length(google_cloud_run_v2_job.account) == 0 &&
      one(google_secret_manager_secret_iam_member.account).secret_id == "FIRST_ACCOUNT" &&
      one(google_secret_manager_secret_iam_member.account).role == "roles/secretmanager.secretAccessor" &&
      one(google_secret_manager_secret_iam_member.account).member == "serviceAccount:invoice-migrator@example-invoice-dev.iam.gserviceaccount.com"
    )
    error_message = "Only the migrator needs access to the initial account secret."
  }
}

run "one_private_account_task" {
  command = plan
  variables { account_phase = "run" }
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
      one(google_cloud_run_v2_job.account).template[0].task_count == 1 &&
      alltrue([for task in one(google_cloud_run_v2_job.account).template[0].template :
        task.max_retries == 0 && task.service_account == "invoice-migrator@example-invoice-dev.iam.gserviceaccount.com" &&
        one(one(task.vpc_access).network_interfaces).subnetwork == "invoice-run" &&
        one(task.vpc_access).egress == "PRIVATE_RANGES_ONLY" &&
        one(task.containers).image == google_cloud_run_v2_service.backend.template[0].containers[0].image &&
        { for item in one(task.containers).env : item.name => item.value_source[0].secret_key_ref[0].secret } == {
          DATABASE_URL  = "MIGRATION_DATABASE_URL"
          FIRST_ACCOUNT = "FIRST_ACCOUNT"
        } && alltrue([for item in one(task.containers).env : item.value_source[0].secret_key_ref[0].version == "1"])
      ])
    )
    error_message = "Require one private setup task with pinned account and migration secrets."
  }
}
