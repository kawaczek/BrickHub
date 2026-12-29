#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""brickpkg - command-line package installer for the TrimUI Brick.

The BrickHub catalog is the package manager: this tool is its
SSH-friendly twin for installs from leszy / a shell. Packages
are zips built by tools/build_packages.py (on leszy: cross
aarch64 in ~/cegla-build for native tools, plain zip for Python
apps), installed to /userdata/system/apps/<install_dir>, with
hidden launchers in .brickhub/launchers (only BrickHub itself
shows in Ports). SHA-256 from the catalog is verified.

Usage (on the Brick, or with --root for a staging tree):
  brickpkg.py list
  brickpkg.py installed
  brickpkg.py install <id> [--catalog catalog.json]
  brickpkg.py install-zip <id> <package.zip>
  brickpkg.py uninstall <id> [--purge]

External tools (nmap, tcpdump, iperf3 ...) come from Entware:
  /userdata/entware/bin/opkg install nmap tcpdump iperf3
See docs/instalator-pakietow.md.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile

DEFAULT_ROOT = "/userdata/system/apps"


def paths(root):
    return {
        "apps": root,
        "data": os.path.join(root, ".brickhub"),
        "launchers": os.path.join(root, ".brickhub", "launchers"),
        "installed": os.path.join(root, ".brickhub", "installed.json"),
        "catalog": os.path.join(root, ".brickhub", "catalog.json"),
    }


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)


def load_catalog(path):
    catalog = read_json(path, {})
    return {a["id"]: a for a in catalog.get("apps", []) if a.get("id")}


def cmd_list(args):
    catalog = load_catalog(args.catalog or paths(args.root)["catalog"])
    installed = read_json(paths(args.root)["installed"], {})
    for app_id in sorted(catalog):
        entry = catalog[app_id]
        mark = "installed %s" % installed[app_id].get("version", "?") \
            if app_id in installed else "-"
        print("%-16s %-10s %s (%s)" % (app_id, entry.get("version"),
                                       entry.get("name"), mark))
    print("%d apps in catalog" % len(catalog))
    return 0


def cmd_installed(args):
    installed = read_json(paths(args.root)["installed"], {})
    for app_id in sorted(installed):
        print("%-16s %s" % (app_id,
                            installed[app_id].get("version", "?")))
    print("%d installed" % len(installed))
    return 0


def install_zip(args, entry, package_path):
    p = paths(args.root)
    expected = entry.get("sha256")
    if expected:
        digest = hashlib.sha256()
        with open(package_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            print("SHA-256 mismatch, refusing to install")
            return 1
    dest = os.path.join(p["apps"], entry.get("install_dir",
                                              entry["id"]))
    keep = entry.get("keep", [])
    saved = {}
    for rel in keep:
        src = os.path.join(dest, rel)
        if os.path.exists(src):
            tmp = src + ".brickpkg-keep"
            if os.path.isdir(src):
                shutil.copytree(src, tmp, dirs_exist_ok=True)
            else:
                shutil.copy2(src, tmp)
            saved[rel] = tmp
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(package_path) as zf:
        for name in zf.namelist():
            target = os.path.normpath(os.path.join(dest, name))
            if not target.startswith(os.path.normpath(dest)):
                print("unsafe path in package: %s" % name)
                return 1
        zf.extractall(dest)
    for rel, tmp in saved.items():
        target = os.path.join(dest, rel)
        if os.path.isdir(tmp):
            shutil.copytree(tmp, target, dirs_exist_ok=True)
            shutil.rmtree(tmp)
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(tmp, target)
    launcher = entry.get("launcher")
    if launcher:
        if entry["id"] == "brickhub":
            ports = os.environ.get("BRICKPKG_PORTS",
                                   "/userdata/roms/ports")
            launcher_path = os.path.join(
                ports, entry.get("launcher_name", "BrickHub.sh"))
        else:
            os.makedirs(p["launchers"], exist_ok=True)
            launcher_path = os.path.join(
                p["launchers"],
                entry.get("launcher_name", entry["id"] + ".sh"))
        os.makedirs(os.path.dirname(launcher_path), exist_ok=True)
        with open(launcher_path, "w", encoding="utf-8") as fh:
            fh.write(launcher)
        os.chmod(launcher_path, 0o755)
    installed = read_json(p["installed"], {})
    installed[entry["id"]] = {
        "version": entry.get("version"),
        "install_dir": entry.get("install_dir", entry["id"]),
        "launcher": launcher,
    }
    write_json(p["installed"], installed)
    print("installed %s %s -> %s" % (entry["id"],
                                     entry.get("version"), dest))
    return 0


def cmd_install(args):
    catalog = load_catalog(args.catalog or paths(args.root)["catalog"])
    entry = catalog.get(args.id)
    if not entry:
        print("no such app in catalog: %s" % args.id)
        return 1
    package = args.package
    if not package:
        print("download %s first (BrickHub Store does this), "
              "then install-zip" % entry.get("url"))
        return 1
    return install_zip(args, entry, package)


def cmd_install_zip(args):
    catalog = load_catalog(args.catalog or paths(args.root)["catalog"])
    entry = catalog.get(args.id, {"id": args.id,
                                  "install_dir": args.id})
    return install_zip(args, entry, args.package)


def cmd_uninstall(args):
    p = paths(args.root)
    installed = read_json(p["installed"], {})
    info = installed.get(args.id, {})
    dest = os.path.join(p["apps"],
                        info.get("install_dir", args.id))
    if os.path.isdir(dest):
        if args.purge:
            shutil.rmtree(dest)
        else:
            # keep-data: move aside, BrickHub convention
            aside = dest + ".brickpkg-data"
            if os.path.exists(aside):
                shutil.rmtree(aside)
            shutil.move(dest, aside)
            print("data kept in %s (use --purge to delete)" % aside)
    launcher = os.path.join(p["launchers"], args.id + ".sh")
    for cand in (launcher,
                 os.path.join(p["launchers"],
                              info.get("launcher_name", ""))):
        if cand and os.path.isfile(cand):
            os.remove(cand)
    installed.pop(args.id, None)
    write_json(p["installed"], installed)
    print("uninstalled %s" % args.id)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=DEFAULT_ROOT,
                        help="apps root (default %(default)s)")
    parser.add_argument("--catalog", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("installed")
    p_install = sub.add_parser("install")
    p_install.add_argument("id")
    p_install.add_argument("--package", default=None)
    p_zip = sub.add_parser("install-zip")
    p_zip.add_argument("id")
    p_zip.add_argument("package")
    p_un = sub.add_parser("uninstall")
    p_un.add_argument("id")
    p_un.add_argument("--purge", action="store_true")
    args = parser.parse_args(argv)
    return {"list": cmd_list, "installed": cmd_installed,
            "install": cmd_install, "install-zip": cmd_install_zip,
            "uninstall": cmd_uninstall}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
