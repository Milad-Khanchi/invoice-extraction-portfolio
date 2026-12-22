# Bind this custom role on the originals bucket only. The upload service
# removes an orphan if persistence fails after a successful object write.
resource "google_project_iam_custom_role" "originals" {
  project = local.project
  role_id = "invoiceOriginals"
  title   = "Invoice original files"
  permissions = [
    "storage.objects.create",
    "storage.objects.get",
    "storage.objects.delete",
  ]

  depends_on = [google_project_service.federation["iam.googleapis.com"]]
}

resource "google_storage_bucket_iam_member" "originals" {
  bucket = google_storage_bucket.originals.name
  role   = google_project_iam_custom_role.originals.name
  member = google_service_account.runtime["backend"].member
}
