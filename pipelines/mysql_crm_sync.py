"""Incremental sync from a customer's MySQL CRM into Earshot (runs as a Cloud Run job).

    python mysql_crm_sync.py --tenant <uuid>       with CRM_MYSQL_HOST / _USER / _PASSWORD / _DB

Reads `call_log` in id order from the last watermark. The watermark moves only after a batch is
stored, so a crash repeats at most one batch and the unique key turns those rows into no-ops.
"""
import argparse
import os
import sys
from datetime import UTC
from pathlib import Path

import pymysql

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from earshot import db, events  # noqa: E402
from earshot.ingest import ConversationIn, ingest  # noqa: E402

SOURCE = "mysql_crm"


def connect():
    return pymysql.connect(host=os.environ["CRM_MYSQL_HOST"], port=int(os.getenv("CRM_MYSQL_PORT", "3306")),
                           user=os.environ["CRM_MYSQL_USER"], password=os.environ["CRM_MYSQL_PASSWORD"],
                           database=os.environ["CRM_MYSQL_DB"], charset="utf8mb4",
                           cursorclass=pymysql.cursors.DictCursor)


def sync(tenant_id: str, source_db, batch: int = 200) -> dict:
    with db.tenant_tx(tenant_id) as conn:
        row = conn.execute("SELECT watermark FROM sync_state WHERE source = %s", (SOURCE,)).fetchone()
    watermark, created, read = (row["watermark"] if row else 0), 0, 0
    while True:
        with source_db.cursor() as cur:
            cur.execute("""SELECT l.id, a.name AS agent, l.customer_name, l.channel, l.started_at,
                                  l.duration_s, l.transcript
                             FROM call_log l JOIN agents a ON a.id = l.agent_id
                            WHERE l.id > %s ORDER BY l.id LIMIT %s""", (watermark, batch))
            rows = cur.fetchall()
        source_db.commit()  # end the read snapshot, so the next batch sees new rows
        if not rows:
            return {"read": read, "created": created, "watermark": watermark}
        for r in rows:
            item = ConversationIn(external_id=str(r["id"]), agent=r["agent"], customer=r["customer_name"],
                                  channel=r["channel"], started_at=r["started_at"].replace(tzinfo=UTC),
                                  duration_s=r["duration_s"], transcript=r["transcript"])
            created += ingest(tenant_id, SOURCE, item)[1]
        watermark, read = rows[-1]["id"], read + len(rows)
        with db.tenant_tx(tenant_id) as conn:
            conn.execute("""INSERT INTO sync_state (tenant_id, source, watermark) VALUES (%s, %s, %s)
                            ON CONFLICT (tenant_id, source) DO UPDATE SET watermark = EXCLUDED.watermark""",
                         (tenant_id, SOURCE, watermark))
        events.flush_best_effort()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    print(sync(parser.parse_args().tenant, connect()))
