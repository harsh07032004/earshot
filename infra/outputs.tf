output "api_url" { value = google_cloud_run_v2_service.api.uri }
output "GCP_WIF_PROVIDER" { value = google_iam_workload_identity_pool_provider.github.name }
output "GCP_DEPLOYER" { value = google_service_account.sa["deployer"].email }
