"""
BrickArchive Engine - Internet Archive (archive.org) Search, Companion Detection & Downloader
Standalone backend for TrimUI Brick (Knulli): saves directly to /userdata/roms/<system>/
and handles multi-file games (.cue/.bin, .gdi, .m3u, patches .ips/.bps, manuals, boxart, .zip/.7z).
"""

import html
import io
import json
import os
import posixpath
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

USER_AGENT = "BrickArchive/2.0 (TrimUI Brick Knulli)"

ROM_EXTS = {
    ".gba", ".gbc", ".gb", ".nes", ".fds", ".sfc", ".smc",
    ".n64", ".z64", ".v64", ".nds", ".md", ".gen", ".smd",
    ".sms", ".gg", ".pce", ".ngp", ".ngc", ".ws", ".wsc",
    ".a26", ".lnx", ".cso", ".pbp", ".chd", ".iso", ".cue",
    ".gdi", ".ccd", ".img", ".sub", ".m3u", ".p8", ".zip", ".7z", ".sh",
}

COMPANION_EXTS = {
    ".bin", ".raw", ".wav", ".iso", ".img", ".sub", ".ccd", ".cue", ".gdi", ".m3u",
    ".sbi", ".ips", ".bps", ".ups", ".xdelta", ".txt", ".nfo", ".md", ".pdf",
    ".png", ".jpg", ".jpeg", ".sav", ".srm",
}

METADATA_SKIP_EXTS = {".xml", ".sqlite", ".torrent", ".json", ".md5", ".sha1"}

DISC_SYSTEMS = {"psx", "psp", "dreamcast", "segacd", "pcenginecd", "saturn", "3do"}
ARCADE_SYSTEMS = {"fbneo", "mame", "arcade", "neogeo"}
DEDUP_SYSTEMS = {
    "nes", "snes", "gb", "gbc", "gba",
    "megadrive", "mastersystem", "gamegear",
    "n64", "nds", "pcengine", "ngp", "wonderswan",
    "atari2600", "atari7800", "lynx",
}
CART_DEDUP_EXTS = {
    ".nes", ".fds", ".sfc", ".smc", ".gb", ".gbc", ".gba",
    ".md", ".gen", ".smd", ".sms", ".gg", ".n64", ".z64", ".v64",
    ".nds", ".pce", ".ngp", ".ngc", ".ws", ".wsc", ".a26", ".a78", ".lnx",
}
_JUNK_BRACKET_RE = re.compile(r"\[(?:b|o|p|h|t|f)\d*[^\]]*\]")
_JUNK_PAREN_RE = re.compile(r"\((?:beta|proto|sample|demo|kiosk|competition|test\s*program|program|promo|aftermarket|pirate)[^)]*\)", re.I)
_TAG_STRIP_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")


def _is_junk_rom(name: str) -> bool:
    stem = Path(name).stem
    return bool(_JUNK_BRACKET_RE.search(stem) or _JUNK_PAREN_RE.search(stem))


def _rom_base_key(name: str) -> str:
    stem = Path(name).stem
    cleaned = _TAG_STRIP_RE.sub("", stem)
    cleaned = re.sub(r"[\[\]\(\)]+$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    m = re.match(r"^(.+),\s*(the|a|an)$", cleaned)
    if m:
        cleaned = f"{m.group(2)} {m.group(1)}"
    return re.sub(r"[^a-z0-9]+", " ", cleaned).strip() or stem.lower()


def _rom_quality_score(name: str) -> Tuple[int, int, str]:
    stem = Path(name).stem
    low = stem.lower()
    score = 0
    if "[b" in stem:
        score -= 3000
    if "[o" in stem:
        score -= 2600
    if "[p" in stem or "(pirate" in low:
        score -= 2200
    if "[h" in stem:
        score -= 2000
    if "[t" in stem:
        score -= 1800
    if "[f" in stem:
        score -= 1400
    if _JUNK_PAREN_RE.search(stem):
        score -= 1600
    if "[a" in stem or "(alt" in low:
        score -= 250
    if "[!]" in stem:
        score += 200
    if "(pl)" in low or "(pol" in low or "[t+pol" in low:
        score += 950
    elif "[t+eng" in low or "[t-eng" in low:
        score += 860
    elif any(t in low for t in ("(w)", "(world)", "(ue)", "(eu)", "(usa, europe)")):
        score += 850
    elif any(t in low for t in ("(u)", "(usa)", "(ju)", "(jue)")):
        score += 820
    elif any(t in low for t in ("(e)", "(europe)", "(uk)", "(en)")):
        score += 780
    elif "(unl)" in low:
        score += 500
    elif any(t in low for t in ("(j)", "(japan)")):
        score += 350
    elif re.search(r"\([a-z]{1,3}\)", low):
        score += 300
    else:
        score += 450
    if any(t in low for t in ("collection)", "virtual console)", "switch)", "classic mini)")):
        score -= 25
    return (score, -len(name), name.lower())


JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}

KNULLI_SYSTEMS = [
    "auto", "gba", "gbc", "gb", "nes", "snes", "n64", "nds",
    "psx", "psp", "megadrive", "mastersystem", "gamegear", "segacd",
    "pcengine", "fbneo", "mame", "arcade", "neogeo",
    "dreamcast", "atari2600", "atari7800", "lynx", "ngp", "wonderswan",
    "pico8", "ports", "scummvm", "bios",
]

EXT_SYSTEM_MAP = {
    ".gba": "gba",
    ".gbc": "gbc",
    ".gb": "gb",
    ".nes": "nes",
    ".fds": "nes",
    ".sfc": "snes",
    ".smc": "snes",
    ".n64": "n64",
    ".z64": "n64",
    ".v64": "n64",
    ".nds": "nds",
    ".md": "megadrive",
    ".gen": "megadrive",
    ".smd": "megadrive",
    ".sms": "mastersystem",
    ".gg": "gamegear",
    ".pce": "pcengine",
    ".ngp": "ngp",
    ".ngc": "ngp",
    ".ws": "wonderswan",
    ".wsc": "wonderswan",
    ".a26": "atari2600",
    ".lnx": "lynx",
    ".cso": "psp",
    ".pbp": "psp",
    ".gdi": "dreamcast",
    ".cue": "psx",
    ".chd": "psx",
    ".iso": "psp",
    ".p8": "pico8",
    ".sh": "ports",
}


