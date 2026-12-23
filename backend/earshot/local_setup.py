"""Prepares the docker-compose stack: schema, bucket, topic, push subscription and a demo tenant."""
import os
import time
from pathlib import Path

import psycopg
from google.api_core.exceptions import AlreadyExists
from google.cloud import pubsub_v1

from . import auth, events, storage
from .config import settings
from .ingest import ConversationIn, ingest
from .sample_data import conversations


def main() -> None:
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], autocommit=True) as conn:
        conn.execute(Path("/srv/db/schema.sql").read_text(encoding="utf-8"))
        conn.execute("ALTER ROLE earshot_app PASSWORD 'earshot'")
        tenant = conn.execute("INSERT INTO tenants (slug, name) VALUES ('demo', 'Demo Telecom') "
                              "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name RETURNING id").fetchone()[0]
        conn.execute("""INSERT INTO users (tenant_id, email, full_name, role, password_hash)
                        VALUES (%s, 'demo@earshot.local', 'Demo Manager', 'admin', %s) ON CONFLICT DO NOTHING""",
                     (tenant, auth.hash_password("demo-password")))

    client = storage._client()
    if not client.bucket(settings.bucket).exists():
        client.create_bucket(settings.bucket)
    publisher, subscriber = pubsub_v1.PublisherClient(), pubsub_v1.SubscriberClient()
    topic = publisher.topic_path(settings.project, settings.topic)
    for create in (lambda: publisher.create_topic(name=topic, timeout=60),
                   lambda: subscriber.create_subscription(request={
                       "name": subscriber.subscription_path(settings.project, "analyze"), "topic": topic,
                       "push_config": {"push_endpoint": os.environ["PUSH_ENDPOINT"]}})):
        try:
            create()
        except AlreadyExists:
            pass
    for item in conversations(200, 30):
        ingest(str(tenant), "api", ConversationIn(**item))
    events.flush()
    time.sleep(1)
    print("Ready. Sign in as demo@earshot.local / demo-password")


if __name__ == "__main__":
    main()
