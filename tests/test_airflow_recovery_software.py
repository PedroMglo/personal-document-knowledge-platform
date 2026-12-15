import pytest

from scripts.package_recovery_software import checked_images

RELEASE = "a" * 40
PAPERLESS = "sha256:" + "1" * 64
APPLICATION = "sha256:" + "2" * 64
INFERENCE = "sha256:" + "3" * 64


@pytest.fixture
def images():
    revision = {"org.opencontainers.image.revision": RELEASE}
    return [
        {"Id": PAPERLESS, "Config": {}},
        {"Id": APPLICATION, "Config": {
            "Entrypoint": ["python", "-m", "knowledge.serving"], "Labels": revision.copy(),
        }},
        {"Id": INFERENCE, "Config": {
            "Entrypoint": ["python", "-m", "knowledge.inference_runtime"],
            "Labels": revision | {"io.pdkp.inference.application-image-id": APPLICATION},
        }},
    ]


def test_recovery_requires_exact_running_release_pair(images):
    assert checked_images([PAPERLESS, APPLICATION, APPLICATION, INFERENCE], images, RELEASE) == {
        "paperless": PAPERLESS, "knowledge": APPLICATION, "inference": INFERENCE,
    }
    with pytest.raises(ValueError, match="immutable image"):
        checked_images([PAPERLESS, APPLICATION, INFERENCE, INFERENCE], images, RELEASE)
    with pytest.raises(ValueError, match="effective Airflow release"):
        checked_images([PAPERLESS, APPLICATION, APPLICATION, INFERENCE], images, "b" * 40)


def test_recovery_refuses_a_mismatched_runtime(images):
    images[-1]["Config"]["Labels"]["io.pdkp.inference.application-image-id"] = PAPERLESS
    with pytest.raises(ValueError, match="effective Airflow release"):
        checked_images([PAPERLESS, APPLICATION, APPLICATION, INFERENCE], images, RELEASE)
