# Local, short-lived opt-in. Remove after deleting the temporary PostgreSQL login.
variable "bootstrap_phase" {
  type    = string
  default = "off"
  validation {
    condition     = contains(["off", "prepare", "run"], var.bootstrap_phase)
    error_message = "Use off, prepare or run."
  }
}

locals {
  bootstrap_enabled = var.bootstrap_phase != "off"
  bootstrap_secrets = local.bootstrap_enabled ? {
    DATABASE_URL           = google_secret_manager_secret.database["DATABASE_URL"].secret_id
    MIGRATION_DATABASE_URL = google_secret_manager_secret.database["MIGRATION_DATABASE_URL"].secret_id
    SQL_BOOTSTRAP_PASSWORD = google_secret_manager_secret.bootstrap[0].secret_id
  } : {}
}

resource "google_service_account" "bootstrap" {
  count        = local.bootstrap_enabled ? 1 : 0
  project      = local.project
  account_id   = "invoice-bootstrap"
  display_name = "Temporary invoice database setup"

  depends_on = [google_project_service.federation["iam.googleapis.com"]]
}

resource "google_secret_manager_secret" "bootstrap" {
  count     = local.bootstrap_enabled ? 1 : 0
  project   = local.project
  secret_id = "SQL_BOOTSTRAP_PASSWORD"

  replication {
    user_managed {
      replicas {
        location = local.region
      }
    }
  }

  depends_on = [google_project_service.secrets]
}

resource "google_secret_manager_secret_iam_member" "bootstrap" {
  for_each  = local.bootstrap_secrets
  project   = local.project
  secret_id = each.value
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.bootstrap[0].member
}

resource "google_cloud_run_v2_job" "bootstrap" {
  count               = var.bootstrap_phase == "run" ? 1 : 0
  name                = "invoice-bootstrap"
  project             = local.project
  location            = local.region
  deletion_protection = false

  template {
    task_count  = 1
    parallelism = 1
    template {
      service_account = google_service_account.bootstrap[0].email
      max_retries     = 0
      timeout         = "180s"

      vpc_access {
        egress = "PRIVATE_RANGES_ONLY"
        network_interfaces {
          network    = google_compute_network.invoice.name
          subnetwork = google_compute_subnetwork.run.name
        }
      }

      containers {
        image   = google_cloud_run_v2_service.backend.template[0].containers[0].image
        command = ["python"]
        args    = ["-c", file("${path.module}/../../../../scripts/bootstrap_sql.py")]

        dynamic "env" {
          for_each = local.bootstrap_secrets
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value
                version = "1"
              }
            }
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.bootstrap]
}
