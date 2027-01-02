"""Appwrite function entrypoints. Everything else is plain Python that knows nothing about Appwrite."""

import json
import os
import random
import time
import traceback
from pathlib import PurePosixPath

from appwrite.client import Client
from appwrite.services.users import Users

from .adapters.appwrite import AppwriteStore
from .config import MAX_SENTENCES_PER_IMPORT


def _client(context):
    return (Client()
            .set_endpoint(os.environ["APPWRITE_FUNCTION_API_ENDPOINT"])
            .set_project(os.environ["APPWRITE_FUNCTION_PROJECT_ID"])
            .set_key(context.req.headers["x-appwrite-key"]))


def _failed(context):
    context.error(traceback.format_exc())
    return context.res.json({"error": "server_error", "message": "Something went wrong. Please try again."}, 500)


def api(context):
    """Only signed-in users. Appwrite sets x-appwrite-user-id itself and strips any sent by the client; a call
    through a function domain has it empty (and is refused by Appwrite anyway while execute is `users`)."""
    try:
        req = context.req
        user_id = req.headers.get("x-appwrite-user-id")
        if not user_id:
            return context.res.json({"error": "signed_out", "message": "Sign in first."}, 401)
        from .api import handle

        client = _client(context)
        try:
            body = json.loads(req.body_text or "{}")
        except ValueError:
            body = None  # handle() answers with bad_request
        path = f"{req.path}?{req.query_string}" if req.query_string else req.path
        status, result = handle(
            AppwriteStore(client), user_id, lambda: Users(client).get(user_id).emailverification,
            req.method, path, body, int(time.time()), random.Random())
        return context.res.json(result, status)
    except Exception:
        return _failed(context)


def ingest(context):
    """Event: a file was created in the uploads bucket."""
    try:
        file = context.req.body_json
        if file.get("bucketId") != "uploads" or file.get("chunksUploaded", 0) < file.get("chunksTotal", 0):
            return context.res.json({"skipped": "not a complete upload"})
        from .core.ingest import import_dataset

        store = AppwriteStore(_client(context))
        filename = file["name"]
        data = store.download("uploads", file["$id"])
        results, offset = [], 0  # offset and "remaining" count cleaned sentences
        while True:  # a file larger than one import becomes several datasets, so no sentence is left out
            result = import_dataset(store, PurePosixPath(filename).stem, filename, data, int(time.time()),
                                    offset=offset)
            results.append(result)
            if not result["remaining"]:
                break
            offset += MAX_SENTENCES_PER_IMPORT
        context.log(json.dumps(results))
        return context.res.json({"datasets": results})
    except ValueError as e:  # unsupported type or no text column: the uploader needs the reason
        context.error(traceback.format_exc())
        return context.res.json({"error": "bad_file", "message": str(e)}, 400)
    except Exception:
        return _failed(context)


def score(context):
    """Runs every 6 hours."""
    try:
        from .jobs import run_scoring

        result = run_scoring(AppwriteStore(_client(context)), int(time.time()))
        context.log(json.dumps(result))
        return context.res.json(result or {})
    except Exception:
        return _failed(context)
