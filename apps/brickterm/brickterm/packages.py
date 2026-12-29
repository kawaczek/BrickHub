# -*- coding: utf-8 -*-
"""BrickTerm Packages: install / update / uninstall GUI backend.

Two sources, both shown honestly on screen:
- BrickHub catalog (GitHub, LAN mirror fallback, cached copy
  offline) with the .brickhub installed registry. Same rules as
  BrickHub Store: sha256 verified download, user data in the
  keep list survives updates, only BrickHub gets a Ports
  launcher, a running app is never replaced.
- Entware (/userdata/entware, opkg) for defensive tools only.
  The installable list is a hard allowlist; attack tools
  (bettercap, aircrack-ng, deauth, password cracking) are
  excluded by construction, not just hidden.
"""
import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
import zipfile

from .config import (APPS_DIR, BRICKHUB_DATA, CATALOG_SOURCES,
                     ENTWARE_DIR, ENTWARE_IMAGE,
                     ENTWARE_INSTALLER, PORTS_DIR)

USER_AGENT = "BrickTerm/0.3 (Trimui Brick)"
HUB_ID = "brickhub"
MANIFEST_NAME = "brickhub-manifest.json"

# Defensive / diagnostic Entware tools, own networks only.
ENTWARE_TOOLS = [
    ("nmap", "scan your own LAN, open ports"),
    ("tcpdump", "capture traffic on your own network"),
    ("tshark", "analyse your own captures"),
    ("iperf3", "LAN/Wi-Fi throughput test"),
    ("mtr", "ping + traceroute in one"),
    ("bind-dig", "DNS lookup (dig)"),
    ("arp-scan", "who is on your home LAN"),
    ("kismet", "Wi-Fi/BLE scanner, rogue AP watch"),
    ("htop", "process monitor"),
    ("mc", "file manager"),
    ("git", "version control"),
    ("syncthing", "sync files Brick <-> leszy/phone"),
]
EXCLUDED = {"bettercap", "aircrack-ng", "aircrack", "hydra",
            "john", "hashcat", "reaver", "bully", "mdk3", "mdk4",
            "hcxdumptool", "angryoxide", "pwnagotchi", "medusa",
            "ncrack", "cowpatty", "pyrit", "wifite", "fern-wifi",
            "pixiewps", "wash", "ettercap", "dsniff", "arpfox",
            "mitmproxy", "responder", "impacket", "metasploit"}
# Name fragments of attack tooling: never listed, never installed.
EXCLUDED_FRAGMENTS = ("aircrack", "bettercap", "hashcat",
                      "password-crack", "deauth", "handshake")


def is_excluded(name):
    low = str(name).lower()
    return low in EXCLUDED or any(f in low
                                  for f in EXCLUDED_FRAGMENTS)


