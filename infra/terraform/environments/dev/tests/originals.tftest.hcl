mock_provider "google" {}

run "backend_originals_access" {
  command = plan

  override_resource {
    target          = google_service_account.runtime["backend"]
    override_during = plan
    values = {
      email  = "invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
      member = "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
    }
  }

  override_resource {
    target          = google_project_iam_custom_role.originals
    override_during = plan
    values = {
      name = "projects/example-invoice-dev/roles/invoiceOriginals"
    }
  }

  assert {
    condition = (
      google_project_iam_custom_role.originals.project == "example-invoice-dev" &&
      google_project_iam_custom_role.originals.role_id == "invoiceOriginals" &&
      toset(google_project_iam_custom_role.originals.permissions) == toset([
        "storage.objects.create", "storage.objects.get", "storage.objects.delete"
      ]) &&
      google_storage_bucket_iam_member.originals.bucket == "example-invoice-dev-originals" &&
      google_storage_bucket_iam_member.originals.role == "projects/example-invoice-dev/roles/invoiceOriginals" &&
      google_storage_bucket_iam_member.originals.member == "serviceAccount:invoice-backend@example-invoice-dev.iam.gserviceaccount.com"
    )
    error_message = "Limit original file access to the backend on the development bucket without listing or IAM permissions."
  }
}
