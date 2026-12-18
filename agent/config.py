"""Configuration for the web_slicer_core agent."""

import functools
import os
import subprocess
from pathlib import Path

# Base paths
AGENT_DIR = Path(__file__).parent
REPO_ROOT = AGENT_DIR.parent
# Use BUNDLE_JOBS_DIR when set by Bundle Launcher (packaged Windows/macOS) so jobs dir is user-writable; otherwise use agent dir (dev or standalone).
JOBS_DIR = Path(os.getenv("BUNDLE_JOBS_DIR", str(AGENT_DIR / "jobs")))

# Slicer engine CLI path (naming-manifest: SLICER_ENGINE_BIN).
# Legacy PRUSA_SLICER_BIN is accepted for local transition only; do not ship it as consumer default.
import sys

def _default_engine_cli() -> Path:
    if sys.platform == "win32":
        candidates = [
            REPO_ROOT / "slicer-engine" / "bin" / "slicer-engine.exe",
            REPO_ROOT / "third_party" / "prusaslicer_build" / "src" / "Release" / "slicer-engine.exe",
        ]
    else:
        candidates = [
            REPO_ROOT / "slicer-engine" / "bin" / "slicer-engine",
            REPO_ROOT / "third_party" / "prusaslicer_build" / "src" / "slicer-engine",
        ]
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


_env_cli = (os.getenv("SLICER_ENGINE_BIN") or os.getenv("PRUSA_SLICER_BIN") or "").strip()
SLICER_ENGINE_CLI = Path(_env_cli) if _env_cli else _default_engine_cli()
# Backward-compatible alias for existing call sites.
PRUSA_SLICER_CLI = SLICER_ENGINE_CLI

# Hollow interior engine (--export-hollow-stl only). Unset: the slicer engine
# above. Set HOLLOW_ENGINE_BIN to the kuroshio binary to run hollowing on the
# clean-room engine while every other operation stays on SLICER_ENGINE_BIN.
_env_hollow = (os.getenv("HOLLOW_ENGINE_BIN") or "").strip()
HOLLOW_ENGINE_CLI = Path(_env_hollow) if _env_hollow else SLICER_ENGINE_CLI

# SLA slicing engine for /execute (run_slicing, --export-sla). Unset: the slicer
# engine above. Set SLA_ENGINE_BIN to the kuroshio binary to slice on the
# clean-room engine. Slices that ask the engine to generate supports itself
# (supports_enable) always stay on SLICER_ENGINE_BIN.
_env_sla = (os.getenv("SLA_ENGINE_BIN") or "").strip()
SLA_ENGINE_CLI = Path(_env_sla) if _env_sla else SLICER_ENGINE_CLI

# Engines that read the two tables (stl_io indexed mesh) are given them as they
# are, and the STL is not written at all (openspec: engine-reads-indexed-mesh).
# A model is landed before anyone knows which engine will read it, so this
# holds only when every engine above reads them. An engine says so by naming
# ".imesh" in its --help. ENGINE_READS_TABLES=0/1 settles it without asking,
# for a setup whose engine path is a switch between engines.
ENGINE_READS_TABLES_ENV = "ENGINE_READS_TABLES"


@functools.lru_cache(maxsize=None)
def _reads_tables(cli: str) -> bool:
    try:
        out = subprocess.run(
            [cli, "--help"], capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return b".imesh" in out


def engines_read_tables() -> bool:
    forced = os.getenv(ENGINE_READS_TABLES_ENV, "").strip()
    if forced in ("0", "1"):
        return forced == "1"
    return all(_reads_tables(str(cli)) for cli in {SLICER_ENGINE_CLI, HOLLOW_ENGINE_CLI, SLA_ENGINE_CLI})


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
# DISABLED: Testing confirmed that PrusaSlicer CLI --export-3mf exports only
# the base model geometry and does NOT preserve support information.
# The exported 3MF is equivalent to the input STL wrapped in 3MF format.
# Keeping code for future reference; set to True to re-enable if needed.
EXPORT_PROJECT_3MF = False

# Ensure jobs directory exists (parents=True when using BUNDLE_JOBS_DIR under user data)
JOBS_DIR.mkdir(parents=True, exist_ok=True)