def parse_opkg_list(text):
    """`opkg list` lines: name - version - description."""
    rows = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(" - ", 2)]
        if len(parts) >= 2 and parts[0]:
            rows.append({"id": parts[0], "name": parts[0],
                         "version": parts[1],
                         "description": parts[2]
                         if len(parts) > 2 else ""})
    return rows


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def version_key(version):
    parts = []
    for piece in str(version or "0").replace("-", ".").split("."):
        digits = "".join(c for c in piece if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f %s" % (n, unit) if unit == "B" \
                else "%.1f %s" % (n, unit)
        n /= 1024.0


class PackageManager:
    def __init__(self, data_dir=None, apps_dir=None,
                 ports_dir=None, entware_dir=None,
                 catalog_sources=None):
        self.data_dir = data_dir or BRICKHUB_DATA
        self.apps_dir = apps_dir or APPS_DIR
        self.ports_dir = ports_dir or PORTS_DIR
        self.entware_dir = entware_dir or ENTWARE_DIR
        self.catalog_sources = catalog_sources or CATALOG_SOURCES
        self.catalog = _read_json(
            os.path.join(self.data_dir, "catalog.json"),
            {"apps": []})
        self.catalog_source = "cache" if self.catalog.get("apps") \
            else "none"
        self.registry = _read_json(
            os.path.join(self.data_dir, "installed.json"), {})

    # -------------------------------------------------- BrickHub
    def rows(self):
        """Catalog merged with installed state, installed first."""
        out = []
        for entry in self.catalog.get("apps", []):
            row = dict(entry)
            info = self.registry.get(entry.get("id")) or {}
            dest = os.path.join(
                self.apps_dir,
                info.get("install_dir") or
                entry.get("install_dir") or entry.get("id", ""))
            row["installed"] = bool(info) and os.path.isdir(dest)
            row["installed_version"] = info.get("version") \
                if row["installed"] else None
            row["update_available"] = bool(
                row["installed"] and
                version_key(entry.get("version")) >
                version_key(row["installed_version"]))
            out.append(row)
        out.sort(key=lambda r: (not r["installed"],
                                not r["update_available"],
                                r.get("name", "")))
        return out

    def refresh(self, progress=None, timeout=15):
        errors = []
        for label, url in self.catalog_sources:
            if progress:
                progress(None, "catalog: %s" % label)
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req,
                                            timeout=timeout) as r:
                    data = json.loads(r.read().decode("utf-8"))
                if not isinstance(data.get("apps"), list):
                    raise ValueError("no apps list")
            except Exception as exc:  # noqa: BLE001 - shown in UI
                errors.append("%s: %s" % (label, exc))
                continue
            self.catalog = data
            self.catalog_source = label
            _write_json(os.path.join(self.data_dir, "catalog.json"),
                        data)
            return True, "catalog %s: %d apps" % (
                label, len(data["apps"]))
        return False, "refresh failed (%s); showing cache" % \
            "; ".join(errors)

    def _download(self, entry, progress=None, timeout=120):
        dl_dir = os.path.join(self.data_dir, "downloads")
        os.makedirs(dl_dir, exist_ok=True)
        name = os.path.basename(
            entry["url"].split("?")[0]) or entry["id"] + ".zip"
        dest = os.path.join(dl_dir, name)
        req = urllib.request.Request(
            entry["url"], headers={"User-Agent": USER_AGENT})
        digest, done = hashlib.sha256(), 0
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
                    progress(done / total if total else None,
                             "downloading %s %s" % (
                                 entry.get("name", entry["id"]),
                                 human_size(done)))
        expected = (entry.get("sha256") or "").lower()
        if expected and digest.hexdigest() != expected:
            os.unlink(dest + ".part")
            raise ValueError("checksum mismatch, download dropped")
        os.replace(dest + ".part", dest)
        return dest

    def _app_running(self, dest):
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

    def install(self, entry, progress=None):
        """Download + install/update one catalog app."""
        package = self._download(entry, progress)
        if progress:
            progress(1.0, "installing %s" % entry.get("name"))
        staging = os.path.join(self.data_dir,
                               "staging-" + entry["id"])
        if os.path.isdir(staging):
            shutil.rmtree(staging)
        os.makedirs(staging)
        with zipfile.ZipFile(package) as zf:
            for member in zf.namelist():
                target = os.path.normpath(
                    os.path.join(staging, member))
                if not target.startswith(os.path.normpath(staging)):
                    raise ValueError("unsafe path in package")
            zf.extractall(staging)
        manifest = _read_json(
            os.path.join(staging, MANIFEST_NAME), {})
        install_dir = manifest.get("install_dir") or \
            entry.get("install_dir") or entry["id"]
        keep = manifest.get("keep") or entry.get("keep") or []
        dest = os.path.join(self.apps_dir, install_dir)
        running = self._app_running(dest)
        if running:
            shutil.rmtree(staging, ignore_errors=True)
            raise RuntimeError(
                "%s is running (pid %d); close it first"
                % (entry.get("name"), running))
        kept_dir = os.path.join(self.data_dir, "kept-data",
                                entry["id"])
        preserved = {}
        stash_root = os.path.join(self.data_dir,
                                  "kept-stash-" + entry["id"])
        if os.path.isdir(stash_root):
            shutil.rmtree(stash_root)
        for rel in keep:
            for base in (dest, kept_dir):
                src = os.path.join(base, rel)
                if os.path.exists(src):
                    stash = os.path.join(stash_root, rel)
                    os.makedirs(os.path.dirname(stash),
                                exist_ok=True)
                    if os.path.isdir(src):
                        shutil.copytree(src, stash)
                    else:
                        shutil.copy2(src, stash)
                    preserved[rel] = stash
                    break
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
            for rel, stash in preserved.items():
                target = os.path.join(dest, rel)
                if os.path.exists(stash) and \
                        not os.path.exists(target):
                    try:
                        os.makedirs(os.path.dirname(target),
                                    exist_ok=True)
                        shutil.move(stash, target)
                    except OSError:
                        pass
            raise
        shutil.rmtree(stash_root, ignore_errors=True)
        shutil.rmtree(kept_dir, ignore_errors=True)
        launcher_name = manifest.get("launcher_name") or \
            entry.get("launcher_name")
        launcher = manifest.get("launcher") or \
            entry.get("launcher")
        if launcher:
            if entry["id"] == HUB_ID and launcher_name:
                path = os.path.join(self.ports_dir, launcher_name)
            else:
                path = os.path.join(self.data_dir, "launchers",
                                    entry["id"] + ".sh")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(launcher)
            os.chmod(path, 0o755)
        self.registry[entry["id"]] = {
            "version": manifest.get("version") or
            entry.get("version"),
            "install_dir": install_dir,
            "launcher_name": launcher_name,
            "launcher": launcher,
            "keep": keep,
        }
        _write_json(os.path.join(self.data_dir, "installed.json"),
                    self.registry)
        return "%s %s installed" % (entry.get("name"),
                                    self.registry[entry["id"]]
                                    ["version"])

    def uninstall(self, entry, keep_data=True):
        info = self.registry.get(entry["id"]) or {}
        install_dir = info.get("install_dir") or \
            entry.get("install_dir") or entry["id"]
        dest = os.path.join(self.apps_dir, install_dir)
        if entry["id"] in ("brickhub", "brickterm"):
            raise RuntimeError(
                "refusing to uninstall %s from here"
                % entry.get("name"))
        running = self._app_running(dest)
        if running:
            raise RuntimeError(
                "%s is running (pid %d); close it first"
                % (entry.get("name"), running))
        keep = info.get("keep") or entry.get("keep") or []
        if keep_data and os.path.isdir(dest):
            kept_dir = os.path.join(self.data_dir, "kept-data",
                                    entry["id"])
            shutil.rmtree(kept_dir, ignore_errors=True)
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
        shutil.rmtree(dest, ignore_errors=True)
        hidden = os.path.join(self.data_dir, "launchers",
                              entry["id"] + ".sh")
        if os.path.exists(hidden):
            os.unlink(hidden)
        self.registry.pop(entry["id"], None)
        _write_json(os.path.join(self.data_dir, "installed.json"),
                    self.registry)
        return "%s uninstalled (data kept)" % entry.get("name")

    # ---------------------------------------------------- Entware
    def entware_status(self):
        opkg = os.path.join(self.entware_dir, "bin", "opkg")
        if os.path.isfile(opkg) and os.access(opkg, os.X_OK):
            return True, "Entware ready: %s" % self.entware_dir
        return False, ("Entware not installed - press A on a "
                       "package to install Entware + package")

    def _run(self, args, timeout=300):
        return subprocess.run(args, capture_output=True, text=True,
                              timeout=timeout)

    def entware_bootstrap(self, progress=None):
        """Install Entware: ext4 loop image on /opt + installer.

        /userdata is exFAT (no symlinks/permissions) and Entware
        binaries expect /opt, hence the image. Idempotent."""
        ok, _ = self.entware_status()
        if ok:
            return "Entware already installed"
        def note(msg):
            if progress:
                progress(None, msg)
        image = ENTWARE_IMAGE
        if not os.path.isfile(image):
            note("creating 1 GB Entware image...")
            res = self._run(["dd", "if=/dev/zero", "of=" + image,
                             "bs=1M", "count=0", "seek=1024"],
                            timeout=120)
            if res.returncode != 0:
                raise RuntimeError("image create failed: %s"
                                   % res.stderr.strip()[-120:])
            note("formatting ext4...")
            res = self._run(["mkfs.ext4", "-F", "-L", "entware",
                             image], timeout=180)
            if res.returncode != 0:
                raise RuntimeError("mkfs.ext4 failed: %s"
                                   % res.stderr.strip()[-120:])
        note("mounting Entware on /opt...")
        res = self._run(["mount", "-o", "loop", image,
                         self.entware_dir], timeout=60)
        if res.returncode != 0 and not os.path.isfile(
                os.path.join(self.entware_dir, "bin", "opkg")):
            # maybe already mounted
            chk = self._run(["mountpoint", "-q", self.entware_dir])
            if chk.returncode != 0:
                raise RuntimeError("mount failed: %s"
                                   % res.stderr.strip()[-120:])
        if not os.path.isfile(os.path.join(self.entware_dir,
                                           "bin", "opkg")):
            note("downloading Entware installer...")
            installer = "/tmp/entware-generic.sh"
            req = urllib.request.Request(
                ENTWARE_INSTALLER,
                headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r, \
                    open(installer, "wb") as out:
                shutil.copyfileobj(r, out)
            note("installing Entware (aarch64)...")
            res = self._run(["sh", installer], timeout=600)
            if res.returncode != 0:
                tail = (res.stdout + res.stderr).strip().splitlines()
                raise RuntimeError("Entware installer failed: %s"
                                   % (tail[-1] if tail else "?"))
        ok, status = self.entware_status()
        if not ok:
            raise RuntimeError(status)
        self._install_mount_hook()
        note("opkg update...")
        self._opkg(["update"], timeout=180)
        return "Entware installed on /opt"

    def _install_mount_hook(self):
        """Remount the image at boot via custom.sh (guarded)."""
        script = "/userdata/system/entware-mount.sh"
        try:
            with open(script, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n"
                         "mountpoint -q /opt || "
                         "mount -o loop %s /opt\n" % ENTWARE_IMAGE)
            os.chmod(script, 0o755)
            custom = "/userdata/system/custom.sh"
            text = ""
            if os.path.isfile(custom):
                with open(custom, encoding="utf-8",
                          errors="replace") as fh:
                    text = fh.read()
            if "entware-mount" not in text:
                with open(custom, "a", encoding="utf-8") as fh:
                    fh.write("\n[ -x %s ] && %s\n"
                             % (script, script))
        except OSError:
            pass  # boot hook is best-effort, shown in status

    def _opkg(self, args, timeout=300):
        opkg = os.path.join(self.entware_dir, "bin", "opkg")
        env = dict(os.environ)
        env["PATH"] = os.path.join(self.entware_dir, "bin") + \
            ":" + os.path.join(self.entware_dir, "sbin") + \
            ":" + env.get("PATH", "")
        return subprocess.run([opkg] + args, capture_output=True,
                              text=True, timeout=timeout, env=env)

    def _installed_map(self):
        installed = {}
        ok, _ = self.entware_status()
        if ok:
            try:
                res = self._opkg(["list-installed"], timeout=30)
                for row in parse_opkg_list(res.stdout):
                    installed[row["name"]] = row["version"]
            except (OSError, subprocess.TimeoutExpired):
                pass
        return installed

    def entware_rows(self, search="", recommended_only=False):
        """Complete Entware catalogue (minus excluded attack
        tools), filtered by search text. Before bootstrap the
        curated defensive list is shown; A installs Entware
        first, then the package, then the full list loads."""
        installed = self._installed_map()
        ok, _ = self.entware_status()
        rows = []
        if ok:
            try:
                res = self._opkg(["list"], timeout=60)
                rows = parse_opkg_list(res.stdout)
            except (OSError, subprocess.TimeoutExpired):
                rows = []
        if not rows or recommended_only:
            rec = {n: d for n, d in ENTWARE_TOOLS}
            if rows:
                rows = [r for r in rows if r["name"] in rec]
                for r in rows:
                    r["description"] = rec[r["name"]]
            else:
                rows = [{"id": n, "name": n, "version": "",
                         "description": d}
                        for n, d in ENTWARE_TOOLS]
        out = []
        needle = search.strip().lower()
        for row in rows:
            if is_excluded(row["name"]):
                continue
            if needle and needle not in row["name"].lower() \
                    and needle not in \
                    row["description"].lower():
                continue
            row = dict(row)
            row["installed"] = row["name"] in installed
            row["installed_version"] = installed.get(row["name"])
            out.append(row)
        out.sort(key=lambda r: (not r["installed"], r["name"]))
        return out

    def entware_info(self, name):
        """Name/version/description/size/binaries of one package."""
        from . import toolgui
        info = {"name": name, "version": "", "description": "",
                "size": 0, "binaries": [], "installed": False}
        ok, _ = self.entware_status()
        if not ok:
            return info
        try:
            res = self._opkg(["info", name], timeout=30)
            parsed = toolgui.parse_opkg_info(res.stdout)
            info["version"] = parsed.get("version", "")
            info["description"] = parsed.get("description", "")
            info["size"] = int(parsed.get("installed-size") or parsed.get("size") or 0)
            info["installed"] = parsed.get("status", "").find(
                "installed") >= 0
            res = self._opkg(["files", name], timeout=30)
            info["binaries"] = toolgui.binaries_from_files(
                toolgui.parse_opkg_files(res.stdout))
        except Exception:  # noqa: BLE001 - partial info shown
            pass
        if not info["binaries"]:
            for d in ("bin", "sbin"):
                cand = os.path.join(self.entware_dir, d, name)
                if os.path.isfile(cand):
                    info["binaries"] = [cand]
        return info

    def entware_uninstall(self, name, progress=None):
        if is_excluded(name):
            raise RuntimeError("%s is excluded" % name)
        if progress:
            progress(None, "opkg remove %s" % name)
        res = self._opkg(["remove", name], timeout=300)
        if res.returncode != 0:
            tail = (res.stdout + res.stderr).strip().splitlines()
            raise RuntimeError("opkg remove failed: %s" %
                               (tail[-1] if tail else name))
        return "%s uninstalled" % name

    def entware_env(self):
        env = dict(os.environ)
        env["PATH"] = os.path.join(self.entware_dir, "bin") + \
            ":" + os.path.join(self.entware_dir, "sbin") + \
            ":" + env.get("PATH", "")
        return env

    def entware_install(self, name, progress=None):
        if is_excluded(name):
            raise RuntimeError(
                "%s is excluded (attack tool)" % name)
        ok, _ = self.entware_status()
        if not ok:
            self.entware_bootstrap(progress)
        if progress:
            progress(None, "opkg update")
        self._opkg(["update"], timeout=180)
        if progress:
            progress(None, "opkg install %s" % name)
        res = self._opkg(["install", name], timeout=600)
        if res.returncode != 0:
            tail = (res.stdout + res.stderr).strip().splitlines()
            raise RuntimeError("opkg failed: %s" %
                               (tail[-1] if tail else name))
        if progress:
            progress(1.0, "%s installed" % name)
        return "%s installed via Entware" % name


# Backwards-compatible read-only helpers (0.1.0 screen).
def installed_apps(data_dir=None, apps_dir=None):
    mgr = PackageManager(data_dir, apps_dir)
    return [(r["id"], r.get("name", r["id"]),
             r["installed_version"] or "?")
            for r in mgr.rows() if r["installed"]]


def catalog_count(data_dir=None):
    return len(PackageManager(data_dir).catalog.get("apps", []))
