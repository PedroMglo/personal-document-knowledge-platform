from zipfile import ZipFile

import pytest

from scripts.audit_airflow_retirement import audit


def project(tree):
    def write(name, text):
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    write("pyproject.toml", '[project]\nname = "knowledge"\n')
    write("airflow/project.yml", 'id: pdkp\n')
    write("deploy/Containerfile.knowledge-airflow", 'FROM python\n')
    return write


def test_audit_finds_dependencies_hooks_and_packaged_modules(tmp_path):
    write = project(tmp_path)
    write("pyproject.toml", '[project]\nname = "knowledge"\ndependencies = ["pif-sdk"]\n')
    write(".github/workflows/release.yml", "jobs:\n  pif_check:\n    runs-on: ubuntu-latest\n")
    write("scripts/run_daily_backup.py", "def run(): pass\n")
    write("docs/history/retirement.md", "An earlier release used the PIF SDK.\n")
    write("airflow/scripts/sql/009_archive_domain_history.sql", "ALTER TABLE public.pif_receipts SET SCHEMA history;\n")
    wheel = write("vendor/renamed.whl", "")
    with ZipFile(wheel, "w") as archive:
        archive.writestr("pif_sdk/__init__.py", "")

    result = audit(tmp_path)
    assert result["references"] == {".github/workflows/release.yml": [2], "pyproject.toml": [3],
                                    "scripts/run_daily_backup.py": [], "vendor/renamed.whl": []}
    assert result["retirement_procedures"] == {"airflow/scripts/sql/009_archive_domain_history.sql": [1]}


def test_audit_finds_executable_launchers_and_dockerfiles(tmp_path):
    write = project(tmp_path)
    launcher = write("deploy/bin/reconcile", "#!/bin/sh\nexec pif sync\n")
    launcher.chmod(0o755)
    write("deploy/Dockerfile.legacy-backup", "FROM python\nRUN pip install pif-sdk\n")
    write("scripts/sync.bash", "exec python -m knowledge.operator\n")

    assert audit(tmp_path)["references"] == {
        "deploy/bin/reconcile": [2], "deploy/Dockerfile.legacy-backup": [2], "scripts/sync.bash": [1],
    }


@pytest.mark.parametrize(("member", "body"), [
    ("helper-1.0.dist-info/METADATA", "Metadata-Version: 2.4\nName: helper\nRequires-Dist: pif-sdk\n"),
    ("helper-1.0.dist-info/entry_points.txt", "[console_scripts]\nsync = knowledge.operator:main\n"),
    ("helper-1.0.data/scripts/sync", "#!python\nfrom pif import run\n"),
])
def test_audit_finds_legacy_references_inside_a_neutrally_named_wheel(tmp_path, member, body):
    write = project(tmp_path)
    wheel = write("vendor/helper-1.0-py3-none-any.whl", "")
    with ZipFile(wheel, "w") as archive:
        archive.writestr(member, body)

    assert audit(tmp_path)["references"] == {"vendor/helper-1.0-py3-none-any.whl": []}


def test_audit_allows_historical_description_in_a_clean_wheel(tmp_path):
    write = project(tmp_path)
    wheel = write("vendor/helper-1.0-py3-none-any.whl", "")
    with ZipFile(wheel, "w") as archive:
        archive.writestr(
            "helper-1.0.dist-info/METADATA",
            "Metadata-Version: 2.4\nName: helper\nRequires-Dist: psycopg\n\nEarlier releases used PIF.\n",
        )

    assert audit(tmp_path)["references"] == {}


@pytest.mark.parametrize("target", ["airflow", "missing"])
def test_audit_requires_real_project_and_refuses_linked_source(tmp_path, target):
    with pytest.raises(ValueError, match="exported PDKP source tree"):
        audit(tmp_path)
    project(tmp_path)
    assert audit(tmp_path)["references"] == {}
    (tmp_path / "scripts").symlink_to(tmp_path / target, target_is_directory=True)
    with pytest.raises(ValueError, match="linked source directory"):
        audit(tmp_path)


@pytest.mark.parametrize("name", ["uv.lock", "scripts/restore"])
def test_audit_refuses_linked_source_files(tmp_path, name):
    project(tmp_path)
    link = tmp_path / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(tmp_path / "missing.lock")
    with pytest.raises(ValueError, match=f"non-regular source member {name}"):
        audit(tmp_path)
