import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

DATABASE_URL = (
    f"postgresql+psycopg2://"
    f"{os.getenv('DB_USER')}:"
    f"{os.getenv('DB_PASSWORD')}@"
    f"{os.getenv('DB_HOST')}:"
    f"{os.getenv('DB_PORT')}/"
    f"{os.getenv('DB_NAME')}"
)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


def init_schema() -> None:
    """Create the invoices table and indexes if they do not exist."""

    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")

    with engine.begin() as connection:
        connection.execute(text(schema_sql))


def check_connection() -> bool:
    """Return True if the database accepts a connection."""

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1;"))
        return True
    except Exception:
        return False


if __name__ == "__main__":
    try:
        init_schema()

        with engine.connect() as connection:
            result = connection.execute(
                text("SELECT current_database(), current_user;")
            )

            print("Connected successfully!")
            print(result.fetchone())
            print(f"Schema applied from {SCHEMA_PATH}")

    except Exception as error:
        print(error)
