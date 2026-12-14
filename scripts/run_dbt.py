"""
Run dbt with the settings from .env (MOTHERDUCK_TOKEN and friends).

dbt does not read .env on its own, so this small wrapper loads it and
points dbt at the transform/ folder.

Usage:
    python -m scripts.run_dbt build            # build and test everything
    python -m scripts.run_dbt build -s silver_invoices
    python -m scripts.run_dbt build --target local
"""

import os
import sys
from pathlib import Path

from dbt.cli.main import dbtRunner
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DBT_DIR = PROJECT_ROOT / "transform"


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    # The offline "local" target keeps its DuckDB file inside transform/.
    os.environ.setdefault("LOCAL_WAREHOUSE", str(DBT_DIR / "invoice_etl.duckdb"))
    args = sys.argv[1:] or ["build"]
    result = dbtRunner().invoke(
        args + ["--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)]
    )
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
