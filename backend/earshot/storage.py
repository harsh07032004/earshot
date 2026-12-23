"""Transcripts live in Cloud Storage. STORAGE_EMULATOR_HOST points the client at an emulator."""
import os
from functools import lru_cache

from google.auth.credentials import AnonymousCredentials
from google.cloud import storage

from .config import settings


@lru_cache(maxsize=1)
def _client() -> storage.Client:
    if os.getenv("STORAGE_EMULATOR_HOST"):
        return storage.Client(project=settings.project, credentials=AnonymousCredentials())
    return storage.Client(project=settings.project)


def put_transcript(tenant_id: str, conversation_id: str, text: str) -> str:
    name = f"{tenant_id}/{conversation_id}.txt"
    _client().bucket(settings.bucket).blob(name).upload_from_string(text, content_type="text/plain; charset=utf-8")
    return f"gs://{settings.bucket}/{name}"


def get_transcript(uri: str) -> str:
    bucket, _, name = uri.removeprefix("gs://").partition("/")
    return _client().bucket(bucket).blob(name).download_as_bytes().decode("utf-8")
