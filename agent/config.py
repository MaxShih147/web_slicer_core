"""Configuration for the web_slicer_core agent."""

import math
import os
from pathlib import Path
from typing import Optional

# Base paths
AGENT_DIR = Path(__file__).parent
REPO_ROOT = AGENT_DIR.parent
# Use BUNDLE_JOBS_DIR when set by Bundle Launcher (packaged Windows/macOS) so jobs dir is user-writable; otherwise use agent dir (dev or standalone).
JOBS_DIR = Path(os.getenv("BUNDLE_JOBS_DIR", str(AGENT_DIR / "jobs")))

# Job retention (agent-job-retention D6): 14 days in packaged builds.
_BUNDLED_RETENTION_HOURS = 336.0


def job_retention_hours() -> Optional[float]:
    """Hours an unused job is kept, or None when nothing may be removed.

    AGENT_JOB_RETENTION_HOURS wins when it is a finite number >= 0 (0 turns
    removal off). Otherwise only a Launcher-provided jobs folder is cleaned, so
    running from source never deletes a developer's jobs.
    """
    try:
        hours = float(os.getenv("AGENT_JOB_RETENTION_HOURS", ""))
    except ValueError:
        hours = math.nan
    if math.isfinite(hours) and hours >= 0:
        return hours or None
    return _BUNDLED_RETENTION_HOURS if os.getenv("BUNDLE_JOBS_DIR") else None


# Slicer engine CLI path (naming-manifest: SLICER_ENGINE_BIN).
import sys

def _default_engine_cli() -> Path:
    if sys.platform == "win32":
        candidates = [
            REPO_ROOT / "slicer-engine" / "bin" / "slicer-engine.exe",
        ]
    else:
        candidates = [
            REPO_ROOT / "slicer-engine" / "bin" / "slicer-engine",
        ]
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


_env_cli = (os.getenv("SLICER_ENGINE_BIN") or "").strip()
SLICER_ENGINE_CLI = Path(_env_cli) if _env_cli else _default_engine_cli()

# Server config
HOST = "127.0.0.1"
PORT = 5179
TLS_DIR = AGENT_DIR / "tls"


def _resolve_tls_path(env_name: str, default_filename: str) -> Path:
    env_value = os.getenv(env_name, "").strip()
    if env_value:
        return Path(env_value)

    # Dev-only fallback: a cert/key the developer generated themselves into
    # agent/tls/ (gitignored). Packaged builds always get per-machine paths
    # from the Launcher via the env vars above. Never fall back to a bundled
    # or sibling-repo certificate: the old shared localhost key is compromised.
    return TLS_DIR / default_filename


TLS_CERT_PATH = _resolve_tls_path("AGENT_TLS_CERTFILE", "localhost.crt")
TLS_KEY_PATH = _resolve_tls_path("AGENT_TLS_KEYFILE", "localhost.key")

# Experimental: Export 3MF project file alongside SLA layers
# DISABLED: Testing confirmed that the engine CLI --export-3mf exports only
# the base model geometry and does NOT preserve support information.
# The exported 3MF is equivalent to the input STL wrapped in 3MF format.
# Keeping code for future reference; set to True to re-enable if needed.
EXPORT_PROJECT_3MF = False

# Ensure jobs directory exists (parents=True when using BUNDLE_JOBS_DIR under user data)
JOBS_DIR.mkdir(parents=True, exist_ok=True)
