# -*- coding: utf-8 -*-
"""Flipper Zero .sub file import/export (RAW protocol).

Format (Flipper "SubGhz RAW" files):
    Filetype: Flipper SubGhz RAW File
    Version: 1
    Frequency: 433920000
    Preset: FuriHalSubGhzPresetOok650Async
    Protocol: RAW
    RAW_Data: 350 -1050 350 -350 ...
RAW_Data lines hold signed microsecond durations (positive = carrier
on, negative = off), wrapped so a line stays readable. Flipper itself
wraps at 512 values per line; we do the same.
"""
import os
import re

MAX_PER_LINE = 512
_HEADER = [
    ("Filetype", "Flipper SubGhz RAW File"),
    ("Version", "1"),
]


class SubFileError(Exception):
    pass


def dumps_sub(freq_hz, timings, preset="FuriHalSubGhzPresetOok650Async"):
    lines = ["%s: %s" % kv for kv in _HEADER]
    lines.append("Frequency: %d" % int(freq_hz))
    lines.append("Preset: %s" % preset)
    lines.append("Protocol: RAW")
    vals = [str(int(t)) for t in timings if int(t) != 0]
    for i in range(0, len(vals), MAX_PER_LINE):
        lines.append("RAW_Data: " + " ".join(vals[i:i + MAX_PER_LINE]))
    return "\n".join(lines) + "\n"


def loads_sub(text):
    """Parse .sub text -> (freq_hz, timings list). Raises SubFileError."""
    freq, timings, _preset = loads_sub_full(text)
    return freq, timings


def loads_sub_full(text):
    """Parse .sub text -> (freq_hz, timings, preset_string_or_None)."""
    freq = None
    timings = []
    protocol = None
    preset = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if key == "Frequency":
            try:
                freq = int(value)
            except ValueError:
                raise SubFileError("bad Frequency: %r" % value)
        elif key == "Protocol":
            protocol = value
        elif key == "Preset":
            preset = value
        elif key == "RAW_Data":
            for tok in value.split():
                try:
                    timings.append(int(tok))
                except ValueError:
                    raise SubFileError("bad RAW_Data value: %r" % tok)
    if protocol is not None and protocol != "RAW":
        raise SubFileError("unsupported protocol: %s (RAW only)" % protocol)
    if freq is None:
        raise SubFileError("missing Frequency")
    if not timings:
        raise SubFileError("missing RAW_Data")
    return freq, timings, preset


def save_sub(path, freq_hz, timings,
             preset="FuriHalSubGhzPresetOok650Async"):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(dumps_sub(freq_hz, timings, preset=preset))
    return path


def load_sub(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return loads_sub(f.read())


def load_sub_full(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return loads_sub_full(f.read())


def list_sub_files(directory):
    """Sorted .sub names in a directory, recursing into subdirs.

    Top-level files come back as plain names; files in a subdir as
    relative paths ("princeton/ev1527-....sub") so callers can
    os.path.join(directory, name) either way. Recursion matters:
    0.4.2 and earlier saved "Princeton/EV1527" signals into a
    captures/princeton/ subdir (slash in the protocol name) where
    a top-level-only listing never showed them in Saved/Send.
    """
    found = []
    for base, _dirs, filenames in os.walk(directory):
        for name in filenames:
            if name.lower().endswith(".sub"):
                found.append(os.path.relpath(
                    os.path.join(base, name), directory))
    return sorted(found)


def _unique_top_name(directory, rel_path, taken):
    """Collision-free top-level name for a subdir .sub file.

    Plain file name first; on collision prefix the subdir chain
    ("princeton-ev1527-....sub"), then -2, -3, ... Comparison is
    case-insensitive (the device filesystem may be). `taken` is a
    set of lower-cased names already present/planned; the chosen
    name is added to it.
    """
    parts = rel_path.split(os.sep)
    base = parts[-1]
    candidates = [base]
    if len(parts) > 1:
        candidates.append("-".join(parts[:-1] + [base]))
    stem, ext = os.path.splitext(candidates[-1])
    candidates += ["%s-%d%s" % (stem, n, ext) for n in range(2, 100)]
    for cand in candidates:
        cand = safe_filename(cand)
        if cand.lower() not in taken and not os.path.exists(
                os.path.join(directory, cand)):
            taken.add(cand.lower())
            return cand
    return None


def flatten_sub_files(directory):
    """Move .sub files from subdirectories of `directory` to its
    top level (startup migration for the captures/princeton/ bug).
    Never overwrites: collisions get the subdir as a name prefix.
    Emptied subdirectories are removed. Returns [(old_rel, new)]
    for the files actually moved."""
    moved = []
    if not os.path.isdir(directory):
        return moved
    taken = set()
    try:
        taken = {n.lower() for n in os.listdir(directory)}
    except OSError:
        return moved
    for rel in list_sub_files(directory):
        if os.sep not in rel:
            continue
        new = _unique_top_name(directory, rel, taken)
        if new is None:
            continue
        try:
            os.rename(os.path.join(directory, rel),
                      os.path.join(directory, new))
        except OSError:
            continue
        moved.append((rel, new))
    # drop subdirectories left empty (bottom-up; rmdir is a no-op
    # failure on any dir still holding other files)
    for base, dirs, _files in os.walk(directory, topdown=False):
        if os.path.normpath(base) == os.path.normpath(directory):
            continue
        try:
            os.rmdir(base)
        except OSError:
            pass
    return moved


_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")
_SEPARATORS = re.compile(r"[/\\]+")


def safe_filename(name):
    """One safe file name (never a path): path separators become
    "-", every other special character "_". This is what keeps a
    protocol name like "Princeton/EV1527" from creating a
    captures/princeton/ subdir invisible to Saved/Send."""
    name = _SEPARATORS.sub("-", str(name))
    name = _SAFE.sub("_", name).strip("._-") or "capture"
    if not name.lower().endswith(".sub"):
        name += ".sub"
    return name
