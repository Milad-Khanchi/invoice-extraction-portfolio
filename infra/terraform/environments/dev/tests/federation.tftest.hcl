mock_provider "google" {}

run "only_manual_promotion_from_private_main" {
  command = plan

  assert {
    condition = (
      google_iam_workload_identity_pool.promotion.project == "example-invoice-dev" &&
      google_iam_workload_identity_pool_provider.github.project == "example-invoice-dev" &&
      google_iam_workload_identity_pool_provider.github.workload_identity_pool_id == "invoice-promotion" &&
      google_iam_workload_identity_pool_provider.github.oidc[0].issuer_uri == "https://token.actions.githubusercontent.com" &&
      google_iam_workload_identity_pool_provider.github.attribute_mapping["google.subject"] == "assertion.sub" &&
      google_iam_workload_identity_pool_provider.github.attribute_mapping["attribute.repository_id"] == "assertion.repository_id"
    )
    error_message = "Keep the promotion pool, GitHub issuer and identity mappings scoped to development."
  }

  assert {
    condition = toset(split(" && ", google_iam_workload_identity_pool_provider.github.attribute_condition)) == toset([
      "assertion.repository_owner_id == '11111111'",
      "assertion.repository_id == '22222222'",
      "assertion.repository_visibility == 'private'",
      "assertion.ref == 'refs/heads/main'",
      "assertion.event_name == 'workflow_dispatch'",
      "assertion.workflow_ref == 'example-org/invoice-promotion/.github/workflows/promote.yml@refs/heads/main'",
    ])
    error_message = "Require every claim for manual promotion from the private repository's main branch."
  }
}

run "writer_only_for_invoice_repository" {
  command = plan

  override_resource {
    target          = google_iam_workload_identity_pool.promotion
    override_during = plan
    values = {
      name = "projects/123456789012/locations/global/workloadIdentityPools/invoice-promotion"
    }
  }

  assert {
    condition = (
      google_artifact_registry_repository_iam_member.promotion.project == "example-invoice-dev" &&
      google_artifact_registry_repository_iam_member.promotion.location == "us-central1" &&
      google_artifact_registry_repository_iam_member.promotion.repository == "invoice-services" &&
      google_artifact_registry_repository_iam_member.promotion.role == "roles/artifactregistry.writer" &&
      google_artifact_registry_repository_iam_member.promotion.member == "principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/invoice-promotion/attribute.repository_id/22222222"
    )
    error_message = "Limit the writer grant to the invoice repository and its dedicated GitHub identity."
  }
}
