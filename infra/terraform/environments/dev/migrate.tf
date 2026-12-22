resource "google_cloud_run_v2_job" "migrate" {
  name                = "invoice-migrate"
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
        args    = ["-c", file("${path.module}/../../../../scripts/migrate_cloud.py")]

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

  depends_on = [google_secret_manager_secret_iam_member.database["MIGRATION_DATABASE_URL"]]
}
