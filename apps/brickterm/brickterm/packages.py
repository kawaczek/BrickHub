# -*- coding: utf-8 -*-
"""BrickTerm Packages screen data: BrickHub catalog + installed
registry, read-only. Install/uninstall itself lives in BrickHub
(the package manager) and tools/brickpkg.py for SSH use."""
import json
import os

from .config import APPS_DIR, BRICKHUB_DATA


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def installed_apps(data_dir=None, apps_dir=None):
    """[(id, name, version, size_mb)] from installed.json, with a
    directory-size fallback. Honest empty list when no registry."""
    data_dir = data_dir or BRICKHUB_DATA
    apps_dir = apps_dir or APPS_DIR
    registry = _read_json(os.path.join(data_dir, "installed.json"), {})
    catalog = _read_json(os.path.join(data_dir, "catalog.json"), {})
    names = {a.get("id"): a.get("name", a.get("id"))
             for a in catalog.get("apps", [])}
    rows = []
    items = registry.items() if isinstance(registry, dict) else []
    for app_id, info in sorted(items):
        if not isinstance(info, dict):
            info = {"version": str(info)}
        rows.append((app_id, names.get(app_id, app_id),
                     str(info.get("version", "?"))))
    if not rows and os.path.isdir(apps_dir):
        for name in sorted(os.listdir(apps_dir)):
            if name.startswith("."):
                continue
            if os.path.isdir(os.path.join(apps_dir, name)):
                rows.append((name, name, "?"))
    return rows


def catalog_count(data_dir=None):
    data_dir = data_dir or BRICKHUB_DATA
    catalog = _read_json(os.path.join(data_dir, "catalog.json"), {})
    return len(catalog.get("apps", []))
