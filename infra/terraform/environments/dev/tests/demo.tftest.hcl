mock_provider "google" {}

run "private_demo_gateway" {
  command = plan

  override_resource {
    target          = google_service_account.demo
    override_during = plan
    values = {
      email  = "invoice-demo@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-demo@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  assert {
    condition = (
      !google_cloud_run_v2_service.demo.invoker_iam_disabled &&
      !google_cloud_run_v2_service.backend.invoker_iam_disabled &&
      !google_cloud_run_v2_service.frontend.invoker_iam_disabled &&
      google_cloud_run_v2_service.demo.name == "invoice-demo" &&
      alltrue([for task in google_cloud_run_v2_service.demo.template :
        task.service_account == google_service_account.demo.email &&
        length(task.vpc_access) == 0 &&
        one(task.scaling).min_instance_count == 0 && one(task.scaling).max_instance_count == 1 &&
        one(task.containers).image == google_cloud_run_v2_service.backend.template[0].containers[0].image &&
        toset([for item in one(task.containers).env : item.name]) == toset(["FRONTEND_URL", "BACKEND_URL"]) &&
        alltrue([for item in one(task.containers).env : length(item.value_source) == 0])
      ])
    )
    error_message = "Keep demo closed by default with no secrets or VPC access."
  }

  assert {
    condition = (
      length(google_cloud_run_v2_service_iam_member.demo) == 2 &&
      alltrue([for key, grant in google_cloud_run_v2_service_iam_member.demo :
        grant.name == "invoice-${key}" && contains(["backend", "frontend"], key) &&
        grant.role == "roles/run.invoker" && grant.member == google_service_account.demo.member
      ])
    )
    error_message = "Only grant service-level invocation to the gateway identity."
  }
}
