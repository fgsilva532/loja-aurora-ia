"""Delivery rules: what goes to each environment and what happens when a version fails."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

FOLDER = Path(__file__).parent.parent / "delivery"
A, B = "sha256:" + "a" * 64, "sha256:" + "b" * 64


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, FOLDER / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def delivery(tmp_path, monkeypatch):
    """The delivery program, with GitHub, Docker and Terraform replaced by fake versions."""
    pytest.importorskip("fcntl", reason="the delivery runs on Linux or WSL")
    module = load("deliver")
    module.released, module.applied, module.faulty = {}, [], set()

    def apply(environment, image):
        module.applied.append((environment, image.split("@")[1]))

    def try_out(environment):
        if module.applied[-1][1] in module.faulty:
            raise module.Failure("faulty")

    monkeypatch.setattr(module, "FOLDER", tmp_path)
    monkeypatch.setattr(module, "published_digest", module.released.get)
    monkeypatch.setattr(module, "prepare_terraform", lambda: None)
    monkeypatch.setattr(module, "apply", apply)
    monkeypatch.setattr(module, "try_out", try_out)
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: None)
    return module


def test_nothing_happens_without_a_released_version(delivery):
    assert delivery.check() and delivery.applied == []


def test_production_only_receives_what_passed_staging(delivery):
    delivery.released["production"] = A
    assert not delivery.check() and delivery.applied == []
    delivery.released["staging"] = A
    assert delivery.check() and delivery.applied == [("staging", A), ("production", A)]


def test_an_installed_version_is_not_installed_again(delivery):
    delivery.released["staging"] = A
    assert delivery.check() and delivery.check() and len(delivery.applied) == 1


def test_a_faulty_version_goes_back_to_the_previous_one(delivery):
    delivery.released["staging"] = A
    delivery.check()
    delivery.released["staging"] = delivery.released["production"] = B
    delivery.faulty.add(B)
    assert not delivery.check()
    assert delivery.applied == [("staging", A), ("staging", B), ("staging", A)]
    delivery.check()  # the rejected one is not tried again by itself
    assert len(delivery.applied) == 3 and delivery.read_versions()["current"] == {"staging": A}
    delivery.faulty.clear()
    assert delivery.check(retry=True) and delivery.read_versions()["current"] == {"staging": B, "production": B}


def test_an_internet_failure_does_not_reject_the_version(delivery, monkeypatch):
    def no_internet(*a, **k):
        raise subprocess.CalledProcessError(1, "docker pull")

    delivery.released["staging"] = A
    monkeypatch.setattr(delivery.subprocess, "run", no_internet)
    with pytest.raises(subprocess.CalledProcessError):
        delivery.check()
    assert delivery.applied == [] and delivery.read_versions()["rejected"]["staging"] == []


def test_rolling_back_production_does_not_reinstall_the_removed_version(delivery):
    assert not delivery.rollback()  # there is no previous version yet
    for version in (A, B):
        delivery.released |= {"staging": version, "production": version}
        delivery.check()
    assert delivery.rollback() and delivery.applied[-1] == ("production", A)
    how_many = len(delivery.applied)
    assert delivery.check() and len(delivery.applied) == how_many


def test_renaming_the_environments_keeps_the_installed_versions(delivery, monkeypatch):
    monkeypatch.setitem(sys.modules, "deliver", delivery)
    (delivery.FOLDER / "versoes.json").write_text(json.dumps({
        "testadas": [A, B], "recusadas": {"homologacao": [], "producao": [B]},
        "atual": {"homologacao": B, "producao": A}, "anterior": {"producao": B}}))
    load("rename_environments").rename_versions()
    versions = delivery.read_versions()
    assert versions["current"] == {"staging": B, "production": A} and versions["tested"] == [A, B]
    assert versions["rejected"] == {"staging": [], "production": [B]} and versions["previous"] == {}
