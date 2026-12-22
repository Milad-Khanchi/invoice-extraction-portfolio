# Workstation forwarding handles /v1 and /health during the private preview.
resource "google_cloud_run_v2_service" "frontend" {
  project              = local.project
  name                 = "invoice-frontend"
  location             = local.region
  deletion_protection  = false
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false

  template {
    service_account                  = google_service_account.runtime["frontend"].email
    max_instance_request_concurrency = 8
    timeout                          = "60s"

    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }

    containers {
      image = "${local.region}-docker.pkg.dev/${local.project}/invoice-services/frontend@sha256:${var.frontend_digest}"

      ports {
        container_port = 8080
      }

      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }

      startup_probe {
        http_get {
          path = "/"
          port = 8080
        }
        timeout_seconds   = 3
        period_seconds    = 5
        failure_threshold = 12
      }
    }
  }

  depends_on = [google_project_service.run]
}
