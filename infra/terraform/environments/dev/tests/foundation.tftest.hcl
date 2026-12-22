mock_provider "google" {}

run "private_development_storage" {
  command = plan

  assert {
    condition = (
      google_storage_bucket.originals.project == "example-invoice-dev" &&
      google_storage_bucket.originals.location == "US-CENTRAL1" &&
      google_storage_bucket.originals.storage_class == "STANDARD" &&
      google_storage_bucket.originals.public_access_prevention == "enforced" &&
      google_storage_bucket.originals.uniform_bucket_level_access &&
      !google_storage_bucket.originals.force_destroy
    )
    error_message = "Originals require private Standard storage in Iowa with non-empty bucket deletion blocked."
  }

  assert {
    condition = (
      google_artifact_registry_repository.images.project == "example-invoice-dev" &&
      google_artifact_registry_repository.images.location == "us-central1" &&
      google_artifact_registry_repository.images.format == "DOCKER" &&
      google_project_service.registry.service == "artifactregistry.googleapis.com" &&
      !google_project_service.registry.disable_on_destroy
    )
    error_message = "Keep Docker images in the development region and preserve the project API on teardown."
  }
}

run "federation_api_scope" {
  command = plan

  assert {
    condition = (
      length(google_project_service.federation) == 4 &&
      alltrue([for api in google_project_service.federation :
        api.project == "example-invoice-dev" && !api.disable_on_destroy &&
        contains([
          "cloudresourcemanager.googleapis.com",
          "iam.googleapis.com",
          "iamcredentials.googleapis.com",
          "sts.googleapis.com",
        ], api.service)
      ])
    )
    error_message = "Only manage the four federation prerequisites in the development project and leave them enabled on teardown."
  }
}

run "private_sql_network_apis" {
  command = plan

  assert {
    condition = (
      toset(keys(google_project_service.private_sql)) == toset([
        "compute.googleapis.com", "servicenetworking.googleapis.com"
      ]) &&
      alltrue([for name, api in google_project_service.private_sql :
        api.project == "example-invoice-dev" && api.service == name && !api.disable_on_destroy
      ])
    )
    error_message = "Limit private SQL prerequisites to Compute and Service Networking in development."
  }
}

run "dedicated_private_sql_network" {
  command = plan

  override_resource {
    target          = google_compute_network.invoice
    override_during = plan
    values = {
      id = "projects/example-invoice-dev/global/networks/invoice-dev"
    }
  }

  assert {
    condition = (
      google_compute_network.invoice.project == "example-invoice-dev" &&
      !google_compute_network.invoice.auto_create_subnetworks &&
      google_compute_network.invoice.routing_mode == "REGIONAL" &&
      google_compute_subnetwork.run.network == google_compute_network.invoice.id &&
      google_compute_subnetwork.run.region == "us-central1" &&
      google_compute_subnetwork.run.ip_cidr_range == "10.80.0.0/24"
    )
    error_message = "Use a custom network with a dedicated Iowa subnet for Cloud Run."
  }

  assert {
    condition = (
      google_compute_global_address.sql.network == google_compute_network.invoice.id &&
      google_compute_global_address.sql.purpose == "VPC_PEERING" &&
      google_compute_global_address.sql.address_type == "INTERNAL" &&
      google_compute_global_address.sql.address == "10.80.1.0" &&
      google_compute_global_address.sql.prefix_length == 24 &&
      google_service_networking_connection.sql.network == google_compute_network.invoice.id &&
      google_service_networking_connection.sql.service == "servicenetworking.googleapis.com" &&
      one(google_service_networking_connection.sql.reserved_peering_ranges) == google_compute_global_address.sql.name
    )
    error_message = "Reserve a separate internal /24 for Private Services Access on the invoice network."
  }
}
