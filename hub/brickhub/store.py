# -*- coding: utf-8 -*-
"""BrickHub store: catalog, download, install, update, uninstall.

Catalog is one JSON file in the public GitHub repo; packages are
zip files next to it. Every package carries brickhub-manifest.json
with its install directory, launcher and the user-data paths
that survive updates and "keep my data" uninstalls.

Only BrickHub itself has a launcher in Ports (the Emulation-
Station menu). Other apps' launchers live in LAUNCHERS_DIR and
BrickHub runs them directly; stale Ports launchers from before
1.4.0 are migrated out of the menu on startup.

Offline rule: the last downloaded catalog is cached, so the hub
opens and launches installed apps with no WiFi at all.
"""
import hashlib
import json
import os
import shutil
import urllib.request
import zipfile

from .config import (APPS_DIR, CATALOG_CACHE, CATALOG_SOURCES,
                     DATA_DIR, DOWNLOAD_DIR, FAVORITES_FILE,
                     HUB_ID, KEPT_DATA_DIR, LAUNCHERS_DIR,
                     MANIFEST_NAME, PORTS_DIR, REGISTRY_FILE)

USER_AGENT = "BrickHub/1.1 (Trimui Brick)"


def _ensure_dirs():
    for path in (DATA_DIR, DOWNLOAD_DIR, KEPT_DATA_DIR,
                 LAUNCHERS_DIR, APPS_DIR, PORTS_DIR):
        os.makedirs(path, exist_ok=True)


