import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from nanolayer.utils.oci_registry import OCIRegistry

REGISTRY = "https://registry.example.invalid"
REPOSITORY = "example/features/demo"
FEATURE_REF = f"registry.example.invalid/{REPOSITORY}:1.0.0"
MANIFEST_URL = f"{REGISTRY}/v2/{REPOSITORY}/manifests/1.0.0"
FILES = {
    "devcontainer-feature.json": b'{"id": "demo", "version": "1.0.0"}',
    "install.sh": b"#!/bin/sh\necho fixture\n",
}


@pytest.fixture
def registry_layer(monkeypatch: pytest.MonkeyPatch) -> tuple[bytes, str]:
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        for name, content in FILES.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
    layer = archive.getvalue()
    digest = f"sha256:{hashlib.sha256(layer).hexdigest()}"

    def request(url: str, headers: dict[str, str] | None = None) -> io.BytesIO:
        if url == MANIFEST_URL:
            assert headers is not None
            assert "application/vnd.oci.image.manifest.v1+json" in headers["Accept"]
            return io.BytesIO(json.dumps({"layers": [{"digest": digest}]}).encode())
        if url == f"{REGISTRY}/v2/{REPOSITORY}/blobs/{digest}":
            return io.BytesIO(layer)
        raise AssertionError(f"Unexpected registry URL: {url}")

    monkeypatch.setattr(OCIRegistry, "_attempt_request", staticmethod(request))
    return layer, digest


def test_get_manifest(registry_layer: tuple[bytes, str]) -> None:
    _, digest = registry_layer
    assert OCIRegistry.get_manifest(FEATURE_REF) == {"layers": [{"digest": digest}]}


def test_download_layer(tmp_path: Path, registry_layer: tuple[bytes, str]) -> None:
    layer, _ = registry_layer
    target = tmp_path / "downloads" / "layer.tgz"
    OCIRegistry.download_layer(FEATURE_REF, 0, target)
    assert target.read_bytes() == layer


def test_download_and_extract_layer(
    tmp_path: Path, registry_layer: tuple[bytes, str]
) -> None:
    target = tmp_path / "feature"
    OCIRegistry.download_and_extract_layer(FEATURE_REF, target, 0)
    assert {path.name: path.read_bytes() for path in target.iterdir()} == FILES
