mock_provider "google" {}

run "separate_cloud_run_identities" {
  command = plan

  assert {
    condition = (
      google_project_service.run.project == "example-invoice-dev" &&
      google_project_service.run.service == "run.googleapis.com" &&
      !google_project_service.run.disable_on_destroy
    )
    error_message = "Keep the Cloud Run API scoped to development and enabled on teardown."
  }

  assert {
    condition = (
      length(google_service_account.runtime) == 2 &&
      google_service_account.runtime["backend"].account_id == "invoice-backend" &&
      google_service_account.runtime["frontend"].account_id == "invoice-frontend" &&
      alltrue([for account in google_service_account.runtime : account.project == "example-invoice-dev"])
    )
    error_message = "Use separate frontend and backend accounts in the development project."
  }
}
