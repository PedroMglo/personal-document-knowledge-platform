"""Initialize a new PostgreSQL database for the PDKP Airflow deployment."""

import argparse
import os

from knowledge.db import AIRFLOW_LAYOUTS, bootstrap_airflow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", choices=tuple(AIRFLOW_LAYOUTS))
    parser.add_argument("database", help="Name of the newly provisioned database")
    parser.add_argument("--dsn-env", required=True, help="Name of the environment variable for the owner DSN")
    args = parser.parse_args()
    bootstrap_airflow(os.environ[args.dsn_env], args.database, args.layout)


if __name__ == "__main__":
    main()
