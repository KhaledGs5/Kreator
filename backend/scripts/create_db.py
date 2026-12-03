"""Create the Kreator database if it doesn't exist.

Usage (from backend/):  python -m scripts.create_db
"""

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import settings


def main() -> None:
    url = make_url(settings.database_url)
    db_name = url.database
    # Connect to the default maintenance database to issue CREATE DATABASE.
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": db_name}
        )
        if exists:
            print(f"Database '{db_name}' already exists.")
        else:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            print(f"Created database '{db_name}'.")
    admin_engine.dispose()


if __name__ == "__main__":
    main()
