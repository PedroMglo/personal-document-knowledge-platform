"""Publish the reviewed PDKP domain registry for Airflow."""

import argparse
import json
import os
from pathlib import Path

from knowledge.catalogue import register_airflow_domains
from knowledge.config import Registry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path, help="Reviewed domain registry")
    parser.add_argument("--dsn-env", required=True, help="Environment variable that names the catalogue owner DSN")
    args = parser.parse_args()
    result = register_airflow_domains(Registry.load(args.registry), os.environ[args.dsn_env])
    print(json.dumps(result))


if __name__ == "__main__":
    main()
