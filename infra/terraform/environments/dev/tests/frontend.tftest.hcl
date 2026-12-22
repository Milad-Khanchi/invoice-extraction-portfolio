mock_provider "google" {}

run "private_static_frontend" {
  command = plan

  override_resource {
    target          = google_service_account.runtime["frontend"]
    override_during = plan
    values = {
      email  = "invoice-frontend@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-frontend@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  assert {
    condition = (
      !google_cloud_run_v2_service.frontend.invoker_iam_disabled &&
      google_cloud_run_v2_service.frontend.location == "us-central1" &&
      google_cloud_run_v2_service.frontend.template[0].service_account == "invoice-frontend@example-invoice-dev.iam.gserviceaccount.com" &&
      google_cloud_run_v2_service.frontend.template[0].scaling[0].min_instance_count == 0 &&
      google_cloud_run_v2_service.frontend.template[0].scaling[0].max_instance_count == 1 &&
      one(google_cloud_run_v2_service.frontend.template[0].containers).image == "us-central1-docker.pkg.dev/example-invoice-dev/invoice-services/frontend@sha256:1111111111111111111111111111111111111111111111111111111111111111" &&
      one(one(google_cloud_run_v2_service.frontend.template[0].containers).ports).container_port == 8080
    )
    error_message = "Keep the promoted frontend on port 8080 behind IAM with its own identity and bounded scaling."
  }
}
