# -*- coding: utf-8 -*-
"""EV1527 / Princeton (PT2262-style) decoder for RAW OOK timings.

Frame shape (T = base pulse, typically 250-450 us):
    sync:  high 1T, low 31T
    bit 0: high 1T, low 3T
    bit 1: high 3T, low 1T
24 bits follow the sync: 20 address bits + 4 data bits.
Remotes repeat the frame many times while the button is held.
Timings use the Flipper RAW convention: positive = carrier on.
"""


def _pairs(timings):
    """Yield (high_us, low_us) pairs from signed RAW timings."""
    i = 0
    n = len(timings)
    while i < n:
        if timings[i] <= 0:
            i += 1
            continue
        high = timings[i]
        low = -timings[i + 1] if i + 1 < n and timings[i + 1] < 0 else 0
        yield high, low
        i += 2 if low else 1


def _decode_frame_pairs(pairs):
    """Try to read 24 Princeton/EV1527 bits from frame pairs.

    Real remotes put the sync (1T high + 31T silence) AFTER the
    24 bits, so a gap-split frame is 24 bit pairs + 1 sync pulse
    (verified live 2026-12-27: Princeton Key 0xC73201, Te 297 us,
    gap ~9.3 ms). Sync-first streams (our encoder) split into the
    same shape. Also try skipping a leading sync pulse.
    Returns (code, te_us) or None."""
    for offset in (0, 1):
        chunk = pairs[offset:offset + 24]
        if len(chunk) != 24:
            continue
        shorts = [min(h, l) for h, l in chunk if l > 0]
        if len(shorts) < 23:
            continue
        te = _median(shorts)
        if not (100 <= te <= 800):
            continue
        bits = []
        ok = True
        for h, l in chunk:
            if l == 0:
                # last bit running into the sync gap: judge by high
                bits.append(1 if h > 2 * te else 0)
                continue
            total = h + l
            if not (3.0 * te <= total <= 5.6 * te):
                ok = False
                break
            if h > 1.8 * l:
                bits.append(1)
            elif l > 1.8 * h:
                bits.append(0)
            else:
                ok = False
                break
        if not ok or len(bits) != 24:
            continue
        code = 0
        for b in bits:
            code = (code << 1) | b
        return code, te
    return None


def decode_ev1527(timings):
    """Decode all Princeton/EV1527 frames in a RAW timing list.

    Splits the stream into frames at long silences (gap > 4 ms,
    the 31T sync gap), decodes 24 PWM bits per frame and counts
    identical repeats. Both polarities are tried (inverted =
    carrier-off pulses carry the bits). Returns entries sorted by
    repeats desc: code, address, data, te_us, repeats."""
    if not timings:
        return []
    found = {}
    for inverted in (False, True):
        stream = [-t for t in timings] if inverted else timings
        for frame in split_frames(stream, gap_us=4000):
            pairs = list(_pairs(frame))
            if not (24 <= len(pairs) <= 26):
                continue
            got = _decode_frame_pairs(pairs)
            if not got:
                continue
            code, te = got
            key = (code, inverted)
            if key in found:
                found[key]["repeats"] += 1
                found[key]["te_us"] = te
            else:
                found[key] = {
                    "code": code,
                    "address": code >> 4,
                    "data": code & 0xF,
                    "te_us": te,
                    "repeats": 1,
                    "inverted": inverted,
                }
    order = sorted(found.values(),
                   key=lambda e: (-e["repeats"], e["inverted"]))
    # Inverted decoding of a normal stream can mirror real frames;
    # keep inverted entries only when nothing normal matched or
    # they repeat at least as often as the best normal entry.
    normal = [e for e in order if not e["inverted"]]
    if normal:
        best = normal[0]["repeats"]
        order = [e for e in order
                 if not e["inverted"] or e["repeats"] > best]
    return order


def encode_ev1527(code, te_us=350, repeats=4):
    """Build RAW timings for a 24-bit EV1527 code (simulator/tests)."""
    timings = []
    for _ in range(repeats):
        timings += [te_us, -31 * te_us]
        for shift in range(23, -1, -1):
            if (code >> shift) & 1:
                timings += [3 * te_us, -te_us]
            else:
                timings += [te_us, -3 * te_us]
    return timings


def reverse_bits(code, nbits):
    """Bit-reversed code, Flipper's 'Yek' (Key backwards).
    Princeton 0xC73201 (24bit) -> 0x804CE3."""
    out = 0
    for i in range(nbits):
        if (code >> i) & 1:
            out |= 1 << (nbits - 1 - i)
    return out


