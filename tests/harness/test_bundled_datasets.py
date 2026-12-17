"""All built-in presets must work without the original author's directory tree."""
import pytest

from tools.verify_datasets import DATA, PRESETS, verify_preset


@pytest.mark.parametrize("name,count", PRESETS.items())
def test_preset_files_and_hashes(name, count):
    verify_preset(DATA / "manifests" / f"{name}.json", count)
