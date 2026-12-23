terraform {
  required_version = ">= 1.6"
  required_providers {
    google  = { source = "hashicorp/google", version = "~> 6.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
    archive = { source = "hashicorp/archive", version = "~> 2.6" }
  }
}

provider "google" {
  project = var.project
  region  = var.region
}

data "google_project" "this" {}

locals {
  apis = ["run", "sqladmin", "pubsub", "storage", "cloudfunctions", "cloudbuild", "eventarc", "artifactregistry",
  "secretmanager", "cloudscheduler", "aiplatform", "logging", "monitoring", "iamcredentials"]
  accounts = {
    api      = "Public API"
    worker   = "Pub/Sub worker"
    pusher   = "Calls the worker from Pub/Sub, Scheduler and the import function"
    deployer = "GitHub Actions deployments"
  }
  pubsub_agent = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
  env = {
    GOOGLE_CLOUD_PROJECT  = var.project
    GOOGLE_CLOUD_LOCATION = var.region
    PUBSUB_TOPIC          = google_pubsub_topic.ingested.name
    TRANSCRIPT_BUCKET     = google_storage_bucket.transcripts.name
    ANALYZER              = var.gemini_model == "" ? "rules" : "gemini"
    GEMINI_MODEL          = var.gemini_model
    CORS_ORIGINS          = var.web_origin
    PUSH_AUDIENCE         = "earshot-worker"
    PUSH_SERVICE_ACCOUNTS = google_service_account.sa["pusher"].email
  }
}

resource "google_project_service" "api" {
  for_each           = toset(local.apis)
  service            = "${each.value}.googleapis.com"
  disable_on_destroy = false
}

# ---------------------------------------------------------------- identities and IAM
resource "google_service_account" "sa" {
  for_each     = local.accounts
  account_id   = "earshot-${each.key}"
  display_name = each.value
}

resource "google_project_iam_member" "sql" {
  for_each = toset(["api", "worker"])
  project  = var.project
  role     = "roles/cloudsql.client"
  member   = google_service_account.sa[each.key].member
}

resource "google_project_iam_member" "vertex" {
  project = var.project
  role    = "roles/aiplatform.user"
  member  = google_service_account.sa["worker"].member
}

resource "google_pubsub_topic_iam_member" "publish" {
  for_each = toset(["api", "worker"])
  topic    = google_pubsub_topic.ingested.id
  role     = "roles/pubsub.publisher"
  member   = google_service_account.sa[each.key].member
}

resource "google_storage_bucket_iam_member" "transcripts" {
  for_each = toset(["api", "worker"])
  bucket   = google_storage_bucket.transcripts.name
  role     = "roles/storage.objectUser"
  member   = google_service_account.sa[each.key].member
}

resource "google_storage_bucket_iam_member" "imports" {
  bucket = google_storage_bucket.imports.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.sa["pusher"].member
}

resource "google_project_iam_member" "eventarc" {
  project = var.project
  role    = "roles/eventarc.eventReceiver"
  member  = google_service_account.sa["pusher"].member
}

# ---------------------------------------------------------------- storage and messaging
resource "google_storage_bucket" "transcripts" {
  name                        = "${var.project}-earshot-transcripts"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
}

resource "google_storage_bucket" "imports" {
  name                        = "${var.project}-earshot-imports"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  lifecycle_rule {
    condition { age = 30 }
    action { type = "Delete" }
  }
}

resource "google_pubsub_topic" "ingested" {
  name       = "conversation-ingested"
  depends_on = [google_project_service.api]
}

resource "google_pubsub_topic" "dead_letter" {
  name       = "conversation-ingested-dead"
  depends_on = [google_project_service.api]
}

resource "google_pubsub_subscription" "dead_letter" {
  name                       = "conversation-ingested-dead-hold"
  topic                      = google_pubsub_topic.dead_letter.id
  message_retention_duration = "604800s"
}

resource "google_pubsub_subscription" "analyze" {
  name                 = "analyze"
  topic                = google_pubsub_topic.ingested.id
  ack_deadline_seconds = 120
  push_config {
    push_endpoint = "${google_cloud_run_v2_service.worker.uri}/pubsub/push"
    oidc_token {
      service_account_email = google_service_account.sa["pusher"].email
      audience              = local.env.PUSH_AUDIENCE
    }
  }
  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = 10
  }
}

