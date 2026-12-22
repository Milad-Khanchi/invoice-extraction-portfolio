mock_provider "google" {}

run "authenticated_saved_backend" {
  command = plan
  variables { langfuse_mode = "full" }

  override_resource {
    target          = google_service_account.runtime["backend"]
    override_during = plan
    values = {
      email  = "invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  assert {
    condition = (
      !google_cloud_run_v2_service.backend.invoker_iam_disabled &&
      google_cloud_run_v2_service.backend.location == "us-central1" &&
      google_cloud_run_v2_service.backend.template[0].service_account == "invoice-backend@example-invoice-dev.iam.gserviceaccount.com" &&
      google_cloud_run_v2_service.backend.template[0].scaling[0].min_instance_count == 0 &&
      google_cloud_run_v2_service.backend.template[0].scaling[0].max_instance_count == 1
    )
    error_message = "Require Cloud Run IAM and the Iowa backend identity with zero to one instances per revision."
  }

  assert {
    condition = alltrue([for container in google_cloud_run_v2_service.backend.template[0].containers :
      container.image == "us-central1-docker.pkg.dev/example-invoice-dev/invoice-services/backend@sha256:2222222222222222222222222222222222222222222222222222222222222222" &&
      one(container.ports).container_port == 8000 &&
      one(one(container.startup_probe).http_get).path == "/health/ready" &&
      length(container.env) == 13 &&
      length(distinct([for item in container.env : item.name])) == 13 &&
      alltrue([for item in container.env :
        contains(["OPENROUTER_API_KEY", "DATABASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"], item.name) ? (
          one(one(item.value_source).secret_key_ref).secret == item.name &&
          one(one(item.value_source).secret_key_ref).version == "1"
          ) : lookup({
            VISION                       = "1"
            INVOICE_MODE                 = "saved"
            LANGFUSE_ENABLED             = "1"
            LANGFUSE_CAPTURE_CONTENT     = "1"
            LANGFUSE_TRACING_ENVIRONMENT = "dev"
            LANGFUSE_BASE_URL            = "https://us.cloud.langfuse.com"
            LANGFUSE_FLUSH_AT            = "1"
            APP_ORIGIN                   = "http://127.0.0.1:8181"
            INVOICE_GCS_BUCKET           = "example-invoice-dev-originals"
        }, item.name, null) == item.value && item.value != null
      ])
    ])
    error_message = "Require the reviewed saved backend with vision, preview origin, originals bucket and pinned runtime secrets."
  }

  assert {
    condition = (
      one(google_cloud_run_v2_service.backend.template[0].vpc_access).egress == "PRIVATE_RANGES_ONLY" &&
      one(one(google_cloud_run_v2_service.backend.template[0].vpc_access).network_interfaces).network == "invoice-dev" &&
      one(one(google_cloud_run_v2_service.backend.template[0].vpc_access).network_interfaces).subnetwork == "invoice-run" &&
      length(google_cloud_run_v2_service.frontend.template[0].vpc_access) == 0
    )
    error_message = "Only the backend should send private traffic into the invoice subnet."
  }
}

run "vision_disabled" {
  command = plan
  variables { vision_enabled = false }
  assert {
    condition     = one([for item in one(google_cloud_run_v2_service.backend.template[0].containers).env : item.value if item.name == "VISION"]) == "0"
    error_message = "Disabling vision must prevent image fallback independently of tracing."
  }
}

run "metadata_only" {
  command = plan
  variables { langfuse_mode = "metadata" }
  assert {
    condition = (
      one([for item in one(google_cloud_run_v2_service.backend.template[0].containers).env : item.value if item.name == "LANGFUSE_ENABLED"]) == "1" &&
      one([for item in one(google_cloud_run_v2_service.backend.template[0].containers).env : item.value if item.name == "LANGFUSE_CAPTURE_CONTENT"]) == "0" &&
      toset([for item in one(google_cloud_run_v2_service.backend.template[0].containers).env : item.value_source[0].secret_key_ref[0].secret if endswith(item.name, "_KEY")]) == toset(["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "OPENROUTER_API_KEY"])
    )
    error_message = "Metadata mode requires both Langfuse keys and must omit content."
  }
}

run "tracing_off" {
  command = plan
  variables { langfuse_mode = "off" }
  assert {
    condition = (
      length(one(google_cloud_run_v2_service.backend.template[0].containers).env) == 11 &&
      alltrue([for item in one(google_cloud_run_v2_service.backend.template[0].containers).env :
        !contains(["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"], item.name) &&
        (!contains(["LANGFUSE_ENABLED", "LANGFUSE_CAPTURE_CONTENT"], item.name) || item.value == "0")
      ])
    )
    error_message = "Disable tracing and content capture and omit Langfuse credentials."
  }
}

run "reject_unknown_capture_mode" {
  command = plan
  variables { langfuse_mode = "verbose" }
  expect_failures = [var.langfuse_mode]
}
