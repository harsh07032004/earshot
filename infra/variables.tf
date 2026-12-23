variable "project" { type = string }

variable "region" {
  type    = string
  default = "asia-south1"
}

variable "image" {
  type        = string
  description = "First backend image to run; the deploy workflow replaces it."
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "db_tier" {
  type    = string
  default = "db-f1-micro"
}

variable "gemini_model" {
  type        = string
  description = "Gemini model id available to the project in Vertex AI. Empty uses the offline rules."
  default     = ""
}

variable "web_origin" {
  type    = string
  default = ""
}

variable "alert_email" { type = string }

variable "github_repository" {
  type        = string
  description = "owner/name of the repository allowed to deploy"
}

variable "deletion_protection" {
  type    = bool
  default = true
}