resource "google_pubsub_topic_iam_member" "dead_letter" {
  topic  = google_pubsub_topic.dead_letter.id
  role   = "roles/pubsub.publisher"
  member = local.pubsub_agent
}

resource "google_pubsub_subscription_iam_member" "dead_letter" {
  subscription = google_pubsub_subscription.analyze.id
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_agent
}

# ---------------------------------------------------------------- database and secrets
resource "random_password" "generated" {
  for_each = toset(["db", "jwt"])
  length   = 48
  special  = false
}

resource "google_sql_database_instance" "main" {
  name                = "earshot"
  database_version    = "POSTGRES_17"
  region              = var.region
  deletion_protection = var.deletion_protection
  settings {
    edition = "ENTERPRISE"
    tier    = var.db_tier
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }
    insights_config { query_insights_enabled = true }
  }
  depends_on = [google_project_service.api]
}

resource "google_sql_database" "earshot" {
  name     = "earshot"
  instance = google_sql_database_instance.main.name
}

resource "google_sql_user" "app" {
  name     = "earshot_app"
  instance = google_sql_database_instance.main.name
  password = random_password.generated["db"].result
}

resource "google_secret_manager_secret" "s" {
  for_each  = toset(["earshot-database-url", "earshot-jwt-secret"])
  secret_id = each.value
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}

resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.s["earshot-database-url"].id
  secret_data = "postgresql://earshot_app:${random_password.generated["db"].result}@/earshot?host=/cloudsql/${google_sql_database_instance.main.connection_name}"
}

resource "google_secret_manager_secret_version" "jwt" {
  secret      = google_secret_manager_secret.s["earshot-jwt-secret"].id
  secret_data = random_password.generated["jwt"].result
}

resource "google_secret_manager_secret_iam_member" "read" {
  for_each = {
    for pair in setproduct(["api", "worker"], ["earshot-database-url", "earshot-jwt-secret"]) :
    "${pair[0]}-${pair[1]}" => pair
  }
  secret_id = google_secret_manager_secret.s[each.value[1]].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.sa[each.value[0]].member
}

# ---------------------------------------------------------------- Cloud Run
resource "google_artifact_registry_repository" "images" {
  repository_id = "earshot"
  format        = "DOCKER"
  location      = var.region
  depends_on    = [google_project_service.api]
}

resource "google_cloud_run_v2_service" "api" {
  name                = "earshot-api"
  location            = var.region
  deletion_protection = var.deletion_protection
  template {
    service_account = google_service_account.sa["api"].email
    scaling { max_instance_count = 5 }
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [google_sql_database_instance.main.connection_name] }
    }
    containers {
      image = var.image
      dynamic "env" {
        for_each = merge(local.env, { APP = "earshot.api:app" })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = { DATABASE_URL = "earshot-database-url", JWT_SECRET = "earshot-jwt-secret" }
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.s[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  lifecycle { ignore_changes = [template[0].containers[0].image] } # the deploy workflow sets it
  depends_on = [google_secret_manager_secret_iam_member.read]
}

resource "google_cloud_run_v2_service" "worker" {
  name                = "earshot-worker"
  location            = var.region
  deletion_protection = var.deletion_protection
  custom_audiences    = ["earshot-worker"]
  template {
    service_account                  = google_service_account.sa["worker"].email
    timeout                          = "120s"
    max_instance_request_concurrency = 20
    scaling { max_instance_count = 5 }
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [google_sql_database_instance.main.connection_name] }
    }
    containers {
      image = var.image
      dynamic "env" {
        for_each = merge(local.env, { APP = "earshot.worker:app" })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = { DATABASE_URL = "earshot-database-url", JWT_SECRET = "earshot-jwt-secret" }
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.s[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  lifecycle { ignore_changes = [template[0].containers[0].image] }
  depends_on = [google_secret_manager_secret_iam_member.read]
}

resource "google_cloud_run_v2_service_iam_member" "public_api" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers" # the API checks its own tokens
}

resource "google_cloud_run_v2_service_iam_member" "worker" {
  name     = google_cloud_run_v2_service.worker.name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.sa["pusher"].member
}

resource "google_cloud_scheduler_job" "outbox" {
  name     = "earshot-outbox-flush"
  region   = var.region
  schedule = "* * * * *"
  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.worker.uri}/internal/outbox/flush"
    oidc_token {
      service_account_email = google_service_account.sa["pusher"].email
      audience              = local.env.PUSH_AUDIENCE
    }
  }
  depends_on = [google_project_service.api]
}

# ---------------------------------------------------------------- Cloud Function: bucket imports
data "archive_file" "function" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/import_transcripts"
  output_path = "${path.module}/.terraform/import_transcripts.zip"
  excludes    = ["__pycache__"]
}

