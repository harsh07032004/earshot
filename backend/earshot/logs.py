"""One JSON object per line on stdout. Cloud Run forwards it to Cloud Logging, which reads
`severity` and the trace field, so every log line of a request is grouped under its trace."""
import json
import logging
import sys
import time
from contextvars import ContextVar

from .config import settings

trace_id: ContextVar[str] = ContextVar("trace_id", default="")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"severity": record.levelname, "message": record.getMessage(), "logger": record.name}
        entry.update(getattr(record, "fields", {}))
        if trace_id.get():
            entry["logging.googleapis.com/trace"] = f"projects/{settings.project}/traces/{trace_id.get()}"
        if record.exc_info:
            entry["stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.getLogger("uvicorn.access").disabled = True


def event(logger: logging.Logger, message: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, message, extra={"fields": fields})


async def request_logging(request, call_next):
    """HTTP middleware: sets the trace id and writes one latency line per request."""
    token = trace_id.set(request.headers.get("x-cloud-trace-context", "").split("/")[0])
    start = time.perf_counter()
    try:
        response = await call_next(request)
        event(logging.getLogger("http"), "request", method=request.method, path=request.url.path,
              status=response.status_code, latency_ms=round((time.perf_counter() - start) * 1000, 1))
        return response
    finally:
        trace_id.reset(token)
