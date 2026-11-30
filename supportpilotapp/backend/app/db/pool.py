from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import settings

pool=ConnectionPool(
    settings.database_url,
    min_size=1,
    max_size=8,
    timeout=10.0,
    kwargs={"row_factory":dict_row},
    open=False

)