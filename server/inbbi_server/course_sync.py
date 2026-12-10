"""Cache synchronization metadata for authenticated I-Class resources."""

import hashlib
import json


def cache_scope(user_id):
    return hashlib.sha256(f"iclass-cache-v1:{user_id}".encode()).hexdigest()


def resource_path(key, payload):
    path = f"/api/v1/{key}"
    if key == "course-progress":
        path += f"?weekStart={payload['thisWeek']['startDate']}"
    return path


def resource_revision(scope, path, payload):
    # A fresh collection with identical data only updates its timestamp.
    content = {name: value for name, value in payload.items() if name != "collectedAt"}
    serialized = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{scope}:{path}:{serialized}".encode()).hexdigest()


def build_manifest(store, user_id, *, week_start=None):
    scope = cache_scope(user_id)
    entries = {}
    for key, payload in store.get_sync_resources(user_id, week_start=week_start).items():
        path = resource_path(key, payload)
        entries[key] = {
            "path": path, "revision": resource_revision(scope, path, payload), "status": payload["status"],
            "collectedAt": payload.get("collectedAt"),
        }
    return {"cacheScope": scope, "resources": entries}


def manifest_etag(manifest):
    data = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return '"' + hashlib.sha256(data.encode()).hexdigest() + '"'


def manifest_is_current(validators, etag):
    return any(tag.strip().removeprefix("W/") in (etag, "*")
               for value in validators for tag in value.split(","))
