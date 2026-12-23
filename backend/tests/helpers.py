import base64
import json


def envelope(payload: dict) -> dict:
    return {"message": {"data": base64.b64encode(json.dumps(payload).encode()).decode(), "messageId": "1"},
            "subscription": "projects/p/subscriptions/s"}


def deliver(worker, published) -> list[int]:
    return [worker.post("/pubsub/push", json=envelope(p)).status_code for p in published]
