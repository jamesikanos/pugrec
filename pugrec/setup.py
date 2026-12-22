"""`pugrec setup`: make a checkout ready to use. Idempotent, stdlib only (runs on the
system Python, before any venv exists) - the PugPal dotfiles' install.sh calls it.

  1. .venv from requirements.txt on the Python in .python-version, made by uv - built or
     updated only when requirements.txt or that version changed (hash marker inside .venv).
     uv brings its own Python, so an OS image moving /usr/bin/python3 on (Fedora 45: 3.14 ->
     3.15, before onnxruntime had 3.15 wheels) does not break the venv.
  2. the whisper model in ~/.cache/pugrec, pinned SHA-256 (skip with --no-model):
     downloaded to .part, verified, renamed; skipped if present and valid
Exit 0 when done; non-zero with one line "setup: <reason>" otherwise.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request

from . import transcript

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENV = os.path.join(REPO, ".venv")
REQS = os.path.join(REPO, "requirements.txt")
MARKER = os.path.join(VENV, ".pugrec-requirements.sha256")
PYVER = os.path.join(REPO, ".python-version")


class SetupError(Exception):
    pass


def _say(msg):
    print(f"setup: {msg}", file=sys.stderr)


def python_version():
    with open(PYVER) as f:
        return f.read().strip()


def _uv():
    uv = shutil.which("uv") or os.path.expanduser("~/.local/bin/uv")
    if not os.access(uv, os.X_OK):
        raise SetupError("uv not found: it builds .venv on the Python in .python-version "
                         "(install: pip install uv, or see https://docs.astral.sh/uv/)")
    return uv


def wanted_marker():
    with open(REQS, "rb") as f:
        reqs = hashlib.sha256(f.read()).hexdigest()
    return f"{reqs} python{python_version()}"


def venv():
    want = wanted_marker()
    py = os.path.join(VENV, "bin", "python")
    try:
        have = open(MARKER).read().strip()
    except OSError:
        have = None
    if have == want and os.access(py, os.X_OK):
        _say(".venv up to date")
        return
    uv = _uv()
    # Rebuild when missing, made by another Python version, or by the pre-uv setup (no marker
    # or one for the system Python): start clean.
    rebuild = not os.access(py, os.X_OK) or not have or have.split()[-1] != want.split()[-1]
    if rebuild:
        _say(f"creating .venv (Python {python_version()}, via uv)")
        r = subprocess.run([uv, "venv", "--quiet", "--clear", "--managed-python", "--python", python_version(), VENV],
                           capture_output=True, text=True)
        if r.returncode:
            last = (r.stderr or r.stdout).strip().splitlines()
            raise SetupError(f"uv venv failed: {last[-1] if last else 'exit ' + str(r.returncode)}")
    _say("installing requirements.txt into .venv")
    r = subprocess.run([uv, "pip", "install", "--quiet", "--python", py, "-r", REQS],
                       capture_output=True, text=True)
    if r.returncode:
        last = (r.stderr or r.stdout).strip().splitlines()
        raise SetupError(f"uv pip install failed: {last[-1] if last else 'exit ' + str(r.returncode)}")
    with open(MARKER, "w") as f:
        f.write(want + "\n")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def model():
    d = transcript._cache()
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, transcript.MODEL)
    if os.path.exists(path):
        if _sha256(path) == transcript.MODEL_SHA256:
            _say(f"whisper model present ({transcript.MODEL})")
            return
        _say(f"{path} doesn't match the pinned SHA-256: downloading again")
    part = path + ".part"
    _say(f"downloading {transcript.MODEL_URL}")
    h = hashlib.sha256()
    try:
        with urllib.request.urlopen(transcript.MODEL_URL, timeout=60) as r, open(part, "wb") as f:
            for chunk in iter(lambda: r.read(1 << 20), b""):
                f.write(chunk)
                h.update(chunk)
    except OSError as e:
        raise SetupError(f"model download failed: {e}") from None
    if h.hexdigest() != transcript.MODEL_SHA256:
        os.unlink(part)
        raise SetupError("downloaded model doesn't match the pinned SHA-256 (deleted)")
    os.replace(part, path)
    _say(f"whisper model ready ({path})")


def run(no_model=False):
    try:
        venv()
        if not no_model:
            model()
    except SetupError as e:
        print(f"setup: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"setup: {e}", file=sys.stderr)
        return 1
    _say("done")
    return 0
