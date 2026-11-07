"""Stage the owner's immutable wheel; never execute a mutable sibling checkout."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default="0.4.0", choices=["0.3.1", "0.3.2", "0.4.0", "0.4.1", "0.5.0"])
    version = parser.parse_args().version
    root = Path("local/pif-releases")
    manifest = json.loads((root / f"release-{version}.json").read_text())
    name = f"personal_ingestion_framework-{version}-py3-none-any.whl"
    target = Path(f"local/pif-runtime-{version}")
    target.mkdir(mode=0o700, exist_ok=True)
    for wheel_name, digest in manifest["wheels"].items():
        if wheel_name != name and not wheel_name.startswith("pif_sdk-"):
            raise ValueError("Unexpected runtime wheel")
        wheel = root / wheel_name
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != digest:
            raise ValueError("Runtime wheel digest mismatch")
        with zipfile.ZipFile(wheel) as archive:
            for item in archive.infolist():
                path = PurePosixPath(item.filename)
                if path.is_absolute() or ".." in path.parts or (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Unsafe wheel member")
            archive.extractall(target)
    (target / "release.json").write_text(json.dumps(manifest, indent=2))
    print(
        json.dumps(
            {"staged_version": version, "sha256": manifest["wheels"][name], "mutable_checkout_used": False}
        )
    )


if __name__ == "__main__":
    main()
