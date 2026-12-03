resource "google_project_service" "required_apis"{

    for_each = toset([
        "iam.googleapis.com",
        "cloudresourcemanager.googleapis.com"
    ])

    project = var.gcp_project_id
    service = each.key
    disable_on_destroy = false
}


//bucket for json files
resource "google_storage_bucket" "analytics_bucket"{
    name = var.gcp_analytics_bucket
    location = upper(var.gcp_region)
    uniform_bucket_level_access = true
    force_destroy = true
}


//bigquery dataset
resource "google_bigquery_dataset" "analytics_dataset"{
    dataset_id = "sharingan_analytics"
    location = var.gcp_region
    delete_contents_on_destroy = true
}


//external table to read json from storage
resource "google_bigquery_table" "predictions_table"{
    dataset_id = google_bigquery_dataset.analytics_dataset.dataset_id
    table_id = "predictions"
    deletion_protection = false

    schema = jsonencode([
        {name = "image_id", type = "STRING", mode = "REQUIRED"},
        { name = "user_id",        type = "STRING",    mode = "NULLABLE" },
        { name = "character_name", type = "STRING",    mode = "NULLABLE" },
        { name = "model_source",   type = "STRING",    mode = "NULLABLE" },
        { name = "confidence",     type = "FLOAT",     mode = "NULLABLE" },
        { name = "latency_ms",     type = "INTEGER",   mode = "NULLABLE" },
        { name = "timestamp",      type = "TIMESTAMP", mode = "NULLABLE" },
    ])

    external_data_configuration {
      autodetect = false
      source_format = "NEWLINE_DELIMITED_JSON"
      ignore_unknown_values = true
      source_uris = [
         "gs://${google_storage_bucket.analytics_bucket.name}/events/*.json"
      ]
    }
}



//service account for aws lambda to talk to gcp
resource "google_service_account" "ai_worker_sa" {
  account_id = "${var.prj_name}-worker"
  display_name = "Sharingan AI AWS worker"

  depends_on = [ google_project_service.required_apis ]
}

//permission for worker
resource "google_storage_bucket_iam_member" "worker_gcp_writer" {
  bucket = google_storage_bucket.analytics_bucket.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.ai_worker_sa.email}"
}

//permission for worker
resource "google_project_iam_member" "worker_vertex_ai_user" {
  project = var.gcp_project_id
  role = "roles/aiplatform.user"
  member = "serviceAccount:${google_service_account.ai_worker_sa.email}"

  depends_on = [ google_project_service.required_apis ]
}

//static key for aws lambda to connect to gcp
resource "google_service_account_key" "ai_worker_key"{
    service_account_id = google_service_account.ai_worker_sa.name
}