
raise ImportError(
    "database/db_config.py is deprecated and must not be used. "
    "Import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD from config.py "
    "instead, which loads them from your local .env file."
)
