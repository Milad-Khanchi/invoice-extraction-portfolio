# The existing development project already has the Storage API enabled.
resource "google_storage_bucket" "originals" {
  project                     = local.project
  name                        = "${local.project}-originals"
  location                    = upper(local.region)
  storage_class               = "STANDARD"
  public_access_prevention    = "enforced"
  uniform_bucket_level_access = true
  force_destroy               = false
}

resource "google_project_service" "registry" {
  project            = local.project
  service            = "artifactregistry.googleapis.com"
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  project       = local.project
  location      = local.region
  repository_id = "invoice-services"
  format        = "DOCKER"

  depends_on = [google_project_service.registry]
}
