"""Asks GitHub which version is released for each environment and installs it on this computer, with Terraform.

The computer asks GitHub for news. GitHub never gets into the computer.
Usage: python3 delivery/deliver.py check | status | rollback | keys ENVIRONMENT | test IMAGE
"""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IMAGE = os.environ.get("STORE_IMAGE", "ghcr.io/fgsilva532/loja-aurora-ia")
# Outside the repository, so that the Terraform state and the keys never go to GitHub.
FOLDER = Path(os.environ.get("STORE_FOLDER", Path.home() / ".local/share/loja-aurora"))
TERRAFORM = Path(__file__).resolve().parent / "environments"
PORTS = {"staging": 8001, "production": 8002}
QUESTION = "How long does delivery take in Portugal?"


class Failure(RuntimeError):
    """The version did not pass. Internet or Docker failures use other errors, and the version is not rejected."""


def published_digest(tag: str) -> str | None:
    """Fingerprint of the image that has the tag, or None if none has been released yet."""
    server, name = IMAGE.split("/", 1)
    protocol = "http" if server.startswith("localhost:") else "https"
    headers = {"Accept": "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
                         "application/vnd.docker.distribution.manifest.list.v2+json, "
                         "application/vnd.docker.distribution.manifest.v2+json"}
    if protocol == "https":  # public image: the read token does not ask for a password
        with urllib.request.urlopen(f"https://{server}/token?scope=repository:{name}:pull", timeout=30) as r:
            headers["Authorization"] = f"Bearer {json.load(r)['token']}"
    request = urllib.request.Request(f"{protocol}://{server}/v2/{name}/manifests/{tag}", headers=headers, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            digest = r.headers["Docker-Content-Digest"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest or ""):
        raise ValueError("GitHub returned an invalid fingerprint.")
    return digest


def terraform(environment: str, *args: str, **options) -> subprocess.CompletedProcess:
    env = os.environ | {"TF_DATA_DIR": str(FOLDER / "terraform"), "TF_IN_AUTOMATION": "1"}
    if environment:
        env["TF_WORKSPACE"] = environment
    return subprocess.run(["terraform", f"-chdir={TERRAFORM}", *args], env=env, check=True, text=True, **options)


def prepare_terraform() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    FOLDER.chmod(0o700)  # only the owner can read it: the keys are here
    terraform("", "init", "-reconfigure", "-input=false", "-no-color",
              f"-backend-config=path={FOLDER / 'initial.tfstate'}",
              f"-backend-config=workspace_dir={FOLDER / 'environments'}", stdout=subprocess.DEVNULL)


def variables(image: str) -> list[str]:
    options = FOLDER / "options.tfvars"
    return [*([f"-var-file={options}"] if options.exists() else []), f"-var=image={image}"]


def apply(environment: str, image: str) -> None:
    try:
        terraform(environment, "apply", "-auto-approve", "-input=false", "-no-color", *variables(image))
    except subprocess.CalledProcessError as error:
        raise Failure("Terraform could not install the version.") from error


def try_out(environment: str) -> None:
    """Quick test: the API responds, and the chat cites its source."""
    base = f"http://127.0.0.1:{PORTS[environment]}"
    body = {"event_id": f"chat-{os.urandom(16).hex()}", "message": QUESTION}
    request = urllib.request.Request(f"{base}/chat/message", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-Chat": "1"})
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=10) as r:
            assert json.load(r) == {"status": "ok"}
        with urllib.request.urlopen(request, timeout=180) as r:
            answer = json.load(r)
    except (OSError, ValueError, AssertionError) as error:
        raise Failure(f"The API did not respond as expected: {type(error).__name__}.") from error
    if not answer["answered"] or not answer["sources"]:
        raise Failure("The chat answered without citing its source.")


def read_versions() -> dict:
    file = FOLDER / "versions.json"
    empty = {"tested": [], "rejected": {e: [] for e in PORTS}, "current": {}, "previous": {}}
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else empty


def save_versions(versions: dict) -> None:
    temporary = FOLDER / "versions.json.new"
    temporary.write_text(json.dumps(versions, indent=2), encoding="utf-8")
    temporary.replace(FOLDER / "versions.json")  # replaced at once: a power cut does not leave half a file


def log(text: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}", flush=True)


def install(environment: str, digest: str, versions: dict) -> bool:
    """Installs and tests. If the version fails, goes back to the one that was running."""
    current = versions["current"].get(environment)
    log(f"{environment}: installing {digest[:19]}")
    subprocess.run(["docker", "pull", "-q", f"{IMAGE}@{digest}"], check=True, stdout=subprocess.DEVNULL)
    try:
        apply(environment, f"{IMAGE}@{digest}")
        try_out(environment)
    except Failure as error:
        log(f"{environment}: version rejected. {error}")
        versions["rejected"][environment].append(digest)
        save_versions(versions)
        if current:
            apply(environment, f"{IMAGE}@{current}")
            try_out(environment)
            log(f"{environment}: back to version {current[:19]}")
        return False
    versions["previous"][environment], versions["current"][environment] = current, digest
    if environment == "staging":
        versions["tested"].append(digest)
    save_versions(versions)
    log(f"{environment}: running and tested")
    return True


def check(retry: bool = False) -> bool:
    """Looks for new versions in both environments. Returns False if any was rejected."""
    versions, ok, ready = read_versions(), True, False
    for environment in PORTS:
        digest = published_digest(environment)
        if retry and digest in versions["rejected"][environment]:
            versions["rejected"][environment].remove(digest)
        if digest is None or digest == versions["current"].get(environment) or digest in versions["rejected"][environment]:
            continue
        if environment == "production" and digest not in versions["tested"]:
            log("production: the version was approved on GitHub, but did not go through staging on this computer")
            ok = False
            continue
        if not ready:
            prepare_terraform()
            ready = True
        ok = install(environment, digest, versions) and ok
    return ok


def rollback() -> bool:
    """Takes production back to the previous version. The one removed is not installed again by itself."""
    versions = read_versions()
    current, previous = versions["current"].get("production"), versions["previous"].get("production")
    if not previous:
        log("production: there is no previous version saved")
        return False
    prepare_terraform()
    if not install("production", previous, versions):
        return False
    versions["previous"]["production"] = None
    versions["rejected"]["production"].append(current)
    save_versions(versions)
    return True


def status() -> None:
    versions = read_versions()
    for environment, port in PORTS.items():
        current, released = versions["current"].get(environment), published_digest(environment)
        if released is None:
            note = "no version released on GitHub"
        elif released == current:
            note = "up to date"
        elif released in versions["rejected"][environment]:
            note = f"version {released[:19]} was rejected or removed here"
        else:
            note = f"there is a new version: {released[:19]}"
        print(f"{environment:10} http://127.0.0.1:{port}/chat  version {current[:19] if current else 'none'}  ({note})")


def show_keys(environment: str) -> None:
    prepare_terraform()
    output = terraform(environment, "output", "-json", "keys", stdout=subprocess.PIPE).stdout
    for name, value in json.loads(output).items():
        print(f"{name}={value}")


def test(image: str) -> None:
    """Used on GitHub: creates staging on a disposable machine and checks the image before publishing it."""
    prepare_terraform()
    apply("staging", image)
    try_out("staging")
    log("image approved in the quick test")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("check", help="installs the new versions").add_argument(
        "--retry", action="store_true", help="tries a rejected version again")
    actions.add_parser("status", help="shows the version of each environment")
    actions.add_parser("rollback", help="takes production back to the previous version")
    actions.add_parser("keys", help="shows the keys of an environment").add_argument("environment", choices=PORTS)
    actions.add_parser("test", help="tests an image that is on this computer").add_argument("image")
    args = parser.parse_args()

    if args.action == "status":
        status()
        return 0
    FOLDER.mkdir(parents=True, exist_ok=True)
    with open(FOLDER / "lock", "w") as lock:  # one delivery at a time
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A delivery is already running.")
            return 0
        try:
            if args.action == "check":
                return 0 if check(args.retry) else 1
            if args.action == "rollback":
                return 0 if rollback() else 1
            show_keys(args.environment) if args.action == "keys" else test(args.image)
        except Failure as error:  # not even the previous version worked, or the image did not pass the test
            log(f"ATTENTION: {error} See: docker ps -a")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
