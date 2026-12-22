variable "langfuse_mode" {
  type        = string
  default     = "metadata"
  description = "Use full only for approved development invoices across all workspaces."

  validation {
    condition     = contains(["off", "metadata", "full"], var.langfuse_mode)
    error_message = "Choose off, metadata or full for langfuse_mode."
  }
}

variable "vision_enabled" {
  type        = bool
  default     = true
  description = "Allow one paid OpenRouter image fallback per eligible development upload."
}

# IAM-authenticated saved workspaces through the local preview and demo gateway.
resource "google_cloud_run_v2_service" "backend" {
  project              = local.project
  name                 = "invoice-backend"
  location             = local.region
  deletion_protection  = false
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false

  template {
    service_account                  = google_service_account.runtime["backend"].email
    max_instance_request_concurrency = 1
    timeout                          = "300s"

    vpc_access {
      egress = "PRIVATE_RANGES_ONLY"
      network_interfaces {
        network    = google_compute_network.invoice.name
        subnetwork = google_compute_subnetwork.run.name
      }
    }

    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }

    containers {
      image = "${local.region}-docker.pkg.dev/${local.project}/invoice-services/backend@sha256:${var.backend_digest}"

      ports {
        container_port = 8000
      }

      resources {
        limits   = { cpu = "1", memory = "1Gi" }
        cpu_idle = true
      }

      env {
        name  = "INVOICE_MODE"
        value = "saved"
      }

      env {
        name  = "VISION"
        value = var.vision_enabled ? "1" : "0"
      }

      env {
        name  = "APP_ORIGIN"
        value = "http://127.0.0.1:8181"
      }

      env {
        name  = "INVOICE_GCS_BUCKET"
        value = google_storage_bucket.originals.name
      }

      env {
        name = "DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.database["DATABASE_URL"].secret_id
            version = "1"
          }
        }
      }

      env {
        name  = "LANGFUSE_ENABLED"
        value = var.langfuse_mode == "off" ? "0" : "1"
      }

      env {
        name  = "LANGFUSE_CAPTURE_CONTENT"
        value = var.langfuse_mode == "full" ? "1" : "0"
      }

      env {
        name  = "LANGFUSE_TRACING_ENVIRONMENT"
        value = "dev"
      }

      env {
        name  = "LANGFUSE_BASE_URL"
        value = "https://us.cloud.langfuse.com"
      }

      # Queue each completed span for export immediately on the low-traffic demo.
      env {
        name  = "LANGFUSE_FLUSH_AT"
        value = "1"
      }

      dynamic "env" {
        for_each = var.langfuse_mode == "off" ? toset([]) : toset(["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"])
        content {
          name = env.value
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.backend[env.value].secret_id
              version = "1"
            }
          }
        }
      }

      env {
        name = "OPENROUTER_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.backend["OPENROUTER_API_KEY"].secret_id
            version = "1"
          }
        }
      }

      startup_probe {
        timeout_seconds   = 3
        period_seconds    = 5
        failure_threshold = 12
        http_get {
          path = "/health/ready"
          port = 8000
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_secret_manager_secret_iam_member.backend,
    google_secret_manager_secret_iam_member.database["DATABASE_URL"],
    google_storage_bucket_iam_member.originals,
  ]
}
