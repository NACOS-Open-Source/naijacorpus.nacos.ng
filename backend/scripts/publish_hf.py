"""Copy the published dataset from Appwrite to Hugging Face. Run daily by GitHub Actions.

    pip install huggingface_hub==1.3.0 && python scripts/publish_hf.py

Reads only the public `dataset` bucket, so it needs no Appwrite key and can never see private data.
Needs APPWRITE_ENDPOINT, APPWRITE_PROJECT_ID, HF_TOKEN and HF_DATASET_REPO (like `someone/naija-corpus`).
"""

import json
import os
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path


def fetch(path, query=()):
    url = f"{os.environ['APPWRITE_ENDPOINT'].rstrip('/')}/storage/buckets/dataset/files{path}"
    if query:
        url += "?" + urllib.parse.urlencode([("queries[]", json.dumps(q)) for q in query])
    request = urllib.request.Request(url, headers={"X-Appwrite-Project": os.environ["APPWRITE_PROJECT_ID"]})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def read_file(name, fetch=fetch):
    """The newest copy of a file. For a moment during an update, the old copy exists too."""
    found = json.loads(fetch("", [{"method": "equal", "attribute": "name", "values": [name]},
                                  {"method": "orderDesc", "attribute": "$createdAt"},
                                  {"method": "limit", "values": [1]}]))["files"]
    if not found:
        raise RuntimeError(f"{name} is missing from the dataset bucket")
    return fetch(f"/{found[0]['$id']}/download")


def collect(read=read_file):
    """The files to upload, by name. Raises if the bucket is half-updated, so nothing is published from it."""
    languages = json.loads(read("stats.json"))["languages"]
    files = {}
    for lang, info in sorted(languages.items()):
        name = f"translations-{lang}.jsonl"
        data = read(name)
        rows = sum(1 for line in data.split(b"\n") if line.strip())
        if rows != info["translations"]:
            raise RuntimeError(f"{name} has {rows} rows, stats.json says {info['translations']}: try again later")
        if rows:
            files[name] = data
    if files:
        files["README.md"] = read("README.md")
    return files


def main():
    files = collect()
    if not files:
        print("No translations yet, nothing to publish.")
        return
    if missing := [n for n in ("HF_TOKEN", "HF_DATASET_REPO") if not os.environ.get(n)]:
        sys.exit(f"missing {', '.join(missing)}: {len(files)} files are ready but were not published")

    from huggingface_hub import HfApi

    repo = os.environ["HF_DATASET_REPO"]
    api = HfApi(token=os.environ["HF_TOKEN"])
    api.create_repo(repo, repo_type="dataset", exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        for name, data in files.items():
            (Path(folder) / name).write_bytes(data)
        # delete_patterns: a language whose translations were all withdrawn must disappear too.
        api.upload_folder(repo_id=repo, repo_type="dataset", folder_path=folder,
                          delete_patterns="translations-*.jsonl", commit_message="Update dataset")
    print(f"Published {len(files)} files to https://huggingface.co/datasets/{repo}")


if __name__ == "__main__":
    main()
