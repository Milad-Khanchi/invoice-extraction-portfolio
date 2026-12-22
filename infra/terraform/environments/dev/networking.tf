# The trial instance is managed separately from its network prerequisites.
resource "google_project_service" "private_sql" {
  for_each = toset([
    "compute.googleapis.com",
    "servicenetworking.googleapis.com",
  ])

  project            = local.project
  service            = each.key
  disable_on_destroy = false
}

resource "google_compute_network" "invoice" {
  project                 = local.project
  name                    = "invoice-dev"
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"

  depends_on = [google_project_service.private_sql["compute.googleapis.com"]]
}

resource "google_compute_subnetwork" "run" {
  project       = local.project
  name          = "invoice-run"
  region        = local.region
  network       = google_compute_network.invoice.id
  ip_cidr_range = "10.80.0.0/24"
}

# Reserve a separate range for Google-managed services in Iowa.
resource "google_compute_global_address" "sql" {
  project       = local.project
  name          = "invoice-sql"
  network       = google_compute_network.invoice.id
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  address       = "10.80.1.0"
  prefix_length = 24
}

resource "google_service_networking_connection" "sql" {
  network                 = google_compute_network.invoice.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.sql.name]

  depends_on = [google_project_service.private_sql["servicenetworking.googleapis.com"]]
}
