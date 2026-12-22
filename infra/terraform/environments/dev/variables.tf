variable "project_id" {
  description = "GCP project ID."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "GCP project ID. Supply a value in the required format."
  }
}

variable "github_owner_id" {
  description = "Numeric owner ID for the private promotion repository."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "Numeric owner ID for the private promotion repository. Supply a value in the required format."
  }
}

variable "github_repository_id" {
  description = "Numeric ID of the private promotion repository."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "Numeric ID of the private promotion repository. Supply a value in the required format."
  }
}

variable "github_repository" {
  description = "Owner and name of the private promotion repository."
  type        = string
  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "Owner and name of the private promotion repository. Supply a value in the required format."
  }
}

variable "frontend_digest" {
  description = "SHA-256 digest of the frontend image, in lowercase hexadecimal."
  type        = string
  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.frontend_digest))
    error_message = "SHA-256 digest of the frontend image, in lowercase hexadecimal. Supply a value in the required format."
  }
}

variable "backend_digest" {
  description = "SHA-256 digest of the backend image, in lowercase hexadecimal."
  type        = string
  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.backend_digest))
    error_message = "SHA-256 digest of the backend image, in lowercase hexadecimal. Supply a value in the required format."
  }
}
