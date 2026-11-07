"""Bind the three approved manifests to one exact wheel, checking code equality."""

import argparse
import hashlib
import json
import tomllib
import zipfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", choices=["home_ai", "document_ai"], default="home_ai")
    package = parser.parse_args().package
    root = Path("processors") / package
    namespace = "pif_home_ai" if package == "home_ai" else "pif_document_ai"
    stem = "home" if package == "home_ai" else "document"
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    wheels = list((root / "dist").glob(f"pdkp_{stem}_processors-{version}-*.whl"))
    if len(wheels) != 1:
        raise RuntimeError("Build the reviewed wheel first")
    wheel = wheels[0]
    with zipfile.ZipFile(wheel) as archive:
        for source in (root / namespace).glob("*.py"):
            if archive.read(namespace + "/" + source.name) != source.read_bytes():
                raise RuntimeError("Wheel differs from reviewed source; rebuild before publication")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    for source, name in [
        ("processor.json", stem + "-ai.json"),
        ("prepare-manifest.json", stem + "-prepare.json"),
        ("embedding-manifest.json", stem + "-embeddings.json"),
    ]:
        data = json.loads((root / source).read_text())
        data["artifact"].update(package=wheel.name, sha256=digest)
        (root / "dist" / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"wheel": wheel.name, "sha256": digest, "manifests": 3, "source_bytes_verified": True}))


if __name__ == "__main__":
    main()
