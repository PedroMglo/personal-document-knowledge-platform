import copy

import yaml

from knowledge.cli import migrate_registry
from knowledge.config import Registry
from scripts.lab_databases import grants
from scripts.lab_env import ROOT, configure

configure(owners=True)
config = yaml.safe_load((ROOT / "config/domains.example.yaml").read_text())
sample = copy.deepcopy(config["domains"][0])
sample.update(
    id="sample",
    database="sample_knowledge",
    dsn_env="SAMPLE_DATABASE_URL",
    migration_dsn_env="SAMPLE_MIGRATION_URL",
    adapter="generic",
)
sample["route"]["require_all_tags"] = ["KB/Sintetico"]
config["domains"].append(sample)
(ROOT / "local").mkdir(exist_ok=True)
config_path = ROOT / "local/domains.lab.yaml"
if config_path.exists():
    config = yaml.safe_load(config_path.read_text())
else:
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True))
migrate_registry(Registry.model_validate(config))
grants()
print("Disposable control + home + independent sample migrated and runtime grants applied")
