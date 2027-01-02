"""Package the code and deploy it to the three functions. Run infra/setup.py first.

    uv run python scripts/deploy.py [--dry-run]
"""

import io
import os
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "infra"))

from appwrite.input_file import InputFile  # noqa: E402
from appwrite.services.functions import Functions  # noqa: E402

from setup import COMMANDS, ENTRYPOINT, FUNCTIONS, admin_client, require_env  # noqa: E402

# The runtime imports the entry file as `function.entry`, so its own folder is not on sys.path.
ENTRY = """import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from naijacorpus.main import {name} as main  # noqa: E402
"""


def package(name: str) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path in sorted((ROOT / "src" / "naijacorpus").rglob("*.py")):
            tar.add(path, path.relative_to(ROOT / "src").as_posix())
        tar.add(ROOT / "requirements.txt", "requirements.txt")
        entry = ENTRY.format(name=name).encode()
        info = tarfile.TarInfo(ENTRYPOINT)
        info.size = len(entry)
        tar.addfile(info, io.BytesIO(entry))
    return out.getvalue()


def deploy(functions, name, sleep=time.sleep, timeout=600):
    found = functions.get(name).name
    if found != f"naijacorpus {name}":
        sys.exit(f"STOP: function {name} is called {found!r}, not ours. Nothing was deployed to it.")
    deployment = functions.create_deployment(
        name, InputFile.from_bytes(package(name), "code.tar.gz", "application/gzip"), True,
        entrypoint=ENTRYPOINT, commands=COMMANDS)
    deadline = time.monotonic() + timeout
    while (status := getattr(deployment.status, "value", deployment.status)) not in ("ready", "failed", "canceled"):
        if time.monotonic() > deadline:
            sys.exit(f"{name}: still {status} after {timeout} s; check the console")
        sleep(5)
        deployment = functions.get_deployment(name, deployment.id)
    if status != "ready":
        sys.exit(f"{name}: build {status}\n{deployment.buildlogs}")
    print(name, "deployed", deployment.id)


def main(argv):
    if unknown := [a for a in argv if a != "--dry-run"]:
        sys.exit(f"unknown arguments: {unknown}")
    require_env("APPWRITE_PROJECT_ID")
    if "--dry-run" in argv:
        for name in FUNCTIONS:
            with tarfile.open(fileobj=io.BytesIO(package(name))) as tar:
                print(name, tar.getnames())
        return
    require_env("APPWRITE_ENDPOINT", "APPWRITE_API_KEY")
    functions = Functions(admin_client())
    for name in FUNCTIONS:
        deploy(functions, name)


if __name__ == "__main__":
    main(sys.argv[1:])
