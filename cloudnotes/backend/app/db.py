from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from app.config import settings

pool = ConnectionPool(
    settings.database_url,
    min_size=settings.db_pool_min_size,
    max_size=settings.db_pool_max_size,
    timeout=settings.db_pool_timeout,
    max_idle=300,
    max_lifetime=1800,
    kwargs={"row_factory": dict_row, "connect_timeout": 10},
    open=False,
)