def get_roms_root() -> Path:
    """Return Knulli /userdata/roms on TrimUI Brick, or ~/BrickROMs on PC."""
    if os.path.isdir("/userdata/roms"):
        return Path("/userdata/roms")
    return Path.home() / "BrickROMs"


def detect_system(filename: str, item_hint: str = "") -> Optional[str]:
    """Guess Knulli target system from filename extension and optional item title/id."""
    lower = filename.lower()
    if lower.endswith(".p8.png"):
        return "pico8"
    ext = Path(lower).suffix
    if ext in EXT_SYSTEM_MAP:
        sys_name = EXT_SYSTEM_MAP[ext]
        if ext in (".chd", ".cue", ".iso") and item_hint:
            h = item_hint.lower()
            if "dreamcast" in h:
                return "dreamcast"
            if "psp" in h or "playstation portable" in h:
                return "psp"
            if "sega cd" in h or "mega-cd" in h or "megacd" in h:
                return "segacd"
            if "pc engine" in h or "turbografx" in h:
                return "pcenginecd"
        return sys_name

    checks = [
        (["game boy advance", "gba"], "gba"),
        (["game boy color", "gbc"], "gbc"),
        (["game boy", "gameboy"], "gb"),
        (["super nintendo", "snes", "super famicom"], "snes"),
        (["nintendo ds", "nds"], "nds"),
        (["nintendo 64", "n64"], "n64"),
        (["atari 2600", "atari2600"], "atari2600"),
        (["atari 7800", "atari7800"], "atari7800"),
        (["sega genesis", "mega drive", "megadrive", "genesis"], "megadrive"),
        (["master system"], "mastersystem"),
        (["game gear"], "gamegear"),
        (["sega cd", "mega cd", "megacd"], "segacd"),
        (["playstation portable", "psp"], "psp"),
        (["playstation", "psx", "ps1"], "psx"),
        (["pc engine", "turbografx", "tg-16", "tg16"], "pcengine"),
        (["finalburn", "fbneo", "fbn"], "fbneo"),
        (["neogeo", "neo geo", "neo-geo"], "neogeo"),
        (["mame", "arcade"], "mame"),
        (["dreamcast"], "dreamcast"),
        (["pico-8", "pico8"], "pico8"),
        (["nes", "famicom"], "nes"),
    ]
    for source_txt in (lower, (item_hint or "").lower()):
        if not source_txt:
            continue
        for keys, target in checks:
            for k in keys:
                if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", source_txt):
                    return target
    return None


def _clean_stem(name: str) -> str:
    """Normalize filename stem for companion matching (strips Track/Disc suffixes)."""
    stem = Path(name).stem
    stem = re.sub(r"\s*\((?:Track|Disc|Disk|CD)\s*\d+[^)]*\)", "", stem, flags=re.IGNORECASE)
    return stem.strip()


