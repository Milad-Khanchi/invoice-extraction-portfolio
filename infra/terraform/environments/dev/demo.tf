# The operator temporarily opens only this gateway. Normal applies restore private mode.
resource "google_service_account" "demo" {
  project      = local.project
  account_id   = "invoice-demo"
  display_name = "Temporary demo access to the invoice services"
  depends_on   = [google_project_service.run]
}

resource "google_cloud_run_v2_service_iam_member" "demo" {
  for_each = {
    frontend = google_cloud_run_v2_service.frontend.name
    backend  = google_cloud_run_v2_service.backend.name
  }
  project  = local.project
  location = local.region
  name     = each.value
  role     = "roles/run.invoker"
  member   = google_service_account.demo.member
}

resource "google_cloud_run_v2_service" "demo" {
  project              = local.project
  location             = local.region
  name                 = "invoice-demo"
  invoker_iam_disabled = false
  deletion_protection  = false
  ingress              = "INGRESS_TRAFFIC_ALL"

  # Both demo commands stamp CLI metadata. Keep IAM and all window settings managed.
  lifecycle {
    ignore_changes = [client, client_version]
  }

  template {
    service_account                  = google_service_account.demo.email
    timeout                          = "330s"
    max_instance_request_concurrency = 4
    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }
    containers {
      image   = google_cloud_run_v2_service.backend.template[0].containers[0].image
      command = ["python"]
      args    = ["-c", file("${path.module}/../../../../scripts/demo_gateway.py")]
      ports { container_port = 8080 }
      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }
      env {
        name  = "FRONTEND_URL"
        value = google_cloud_run_v2_service.frontend.uri
      }
      env {
        name  = "BACKEND_URL"
        value = google_cloud_run_v2_service.backend.uri
      }
    }
  }
  depends_on = [google_cloud_run_v2_service_iam_member.demo]
}
