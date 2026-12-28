"""The service saves a finished slice to the file library itself.

openspec: slice-saved-by-service. The page hands over what only it has (card
data, thumbnail, the two .prz header previews) while the slice runs. When the
slice is done the service packs the .prz and posts it to the library, so the
page does not have to be open.

Files, all in ``<job>/library_save/``: ``request.json`` (what the page sent),
``state.json`` (``saved`` with the library's record, or ``failed``).
"""

import base64
import json
import logging
import ssl
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from .config import TLS_CERT_PATH
from .jobs import JobStatus, get_job_dir, read_job_status

logger = logging.getLogger(__name__)

CAPABILITY = "slice_library_save_v1"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_TIMEOUT_SEC = 120
_locks: dict = {}
_locks_guard = threading.Lock()


def _dir(job_id: str) -> Path:
    return get_job_dir(job_id) / "library_save"


def _read(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def state_of(job_id: str) -> Optional[dict]:
    """``{"state": "saved", "slicedFile": {...}}``, ``{"state": "failed", ...}``, or None."""
    return _read(_dir(job_id) / "state.json")


def has_request(job_id: str) -> bool:
    return (_dir(job_id) / "request.json").is_file()


def keep_request(job_id: str, request: dict, origin: Optional[str]) -> None:
    """Keep what the page sent. Raises ValueError for a library that is not on this computer."""
    url = urlsplit(str(request.get("library_url") or ""))
    # Only this computer: the page names the library, and a page must not be
    # able to make the service post a slice file anywhere else.
    if url.scheme not in ("http", "https") or url.hostname not in _LOOPBACK:
        raise ValueError("library_url must be a file library on this computer")
    if not request.get("client_token"):
        raise ValueError("client_token is required")
    folder = _dir(job_id)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "request.json.tmp"
    tmp.write_text(json.dumps({**request, "origin": origin}))
    tmp.replace(folder / "request.json")


def _fixed(value) -> str:
    return f"{float(value or 0):.2f}"


def _metadata(request: dict, status: dict) -> dict:
    """The page's metadata, plus the numbers only the finished job has (page format: toFixed(2))."""
    metadata = dict(request.get("metadata") or {})
    resin = {"value": _fixed(status.get("resin_volume_ml")), "unit": "ml"}
    metadata["print_data"] = {
        **(metadata.get("print_data") or {}),
        "estimatedPrintTime": {"value": _fixed(status.get("estimated_print_time")), "unit": "s"},
        "resinVolume": resin,
        "volume": dict(resin),
    }
    return metadata


def _pack_prz(job_id: str, request: dict, out: Path) -> None:
    from .api_v2 import prz_stream  # imports this module

    body = {k: request[k] for k in ("preview_small", "preview_large") if request.get(k)}
    with open(out, "wb") as f:
        for chunk in prz_stream(job_id, read_job_status(job_id), body):
            f.write(chunk)


def _preview_zip(job_id: str) -> Optional[bytes]:
    output = get_job_dir(job_id) / "output"
    engine_made = output / "model_preview.zip"
    if engine_made.is_file():
        return engine_made.read_bytes()
    try:
        from .preview_service import generate_preview_zip

        generate_preview_zip(output / "model.sl1", output / "preview.zip")
        return (output / "preview.zip").read_bytes()
    except Exception as exc:  # the page falls back to the frames in the .prz
        logger.warning("no preview.zip for the library (job=%s): %s", job_id, exc)
        return None


def _multipart(fields: list) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = bytearray()
    for name, filename, content_type, data in fields:
        out += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"".encode()
        if filename:
            out += f"; filename=\"{filename}\"".encode()
        out += f"\r\nContent-Type: {content_type}\r\n\r\n".encode() + data + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def _tls_context() -> ssl.SSLContext:
    """Trust what this service itself is served with: both local services get the same certificate."""
    context = ssl.create_default_context()
    # The Launcher's certificate is signed by a CA made on this computer and
    # kept beside it (ca.crt); a developer's is self-signed.
    for anchor in (TLS_CERT_PATH.with_name("ca.crt"), TLS_CERT_PATH):
        if anchor.is_file():
            context.load_verify_locations(cafile=str(anchor))
    return context


def _post(request: dict, fields: list) -> dict:
    body, content_type = _multipart(fields)
    headers = {"Content-Type": content_type}
    # The library refuses writes without an allowed Origin. The page that asked
    # for this save already passed this service's own origin check, so the
    # service writes in that page's name.
    if request.get("origin"):
        headers["Origin"] = request["origin"]
    url = request["library_url"].rstrip("/") + "/api/v2/sliced-files"
    context = _tls_context() if url.startswith("https") else None
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=_TIMEOUT_SEC, context=context) as res:
        return json.loads(res.read())["data"]


def save_now(job_id: str) -> Optional[dict]:
    """Save the finished job's slice to the library. Returns the state; None when no page asked.

    Never raises: a failure is a state the page reads, and it can ask again.
    Blocking (packs and posts a file): call it from a worker thread.
    """
    with _locks_guard:
        lock = _locks.setdefault(job_id, threading.Lock())
    with lock:
        request = _read(_dir(job_id) / "request.json")
        if request is None:
            return None
        state = state_of(job_id)
        if state and state.get("state") == "saved":
            return state
        try:
            status = read_job_status(job_id)
            if status["status"] != JobStatus.COMPLETED.value:
                return None
            prz = _dir(job_id) / "sliced.prz"
            _pack_prz(job_id, request, prz)
            # The same strings the page puts in the same form (localSlicedFileApi.createSlicedFile).
            fields = [("file", request.get("filename") or "sliced.prz", "application/octet-stream", prz.read_bytes())]
            if request.get("thumbnail_png_b64"):
                fields.append(("thumbnail", "thumbnail.png", "image/png", base64.b64decode(request["thumbnail_png_b64"])))
            preview = _preview_zip(job_id)
            if preview:
                fields.append(("preview", "preview.zip", "application/zip", preview))
            if request.get("display_name"):
                fields.append(("display_name", None, "text/plain; charset=utf-8", str(request["display_name"]).encode()))
            fields.append(("metadata", None, "text/plain; charset=utf-8", json.dumps(_metadata(request, status)).encode()))
            fields.append(("client_token", None, "text/plain; charset=utf-8", str(request["client_token"]).encode()))
            state = {"state": "saved", "slicedFile": _post(request, fields)}
            prz.unlink(missing_ok=True)
        except Exception as exc:
            detail = exc.read().decode(errors="replace")[:300] if isinstance(exc, urllib.error.HTTPError) else str(exc)
            logger.warning("could not save the slice to the library (job=%s): %s", job_id, detail)
            state = {"state": "failed", "error": detail}
        (_dir(job_id) / "state.json").write_text(json.dumps(state))
        return state