resource "google_storage_bucket" "source" {
  name                        = "${var.project}-earshot-source"
  location                    = var.region
  uniform_bucket_level_access = true
}

resource "google_storage_bucket_object" "function" {
  name   = "import_transcripts-${data.archive_file.function.output_md5}.zip"
  bucket = google_storage_bucket.source.name
  source = data.archive_file.function.output_path
}

resource "google_cloudfunctions2_function" "import" {
  name     = "earshot-import"
  location = var.region
  build_config {
    runtime     = "python313"
    entry_point = "import_transcripts"
    source {
      storage_source {
        bucket = google_storage_bucket.source.name
        object = google_storage_bucket_object.function.name
      }
    }
  }
  service_config {
    service_account_email = google_service_account.sa["pusher"].email
    timeout_seconds       = 300
    max_instance_count    = 2
    environment_variables = {
      WORKER_URL      = google_cloud_run_v2_service.worker.uri
      WORKER_AUDIENCE = local.env.PUSH_AUDIENCE
    }
  }
  event_trigger {
    trigger_region        = var.region
    event_type            = "google.cloud.storage.object.v1.finalized"
    retry_policy          = "RETRY_POLICY_RETRY"
    service_account_email = google_service_account.sa["pusher"].email
    event_filters {
      attribute = "bucket"
      value     = google_storage_bucket.imports.name
    }
  }
}

# ---------------------------------------------------------------- Cloud Logging and Monitoring
resource "google_logging_metric" "gave_up" {
  name   = "earshot/analysis_gave_up"
  filter = "resource.type=\"cloud_run_revision\" AND jsonPayload.message=\"analysis failed\" AND jsonPayload.gave_up=true"
}

resource "google_monitoring_notification_channel" "email" {
  display_name = "Earshot on-call"
  type         = "email"
  labels       = { email_address = var.alert_email }
}

resource "google_monitoring_alert_policy" "backlog" {
  display_name          = "Earshot: conversations are not being analyzed"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.email.id]
  conditions {
    display_name = "Oldest unprocessed message is over 10 minutes old"
    condition_threshold {
      filter          = "resource.type=\"pubsub_subscription\" AND resource.labels.subscription_id=\"analyze\" AND metric.type=\"pubsub.googleapis.com/subscription/oldest_unacked_message_age\""
      comparison      = "COMPARISON_GT"
      threshold_value = 600
      duration        = "300s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }
}

# ---------------------------------------------------------------- keyless deploys from GitHub
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "earshot-github"
  depends_on                = [google_project_service.api]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  attribute_mapping                  = { "google.subject" = "assertion.sub", "attribute.repository" = "assertion.repository" }
  attribute_condition                = "assertion.repository == \"${var.github_repository}\" && assertion.ref == \"refs/heads/main\""
  oidc { issuer_uri = "https://token.actions.githubusercontent.com" }
}

resource "google_service_account_iam_member" "github" {
  service_account_id = google_service_account.sa["deployer"].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}

resource "google_project_iam_member" "deployer" {
  for_each = toset(["roles/run.developer", "roles/artifactregistry.writer"])
  project  = var.project
  role     = each.value
  member   = google_service_account.sa["deployer"].member
}

resource "google_service_account_iam_member" "deployer_acts_as" {
  for_each           = toset(["api", "worker"])
  service_account_id = google_service_account.sa[each.key].name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.sa["deployer"].member
}