def yek_hex(code, nbits):
    """Yek as Flipper shows it: 0x + zero-padded hex, at least
    8 digits for 24bit codes (0x00804CE3)."""
    digits = max(8, (nbits + 3) // 4)
    return "0x%0*X" % (digits, reverse_bits(code, nbits))


def key_hex(code, nbits):
    digits = max(8, (nbits + 3) // 4)
    return "0x%0*X" % (digits, code)


def guard_time(timings, te_us):
    """Guard time between frames: median long silence and its
    ratio to Te, Flipper style GT:Te*31. Returns (gap_us, ratio)
    or (0, 0) when no long gap was captured."""
    gaps = [-t for t in timings if t < -4000]
    if not gaps or not te_us:
        return 0, 0
    gap = _median(gaps)
    return gap, int(round(gap / float(te_us)))


def format_code(entry):
    return ("Princeton/EV1527 24bit Key 0x%06X  Sn 0x%05X Btn %X  "
            "Te %d us  x%d" % (
                entry["code"], entry["address"], entry["data"],
                entry["te_us"], entry["repeats"]))


# ---------------------------------------------------------- generic analysis
# Structure only: bit patterns, timing clusters, encoding guess.
# No rolling-code / encrypted car-key protocol handling anywhere here.

def _median(vals):
    if not vals:
        return 0
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) // 2


def _cluster2(vals):
    """Split durations into (short, long) clusters by largest ratio gap.
    Returns (short_median, long_median, split_threshold) or None."""
    vals = sorted(v for v in vals if v > 0)
    if len(vals) < 4:
        return None
    best_i, best_ratio = None, 1.35
    for i in range(len(vals) - 1):
        if vals[i] <= 0:
            continue
        ratio = vals[i + 1] / float(vals[i])
        if ratio > best_ratio:
            best_ratio, best_i = ratio, i
    if best_i is None:
        return None
    short, long_ = vals[:best_i + 1], vals[best_i + 1:]
    if len(short) < 2 or len(long_) < 2:
        return None
    return _median(short), _median(long_), (vals[best_i] + vals[best_i + 1]) / 2.0


def split_frames(timings, gap_us=4000):
    """Split RAW timings into frames at long silences (>gap_us)."""
    frames, cur = [], []
    for t in timings:
        if t < -gap_us:
            if cur:
                frames.append(cur)
                cur = []
            continue
        cur.append(t)
    if cur:
        frames.append(cur)
    # drop tiny noise frames
    return [f for f in frames if len(f) >= 6]


def _bits_to_hex(bits):
    if not bits:
        return ""
    pad = (-len(bits)) % 4
    val = int("0" * pad + bits, 2)
    return ("%0" + str((len(bits) + pad) // 4) + "X") % val


def _analyze_frame(frame):
    pairs = list(_pairs(frame))
    if len(pairs) < 4 or len(pairs) > 220:
        return None
    highs = [h for h, l in pairs]
    lows = [l for h, l in pairs if l > 0]
    hc = _cluster2(highs)
    lc = _cluster2(lows)
    # Manchester: durations cluster at Te and 2Te, levels alternate,
    # no duration near 3Te. Expand to half-bit cells and sample pairs.
    durs = [abs(t) for t in frame if 0 < abs(t) < 4000]
    dc = _cluster2(durs)
    if dc:
        short, long_, _thr = dc
        cells_total = sum(max(1, int(round(d / float(short))))
                          for d in durs)
        if 1.6 <= long_ / float(short) <= 2.5 and cells_total <= 600:
            cells = []
            # rebuild level sequence from signed timings
            seq = [(1 if t > 0 else 0, abs(t)) for t in frame
                   if 0 < abs(t) < 4000]
            for lv, d in seq:
                cells.extend([lv] * max(1, int(round(d / float(short)))))
            # align: try both offsets, pick the one with valid transitions
            best = None
            for off in (0, 1):
                bits, bad = [], 0
                for i in range(off, len(cells) - 1, 2):
                    a, b = cells[i], cells[i + 1]
                    if a == b:
                        bad += 1
                    bits.append("1" if (a, b) == (1, 0) else "0")
                if len(bits) >= 8 and (best is None or bad < best[1]):
                    best = ("".join(bits), bad)
            if best and best[1] <= max(1, len(best[0]) // 8):
                # PWM/EV1527 also has 1Te/3Te -> excluded by ratio<=2.5;
                # constant-period PWM with 1:2 highs would land here,
                # require cell count even-ish to prefer Manchester
                return {"encoding": "Manchester", "bits": best[0],
                        "te_us": short, "short_us": short,
                        "long_us": long_}
    # PPM: high roughly constant, low bimodal -> bit from gap length
    if lc and (not hc or _median(highs) and
               max(highs) / float(max(1, min(highs))) < 1.8):
        short, long_, thr = lc
        bits = "".join("1" if l > thr else "0" for h, l in pairs if l > 0)
        if len(bits) >= 8:
            return {"encoding": "PPM", "bits": bits,
                    "te_us": _median(highs), "short_us": short,
                    "long_us": long_}
    # PWM: bit from high pulse width (short=0, long=1); EV1527 shape
    # (high 1T/3T, low opposite) is the common case.
    if hc:
        short, long_, thr = hc
        bits = "".join("1" if h > thr else "0" for h, l in pairs)
        # drop a leading sync pulse if it is much shorter than short
        if len(bits) >= 9 and highs[0] < 0.7 * short:
            bits = bits[1:]
        if len(bits) >= 8:
            return {"encoding": "PWM", "bits": bits, "te_us": short,
                    "short_us": short, "long_us": long_}
    return None


def analyze_timings(timings, ev=None):
    """Generic frame analysis for display: encoding guess, bit count,
    hex, timing clusters, repeats. Returns dict or None.
    EV1527 matches are reported via 'ev1527' when present."""
    if not timings:
        return None
    frames = split_frames(timings)
    gaps = [-t for t in timings if t < -4000]
    results = {}
    order = []
    for frame in frames:
        r = _analyze_frame(frame)
        if not r:
            continue
        key = (r["encoding"], r["bits"])
        if key in results:
            results[key]["repeats"] += 1
        else:
            r = dict(r)
            r["repeats"] = 1
            r["bit_count"] = len(r["bits"])
            r["hex"] = _bits_to_hex(r["bits"])
            r["gap_us"] = _median(gaps) if gaps else 0
            results[key] = r
            order.append(r)
    if not order:
        return None
    # most repeated, then longest frame wins
    best = max(order, key=lambda r: (r["repeats"], r["bit_count"]))
    if ev is None:
        ev = decode_ev1527(timings)
    if ev:
        best["ev1527"] = ev[0]
        best["encoding"] = "Princeton/EV1527"
        best["bits"] = format(ev[0]["code"], "024b")
        best["bit_count"] = 24
        best["hex"] = "%06X" % ev[0]["code"]
        best["repeats"] = ev[0]["repeats"]
    best["frames"] = len(frames)
    return best


def format_analysis(a):
    if not a:
        return "No frame structure detected yet"
    return ("%s  %d bits  %s  short %d us  long %d us  gap %d us  x%d"
            % (a["encoding"], a["bit_count"], a["hex"], a["short_us"],
               a["long_us"], a["gap_us"], a["repeats"]))


# ---------------------------------------------------------- timing tuner
DEFINITIONS = [
    # name, short ratio, long ratio, gap ratio (in Te units), note
    ("EV1527/Princeton", 1, 3, 31, "sync 1T + 31T gap, 24 bits"),
    ("Generic PWM 1:2", 1, 2, 0, "short/long pulse, fixed period"),
    ("Generic PWM 1:3", 1, 3, 0, "short/long pulse 1:3"),
    ("Manchester", 1, 2, 0, "half-bit cells Te/2Te, mid-bit edge"),
    ("PPM", 1, 3, 0, "fixed pulse, gap carries the bit"),
]


def timing_stats(timings):
    """Histogram + cluster stats for the Timing Tuner screen."""
    durs = [abs(t) for t in timings if t != 0]
    if not durs:
        return None
    body = [d for d in durs if d < 4000]
    gaps = [d for d in durs if d >= 4000]
    cluster = _cluster2(body)
    short = cluster[0] if cluster else _median(body)
    long_ = cluster[1] if cluster else _median(body)
    # histogram buckets of 100 us up to 2000, then overflow
    buckets = [0] * 21
    for d in body:
        buckets[min(20, d // 100)] += 1
    te = short or 1
    defs = []
    for name, sr, lr, gr, note in DEFINITIONS:
        exp_short, exp_long = sr * te, lr * te
        err = (abs(short - exp_short) / float(exp_short)
               + abs(long_ - exp_long) / float(exp_long)) / 2.0
        gap_ok = True
        if gr and gaps:
            gap_ok = abs(_median(gaps) - gr * te) <= 0.45 * gr * te
        match = max(0, int(round(100 * (1 - min(1.0, err)))))
        if not gap_ok:
            match = min(match, 40)
        defs.append({"name": name, "note": note, "match": match,
                     "exp_short": exp_short, "exp_long": exp_long,
                     "exp_gap": gr * te if gr else 0})
    defs.sort(key=lambda d: -d["match"])
    return {"count": len(durs), "short_us": short, "long_us": long_,
            "gap_us": _median(gaps) if gaps else 0, "te_us": te,
            "min_us": min(durs), "max_us": max(durs),
            "buckets": buckets, "definitions": defs,
            "tolerance_pct": 30}


def filter_noise(timings, min_pulse_us=100):
    """Drop RF noise from a RAW timing stream (live 2026-12-27:
    idle AM650 produced 1000+ noise timings, remote RSSI -31..-57
    vs noise floor -97 dBm).

    - pulses shorter than min_pulse_us are glitches: merged away
    - only frames separated by a long sync gap (>4 ms) survive,
      and only when they look like a real frame: 12..90 pulses
      pairs, most durations in 100..2500 us
    - the trailing partial frame is kept (capped) so a frame
      still arriving is not lost; it gets judged once its gap
      lands. In silence the result stays empty."""
    if not timings:
        return []
    # merge glitch pulses into neighbours
    merged = []
    for t in timings:
        if abs(t) < min_pulse_us and merged:
            merged[-1] += t
            continue
        if merged and (merged[-1] > 0) == (t > 0):
            merged[-1] += t
        else:
            merged.append(t)
    frames, cur, gaps = [], [], []
    for t in merged:
        if t < -4000:
            frames.append(cur)
            gaps.append(t)
            cur = []
        else:
            cur.append(t)
    out = []
    for i, frame in enumerate(frames):
        pairs = list(_pairs(frame))
        durs = [abs(t) for t in frame]
        good = [d for d in durs if 100 <= d <= 2500]
        if 12 <= len(pairs) <= 90 and durs and \
                len(good) >= 0.85 * len(durs):
            out.extend(frame)
            out.append(gaps[i])
    # trailing partial frame: keep bounded tail
    if cur:
        out.extend(cur[-400:])
    return out


# ------------------------------------------------- static protocol library
# Flipper-style Sub-GHz decoders, DISPLAY ONLY. Static protocols
# decode to a code; rolling-code families are recognised by frame
# shape/name only -- no emulation, no counter increment, no brute
# force, no KeeLoq/AES/XTEA decryption, and they never reach Send.
# (name, bits, te_min, te_max, period_in_te, inverted_bits)
STATIC_PROTOCOLS = [
    ("CAME 12bit", 12, 220, 450, 3.0, False),
    ("CAME 24bit", 24, 220, 450, 3.0, False),
    ("Nice Flo 12bit", 12, 500, 900, 3.0, False),
    ("Linear 10bit", 10, 350, 700, 3.0, False),
    ("HT12X 12bit", 12, 300, 650, 3.0, False),
    ("SMC5326 25bit", 25, 200, 450, 4.0, False),
    ("Gate TX 24bit", 24, 100, 220, 4.0, False),
    ("Doitrand 37bit", 37, 350, 700, 3.0, False),
]
# MegaCode is Manchester-coded; recognised via generic analysis
# only for now. Rolling families: recognised by bit count only, structure display.
ROLLING_RECOGNITION = [
    ("Chamberlain (rolling, read-only)", (41, 42)),
    ("Hormann (rolling, read-only)", (44,)),
    ("FAAC SLH (rolling, read-only)", (64,)),
    ("AN-Motors (rolling, read-only)", (64, 66)),
]


def _decode_pwm_frame(pairs, nbits, te_min, te_max, period_te):
    for offset in (0, 1):
        chunk = pairs[offset:offset + nbits]
        if len(chunk) != nbits:
            continue
        shorts = [min(h, l) for h, l in chunk if l > 0]
        if len(shorts) < nbits - 1:
            continue
        te = _median(shorts)
        if not (te_min <= te <= te_max):
            continue
        bits, ok = [], True
        for h, l in chunk:
            if l == 0:
                bits.append(1 if h > 1.5 * te else 0)
                continue
            total = h + l
            if not ((period_te - 0.9) * te <= total
                    <= (period_te + 1.6) * te):
                ok = False
                break
            if h > 1.6 * l:
                bits.append(1)
            elif l > 1.6 * h:
                bits.append(0)
            else:
                ok = False
                break
        if ok and len(bits) == nbits:
            code = 0
            for b in bits:
                code = (code << 1) | b
            return code, te, "".join(str(b) for b in bits)
    return None


def decode_static(timings, ev=None, analysis=None, filtered=None):
    """Decode static Sub-GHz protocols + rolling recognition.

    Princeton/EV1527 first (real-hardware verified). Other static
    protocols need >=2 identical repeats to reject noise.
    Returns entries sorted by repeats: name, bits, code, hex,
    te_us, repeats, rolling (bool)."""
    if not timings:
        return []
    out = []
    for e in (decode_ev1527(timings) if ev is None else ev):
        out.append({"name": "Princeton/EV1527", "bits": 24,
                    "code": e["code"], "hex": "%06X" % e["code"],
                    "te_us": e["te_us"], "repeats": e["repeats"],
                    "rolling": False})
    frames = [list(_pairs(f)) for f in split_frames(
        timings if filtered is not None else filter_noise(timings),
        gap_us=4000)]
    seen = {}
    for name, nbits, te_min, te_max, period, _inv in STATIC_PROTOCOLS:
        for pairs in frames:
            if not (nbits <= len(pairs) <= nbits + 2):
                continue
            got = _decode_pwm_frame(pairs, nbits, te_min, te_max,
                                    period)
            if not got:
                continue
            code, te, _bits = got
            key = (name, code)
            if key in seen:
                seen[key]["repeats"] += 1
            else:
                seen[key] = {"name": name, "bits": nbits,
                             "code": code,
                             "hex": ("%0" + str((nbits + 3) // 4)
                                     + "X") % code,
                             "te_us": te, "repeats": 1,
                             "rolling": False}
    # PT2262: 12 tri-state symbols from 24 PWM bits (00/11/01)
    for e in list(out):
        if e["name"] == "Princeton/EV1527" and e["repeats"] >= 2:
            syms = []
            for i in range(12):
                pair = (e["code"] >> (22 - 2 * i)) & 3
                syms.append({0: "0", 3: "1", 1: "F"}.get(pair, "?"))
            if "?" not in syms:
                out.append({"name": "PT2262 (tri-state)",
                            "bits": 24, "code": e["code"],
                            "hex": "".join(syms),
                            "te_us": e["te_us"],
                            "repeats": e["repeats"],
                            "rolling": False})
    out.extend(e for e in seen.values() if e["repeats"] >= 2)
    # Rolling recognition by generic frame bit count, name only.
    if analysis is None:
        analysis = analyze_timings(timings, ev=ev)
    if analysis and analysis.get("repeats", 0) >= 2:
        for name, counts in ROLLING_RECOGNITION:
            if analysis["bit_count"] in counts:
                out.append({"name": name,
                            "bits": analysis["bit_count"],
                            "code": 0, "hex": analysis["hex"],
                            "te_us": analysis["te_us"],
                            "repeats": analysis["repeats"],
                            "rolling": True})
                break
    # One frame = one best protocol (live 2026-12-27: a Princeton
    # remote also matched CAME 24bit with the same code and
    # SMC5326 25bit with code<<1, cluttering the Read list).
    # Princeton/EV1527 is hardware-verified and wins; derived
    # PT2262 and same/shifted-code interpretations are dropped.
    # Other protocols still show when Princeton does not match.
    princeton = [e for e in out if e["name"] == "Princeton/EV1527"]
    if princeton:
        shadows = set()
        for e in princeton:
            shadows.add(e["code"])
            shadows.add(e["code"] << 1)
        kept = []
        for e in out:
            if e["name"] == "Princeton/EV1527" or e["rolling"]:
                kept.append(e)
            elif e["name"] == "PT2262 (tri-state)":
                continue
            elif e["code"] in shadows and \
                    e["repeats"] <= max(p["repeats"] for p in princeton):
                continue
            else:
                kept.append(e)
        out = kept
    out.sort(key=lambda e: -e["repeats"])
    return out


def format_static(entry):
    if entry["rolling"]:
        return "%s  %d bits  Te %d us  x%d" % (
            entry["name"], entry["bits"], entry["te_us"],
            entry["repeats"])
    return "%s  Key 0x%s  Te %d us  x%d" % (
        entry["name"], entry["hex"], entry["te_us"],
        entry["repeats"])
