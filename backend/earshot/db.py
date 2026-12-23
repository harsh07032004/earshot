from contextlib import contextmanager
from functools import lru_cache

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings


@lru_cache(maxsize=1)
def pool() -> ConnectionPool:
    return ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True,
                          kwargs={"row_factory": dict_row})


@contextmanager
def tenant_tx(tenant_id):
    """A transaction that can only see one tenant.

    set_config(..., is_local => true) ends with the transaction, so a pooled connection
    never carries one tenant's identity into the next request.
    """
    with pool().connection() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
        yield conn


@contextmanager
def system_tx():
    """A transaction with no tenant: sees only the outbox, tenant names and find_login()."""
    with pool().connection() as conn, conn.transaction():
        yield conn
