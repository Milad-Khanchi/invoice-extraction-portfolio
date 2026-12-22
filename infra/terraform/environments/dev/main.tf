terraform {
  required_version = ">= 1.15, < 2.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }
}

locals {
  project = var.project_id
  region  = "us-central1"
}

provider "google" {
  project = local.project
  region  = local.region
}
