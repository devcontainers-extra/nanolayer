import pathlib

import pytest

from nanolayer.utils.oci_registry import OCIRegistry

pytestmark = pytest.mark.integration

TEST_OCI_OBJECT = "ghcr.io/devcontainers-extra/features/bash-command:1.0.0"


@pytest.mark.parametrize(
    "oci_ref",
    [TEST_OCI_OBJECT],
)
def test_oci_registry_get_manifest(oci_ref: str) -> None:
    manifest = OCIRegistry.get_manifest(oci_ref)
    assert isinstance(manifest, dict)
    assert "layers" in manifest
    assert len(manifest["layers"]) > 0


@pytest.mark.parametrize(
    "oci_ref",
    [TEST_OCI_OBJECT],
)
def test_oci_registry_download_layer(tmp_path: pathlib.Path, oci_ref: str) -> None:
    output_location = tmp_path.joinpath("layer.tgz")
    assert not output_location.exists()
    OCIRegistry.download_layer(
        oci_input=oci_ref, layer_num=0, output_file=output_location
    )
    assert output_location.exists()
    assert output_location.stat().st_size > 0


@pytest.mark.parametrize(
    "oci_ref",
    [TEST_OCI_OBJECT],
)
def test_oci_registry_download_and_extract_layer(
    tmp_path: pathlib.Path, oci_ref: str
) -> None:
    output_location = tmp_path.joinpath("somedir")
    assert not output_location.exists()
    OCIRegistry.download_and_extract_layer(
        oci_input=oci_ref, layer_num=0, output_dir=output_location
    )
    assert output_location.exists()
    extracted_files = {p.name for p in output_location.iterdir()}
    assert {"devcontainer-feature.json", "install.sh"}.issubset(extracted_files)