def _is_archive_host(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
    return host == "archive.org" or host.endswith(".archive.org")


def _auth_file_path() -> Path:
    return Path(__file__).resolve().parent / ".ia_auth.json"


def load_ia_auth() -> dict:
    p = _auth_file_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_ia_auth_summary() -> dict:
    auth = load_ia_auth()
    cookies = auth.get("cookies") or {}
    return {
        "logged_in": bool(cookies.get("logged-in-user") and cookies.get("logged-in-sig")),
        "screenname": str(auth.get("screenname") or ""),
    }


def ia_headers_for_url(url: str) -> Dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if not _is_archive_host(url):
        return headers
    auth = load_ia_auth()
    cookies = auth.get("cookies") or {}
    u, sig = cookies.get("logged-in-user"), cookies.get("logged-in-sig")
    if u and sig:
        headers["Cookie"] = f"logged-in-user={u}; logged-in-sig={sig}"
    s3 = auth.get("s3") or {}
    acc, sec = s3.get("access"), s3.get("secret")
    if acc and sec:
        headers["Authorization"] = f"LOW {acc}:{sec}"
    return headers


class _ArchiveRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        for k, v in ia_headers_for_url(new_req.full_url).items():
            new_req.add_unredirected_header(k, v)
        if not _is_archive_host(new_req.full_url):
            new_req.headers.pop("Cookie", None)
            new_req.headers.pop("Authorization", None)
        return new_req


def ia_urlopen(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers=ia_headers_for_url(url))
    opener = urllib.request.build_opener(_ArchiveRedirectHandler())
    return opener.open(req, timeout=timeout)


def _http_get_json(url: str, timeout: int = 15) -> dict:
    with ia_urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_get_text(url: str, timeout: int = 10) -> str:
    with ia_urlopen(url, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


INCOMPATIBLE_ARCHIVE_RE = re.compile(
    r"(?:windows(?:\s+(?:3\.1|95|98|me|2000|xp|vista|7|8|10|11))?\b|\bfor\s+windows\b|\bmicrosoft\s+windows\b|\bwin(?:32|64|xp|10|11)\b|"
    r"\bplaystation\s*[2345]\b|\bps[2345]\b|\bps\s*vita\b|\bpsvita\b|\bsony\s*ps[2345]\b|"
    r"\bxbox(?:\s*(?:360|one|series))?\b|\bwii(?:\s*u)?\b|\bnintendo\s*switch\b|\bswitch\s*(?:nsp|xci)\b|"
    r"\b(?:nintendo\s*)?3ds\b|\bgamecube\b|\bandroid\b|\bmacos\b|\bmac\s*os\b|\bipad\b|\biphone\b|\b\.?ipa\b|\b\.?apk\b|"
    r"\bmicrosoft\s+office\b|\badobe\b|\bphotoshop\b|\bvmware\b|\bpc\s*(?:dvd|cd-?rom|game|editions?|ports?|repack|full|rip)\b|\[pc\]|\bfor\s+pc\b|"
    r"\bsetup\.exe\b|\brepack\b|\bfitgirl\b|\bdefinitive\s*edition\b|\bmixmods\b|\bcleo\b|"
    r"\b(?:gta|grand\s+theft\s+auto)\s*(?:iv|v|vi|4|5|6|sa|san\s+andreas)\b|\bsan\s+andreas\b)",
    re.I,
)

INCOMPATIBLE_FILE_EXTS = {
    ".exe", ".msi", ".bat", ".cmd", ".dll", ".com", ".dmg", ".pkg",
    ".apk", ".ipa", ".nsp", ".xci", ".cia", ".3ds", ".rvz", ".wbfs",
    ".xiso", ".vpk", ".appimage", ".deb", ".rpm",
}

BRICK_SOLR_HINT = (
    '(homebrew OR no-intro OR redump OR tosec OR gba OR gbc OR gb OR nes OR snes OR n64 OR nds '
    'OR ps1 OR psx OR "playstation 1" OR psp OR "playstation portable" OR dreamcast OR genesis OR megadrive '
    'OR "mega drive" OR "master system" OR "game gear" OR atari OR pico-8 OR mame OR fbneo OR neogeo '
    'OR scummvm OR wonderswan OR "pc engine" OR turbografx OR segacd OR "sega cd")'
)


def is_brick_compatible_item(title: str, identifier: str = "", subject: str = "", query: str = "") -> bool:
    """Return False if archive item looks like Windows/macOS/Android or modern consoles (PS2-PS5/Xbox/Switch/3DS/Wii/GC)."""
    blob = f"{title} {identifier} {subject}"
    if INCOMPATIBLE_ARCHIVE_RE.search(blob):
        return False
    return True


def _clean_text(value, limit=600) -> str:
    """Plain text from archive.org fields (may hold HTML/lists)."""
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value if v)
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _year_of(value) -> str:
    match = re.search(r"(19|20)\d\d", str(value or ""))
    return match.group(0) if match else ""


def search_archive(query: str, rows: int = 30, page: int = 1, brick_only: bool = True, include_restricted: Optional[bool] = None) -> dict:
    """Search software items on archive.org (prioritizing title matches and Brick platforms)."""
    q = (query or "").strip()
    if not q:
        return {"ok": True, "items": [], "num_found": 0}

    allow_restricted = get_ia_auth_summary()["logged_in"] if include_restricted is None else bool(include_restricted)
    fetch_rows = max(rows * 3, 60) if brick_only else rows

    def _run_q(expr: str) -> dict:
        rest_clause = "" if allow_restricted else " AND NOT access-restricted-item:true"
        full_q = f"({expr}) AND mediatype:software{rest_clause}"
        params = urllib.parse.urlencode({
            "q": full_q,
            "fl[]": ["identifier", "title", "downloads", "item_size",
                     "subject", "description", "date", "collection",
                     "creator"],
            "sort[]": "downloads desc",
            "rows": fetch_rows,
            "page": page,
            "output": "json",
        }, doseq=True)
        return _http_get_json(f"https://archive.org/advancedsearch.php?{params}")

    has_ops = (":" in q or " AND " in q or " OR " in q)
    if not has_ops:
        q = re.sub(r'([+\-!(){}\[\]^"~*?:\\/])', r"\\\1", q)
    if has_ops:
        data = _run_q(f"({q}) AND {BRICK_SOLR_HINT}" if brick_only else q)
    else:
        t_expr = f"(title:({q})) AND {BRICK_SOLR_HINT}" if brick_only else f"title:({q})"
        data = _run_q(t_expr)
        if int(data.get("response", {}).get("numFound") or 0) == 0:
            b_expr = f"(title:({q}) OR subject:({q}) OR ({q}))"
            if brick_only:
                b_expr = f"({b_expr}) AND {BRICK_SOLR_HINT}"
            data = _run_q(b_expr)

    resp = data.get("response", {})
    items = []
    filtered_out = 0
    for doc in resp.get("docs", []):
        title_str = str(doc.get("title") or doc.get("identifier", ""))
        ident_str = str(doc.get("identifier", ""))
        subj_str = str(doc.get("subject") or "")
        if brick_only and not is_brick_compatible_item(title_str, ident_str, subj_str, q):
            filtered_out += 1
            continue
        subject = _clean_text(doc.get("subject"), 200)
        collection = _clean_text(doc.get("collection"), 200)
        # Best guess at the target system from title/subject/
        # collection; the file list inside confirms it per file.
        guessed = detect_system(
            "", "%s %s %s %s" % (title_str, ident_str, subject,
                                 collection))
        items.append({
            "source": "archive",
            "identifier": ident_str,
            "title": title_str,
            "downloads": int(doc.get("downloads") or 0),
            "item_size": int(doc.get("item_size") or 0),
            "system": guessed or "",
            "system_guess": bool(guessed),
            "description": _clean_text(doc.get("description")),
            "year": _year_of(doc.get("date")),
            "collection": collection,
            "creator": _clean_text(doc.get("creator"), 120),
            "subject": subject,
        })
        if len(items) >= rows:
            break
    return {"ok": True, "num_found": int(resp.get("numFound") or 0), "filtered_out": filtered_out, "items": items}


MAMEDEV_CURATED = [
    ("circus", "Circus", "Exidy 1977 - Gra w rozbijanie balonikow klownem"),
    ("robotbwl", "Robot Bowl", "Exidy 1977 - Wczesny automat kregielski z robotami"),
    ("carpolo", "Car Polo", "Exidy 1977 - Polo samochodowe dla 4 graczy"),
    ("sidetrac", "Side Trak", "Exidy 1979 - Manewrowanie pociagiem na zwrotnicach"),
    ("ripcord", "Rip Cord", "Exidy 1979 - Skoki spadochronowe na cel"),
    ("fireone", "Fire One", "Exidy 1979 - Pojedynek lodzi podwodnych"),
    ("crash", "Crash", "Exidy 1979 - Zbieranie punktow samochodzikiem"),
    ("starfire", "Star Fire", "Exidy 1979 - Symulator walki kosmicznej"),
    ("targ", "Targ", "Exidy 1980 - Strzelanka w labiryncie miejskim"),
    ("spectar", "Spectar", "Exidy 1980 - Kontynuacja Targ z labiryntem"),
    ("hardhat", "Hard Hat", "Exidy 1982 - Budowanie murow i unikanie potworow"),
    ("victory", "Victory", "Exidy 1982 - Walka kosmiczna z wektorowa fizyka"),
    ("teetert", "Teeter Torture", "Exidy 1982 - Rownowazenie pociskow na hustawce"),
    ("fax", "FAX", "Exidy 1983 - Wczesny teleturniej i quiz zrecznosciowy"),
    ("topgunnr", "Top Gunner", "Exidy 1986 - Wojskowa strzelanka lotnicza"),
    ("falcnwld", "Falcons Wild - World Wide Poker", "Video Amusement 1989 - Automat wideo-poker"),
    ("witchcrd", "Witch Card", "Video Amusement 1991 - Gra karciana"),
    ("witchgme", "Witch Game", "Video Amusement 1991 - Automat zrecznosciowo-losowy"),
    ("wstrike", "Witch Strike", "Video Amusement 1991 - Edycja automatowa"),
    ("witchjol", "Jolli Witch", "Video Amusement 1991 - Karciany automat"),
    ("wtchjack", "Witch Jack", "Video Amusement 1991 - Blackjack automatowy"),
    ("wupndown", "Witch Up & Down", "Video Amusement 1991 - Gra typu hi-lo"),
    ("wldwitch", "Wild Witch", "Video Amusement 1991 - Automat slotowy"),
    ("robby", "Robby Roto", "Bally/Midway 1981 - Przekopywanie korytarzy"),
    ("supertnk", "Super Tank", "Video Games GmbH 1981 - Pojedynek czolgow"),
    ("looping", "Looping", "Video Games GmbH 1982 - Petla akrobatyczna samolotem"),
    ("gridlee", "Gridlee", "Videa 1982 - Prototyp tworcow Amigi"),
    ("alienar", "Alien Arena", "Duncan Brown 1985 - Obrona bazy przed obcymi"),
]


def search_mamedev(query: str = "") -> dict:
    """Filter curated free legal arcade ROMs from mamedev.org/roms."""
    terms = [t for t in (query or "").strip().lower().split() if t]
    items = []
    for slug, title, desc in MAMEDEV_CURATED:
        haystack = f"{slug} {title} {desc} mame arcade".lower()
        if terms and not all(t in haystack for t in terms):
            continue
        maker_year = desc.split(" - ")[0]
        items.append({
            "source": "mamedev",
            "identifier": f"mamedev:{slug}",
            "title": title,
            "subtitle": f"mame/{slug}.zip  •  {desc}",
            "system": "mame",
            "filename": f"{slug}.zip",
            "download_url": f"https://www.mamedev.org/roms/{slug}/{slug}.zip",
            "downloads": 0,
            "item_size": 0,
            "description": desc,
            "year": _year_of(desc),
            "creator": _year_of(desc) and maker_year.rsplit(
                " ", 1)[0] or maker_year,
            "collection": "MAMEDev legal ROMs",
        })
    return {"ok": True, "num_found": len(items), "items": items}


def search_homebrew_hub(query: str = "", platform: str = "", page: int = 1, limit: int = 30) -> dict:
    """Search GB / GBC / GBA homebrew ROMs on Homebrew Hub (hh3.gbdev.io)."""
    params: Dict[str, str] = {"q": (query or "").strip(), "page": str(max(1, page))}
    if platform and platform.upper() in ("GB", "GBC", "GBA"):
        params["platform"] = platform.upper()
    url = f"https://hh3.gbdev.io/api/search?{urllib.parse.urlencode(params)}"
    data = _http_get_json(url, timeout=12)

    items = []
    for ent in data.get("entries", [])[:limit]:
        slug = ent.get("slug", "")
        basepath = ent.get("basepath", "database-gb")
        plat = (ent.get("platform") or "GB").lower()
        target_sys = plat if plat in ("gb", "gbc", "gba") else "gb"

        files = ent.get("files") or []
        rom_file = next((f for f in files if f.get("default")), files[0] if files else None)
        if not rom_file:
            continue
        rel_rom = rom_file.get("filename", "")
        if not rel_rom:
            continue
        enc_rom = "/".join(urllib.parse.quote(p) for p in rel_rom.split("/"))
        rom_url = f"https://hh3.gbdev.io/static/{basepath}/entries/{urllib.parse.quote(slug)}/{enc_rom}"
        dev = ent.get("developer") or "Homebrew"
        tags = ent.get("tags") or ent.get("tag") or []
        items.append({
            "source": "homebrew_hub",
            "identifier": f"hh:{slug}",
            "title": ent.get("title") or slug,
            "subtitle": f"{target_sys}/{Path(rel_rom).name}  •  {dev}",
            "system": target_sys,
            "filename": Path(rel_rom).name,
            "download_url": rom_url,
            "downloads": 0,
            "item_size": int(rom_file.get("size") or 0),
            "description": _clean_text(
                ent.get("description") or ent.get("desc")),
            "year": _year_of(ent.get("date") or
                             ent.get("released") or
                             ent.get("year")),
            "creator": _clean_text(dev, 120),
            "collection": _clean_text(tags, 160),
        })
    return {
        "ok": True,
        "num_found": int(data.get("results") or len(items)),
        "items": items,
    }


def fetch_item_metadata(identifier: str, brick_only: bool = True, include_restricted: Optional[bool] = None) -> dict:
    """Fetch item files and identify primary ROMs + companion files."""
    data = _http_get_json(f"https://archive.org/metadata/{urllib.parse.quote(identifier)}")
    if not data or data.get("is_dark"):
        return {"ok": False, "error": "Pozycja niedostępna na archive.org"}

    allow_restricted = get_ia_auth_summary()["logged_in"] if include_restricted is None else bool(include_restricted)
    meta = data.get("metadata", {})
    if str(meta.get("access-restricted-item", "")).lower() == "true" and not allow_restricted:
        return {
            "ok": False,
            "restricted": True,
            "error": "Wymaga konta archive.org (zaloguj w panelu PC i wyslij sesje)",
        }

    title = str(meta.get("title") or identifier)
    all_files = []
    for f in data.get("files", []):
        name = f.get("name", "")
        if not name or f.get("source") == "metadata":
            continue
        lower = name.lower()
        if lower.endswith("_ia_thumb.jpg") or lower.startswith("__"):
            continue
        ext = ".p8" if lower.endswith(".p8.png") else Path(lower).suffix
        if ext in METADATA_SKIP_EXTS:
            continue
        if brick_only and ext in INCOMPATIBLE_FILE_EXTS:
            continue
        try:
            size = int(f.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        all_files.append({
            "name": name,
            "basename": os.path.basename(name),
            "dir": posixpath.dirname(name),
            "ext": ext,
            "size": size,
            "stem": _clean_stem(os.path.basename(name)),
        })

    by_dir_stem: Dict[Tuple[str, str], List[dict]] = {}
    by_dir: Dict[str, List[dict]] = {}
    for f in all_files:
        by_dir_stem.setdefault((f["dir"], f["stem"].lower()), []).append(f)
        by_dir.setdefault(f["dir"], []).append(f)

    cue_dirs_stems = {
        (f["dir"], f["stem"].lower())
        for f in all_files
        if f["ext"] in (".cue", ".gdi", ".ccd", ".m3u")
    }

    entries = []
    for f in all_files:
        if f["ext"] not in ROM_EXTS and f["ext"] not in (".cue", ".gdi", ".m3u"):
            continue
        if f["ext"] in (".bin", ".img", ".sub") and (f["dir"], f["stem"].lower()) in cue_dirs_stems:
            continue

        companions = []
        for cand in by_dir_stem.get((f["dir"], f["stem"].lower()), []):
            if cand["name"] != f["name"] and (cand["ext"] in COMPANION_EXTS or cand["ext"] in ROM_EXTS):
                companions.append(cand)

        dir_files = by_dir.get(f["dir"], [])
        if 1 < len(dir_files) <= 12:
            seen = {f["name"]} | {c["name"] for c in companions}
            for cand in dir_files:
                if cand["name"] not in seen and cand["ext"] in (".ips", ".bps", ".ups", ".sbi", ".txt", ".pdf", ".png", ".jpg"):
                    companions.append(cand)
                    seen.add(cand["name"])

        total_size = f["size"] + sum(c["size"] for c in companions)
        guessed = detect_system(f["basename"], f"{title} {identifier} {f['dir']}")
        entries.append({
            "name": f["name"],
            "basename": f["basename"],
            "dir": f["dir"],
            "ext": f["ext"],
            "size": f["size"],
            "total_size": total_size,
            "companions": companions,
            "guessed_system": guessed or "auto",
        })

    entries.sort(key=lambda e: e["name"].lower())
    return {
        "ok": True,
        "identifier": identifier,
        "title": title,
        "entries": entries,
        "all_files": all_files,
        "description": _clean_text(meta.get("description")),
        "year": _year_of(meta.get("date")),
        "collection": _clean_text(meta.get("collection"), 200),
        "creator": _clean_text(meta.get("creator"), 120),
        "subject": _clean_text(meta.get("subject"), 200),
    }


def resolve_cue_references(identifier: str, cue_entry: dict, all_files: List[dict]) -> List[dict]:
    """Fetch a .cue or .m3u file and include every referenced track/disc file from all_files."""
    encoded = "/".join(urllib.parse.quote(p) for p in cue_entry["name"].split("/"))
    url = f"https://archive.org/download/{urllib.parse.quote(identifier)}/{encoded}"
    referenced: List[dict] = []
    try:
        text = _http_get_text(url, timeout=10)
    except Exception:
        return referenced

    names_needed: Set[str] = set()
    if cue_entry["ext"] == ".cue":
        for m in re.finditer(r'FILE\s+"([^"]+)"|FILE\s+(\S+)', text, re.IGNORECASE):
            ref = (m.group(1) or m.group(2) or "").strip()
            if ref:
                names_needed.add(os.path.basename(ref).lower())
    elif cue_entry["ext"] == ".m3u":
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                names_needed.add(os.path.basename(line).lower())

    cue_dir = cue_entry["dir"]
    for f in all_files:
        if f["dir"] == cue_dir and f["basename"].lower() in names_needed:
            referenced.append(f)
    return referenced


class ArchiveDownloadWorker:
    """Background download queue writing directly to /userdata/roms/<system>/."""

    def __init__(self, roms_root: Optional[Path] = None):
        self.roms_root = roms_root or get_roms_root()
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.jobs: List[dict] = []  # recent + active + queued history
        self.active_job: Optional[dict] = None
        self.pending_count = 0
        self.completed_count = 0
        self.last_message = ""
        self.last_error = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._queue.put(None)

    def enqueue_entry(
        self,
        identifier: str,
        entry: dict,
        all_files: List[dict],
        system: str,
        extract_archive: bool = True,
    ) -> None:
        """Queue a ROM entry along with all its companion files."""
        files_to_get = [{
            "name": entry["name"],
            "basename": entry["basename"],
            "size": entry["size"],
            "ext": entry["ext"],
        }]
        seen = {entry["name"]}
        for c in entry.get("companions", []):
            if c["name"] not in seen:
                files_to_get.append(c)
                seen.add(c["name"])

        if entry["ext"] in (".cue", ".m3u"):
            for ref in resolve_cue_references(identifier, entry, all_files):
                if ref["name"] not in seen:
                    files_to_get.append(ref)
                    seen.add(ref["name"])

        use_subfolder = (len(files_to_get) > 1) or (system in DISC_SYSTEMS and entry["ext"] in (".cue", ".gdi", ".m3u"))
        folder_name = _clean_stem(entry["basename"]) if use_subfolder else ""

        job = {
            "identifier": identifier,
            "title": entry["basename"],
            "system": system,
            "folder_name": folder_name,
            "files": files_to_get,
            "extract_archive": extract_archive,
            "file_idx": 0,
            "file_total": len(files_to_get),
            "downloaded": 0,
            "total": sum(max(0, int(f.get("size") or 0)) for f in files_to_get),
            "file_downloaded": 0,
            "file_size": 0,
            "speed_bps": 0,
            "status": "queued",
            "error": "",
        }
        with self._lock:
            self.pending_count += 1
            self.last_error = ""
            self.jobs.append(job)
            if len(self.jobs) > 40:
                self.jobs = self.jobs[-40:]
        self._queue.put(job)

    def enqueue_all_files(self, identifier: str, title: str, all_files: List[dict], system: str) -> None:
        """Queue every downloadable file in a single-game item into one game folder."""
        files_to_get = [
            f for f in all_files
            if f["ext"] in ROM_EXTS or f["ext"] in COMPANION_EXTS
        ]
        if not files_to_get:
            return
        safe_folder = re.sub(r'[<>:"/\\|?*]+', "_", title).strip() or identifier
        job = {
            "identifier": identifier,
            "title": f"{safe_folder} (cały zestaw)",
            "system": system,
            "folder_name": safe_folder,
            "files": files_to_get,
            "extract_archive": True,
            "file_idx": 0,
            "file_total": len(files_to_get),
            "downloaded": 0,
            "total": sum(max(0, int(f.get("size") or 0)) for f in files_to_get),
            "file_downloaded": 0,
            "file_size": 0,
            "speed_bps": 0,
            "status": "queued",
            "error": "",
        }
        with self._lock:
            self.pending_count += 1
            self.last_error = ""
            self.jobs.append(job)
            if len(self.jobs) > 40:
                self.jobs = self.jobs[-40:]
        self._queue.put(job)

    def enqueue_direct_download(
        self,
        identifier: str,
        title: str,
        download_url: str,
        filename: str,
        system: str,
        expected_size: int = 0,
        extract_archive: bool = False,
    ) -> None:
        """Queue a direct HTTPS ROM download (MAMEDev, Homebrew Hub)."""
        clean_name = os.path.basename(filename) or "rom.bin"
        fmeta = {
            "name": clean_name,
            "basename": clean_name,
            "size": int(expected_size or 0),
            "ext": Path(clean_name.lower()).suffix,
            "url": download_url,
        }
        job = {
            "identifier": identifier,
            "title": title or clean_name,
            "system": system,
            "folder_name": "",
            "files": [fmeta],
            "extract_archive": extract_archive,
            "file_idx": 0,
            "file_total": 1,
            "downloaded": 0,
            "total": int(expected_size or 0),
            "file_downloaded": 0,
            "file_size": 0,
            "speed_bps": 0,
            "status": "queued",
            "error": "",
        }
        with self._lock:
            self.pending_count += 1
            self.last_error = ""
            self.jobs.append(job)
            if len(self.jobs) > 40:
                self.jobs = self.jobs[-40:]
        self._queue.put(job)

    def cancel_active(self) -> None:
        self._cancel.set()

    def clear_finished(self) -> None:
        with self._lock:
            self.jobs = [j for j in self.jobs if j["status"] in ("queued", "downloading", "extracting")]

    def get_snapshot(self) -> dict:
        with self._lock:
            return {
                "active": dict(self.active_job) if self.active_job else None,
                "jobs": [dict(j) for j in reversed(self.jobs)],
                "pending": self.pending_count,
                "completed": self.completed_count,
                "last_message": self.last_message,
                "last_error": self.last_error,
            }

    def _run(self) -> None:
        while not self._stop.is_set():
            job = self._queue.get()
            if job is None:
                break
            self._cancel.clear()
            try:
                self._execute_job(job)
            except Exception as exc:
                with self._lock:
                    job["status"] = "error"
                    job["error"] = str(exc)
                    job["speed_bps"] = 0
                    self.last_error = str(exc)
                    self.active_job = None
                    self.pending_count = max(0, self.pending_count - 1)
            finally:
                self._queue.task_done()

    @staticmethod
    def _peek_nested_zip_system(raw_bytes: bytes) -> Optional[str]:
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as nzf:
                for nm in nzf.namelist():
                    ext = Path(nm.lower()).suffix
                    if ext in EXT_SYSTEM_MAP:
                        return EXT_SYSTEM_MAP[ext]
        except Exception:
            pass
        return None

    def _route_and_extract_zip(self, zip_path: Path, requested_sys: str, extract_zip: bool) -> str:
        """Inspect arbitrary .zip contents and smartly route/extract ROMs by content."""
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = []
            for m in zf.infolist():
                if m.is_dir():
                    continue
                raw_rel = m.filename.replace("\\", "/")
                parts = [p for p in raw_rel.split("/") if p and p not in (".", "..")]
                if not parts or "__MACOSX" in parts:
                    continue
                cname = parts[-1]
                if cname.startswith(".") or cname.lower() in JUNK_NAMES:
                    continue
                members.append((m, parts, cname))

            if not members:
                target_sys = "_unsorted" if requested_sys in ("auto", "") else requested_sys
                dest_dir = self.roms_root / target_sys
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(zip_path), str(dest_dir / zip_path.name))
                return target_sys

            has_disc = any(Path(c.lower()).suffix in (".cue", ".gdi", ".ccd", ".m3u") for _, _, c in members)
            console_hits: Dict[str, int] = {}
            nested_zips = 0
            for _, _, cname in members:
                ext = ".p8" if cname.lower().endswith(".p8.png") else Path(cname.lower()).suffix
                if ext in EXT_SYSTEM_MAP and ext not in (".cue", ".gdi", ".chd", ".iso"):
                    s = EXT_SYSTEM_MAP[ext]
                    console_hits[s] = console_hits.get(s, 0) + 1
                elif ext == ".zip":
                    nested_zips += 1

            is_arcade = (
                requested_sys in ARCADE_SYSTEMS
                or (not has_disc and not console_hits and nested_zips == 0 and len(members) >= 2 and requested_sys in ("auto", ""))
            )
            if is_arcade:
                target_sys = requested_sys if requested_sys not in ("auto", "") else "fbneo"
                dest_dir = self.roms_root / target_sys
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(zip_path), str(dest_dir / zip_path.name))
                return target_sys

            if not extract_zip and not has_disc and len(console_hits) == 1 and sum(console_hits.values()) == 1 and nested_zips == 0:
                detected_sys = next(iter(console_hits))
                target_sys = requested_sys if requested_sys not in ("auto", "") else detected_sys
                dest_dir = self.roms_root / target_sys
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(zip_path), str(dest_dir / zip_path.name))
                return target_sys

            if has_disc or requested_sys in DISC_SYSTEMS:
                if requested_sys not in ("auto", ""):
                    target_sys = requested_sys
                elif any(c.lower().endswith(".gdi") for _, _, c in members):
                    target_sys = "dreamcast"
                elif any(c.lower().endswith((".cso", ".pbp")) for _, _, c in members):
                    target_sys = "psp"
                else:
                    target_sys = "psx"

                base_dir = self.roms_root / target_sys
                has_root_sub = any(len(parts) > 1 for _, parts, _ in members)
                dest_root = (base_dir if has_root_sub else (base_dir / zip_path.stem)).resolve()
                dest_root.mkdir(parents=True, exist_ok=True)
                for m, parts, cname in members:
                    out_p = (dest_root / Path(*parts) if has_root_sub else dest_root / cname).resolve()
                    if not str(out_p).startswith(str(dest_root)):
                        continue
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(m, "r") as src, open(out_p, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                zip_path.unlink(missing_ok=True)
                self._maybe_create_m3u(dest_root, dest_root.name)
                return target_sys

            # Multi-game or mixed-system cartridge pack: apply 1G1R filter and route each file individually
            routed_systems = set()
            stem_to_sys: Dict[str, str] = {}
            deferred_companions = []

            best_by_sys_key: Dict[Tuple[str, str], Tuple[zipfile.ZipInfo, str]] = {}
            non_cart = []
            for m, parts, cname in members:
                ext = ".p8" if cname.lower().endswith(".p8.png") else Path(cname.lower()).suffix
                member_sys = EXT_SYSTEM_MAP.get(ext)
                if not member_sys and ext not in (".zip", ".ips", ".bps", ".ups", ".sav", ".srm", ".png", ".jpg") and requested_sys not in ("auto", ""):
                    member_sys = requested_sys
                if member_sys in DEDUP_SYSTEMS and ext in CART_DEDUP_EXTS:
                    if _is_junk_rom(cname):
                        continue
                    sk = (member_sys, _rom_base_key(cname))
                    cur = best_by_sys_key.get(sk)
                    if cur is None or _rom_quality_score(cname) > _rom_quality_score(cur[1]):
                        best_by_sys_key[sk] = (m, cname)
                else:
                    non_cart.append((m, parts, cname))

            for (member_sys, bkey), (m, cname) in sorted(best_by_sys_key.items()):
                dest_dir = self.roms_root / member_sys
                dest_dir.mkdir(parents=True, exist_ok=True)
                existing = [
                    p for p in dest_dir.iterdir()
                    if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in CART_DEDUP_EXTS and _rom_base_key(p.name) == bkey
                ]
                if existing and max(_rom_quality_score(p.name) for p in existing) >= _rom_quality_score(cname):
                    continue
                for p in existing:
                    p.unlink(missing_ok=True)
                out_p = (dest_dir / cname).resolve()
                if str(out_p).startswith(str(dest_dir.resolve())):
                    with zf.open(m, "r") as src, open(out_p, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    stem_to_sys[Path(cname).stem.lower()] = member_sys
                    routed_systems.add(member_sys)

            for m, parts, cname in non_cart:
                ext = ".p8" if cname.lower().endswith(".p8.png") else Path(cname.lower()).suffix
                member_sys = EXT_SYSTEM_MAP.get(ext)
                if ext == ".zip" and m.file_size <= 64 * 1024 * 1024:
                    with zf.open(m, "r") as src:
                        raw = src.read()
                    member_sys = self._peek_nested_zip_system(raw) or (requested_sys if requested_sys not in ("auto", "") else "_unsorted")
                    dest_dir = self.roms_root / member_sys
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    if member_sys in DEDUP_SYSTEMS and _is_junk_rom(cname):
                        continue
                    (dest_dir / cname).write_bytes(raw)
                    routed_systems.add(member_sys)
                    continue

                if member_sys:
                    stem_to_sys[Path(cname).stem.lower()] = member_sys
                elif ext in (".ips", ".bps", ".ups", ".sav", ".srm", ".png", ".jpg"):
                    deferred_companions.append((m, cname))
                    continue
                elif requested_sys not in ("auto", ""):
                    member_sys = requested_sys
                else:
                    member_sys = "_unsorted"

                dest_dir = self.roms_root / member_sys
                dest_dir.mkdir(parents=True, exist_ok=True)
                out_p = (dest_dir / cname).resolve()
                if str(out_p).startswith(str(dest_dir.resolve())):
                    with zf.open(m, "r") as src, open(out_p, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    routed_systems.add(member_sys)

            for m, cname in deferred_companions:
                target_sys = stem_to_sys.get(Path(cname).stem.lower())
                if not target_sys:
                    target_sys = requested_sys if requested_sys not in ("auto", "") else "_unsorted"
                dest_dir = self.roms_root / target_sys
                dest_dir.mkdir(parents=True, exist_ok=True)
                out_p = (dest_dir / cname).resolve()
                if str(out_p).startswith(str(dest_dir.resolve())):
                    with zf.open(m, "r") as src, open(out_p, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    routed_systems.add(target_sys)

            zip_path.unlink(missing_ok=True)
            return ", ".join(sorted(routed_systems)) if routed_systems else requested_sys

    def _execute_job(self, job: dict) -> None:
        req_sys = job["system"] or "auto"
        if req_sys == "auto":
            dest_dir = self.roms_root / ".incoming"
        else:
            sys_dir = self.roms_root / req_sys
            dest_dir = sys_dir / job["folder_name"] if job["folder_name"] else sys_dir
        dest_dir.mkdir(parents=True, exist_ok=True)

        with self._lock:
            self.active_job = job
            job["status"] = "downloading"

        completed_bytes_before = 0
        final_label = req_sys
        for idx, fmeta in enumerate(job["files"], start=1):
            if self._stop.is_set():
                return
            if self._cancel.is_set():
                raise RuntimeError('Anulowano pobieranie')
            bname = os.path.basename(fmeta["name"])
            if fmeta.get("url"):
                url = fmeta["url"]
            else:
                encoded = "/".join(urllib.parse.quote(p) for p in fmeta["name"].split("/"))
                url = f"https://archive.org/download/{urllib.parse.quote(job['identifier'])}/{encoded}"

            with self._lock:
                job["file_idx"] = idx
                job["file_downloaded"] = 0
                job["file_size"] = int(fmeta.get("size") or 0)

            part_path = dest_dir / f".{bname}.part"
            final_path = dest_dir / bname

            try:
                with ia_urlopen(url, timeout=30) as resp:
                    cl = resp.headers.get("Content-Length")
                    fsize = int(cl) if cl and cl.isdigit() else int(fmeta.get("size") or 0)
                    with self._lock:
                        job["file_size"] = fsize
                    t0 = time.time()
                    got = 0
                    with open(part_path, "wb") as out_f:
                        while not self._stop.is_set() and not self._cancel.is_set():
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out_f.write(chunk)
                            got += len(chunk)
                            elapsed = max(0.2, time.time() - t0)
                            with self._lock:
                                job["file_downloaded"] = got
                                job["downloaded"] = completed_bytes_before + got
                                job["speed_bps"] = int(got / elapsed)
            except urllib.error.HTTPError as exc:
                part_path.unlink(missing_ok=True)
                msg = f"HTTP {exc.code}: plik zastrzeżony" if exc.code in (401, 403) else f"HTTP {exc.code}"
                raise RuntimeError(f"{bname}: {msg}")
            except Exception:
                part_path.unlink(missing_ok=True)
                raise

            if self._cancel.is_set():
                part_path.unlink(missing_ok=True)
                raise RuntimeError('Anulowano pobieranie')
            if fsize and got < fsize:
                part_path.unlink(missing_ok=True)
                raise RuntimeError(f'{bname}: pobieranie przerwane ({got}/{fsize} B)')
            os.replace(part_path, final_path)
            completed_bytes_before += got

            if final_path.suffix.lower() == ".zip" and (job["extract_archive"] or req_sys == "auto"):
                if req_sys == "auto":
                    with self._lock:
                        job["status"] = "extracting"
                    final_label = self._route_and_extract_zip(final_path, req_sys, job["extract_archive"])
                else:
                    self._maybe_extract(final_path, dest_dir, req_sys)
            elif final_path.suffix.lower() == ".7z" and job["extract_archive"]:
                self._maybe_extract(final_path, dest_dir, req_sys if req_sys != "auto" else "_unsorted")
            elif req_sys == "auto":
                ext_sys = EXT_SYSTEM_MAP.get(final_path.suffix.lower()) or "_unsorted"
                target_dir = self.roms_root / ext_sys
                target_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(final_path), str(target_dir / final_path.name))
                final_label = ext_sys

        if job["folder_name"] and req_sys != "auto":
            self._maybe_create_m3u(dest_dir, job["folder_name"])

        try:
            urllib.request.urlopen("http://127.0.0.1:1234/reloadgames", timeout=1.5).read()
        except Exception:
            pass

        with self._lock:
            job["system"] = final_label
            job["status"] = "done"
            job["speed_bps"] = 0
            self.pending_count = max(0, self.pending_count - 1)
            self.completed_count += 1
            self.last_message = f"Pobrano: {final_label}/{job['title']} ({len(job['files'])} pl.)"
            self.active_job = None

    def _maybe_extract(self, archive_path: Path, dest_dir: Path, system: str) -> None:
        ext = archive_path.suffix.lower()
        junk_names = {"thumbs.db", "desktop.ini", ".ds_store"}
        if ext == ".zip":
            try:
                with zipfile.ZipFile(archive_path, "r") as zf:
                    members = [m for m in zf.infolist() if not m.is_dir()]
                    clean_names = [
                        m.filename for m in members
                        if "__MACOSX" not in m.filename.split("/")
                        and os.path.basename(m.filename).lower() not in junk_names
                    ]
                    has_disc = any(
                        Path(n.lower()).suffix in (".cue", ".gdi", ".ccd", ".m3u")
                        for n in clean_names
                    )
                    has_companions = len(clean_names) > 1 or any(
                        Path(n.lower()).suffix in (".cue", ".bin", ".gdi", ".iso", ".chd", ".ips", ".bps", ".sbi")
                        for n in clean_names
                    )
                    if system in DISC_SYSTEMS or has_companions:
                        with self._lock:
                            if self.active_job:
                                self.active_job["status"] = "extracting"
                        in_system_root = (dest_dir.parent == self.roms_root)
                        use_sub = (system in DISC_SYSTEMS or has_disc) and in_system_root and len(clean_names) > 1
                        target_dir = dest_dir / archive_path.stem if use_sub else dest_dir
                        target_dir.mkdir(parents=True, exist_ok=True)
                        dest_root = target_dir.resolve()
                        for member in members:
                            raw_rel = member.filename.replace("\\", "/")
                            parts = [p for p in raw_rel.split("/") if p and p not in (".", "..")]
                            if not parts or "__MACOSX" in parts:
                                continue
                            clean_name = parts[-1]
                            if clean_name.startswith(".") or clean_name.lower() in junk_names:
                                continue
                            if has_disc and len(parts) > 1 and not use_sub:
                                out_p = (target_dir / Path(*parts)).resolve()
                            else:
                                out_p = (target_dir / clean_name).resolve()
                            if not str(out_p).startswith(str(dest_root)):
                                continue
                            out_p.parent.mkdir(parents=True, exist_ok=True)
                            with zf.open(member, "r") as src, open(out_p, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                        archive_path.unlink(missing_ok=True)
            except Exception:
                pass
        elif ext == ".7z":
            seven_z = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")
            if seven_z:
                with self._lock:
                    if self.active_job:
                        self.active_job["status"] = "extracting"
                in_system_root = (dest_dir.parent == self.roms_root)
                target_dir = dest_dir / archive_path.stem if in_system_root else dest_dir
                target_dir.mkdir(parents=True, exist_ok=True)
                res = subprocess.run([seven_z, "x", "-y", f"-o{target_dir}", str(archive_path)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if res.returncode == 0:
                    archive_path.unlink(missing_ok=True)

    @staticmethod
    def _maybe_create_m3u(game_dir: Path, folder_name: str) -> None:
        discs = sorted(
            [p.name for p in game_dir.iterdir() if p.is_file() and p.suffix.lower() in (".cue", ".chd")]
        )
        if len(discs) > 1:
            m3u_path = game_dir / f"{folder_name}.m3u"
            if not m3u_path.exists():
                m3u_path.write_text("\n".join(discs) + "\n", encoding="utf-8")
