"""Analyzer tests need the optional `analyzer` extra (`uv sync --extra analyzer`)."""

from importlib.util import find_spec

collect_ignore_glob = [] if find_spec("scipy") and find_spec("numpy") else ["test_*.py"]
