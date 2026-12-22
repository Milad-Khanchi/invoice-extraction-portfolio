variable "account_phase" {
  type    = string
  default = "off"
  validation {
    condition     = contains(["off", "prepare", "run"], var.account_phase)
    error_message = "Use off, prepare or run."
  }
}

resource "google_secret_manager_secret" "account" {
  count     = var.account_phase == "off" ? 0 : 1
  project   = local.project
  secret_id = "FIRST_ACCOUNT"
  replication {
    user_managed {
      replicas {
        location = local.region
      }
    }
  }
  depends_on = [google_project_service.secrets]
}

resource "google_secret_manager_secret_iam_member" "account" {
  count     = var.account_phase == "off" ? 0 : 1
  project   = local.project
  secret_id = google_secret_manager_secret.account[0].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.migrator.member
}

resource "google_cloud_run_v2_job" "account" {
  count               = var.account_phase == "run" ? 1 : 0
  name                = "invoice-first-account"
  project             = local.project
  location            = local.region
  deletion_protection = false

  template {
    task_count  = 1
    parallelism = 1
    template {
      service_account = google_service_account.migrator.email
      max_retries     = 0
      timeout         = "300s"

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
        args    = ["-c", file("${path.module}/../../../../scripts/first_account.py")]

        env {
          name = "FIRST_ACCOUNT"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.account[0].secret_id
              version = "1"
            }
          }
        }

        env {
          name = "DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.database["MIGRATION_DATABASE_URL"].secret_id
              version = "1"
            }
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.account, google_secret_manager_secret_iam_member.database["MIGRATION_DATABASE_URL"]]
}
