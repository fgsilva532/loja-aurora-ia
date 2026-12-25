"""One-time step: takes homologacao and producao, with their data and keys, to staging and production.

Usage: python3 delivery/rename_environments.py
The old volumes and the old Terraform state are kept, untouched, as a backup. Running it again skips what is done.
"""

import fcntl
import json
import shutil
import subprocess
import sys

import deliver

NAMES = {"homologacao": "staging", "producao": "production"}
RESOURCES = {"random_password.chave": "random_password.key", "docker_network.rede": "docker_network.network"}


def docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, stdout=subprocess.DEVNULL)


def copy_volume(old: str, new: str, image: str) -> None:
    """The API is stopped, so the database is not being written to."""
    docker("volume", "create", new)
    docker("run", "--rm", "--user", "0", "--network", "none", "-v", f"{old}:/from:ro", "-v", f"{new}:/to",
           image, "cp", "-a", "/from/.", "/to/")


def rename(old: str, new: str) -> bool:
    before = deliver.FOLDER / "ambientes" / old / "terraform.tfstate"
    after = deliver.FOLDER / "environments" / new / "terraform.tfstate"
    if after.exists() or not before.exists():
        deliver.log(f"{old}: nothing to do")
        return False
    resources = {r["type"] + "." + r["name"]: r for r in json.loads(before.read_text(encoding="utf-8"))["resources"]}
    image = resources["docker_container.api"]["instances"][0]["attributes"]["image"]
    old_name, new_name = f"loja-aurora-{old}", f"loja-aurora-{new}"
    deliver.log(f"{old}: becoming {new}")
    docker("stop", f"{old_name}-api")
    copy_volume(f"{old_name}-dados", f"{new_name}-data", image)

    after.parent.mkdir(parents=True, exist_ok=True)
    partial = after.with_name("partial.tfstate")  # only becomes the state when it is complete
    shutil.copy2(before, partial)
    state = [f"-state={partial}", "-backup=-"]
    for a, b in RESOURCES.items():
        deliver.terraform("", "state", "mv", *state, a, b, stdout=subprocess.DEVNULL)
    deliver.terraform("", "state", "rm", *state, "docker_volume.dados", stdout=subprocess.DEVNULL)
    partial.replace(after)
    deliver.terraform(new, "import", "-input=false", "-no-color", *deliver.variables(image),
                      "docker_volume.data", f"{new_name}-data", stdout=subprocess.DEVNULL)
    deliver.apply(new, image)
    deliver.try_out(new)
    deliver.log(f"{new}: running and tested, with the data and keys of {old}")
    return True


def rename_versions() -> None:
    old, new = deliver.FOLDER / "versoes.json", deliver.FOLDER / "versions.json"
    if not old.exists() or new.exists():
        return
    v = json.loads(old.read_text(encoding="utf-8"))
    deliver.save_versions({
        "tested": v["testadas"], "rejected": {NAMES[e]: d for e, d in v["recusadas"].items()},
        "current": {NAMES[e]: d for e, d in v["atual"].items()},
        "previous": {}})  # older versions do not know the new folder and settings


def main() -> int:
    options = deliver.FOLDER / "opcoes.tfvars"
    with open(deliver.FOLDER / "trava", "w") as old_lock, open(deliver.FOLDER / "lock", "w") as lock:
        try:
            for file in (old_lock, lock):
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A delivery is running. Try again when it finishes.")
            return 1
        if options.exists() and not (deliver.FOLDER / "options.tfvars").exists():
            shutil.copy2(options, deliver.FOLDER / "options.tfvars")
        deliver.prepare_terraform()
        for old, new in NAMES.items():
            rename(old, new)
        rename_versions()
    return 0


if __name__ == "__main__":
    sys.exit(main())