def _read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def version_key(version):
    parts = []
    for piece in str(version or "0").replace("-", ".").split("."):
        digits = "".join(c for c in piece if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


class Store:
    def __init__(self):
        _ensure_dirs()
        self.catalog = _read_json(CATALOG_CACHE, {"apps": []})
        self.catalog_source = "cache" if self.catalog.get("apps") \
            else "none"
        self.registry = _read_json(REGISTRY_FILE, {})
        favorites = _read_json(FAVORITES_FILE, [])
        self.favorites = list(favorites) \
            if isinstance(favorites, list) else []
        self._apps_cache = None
        self._apps_cache_key = None
        # Migration: launchers installed before 1.4.0 sit in
        # Ports and flood the menu. Move ours out; third-party
        # ports are never touched (exact catalog names only).
        self.cleanup_ports_launchers()

    # ---------------------------------------------------- launchers
    def _hidden_launcher(self, app_id):
        return os.path.join(LAUNCHERS_DIR, app_id + ".sh")

    def _ports_launcher(self, entry):
        name = entry.get("launcher_name")
        return os.path.join(PORTS_DIR, name) if name else None

    def _write_launcher(self, path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
        os.chmod(path, 0o755)
        return path

    def _launcher_content(self, entry):
        """Launcher script from catalog, registry, the installed
        manifest, or the stale Ports file itself."""
        if entry.get("launcher"):
            return entry["launcher"]
        info = self.registry.get(entry.get("id")) or {}
        if info.get("launcher"):
            return info["launcher"]
        install_dir = info.get("install_dir") or \
            entry.get("install_dir") or entry.get("id")
        manifest = _read_json(
            os.path.join(APPS_DIR, install_dir, MANIFEST_NAME),
            {})
        if manifest.get("launcher"):
            return manifest["launcher"]
        ports = self._ports_launcher(entry)
        if ports and os.path.isfile(ports):
            try:
                with open(ports) as f:
                    return f.read()
            except Exception:
                pass
        return None

    def _migrate_ports_launcher(self, entry):
        """Move one app's launcher out of Ports. Returns True
        when a Ports file was removed. The script itself is
        preserved in LAUNCHERS_DIR, never just deleted, unless
        an identical hidden copy already exists."""
        if entry.get("id") == HUB_ID:
            return False
        ports = self._ports_launcher(entry)
        if not ports or not os.path.isfile(ports):
            return False
        hidden = self._hidden_launcher(entry["id"])
        if os.path.isfile(hidden):
            os.unlink(ports)
        else:
            os.makedirs(LAUNCHERS_DIR, exist_ok=True)
            shutil.move(ports, hidden)
            os.chmod(hidden, 0o755)
        print("BrickHub: launcher %s moved out of Ports"
              % entry.get("launcher_name"), flush=True)
        return True

    def cleanup_ports_launchers(self):
        """Ports shows BrickHub only. Runs on startup and after
        a catalog refresh; safe to run any number of times."""
        _ensure_dirs()
        entries = {}
        for entry in self.catalog.get("apps", []):
            if entry.get("id"):
                entries[entry["id"]] = entry
        for app_id, info in self.registry.items():
            if app_id not in entries:
                entries[app_id] = dict(info, id=app_id)
        moved = 0
        for entry in entries.values():
            try:
                if self._migrate_ports_launcher(entry):
                    moved += 1
            except Exception as exc:
                print("BrickHub: launcher cleanup failed for "
                      "%s: %s" % (entry.get("id"), exc),
                      flush=True)
        if moved:
            print("BrickHub: %d launcher(s) moved out of "
                  "Ports; only BrickHub stays in the menu"
                  % moved, flush=True)
        return moved

    # ------------------------------------------------------ catalog
    def refresh_catalog(self, timeout=15, progress=None):
        """Fetch catalog.json: GitHub first, LAN mirror second.

        Returns (ok, message) with a plain-language result; every
        attempt is printed to the log so a dead refresh can be
        diagnosed from brickhub.log. progress(note) is called
        before each attempt so the UI shows what is happening.
        """
        errors = []
        for label, url in CATALOG_SOURCES:
            if progress:
                progress("Pobieram katalog: %s" % label)
            print("BrickHub refresh: trying %s %s" % (label, url),
                  flush=True)
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(
                        req, timeout=timeout) as resp:
                    data = json.loads(
                        resp.read().decode("utf-8"))
                if not isinstance(data.get("apps"), list):
                    raise ValueError("catalog has no apps list")
            except Exception as exc:
                print("BrickHub refresh: %s failed: %s"
                      % (label, exc), flush=True)
                errors.append("%s: %s" % (label, exc))
                continue
            self.catalog = data
            self._apps_cache = None
            self.catalog_source = label
            _write_json(CATALOG_CACHE, data)
            self.cleanup_ports_launchers()
            message = ("Katalog odswiezony (%s): %d aplikacji"
                       % (label, len(data["apps"])))
            print("BrickHub refresh:", message, flush=True)
            return True, message
        message = ("Nie udalo sie odswiezyc katalogu. "
                   + " | ".join(errors)
                   + ". Pokazuje ostatni zapisany katalog.")
        print("BrickHub refresh:", message, flush=True)
        return False, message

    # ---------------------------------------------------- favorites
    def is_favorite(self, app_id):
        return app_id in self.favorites

    def toggle_favorite(self, app_id):
        if app_id in self.favorites:
            self.favorites.remove(app_id)
            now = False
        else:
            self.favorites.append(app_id)
            now = True
        _write_json(FAVORITES_FILE, self.favorites)
        self._apps_cache = None
        return now

    def apps(self):
        """Catalog entries merged with installed state.

        Cached: this used to hit the exFAT card (isdir + a
        manifest read per app) several times per frame, which
        saturated a core and starved input (2026-12-27).
        Invalidated on refresh/install/uninstall/favorite."""
        key = (id(self.catalog), len(self.favorites),
               len(self.registry))
        if self._apps_cache is not None and \
                self._apps_cache_key == key:
            return self._apps_cache
        result = []
        for entry in self.catalog.get("apps", []):
            app = dict(entry)
            installed = self.installed_info(app)
            app["installed"] = installed is not None
            app["installed_version"] = \
                installed.get("version") if installed else None
            app["favorite"] = self.is_favorite(app.get("id"))
            app["update_available"] = bool(
                installed and installed.get("version") and
                version_key(app.get("version")) >
                version_key(installed.get("version")))
            result.append(app)
        self._apps_cache = result
        self._apps_cache_key = key
        return result

    def installed_info(self, entry):
        """Registry first, then a manifest already on disk, then a
        bare app directory (installed before BrickHub existed)."""
        app_id = entry.get("id")
        if app_id in self.registry:
            info = dict(self.registry[app_id])
            if os.path.isdir(os.path.join(APPS_DIR,
                                          info["install_dir"])):
                return info
            return None
        install_dir = entry.get("install_dir") or app_id
        app_path = os.path.join(APPS_DIR, install_dir)
        if not os.path.isdir(app_path):
            return None
        manifest = _read_json(os.path.join(app_path, MANIFEST_NAME),
                              {})
        return {"version": manifest.get("version"),
                "install_dir": install_dir,
                "launcher_name": entry.get("launcher_name"),
                "launcher": manifest.get("launcher")}

    # ------------------------------------------------------ install
    def download(self, entry, progress=None, timeout=60):
        """Download the package zip, verify sha256. Returns path."""
        _ensure_dirs()
        url = entry["url"]
        name = os.path.basename(url.split("?")[0]) or \
            entry["id"] + ".zip"
        dest = os.path.join(DOWNLOAD_DIR, name)
        req = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT})
        digest = hashlib.sha256()
        done = 0
        total = int(entry.get("size") or 0)
        with urllib.request.urlopen(req, timeout=timeout) as resp, \
                open(dest + ".part", "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        expected = (entry.get("sha256") or "").lower()
        if expected and digest.hexdigest() != expected:
            os.unlink(dest + ".part")
            raise ValueError("Downloaded package checksum mismatch")
        os.replace(dest + ".part", dest)
        return dest

    def install(self, entry, progress=None):
        """Download + install or update. User data in the
        manifest's keep list is preserved across updates and
        restored after a keep-data uninstall."""
        package = self.download(entry, progress=progress)
        return self.install_package(entry, package)

    def _app_running(self, dest):
        """PID of a process running from dest (not ourselves)."""
        dest = os.path.normpath(dest)
        try:
            pids = os.listdir("/proc")
        except OSError:
            return None
        for pid in pids:
            if not pid.isdigit() or int(pid) == os.getpid():
                continue
            try:
                with open("/proc/%s/cmdline" % pid, "rb") as fh:
                    cmd = fh.read().replace(b"\0", b" ").decode(
                        "utf-8", "replace")
            except OSError:
                continue
            if dest in cmd:
                return int(pid)
        return None

    def install_package(self, entry, package_path):
        _ensure_dirs()
        staging = os.path.join(DATA_DIR, "staging-" + entry["id"])
        if os.path.isdir(staging):
            shutil.rmtree(staging)
        os.makedirs(staging)
        with zipfile.ZipFile(package_path) as zf:
            for member in zf.namelist():
                target = os.path.normpath(os.path.join(staging,
                                                       member))
                if not target.startswith(os.path.normpath(staging)):
                    raise ValueError("Unsafe path in package: %s"
                                     % member)
            zf.extractall(staging)
        manifest = _read_json(os.path.join(staging, MANIFEST_NAME),
                              {})
        install_dir = manifest.get("install_dir") or \
            entry.get("install_dir") or entry["id"]
        keep = manifest.get("keep") or entry.get("keep") or []
        dest = os.path.join(APPS_DIR, install_dir)

        # Preserve user data: from the current install (update)
        # or from kept-data storage (reinstall after uninstall).
        preserved = {}
        stash_root = os.path.join(DATA_DIR, "kept-stash-" + entry["id"])
        if os.path.isdir(stash_root):
            shutil.rmtree(stash_root)
        for rel in keep:
            for base in (dest, os.path.join(KEPT_DATA_DIR,
                                            entry["id"])):
                src = os.path.join(base, rel)
                if os.path.exists(src):
                    stash = os.path.join(stash_root, rel)
                    os.makedirs(os.path.dirname(stash), exist_ok=True)
                    if os.path.isdir(src):
                        shutil.copytree(src, stash)
                    else:
                        shutil.copy2(src, stash)
                    preserved[rel] = stash
                    break

        running = self._app_running(dest)
        if running:
            raise RuntimeError(
                "%s is running (pid %d) - close it before updating; "
                "nothing was changed" % (entry.get("name", entry["id"]),
                                          running))
        try:
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            shutil.move(staging, dest)
            for rel, stash in preserved.items():
                target = os.path.join(dest, rel)
                if os.path.isdir(target):
                    shutil.rmtree(target)
                elif os.path.exists(target):
                    os.unlink(target)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.move(stash, target)
        except Exception:
            # Never lose user data on a failed swap: put every
            # preserved keep item back under dest, then re-raise.
            for rel, stash in preserved.items():
                target = os.path.join(dest, rel)
                if os.path.exists(stash) and not os.path.exists(target):
                    try:
                        os.makedirs(os.path.dirname(target),
                                    exist_ok=True)
                        shutil.move(stash, target)
                    except OSError:
                        pass
            raise
        if os.path.isdir(stash_root):
            shutil.rmtree(stash_root, ignore_errors=True)
        # Kept-data copy has served its purpose.
        kept_dir = os.path.join(KEPT_DATA_DIR, entry["id"])
        if os.path.isdir(kept_dir):
            shutil.rmtree(kept_dir)

        launcher_name = manifest.get("launcher_name") or \
            entry.get("launcher_name")
        launcher = manifest.get("launcher") or entry.get("launcher")
        if launcher:
            if entry["id"] == HUB_ID:
                # The one launcher that belongs in Ports.
                if launcher_name:
                    self._write_launcher(
                        os.path.join(PORTS_DIR, launcher_name),
                        launcher)
            else:
                self._write_launcher(
                    self._hidden_launcher(entry["id"]), launcher)
                # A pre-1.4.0 install may have left its launcher
                # in Ports; the hidden copy above replaces it.
                self._migrate_ports_launcher(
                    dict(entry, launcher_name=launcher_name))

        self.registry[entry["id"]] = {
            "version": manifest.get("version") or
            entry.get("version"),
            "install_dir": install_dir,
            "launcher_name": launcher_name,
            "launcher": launcher,
            "keep": keep,
        }
        _write_json(REGISTRY_FILE, self.registry)
        self._apps_cache = None
        return self.registry[entry["id"]]

    # ---------------------------------------------------- uninstall
    def uninstall(self, entry, keep_data=True):
        info = self.installed_info(entry)
        if not info:
            return False
        install_dir = info["install_dir"]
        dest = os.path.join(APPS_DIR, install_dir)
        keep = info.get("keep") or entry.get("keep") or []
        if keep_data and os.path.isdir(dest):
            kept_dir = os.path.join(KEPT_DATA_DIR, entry["id"])
            if os.path.isdir(kept_dir):
                shutil.rmtree(kept_dir)
            for rel in keep:
                src = os.path.join(dest, rel)
                if os.path.exists(src):
                    target = os.path.join(kept_dir, rel)
                    os.makedirs(os.path.dirname(target),
                                exist_ok=True)
                    if os.path.isdir(src):
                        shutil.copytree(src, target)
                    else:
                        shutil.copy2(src, target)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        launcher_name = info.get("launcher_name") or \
            entry.get("launcher_name")
        for launcher_path in (
                self._hidden_launcher(entry["id"]),
                os.path.join(PORTS_DIR, launcher_name)
                if launcher_name else None):
            if launcher_path and os.path.exists(launcher_path):
                os.unlink(launcher_path)
        self.registry.pop(entry["id"], None)
        _write_json(REGISTRY_FILE, self.registry)
        self._apps_cache = None
        return True

    def launcher_path(self, entry):
        info = self.installed_info(entry) or {}
        entry = dict(entry,
                     launcher_name=info.get("launcher_name") or
                     entry.get("launcher_name"),
                     launcher=info.get("launcher") or
                     entry.get("launcher"))
        if entry.get("id") == HUB_ID:
            ports = self._ports_launcher(entry)
            return ports if ports and os.path.isfile(ports) \
                else None
        hidden = self._hidden_launcher(entry["id"])
        if os.path.isfile(hidden):
            # Even then, sweep a stale Ports copy if one
            # reappeared (old package, manual copy).
            self._migrate_ports_launcher(entry)
            return hidden
        if self._migrate_ports_launcher(entry):
            return hidden
        content = self._launcher_content(entry)
        if content:
            return self._write_launcher(hidden, content)
        return None
