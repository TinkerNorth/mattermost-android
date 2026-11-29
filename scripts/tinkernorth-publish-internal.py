"""Upload tagged Android bundles to Play internal testing with a short-lived token."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys


class PlayError(Exception):
    """A message safe to include in public workflow logs."""


def request(method, path, *, payload=None, upload=None):
    headers = {"Authorization": "Bearer " + os.environ["PLAY_ACCESS_TOKEN"]}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if upload is not None:
        body = upload
        headers["Content-Type"] = "application/octet-stream"
        headers["Content-Length"] = str(os.fstat(upload.fileno()).st_size)
    connection = http.client.HTTPSConnection("androidpublisher.googleapis.com", timeout=300)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        if not 200 <= response.status < 300:
            raise PlayError(f"Google Play rejected the {method} request (HTTP {response.status}).")
        raw = response.read()
        return json.loads(raw) if raw else {}
    finally:
        connection.close()


def release(bundle, tag, commit, version_code):
    match = re.fullmatch(r"android(-check)?-v\d+\.\d+\.\d+-([1-9]\d*)", tag)
    if not match or match[2] != version_code:
        raise PlayError("Release tag and expected version code must match.")

    package = os.environ["ANDROID_APPLICATION_ID"]
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", package):
        raise PlayError("Configure a valid Android application ID.")
    edits = f"/androidpublisher/v3/applications/{package}/edits"
    edit_id = request("POST", edits, payload={})["id"]
    edit = f"{edits}/{edit_id}"
    committed = False
    try:
        tracks = {item["track"]: item for item in request("GET", edit + "/tracks").get("tracks", [])}
        # Play clients use "internal"; the API also documents "qa" as its default name.
        track = tracks.get("internal") or tracks.get("qa")
        if not track:
            raise PlayError("The app has no internal testing track accessible to this account.")
        if match[1]:
            print("Verified Google Play access to internal testing. Discarding the inspection edit.")
            return

        # Do not roll an older tag over a newer release, including overlapping tag runs.
        releases = track.get("releases", [])
        highest = max((int(code) for item in releases for code in item.get("versionCodes", [])), default=0)
        name = f"{tag} ({commit[:12]})"
        if int(version_code) == highest and any(
            item.get("name") == name and item.get("status") == "completed"
            and version_code in item.get("versionCodes", []) for item in releases
        ):
            print(f"{name} is already on internal testing.")
            return
        if int(version_code) <= highest:
            raise PlayError(f"Use a version code above the current internal track maximum ({highest}).")

        with bundle.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            stream.seek(0)
            uploaded = request("POST", "/upload" + edit + "/bundles?uploadType=media", upload=stream)
        if str(uploaded["versionCode"]) != version_code or uploaded["sha256"].lower() != checksum:
            raise PlayError("Play returned a different bundle version or SHA-256.")
        internal_release = {"name": name, "versionCodes": [version_code], "status": "completed"}
        track_name = track["track"]
        request("PUT", f"{edit}/tracks/{track_name}", payload={"track": track_name, "releases": [internal_release]})
        # Avoid canceling an unrelated review that started while the build ran.
        request("POST", edit + ":commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW")
        committed = True
        print(f"Committed {name} to internal testing.")
    finally:
        if not committed:
            request("DELETE", edit)


if __name__ == "__main__":
    try:
        release(Path(sys.argv[1]), os.environ["GITHUB_REF_NAME"], os.environ["GITHUB_SHA"],
                os.environ["TAG_VERSION_CODE"])
    except PlayError as error:
        sys.exit(str(error))
    except (KeyError, ValueError, OSError, http.client.HTTPException):
        sys.exit("Could not complete the Play request. Check connectivity and the release configuration.")
