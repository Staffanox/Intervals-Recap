#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Intervals.icu Jahresrückblick ("Wrapped") – Generator
======================================================

Erzeugt eine interaktive, animierte HTML-Seite mit einem detaillierten Jahresrückblick.
Die Trainingsanalyse für Wochen & Monate ist ein eigenes Skript: intervals_training.py (nutzt diese Datei).
Datenquelle: bevorzugt direkt intervals.icu per API-Key (alle Aktivitäten, Profilbild, Wellness …),
ohne Key die FIT-Dateien (z. B. Export von intervals.icu) neben dem Skript.

Benutzung:
    python3 intervals_recap.py                         # sucht FIT-Dateien neben dem Skript
    python3 intervals_recap.py ORDNER_ODER_ZIP [...]   # eigene Quelle(n)
    python3 intervals_recap.py --year 2026 --out mein_jahr.html

Wichtige Optionen (siehe --help):
    --year / --all-years   Jahr wählen (Standard: aktuelles Jahr) bzw. alle Jahre erzeugen
    --api-key KEY          intervals.icu-API-Key (wird sonst beim Start abgefragt): lädt alle Aktivitäten direkt
                           (FIT-Dateien gecacht in .recap_cache/fit_<id>/), Profilbild, Wettkämpfe, Gefühl/RPE,
                           Material, Wellness (Ruhepuls, HRV, Schlaf, Gewicht) und eFTP
    --goal NAME --goal-date JJJJ-MM-TT   Triathlon-Saisonziel für die Folie „Road to …“
    --race / --no-race IDS  Aktivitäts-IDs zusätzlich als/nicht als Wettkampf werten
    --show-all             Alle Folien und Kacheln anzeigen (ohne Kürzung)
    --offline              Nichts online nachschlagen (Ortsnamen, Pässe & Gipfel, API)
    --no-open              HTML am Ende nicht automatisch öffnen

    --lang de              Rückblick auf Deutsch (Standard: Englisch; oder LANGUAGE = "de" unten setzen)
    --design NAME          classic | aurora | editorial | bold | all (sonst Auswahl im Startmenü)
    --no-menu              Keine Rückfragen (Standardwerte)
Das Animationstempo pro Design steht in DESIGNS[...]["config"]["tm"] (1 = schnell, 2 = ruhig).
Anleitung für alle (auch ohne Programmierkenntnisse): siehe README.md

Keine externen Python-Pakete nötig (Python >= 3.8).
"""

import argparse
import datetime as dt
import gzip
import json
import math
import operator
import os
import re
import struct
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from collections import Counter, defaultdict

# --------------------------------------------------------------------------------------
# Konfiguration
# --------------------------------------------------------------------------------------

# Zeitzone für FIT-Dateien ohne lokale Zeitangabe ("" = Zeitzone dieses Rechners, sonst z. B. "Europe/Berlin")
DEFAULT_TZ = ""

# Standard-Sprache & -Design (überschreibbar per --lang/--design, Umgebungsvariable RECAP_LANG/RECAP_DESIGN
# oder im Startmenü). LANGUAGE = "de" macht den Rückblick standardmäßig deutsch.
LANGUAGE = "en"
DEFAULT_DESIGN = "classic"

LANG = LANGUAGE
DESIGN = {"name": "", "label": "Classic", "head": "", "css": "", "js": "", "config": {}}


def L(de, en):
    """Konsolentext in der gewählten Sprache."""
    return en if LANG == "en" else de

# Wettkämpfe = Aktivitäten, die in intervals.icu als „Race“ markiert sind (per API, siehe --api-key).
# Zusätzlich/ersatzweise können IDs hier oder per --race / --no-race gesetzt werden.
MANUAL_RACE_IDS = []      # z. B. ["i224084966"]
MANUAL_NO_RACE_IDS = []

# Ausgeblendete Folien (mit --show-all trotzdem anzeigen)
HIDE_SLIDES = ["rhythm", "tours", "home", "heat", "quiz-streak", "quiz-tod", "quiz-place", "quiz-speed", "quiz-beats"]
RECORDS_SHOWN = ["Längste Einheit", "Weiteste Radfahrt", "Längster Lauf", "Längste Schwimmeinheit", "Meiste Höhenmeter",
                 "Höchster Training Load", "Top-Speed", "Schnellste Lauf-Pace (≥ 5 km)"]
FUNFACTS_SHOWN = ["Blut gepumpt", "Schweiß (geschätzt)", "Kurbelumdrehungen", "Laufschritte", "der Erdumrundung",
                  "um die Erde", "der Tour de France", "Bahnen à 25 m", "Pausenzeit", "Herr der Ringe (Extended)",
                  "frühester Start", "kälteste Einheit", "Smartphone-Akkus", "virtuelle Kilometer"]

INTERVALS_BASE = os.environ.get("INTERVALS_BASE_URL", "https://intervals.icu").rstrip("/")
INTERVALS_API = INTERVALS_BASE + "/api/v1/athlete/%s/activities"
IV = {}  # Daten aus der intervals.icu-API: {"acts": {id: {...}}, "wellness": {datum: {...}}, "gear": [...]}
SUMMITS = {}

GEOCODE_URL = "https://nominatim.openstreetmap.org/reverse"
GEOCODE_UA = "IntervalsRecap/1.0 (personal year in review)"

GROUPS = {
    "ride":     {"label": "Radfahren",       "emoji": "🚴", "color": "#ff4d6d"},
    "run":      {"label": "Laufen",          "emoji": "🏃", "color": "#1ed760"},
    "swim":     {"label": "Schwimmen",       "emoji": "🏊", "color": "#3ec1ff"},
    "strength": {"label": "Kraft",           "emoji": "🏋️", "color": "#ffc53d"},
    "hike":     {"label": "Wandern & Gehen", "emoji": "🥾", "color": "#b57bff"},
    "winter":   {"label": "Wintersport",     "emoji": "⛷️", "color": "#9af0ff"},
    "water":    {"label": "Wassersport",     "emoji": "🚣", "color": "#2ec4b6"},
    "yoga":     {"label": "Yoga & Mobility", "emoji": "🧘", "color": "#ff8fd8"},
    "fitness":  {"label": "Fitness",         "emoji": "💪", "color": "#ff9f45"},
    "multi":    {"label": "Multisport",      "emoji": "🏅", "color": "#f5f5f5"},
    "other":    {"label": "Sonstiges",       "emoji": "✨", "color": "#a0a0b8"},
}

ZWIFT_WORLDS = [
    ("Crit City", -10.40, -10.36, 165.78, 165.83),
    ("Watopia", -11.80, -11.55, 166.80, 167.10),
    ("Makuri Islands", -10.90, -10.70, 165.70, 165.95),
    ("France", -21.80, -21.60, 166.10, 166.25),
    ("Richmond", 37.50, 37.60, -77.50, -77.40),
    ("London", 51.40, 51.60, -0.25, 0.05),
    ("New York", 40.70, 40.85, -74.05, -73.90),
    ("Innsbruck", 47.20, 47.32, 11.30, 11.50),
    ("Yorkshire", 53.90, 54.05, -1.70, -1.50),
    ("Paris", 48.80, 48.92, 2.20, 2.40),
    ("Scotland", 55.60, 55.70, -5.30, -5.15),
    ("Bologna", 44.45, 44.52, 11.25, 11.40),
]

# Wörter mit Umlauten, die intervals.icu in Dateinamen "verschluckt" (Allgäu -> Allgu)
UMLAUT_WORDS = [
    "Allgäu", "Füssen", "München", "Österreich", "Zürich", "Grünten", "Säntis", "Nürnberg",
    "Köln", "Düsseldorf", "Würzburg", "Lübeck", "Tübingen", "Kärnten", "Südtirol", "Bühl",
    "Läufe", "Lauf", "Tempoläufe", "Steigerungsläufe", "Höhenmeter", "Höhe", "Übungen", "Rücken",
    "Kräftigung", "Mobilität", "Rückweg", "Frühsport", "Schwäbische", "Bayerische", "Grüße",
    "Ausdauer", "Fahrtspiel", "Gebirgsjäger", "Hügel", "Hügelrunde", "Wäldchen", "Seeblick",
    "Pässe", "Passstraße", "Bergläufe", "Schöne", "Größte", "Lässig", "Fußball", "Brückentag",
]

# --------------------------------------------------------------------------------------
# Minimaler FIT-Parser (reines Python)
# --------------------------------------------------------------------------------------

FIT_EPOCH = 631065600
SEMI = 180.0 / 2 ** 31

_BT = {
    0x00: ("B", 1, 0xFF), 0x01: ("b", 1, 0x7F), 0x02: ("B", 1, 0xFF), 0x83: ("h", 2, 0x7FFF),
    0x84: ("H", 2, 0xFFFF), 0x85: ("i", 4, 0x7FFFFFFF), 0x86: ("I", 4, 0xFFFFFFFF),
    0x07: ("s", 1, None), 0x88: ("f", 4, None), 0x89: ("d", 8, None), 0x0A: ("B", 1, 0),
    0x8B: ("H", 2, 0), 0x8C: ("I", 4, 0), 0x0D: ("B", 1, 0xFF),
    0x8E: ("q", 8, 0x7FFFFFFFFFFFFFFF), 0x8F: ("Q", 8, 0xFFFFFFFFFFFFFFFF), 0x90: ("Q", 8, 0),
}
_BT_NUM = {k & 0x1F: v for k, v in _BT.items()}

FIELDS = {
    0: {1: "manufacturer", 2: "product", 4: "time_created", 8: "product_name"},
    3: {0: "friendly_name", 1: "gender", 2: "age", 4: "weight", 8: "resting_heart_rate",
        11: "default_max_heart_rate"},
    12: {0: "sport", 1: "sub_sport", 3: "name"},
    18: {2: "start_time", 3: "start_lat", 4: "start_lon", 5: "sport", 6: "sub_sport",
         7: "total_elapsed_time", 8: "total_timer_time", 9: "total_distance", 11: "total_calories",
         14: "avg_speed", 15: "max_speed", 16: "avg_heart_rate", 17: "max_heart_rate",
         18: "avg_cadence", 19: "max_cadence", 20: "avg_power", 21: "max_power",
         22: "total_ascent", 23: "total_descent", 26: "num_laps", 34: "normalized_power",
         35: "training_stress_score", 36: "intensity_factor", 44: "pool_length",
         45: "threshold_power", 48: "total_work", 57: "avg_temperature", 58: "max_temperature",
         124: "enhanced_avg_speed", 125: "enhanced_max_speed", 50: "max_altitude",
         128: "enhanced_max_altitude"},
    20: {0: "lat", 1: "lon", 2: "altitude", 3: "heart_rate", 4: "cadence", 5: "distance",
         6: "speed", 7: "power", 13: "temperature", 73: "enhanced_speed", 78: "enhanced_altitude"},
    34: {0: "total_timer_time", 5: "local_timestamp"},
}

SCALE = {
    3: {"weight": (10, 0)},
    18: {"total_elapsed_time": (1000, 0), "total_timer_time": (1000, 0), "total_distance": (100, 0),
         "avg_speed": (1000, 0), "max_speed": (1000, 0), "training_stress_score": (10, 0),
         "intensity_factor": (1000, 0), "pool_length": (100, 0), "enhanced_avg_speed": (1000, 0),
         "enhanced_max_speed": (1000, 0), "max_altitude": (5, 500), "enhanced_max_altitude": (5, 500)},
    20: {"altitude": (5, 500), "distance": (100, 0), "speed": (1000, 0), "enhanced_speed": (1000, 0),
         "enhanced_altitude": (5, 500)},
    34: {"total_timer_time": (1000, 0)},
}


def _extract(vals, ext):
    m = {}
    for idx, name, inv, sc, off in ext:
        v = vals[idx]
        if inv == "S":
            v = v.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
            if v:
                m[name] = v
            continue
        if v == inv or (isinstance(v, float) and v != v):
            continue
        if sc != 1 or off:
            v = v / sc - off
        m[name] = v
    return m


def parse_fit(data):
    """Dekodiert die für den Rückblick relevanten Nachrichten einer FIT-Datei."""
    out = {k: [] for k in FIELDS}
    pos, n = 0, len(data)
    try:
        while pos + 12 <= n:
            hsize = data[pos]
            if hsize < 12 or data[pos + 8:pos + 12] != b".FIT":
                break
            dsize = struct.unpack_from("<I", data, pos + 4)[0]
            p = pos + hsize
            end = min(p + dsize, n)
            defs = {}
            last_ts = None
            while p < end:
                h = data[p]
                p += 1
                if h & 0x80:  # komprimierter Zeitstempel-Header
                    d = defs.get((h >> 5) & 3)
                    if d is None:
                        raise ValueError("compressed header without definition")
                    gnum, size, st, ext, ts_idx = d
                    if last_ts is not None:
                        off = h & 0x1F
                        last_ts = last_ts + ((off - (last_ts & 0x1F)) & 0x1F)
                    if st is not None and gnum in out:
                        m = _extract(st.unpack_from(data, p), ext)
                        if last_ts is not None:
                            m["timestamp"] = last_ts
                        out[gnum].append(m)
                    p += size
                elif h & 0x40:  # Definitionsnachricht
                    local = h & 0x0F
                    e = ">" if data[p + 1] == 1 else "<"
                    gnum = struct.unpack_from(e + "H", data, p + 2)[0]
                    nf = data[p + 4]
                    p += 5
                    fdefs = FIELDS.get(gnum)
                    scales = SCALE.get(gnum, {})
                    fmt, ext, idx, size, ts_idx = [e], [], 0, 0, None
                    for _ in range(nf):
                        fnum, fsize, bt = data[p], data[p + 1], data[p + 2]
                        p += 3
                        size += fsize
                        info = _BT.get(bt) or _BT_NUM.get(bt & 0x1F)
                        name = "timestamp" if fnum == 253 else (fdefs.get(fnum) if fdefs else None)
                        if name is None or info is None or fsize == 0:
                            fmt.append("%dx" % fsize)
                            continue
                        c, bsz, inv = info
                        if c == "s":
                            fmt.append("%ds" % fsize)
                            ext.append((idx, name, "S", 1, 0))
                        elif fsize == bsz:
                            fmt.append(c)
                            sc, of = scales.get(name, (1, 0))
                            ext.append((idx, name, inv, sc, of))
                            if name == "timestamp":
                                ts_idx = idx
                        else:
                            fmt.append("%dx" % fsize)
                            continue
                        idx += 1
                    if h & 0x20:  # Developer-Felder überspringen
                        nd = data[p]
                        p += 1
                        for _ in range(nd):
                            fsize = data[p + 1]
                            p += 3
                            size += fsize
                            fmt.append("%dx" % fsize)
                    st = struct.Struct("".join(fmt)) if ext else None
                    defs[local] = (gnum, size, st, ext, ts_idx)
                else:  # Datennachricht
                    d = defs.get(h & 0x0F)
                    if d is None:
                        raise ValueError("data message without definition")
                    gnum, size, st, ext, ts_idx = d
                    if st is not None:
                        vals = st.unpack_from(data, p)
                        if ts_idx is not None and vals[ts_idx] != 0xFFFFFFFF:
                            last_ts = vals[ts_idx]
                        if gnum in out:
                            out[gnum].append(_extract(vals, ext))
                    p += size
            pos = end + 2
    except (struct.error, IndexError, ValueError):
        pass  # beschädigte/abgeschnittene Datei: bis hierhin gelesene Daten verwenden
    return out


# --------------------------------------------------------------------------------------
# Hilfsfunktionen
# --------------------------------------------------------------------------------------

SPORTS = {0: "generic", 1: "running", 2: "cycling", 3: "transition", 4: "fitness_equipment",
          5: "swimming", 6: "basketball", 7: "soccer", 8: "tennis", 9: "american_football",
          10: "training", 11: "walking", 12: "cross_country_skiing", 13: "alpine_skiing",
          14: "snowboarding", 15: "rowing", 16: "mountaineering", 17: "hiking", 18: "multisport",
          19: "paddling", 20: "flying", 21: "e_biking", 22: "motorcycling", 23: "boating",
          24: "driving", 25: "golf", 26: "hang_gliding", 27: "horseback_riding", 28: "hunting",
          29: "fishing", 30: "inline_skating", 31: "rock_climbing", 32: "sailing",
          33: "ice_skating", 34: "sky_diving", 35: "snowshoeing", 36: "snowmobiling",
          37: "stand_up_paddleboarding", 38: "surfing", 39: "wakeboarding", 40: "water_skiing",
          41: "kayaking", 42: "rafting", 43: "windsurfing", 44: "kitesurfing", 47: "boxing",
          48: "floor_climbing", 53: "diving", 62: "hiit", 64: "racket", 67: "meditation",
          83: "dance", 84: "jump_rope"}
SUB_SPORTS = {0: "generic", 1: "treadmill", 2: "street", 3: "trail", 4: "track", 5: "spin",
              6: "indoor_cycling", 7: "road", 8: "mountain", 9: "downhill", 10: "recumbent",
              11: "cyclocross", 12: "hand_cycling", 13: "track_cycling", 14: "indoor_rowing",
              15: "elliptical", 16: "stair_climbing", 17: "lap_swimming", 18: "open_water",
              19: "flexibility_training", 20: "strength_training", 21: "warm_up", 22: "match",
              23: "exercise", 24: "challenge", 25: "indoor_skiing", 26: "cardio_training",
              27: "indoor_walking", 28: "e_bike_fitness", 29: "bmx", 30: "casual_walking",
              31: "speed_walking", 37: "backcountry", 38: "resort", 41: "whitewater",
              42: "skate_skiing", 43: "yoga", 44: "pilates", 45: "indoor_running",
              46: "gravel_cycling", 47: "e_bike_mountain", 48: "commuting", 49: "mixed_surface",
              58: "virtual_activity", 59: "obstacle", 62: "breathing", 67: "ultra",
              68: "indoor_climbing", 69: "bouldering", 70: "hiit"}
INDOOR_SUBS = {"indoor_cycling", "virtual_activity", "spin", "treadmill", "indoor_running",
               "indoor_rowing", "indoor_walking", "indoor_skiing", "e_bike_fitness",
               "elliptical", "stair_climbing", "indoor_climbing"}
VIRTUAL_RE = re.compile(r"zwift|mywhoosh|rouvy|trainerroad|systm|fulgaz|kinomap|bkool|"
                        r"indoor|rolle|trainer|turbo|wahoo rgt|\brgt\b", re.I)


def classify(sport, sub, name):
    n = name.lower()
    if sport in ("cycling", "e_biking"):
        return "ride"
    if sport == "running":
        return "run"
    if sport == "swimming":
        return "swim"
    if sport in ("walking", "hiking", "mountaineering", "snowshoeing"):
        return "hike"
    if sport in ("cross_country_skiing", "alpine_skiing", "snowboarding", "ice_skating",
                 "snowmobiling") or sub in ("indoor_skiing", "skate_skiing", "backcountry"):
        return "winter"
    if sport in ("rowing", "paddling", "kayaking", "stand_up_paddleboarding", "surfing", "rafting",
                 "sailing", "windsurfing", "kitesurfing", "wakeboarding", "water_skiing", "boating",
                 "diving") or sub == "indoor_rowing":
        return "water"
    if sport in ("multisport", "transition"):
        return "multi"
    if sub == "strength_training" or re.search(r"kraft|strength|gym|weights|hyrox|hantel", n):
        return "strength"
    if sub in ("yoga", "pilates", "flexibility_training", "breathing") or \
            re.search(r"yoga|pilates|mobility|mobilit|stretch|dehn", n):
        return "yoga"
    if re.search(r"\blauf|\brun\b|running|jogg", n):
        return "run"
    if re.search(r"\brad\b|ride|bike|zwift|cycling|mtb|gravel", n):
        return "ride"
    if re.search(r"schwimm|swim", n):
        return "swim"
    if re.search(r"wander|hike|spazier|walk", n):
        return "hike"
    if re.search(r"ski|langlauf|snowboard", n):
        return "winter"
    if sport in ("training", "fitness_equipment", "hiit", "boxing", "floor_climbing",
                 "rock_climbing", "jump_rope", "dance") or sub in ("cardio_training", "hiit",
                                                                 "elliptical", "stair_climbing"):
        return "fitness"
    return "other"


def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def rdp(pts, eps):
    n = len(pts)
    if n < 3:
        return pts
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    e2 = eps * eps
    while stack:
        s, e = stack.pop()
        ax, ay = pts[s]
        bx, by = pts[e]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        md, mi = -1.0, -1
        for i in range(s + 1, e):
            px, py = pts[i]
            if l2 == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d > md:
                md, mi = d, i
        if md > e2:
            keep[mi] = True
            stack.append((s, mi))
            stack.append((mi, e))
    return [p for p, k in zip(pts, keep) if k]


def simplify_route(coords, max_pts=320):
    if len(coords) < 2:
        return coords
    step = max(1, len(coords) // 2000)
    pts = coords[::step]
    if pts[-1] != coords[-1]:
        pts.append(coords[-1])
    eps = 0.00008
    out = rdp(pts, eps)
    while len(out) > max_pts:
        eps *= 1.6
        out = rdp(pts, eps)
    return [[round(a, 5), round(b, 5)] for a, b in out]


def calc_ascent(alts):
    up = down = 0.0
    ref = None
    for a in alts:
        if a is None:
            continue
        if ref is None:
            ref = a
            continue
        d = a - ref
        if d >= 3:
            up += d
            ref = a
        elif d <= -3:
            down -= d
            ref = a
    return up, down


def _median(v):
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def clean_altitude(alt, dist):
    """Entfernt Messfehler aus der Höhenkurve und gibt (bereinigt, Punkte in verworfenen Aussetzern) zurück.

    1. Abschnitte: Zwischen zwei gültigen Punkten ist ein Sprung über 25 m + 35 % Steigung der Strecke
       physikalisch unmöglich (typisch: GPS-Höhe fällt kurz auf 0 m und zurück). Die Kurve wird dort
       geteilt; der jeweils kürzere Abschnitt neben einem Sprung ist der Aussetzer und wird verworfen.
    2. Einzelzacken: Hampel-Filter (gleitender Median über 9 Punkte).
    3. Lücken linear füllen und leicht glätten.
    """
    n = len(alt)
    idx = [i for i in range(n) if alt[i] is not None]
    if len(idx) < 10:
        return list(alt), 0
    a = list(alt)

    def jump_limit(i, j):
        d0, d1 = dist[i], dist[j]
        dd = abs(d1 - d0) if d0 is not None and d1 is not None else 0.0
        return 25.0 + 0.35 * dd

    segs = [[idx[0]]]
    for p, q in zip(idx, idx[1:]):
        if abs(a[q] - a[p]) > jump_limit(p, q):
            segs.append([q])
        else:
            segs[-1].append(q)
    removed = 0
    while len(segs) > 1:
        k = min(range(len(segs)), key=lambda s: len(segs[s]))
        neigh = [len(segs[s]) for s in (k - 1, k + 1) if 0 <= s < len(segs)]
        if len(segs[k]) >= max(neigh):
            break
        edge = k == 0 or k == len(segs) - 1
        if edge and len(segs[k]) >= 30:
            # Ein langer Randabschnitt mit mäßigem Sprung ist eine Barometer-Nachkalibrierung:
            # die Daten stimmen, nur der Nullpunkt verschiebt sich – also anschließen statt verwerfen.
            other = segs[1] if k == 0 else segs[-2]
            p, q = (segs[0][-1], other[0]) if k == 0 else (other[-1], segs[k][0])
            step = a[q] - a[p]
            if abs(step) < 100:
                shift = step if k == 0 else -step
                for i in segs[k]:
                    a[i] += shift
                if k == 0:
                    segs[0:2] = [segs[0] + segs[1]]
                else:
                    segs[-2:] = [segs[-2] + segs[-1]]
                continue
        removed += len(segs[k])
        for i in segs[k]:
            a[i] = None
        del segs[k]
        if 0 < k < len(segs):
            left, right = segs[k - 1], segs[k]
            if abs(a[right[0]] - a[left[-1]]) <= jump_limit(left[-1], right[0]) + 0.1 * (right[0] - left[-1]):
                segs[k - 1] = left + right
                del segs[k]

    vals = [(i, a[i]) for i in range(n) if a[i] is not None]
    w = 4
    for p in range(len(vals)):
        win = [v for _, v in vals[max(0, p - w):p + w + 1]]
        med = _median(win)
        mad = _median([abs(v - med) for v in win]) * 1.4826
        if abs(vals[p][1] - med) > max(8.0, 3.5 * mad):
            a[vals[p][0]] = None

    known = [i for i in range(n) if a[i] is not None]
    if not known:
        return [None] * n, removed
    filled = [None] * n
    for i in range(known[0]):
        filled[i] = a[known[0]]
    for p, q in zip(known, known[1:]):
        filled[p] = a[p]
        for i in range(p + 1, q):
            filled[i] = a[p] + (a[q] - a[p]) * (i - p) / (q - p)
    for i in range(known[-1], n):
        filled[i] = a[known[-1]]
    sm, acc, w = [], 0.0, 5
    for i, v in enumerate(filled):
        acc += v
        if i >= w:
            acc -= filled[i - w]
        sm.append(acc / min(i + 1, w))
    half = w // 2
    out = sm[half:] + sm[-1:] * half
    return [None if alt[i] is None and not (known[0] <= i <= known[-1]) else round(out[i], 1) for i in range(n)], removed


def clean_positions(ts, pos, max_mps):
    """Verwirft GPS-Punkte, die eine unmögliche Geschwindigkeit zum letzten guten Punkt bedeuten würden."""
    out, last = [], None
    for t, p in zip(ts, pos):
        if p is None:
            out.append(None)
            continue
        if last is not None:
            dtt = max(1, t - last[0])
            if haversine(last[1], p) * 1000.0 / dtt > max_mps and haversine(last[1], p) > 0.05:
                out.append(None)
                continue
        out.append(p)
        last = (t, p)
    return out


def biggest_climb(dist, alt):
    pairs = [(d, a) for d, a in zip(dist, alt) if d is not None and a is not None]
    if len(pairs) < 20:
        return None
    ds = [p[0] for p in pairs]
    raw = [p[1] for p in pairs]
    w = 5
    sm = []
    acc = 0.0
    for i, a in enumerate(raw):
        acc += a
        if i >= w:
            acc -= raw[i - w]
        sm.append(acc / min(i + 1, w))
    best = None
    lo_i = hi_i = 0
    for i, a in enumerate(sm):
        if a > sm[hi_i]:
            hi_i = i
        stalled = ds[i] - ds[hi_i] > 1500  # 1,5 km ohne neuen Hochpunkt -> Anstieg vorbei
        if sm[hi_i] - a > 15 or stalled or i == len(sm) - 1 or a < sm[lo_i]:
            gain = sm[hi_i] - sm[lo_i]
            length = ds[hi_i] - ds[lo_i]
            if gain > 0 and length > 0 and (best is None or gain > best[0]):
                best = (gain, length)
            if sm[hi_i] - a > 15 or stalled or a < sm[lo_i]:
                lo_i = hi_i = i
    if not best or best[0] < 30:
        return None
    return {"gain": round(best[0]), "len": round(best[1] / 1000, 2),
            "grade": round(best[0] / best[1] * 100, 1)}


def summit_candidates(dist, alt, pos, min_gain=40, max_n=8):
    """Hochpunkte nach Anstiegen (≥ min_gain Hm) mit Koordinaten – Kandidaten für Pässe & Gipfel."""
    idx = [i for i in range(len(alt)) if alt[i] is not None and dist[i] is not None and pos[i]]
    if len(idx) < 20:
        return []
    out = []
    lo = hi = idx[0]
    for j in idx[1:]:
        if alt[j] > alt[hi]:
            hi = j
        if alt[hi] - alt[j] > 25 or dist[j] - dist[hi] > 2000 or alt[j] < alt[lo]:
            if alt[hi] - alt[lo] >= min_gain:
                out.append([round(pos[hi][0], 5), round(pos[hi][1], 5), round(alt[hi]), round(alt[hi] - alt[lo])])
            lo = hi = j
    if alt[hi] - alt[lo] >= min_gain:
        out.append([round(pos[hi][0], 5), round(pos[hi][1], 5), round(alt[hi]), round(alt[hi] - alt[lo])])
    top = max(idx, key=lambda i: alt[i])
    out.append([round(pos[top][0], 5), round(pos[top][1], 5), round(alt[top]), 0])
    out.sort(key=lambda c: -c[2])
    return out[:max_n]


OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]


def find_summits(acts, limit=360):
    """Gleicht Hochpunkte mit OpenStreetMap ab (Pässe, Sättel, Gipfel). Ergebnis wird gecacht."""
    cache_dir = SUMMITS.get("cache_dir")
    if not cache_dir:
        return []
    path = os.path.join(cache_dir, "osm_summits.json")
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {"pts": {}, "feat": {}}
    key = lambda c: "%.3f,%.3f" % (c[0], c[1])
    cands = {}
    for a in acts:
        for c in a.get("tops") or []:
            cands.setdefault(key(c), c)
    todo = [c for k, c in sorted(cands.items(), key=lambda kv: -kv[1][2]) if k not in cache["pts"]][:limit]
    if todo and not SUMMITS.get("offline"):
        print(L("⛰️  Suche Pässe & Gipfel in OpenStreetMap (%d Punkte) …", "⛰️  Looking up passes & summits in OpenStreetMap (%d points) …") % len(todo))
        fails = 0
        for i in range(0, len(todo), 15):
            chunk = todo[i:i + 15]
            parts = "".join('node(around:300,%.5f,%.5f)["mountain_pass"="yes"];node(around:300,%.5f,%.5f)["natural"="saddle"]["name"];'
                            'node(around:250,%.5f,%.5f)["natural"="peak"]["name"];' % ((c[0], c[1]) * 3) for c in chunk)
            q = "[out:json][timeout:90];(%s);out body;" % parts
            data, err = None, ""
            for attempt in range(4):
                url = OVERPASS[attempt % len(OVERPASS)]
                try:
                    req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                                 headers={"User-Agent": GEOCODE_UA})
                    with urllib.request.urlopen(req, timeout=120) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    break
                except Exception as e:
                    err = str(e)
                    time.sleep(4 * (attempt + 1))
            if data is None:
                fails += 1
                if fails >= 3:
                    print(L("   ⚠️  OpenStreetMap (Overpass) antwortet nicht (%s) – Rest beim nächsten Lauf.", "   ⚠️  OpenStreetMap (Overpass) not responding (%s) – the rest will follow on the next run.") % err)
                    break
                continue
            print("   %d/%d" % (min(i + 15, len(todo)), len(todo)), end="\r", flush=True)
            for el in data.get("elements", []):
                t = el.get("tags", {})
                nm = t.get("name:de") or t.get("name")
                if not nm:
                    continue
                kind = "pass" if t.get("mountain_pass") == "yes" or t.get("natural") == "saddle" else "peak"
                ele = t.get("ele", "")
                try:
                    ele = round(float(str(ele).replace(",", ".").split()[0]))
                except Exception:
                    ele = None
                cache["feat"][str(el["id"])] = {"name": nm, "kind": kind, "ele": ele, "lat": el["lat"], "lon": el["lon"]}
            for c in chunk:
                near = [fid for fid, f in cache["feat"].items()
                        if haversine((c[0], c[1]), (f["lat"], f["lon"])) <= (0.3 if f["kind"] == "pass" else 0.2)]
                cache["pts"][key(c)] = near
            time.sleep(1)
        print()
        os.makedirs(cache_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    found = {}
    for a in sorted(acts, key=lambda a: a["start_utc"]):
        hit = set()
        for c in a.get("tops") or []:
            for fid in cache["pts"].get(key(c), []):
                f = cache["feat"].get(fid)
                if not f or fid in hit:
                    continue
                # Gipfel nur, wenn du wirklich oben warst (Höhe passt ± 60 m)
                if f["kind"] == "peak" and f.get("ele") and abs(f["ele"] - c[2]) > 60:
                    continue
                hit.add(fid)
                e = found.setdefault(fid, {"name": f["name"], "kind": f["kind"], "ele": f.get("ele") or c[2],
                                           "n": 0, "first": a["date"], "id": a["id"], "g": a["g"], "pt": [f["lat"], f["lon"]]})
                e["n"] += 1
    return sorted(found.values(), key=lambda e: -(e["ele"] or 0))


def tz_offset_for(utc_ts):
    try:
        if DEFAULT_TZ:
            from zoneinfo import ZoneInfo
            return int(dt.datetime.fromtimestamp(utc_ts, tz=ZoneInfo(DEFAULT_TZ)).utcoffset().total_seconds())
    except Exception:
        pass
    try:
        return int(dt.datetime.fromtimestamp(utc_ts).astimezone().utcoffset().total_seconds())
    except Exception:
        return 0


PC_DURS = [1, 5, 15, 30, 60, 120, 300, 600, 1200, 1800, 3600, 5400, 7200]
RUN_BESTS = [(400, "400 m"), (1000, "1 km"), (5000, "5 km"), (10000, "10 km"),
             (21097.5, "Halbmarathon"), (42195, "Marathon")]

# --------------------------------------------------------------------------------------
# Analyse einer einzelnen Aktivität
# --------------------------------------------------------------------------------------


def load_source(src):
    if isinstance(src, (tuple, list)):
        with zipfile.ZipFile(src[0]) as z:
            data = z.read(src[1])
        fname = os.path.basename(src[1])
    else:
        with open(src, "rb") as f:
            data = f.read()
        fname = os.path.basename(src)
    if fname.lower().endswith(".gz"):
        data = gzip.decompress(data)
        fname = fname[:-3]
    if fname.lower().endswith(".fit"):
        fname = fname[:-4]
    return data, fname


def analyze_source(src):
    try:
        data, fname = load_source(src)
        return build_activity(fname, parse_fit(data))
    except Exception as e:  # noqa: BLE001 – eine kaputte Datei soll nicht alles stoppen
        return {"error": "%s: %s" % (type(e).__name__, e), "file": str(src)}


def build_activity(fname, msgs):
    sessions, recs = msgs[18], msgs[20]
    if not sessions and not recs:
        return None
    prof = msgs[3][0] if msgs[3] else {}
    actm = msgs[34][0] if msgs[34] else {}
    spm = msgs[12][0] if msgs[12] else {}
    s0 = sessions[0] if sessions else {}

    m = re.match(r"^(i\d+)_(.*)$", fname)
    aid, raw_name = (m.group(1), m.group(2)) if m else (fname, fname)
    name = re.sub(r"\s+", " ", raw_name.replace("__", " – ").replace("_", " ")).strip()
    if not name:
        name = spm.get("name") or ""

    sport = SPORTS.get(s0.get("sport", spm.get("sport", 0)), "generic")
    sub = SUB_SPORTS.get(s0.get("sub_sport", spm.get("sub_sport", 0)), "generic")
    if len({s.get("sport") for s in sessions}) > 1:
        sport = "multisport"
    group = classify(sport, sub, name)

    def ssum(k):
        v = [s[k] for s in sessions if s.get(k) is not None]
        return sum(v) if v else None

    def smax(k):
        v = [s[k] for s in sessions if s.get(k) is not None]
        return max(v) if v else None

    def swavg(k):
        num = den = 0.0
        for s in sessions:
            if s.get(k) is not None:
                w = s.get("total_timer_time") or 1
                num += s[k] * w
                den += w
        return num / den if den else None

    # ---- Records einsammeln
    ts, hr, pw, cad, dist, spd, alt, pos, temp = [], [], [], [], [], [], [], [], []
    for r in recs:
        t = r.get("timestamp")
        if t is None or (ts and t <= ts[-1]):
            continue
        ts.append(t)
        h = r.get("heart_rate")
        hr.append(h if h and 25 < h < 240 else None)
        p = r.get("power")
        pw.append(p if p is not None and p < 2500 else None)
        cad.append(r.get("cadence"))
        dist.append(r.get("distance"))
        spd.append(r.get("enhanced_speed", r.get("speed")))
        a = r.get("enhanced_altitude", r.get("altitude"))
        alt.append(a if a is not None and -500 < a < 9000 else None)
        la, lo = r.get("lat"), r.get("lon")
        if la is not None and lo is not None:
            la, lo = la * SEMI, lo * SEMI
            pos.append((la, lo) if abs(la) <= 90 and abs(lo) <= 180 and (la or lo) else None)
        else:
            pos.append(None)
        tc = r.get("temperature")
        temp.append(tc if tc is not None and -40 < tc < 60 else None)
    n = len(ts)
    if group == "swim":
        alt = [None] * n  # Höhe im Wasser ist Rauschen
    alt, alt_fixed = clean_altitude(alt, dist)
    pos = clean_positions(ts, pos, {"ride": 45.0, "run": 15.0, "swim": 5.0, "hike": 12.0}.get(group, 60.0))

    start = s0.get("start_time") or (ts[0] if ts else None) or actm.get("timestamp")
    if start is None:
        return None
    start_utc = start + FIT_EPOCH
    if actm.get("local_timestamp") and actm.get("timestamp"):
        off = int(round((actm["local_timestamp"] - actm["timestamp"]) / 900.0) * 900)
        if abs(off) > 14 * 3600:
            off = tz_offset_for(start_utc)
    else:
        off = tz_offset_for(start_utc)
    local = dt.datetime.utcfromtimestamp(start_utc + off)

    timer = ssum("total_timer_time") or (ts[-1] - ts[0] if n > 1 else 0)
    elapsed = ssum("total_elapsed_time") or timer
    distance = ssum("total_distance")
    if distance is None:
        dv = [d for d in dist if d is not None]
        distance = dv[-1] if dv else 0
    asc, desc = ssum("total_ascent"), ssum("total_descent")
    if group == "swim":
        asc, desc = 0, 0
    elif any(a is not None for a in alt):
        c_up, c_down = calc_ascent(alt)
        # Das Gerät zählt Aussetzer (0 m → 700 m) als Anstieg mit; dann gilt die bereinigte Kurve.
        if asc is None or (alt_fixed and asc > c_up * 1.25 + 30):
            asc, desc = c_up, c_down

    hrv = [h for h in hr if h]
    avg_hr = swavg("avg_heart_rate") or (sum(hrv) / len(hrv) if hrv else None)
    max_hr = smax("max_heart_rate") or (max(hrv) if hrv else None)
    pwv = [p for p in pw if p is not None]
    has_power = bool(pwv) and max(pwv) > 0
    avg_pw = swavg("avg_power") or (sum(pwv) / len(pwv) if has_power else None)
    max_pw = smax("max_power") or (max(pwv) if has_power else None)
    np_ = smax("normalized_power")
    ftp = smax("threshold_power")
    tss = ssum("training_stress_score")
    if_ = swavg("intensity_factor")
    work = ssum("total_work")
    calories = ssum("total_calories")
    laps = ssum("num_laps") or 1

    # ---- Zeitbasierte Auswertungen über Records
    beats = 0.0
    hr_hist = Counter()
    revs = 0.0
    pz = [0] * 7
    zbounds = [0.55, 0.75, 0.90, 1.05, 1.20, 1.50]
    work_rec = 0.0
    for i in range(n - 1):
        d = ts[i + 1] - ts[i]
        if d <= 0 or d > 30:
            continue
        h = hr[i]
        if h:
            beats += h * d / 60.0
            hr_hist[int(h)] += d
        c = cad[i]
        if c:
            revs += c * d / 60.0
        p = pw[i]
        if p is not None and has_power:
            work_rec += p * d
            if ftp and group == "ride":
                r = p / ftp
                z = 0
                while z < 6 and r >= zbounds[z]:
                    z += 1
                pz[z] += d
    if not work and work_rec:
        work = work_rec
    pwh = Counter()
    if has_power and group == "ride":
        for i in range(n - 1):
            d = ts[i + 1] - ts[i]
            if 0 < d <= 30 and pw[i] is not None:
                pwh[int(pw[i]) // 10] += d

    # ---- Aerobe Entkopplung (Pa:HR bzw. Pw:HR, 1. vs. 2. Hälfte der Bewegungszeit)
    dec = None
    if group in ("run", "ride") and n > 600 and (group == "run" or has_power):
        pts = []
        for i in range(n - 1):
            d = ts[i + 1] - ts[i]
            h, sp_ = hr[i], spd[i]
            if not (0 < d <= 10) or not h or sp_ is None or sp_ < 1.0:
                continue
            o = pw[i] if group == "ride" else sp_
            if o is not None:
                pts.append((d, h, o))
        tot = sum(p[0] for p in pts)
        if tot >= 1800:
            half, acc, h1, h2 = tot / 2.0, 0.0, [0.0, 0.0], [0.0, 0.0]
            for d, h, o in pts:
                tgt = h1 if acc < half else h2
                tgt[0] += h * d
                tgt[1] += o * d
                acc += d
            if h1[0] and h2[0] and h1[1]:
                r1, r2 = h1[1] / h1[0], h2[1] / h2[0]
                dec = round((r1 - r2) / r1 * 100, 1)
    if group == "run":
        revs *= 2  # FIT: Lauf-Kadenz = Doppelschritte/min

    # ---- Power-Kurve (1-Hz-Raster)
    pcurve = {}
    if has_power and n > 1 and group == "ride":
        t0 = ts[0]
        L = min(ts[-1] - t0 + 1, 12 * 3600)
        arr = [0] * L
        prev_i, prev_p = None, 0
        for t, p in zip(ts, pw):
            if p is None:
                continue
            i = t - t0
            if i >= L:
                break
            arr[i] = p
            if prev_i is not None and 1 < i - prev_i <= 5:
                for k in range(prev_i + 1, i):
                    arr[k] = prev_p
            prev_i, prev_p = i, p
        ps = [0]
        acc = 0
        for v in arr:
            acc += v
            ps.append(acc)
        for w in PC_DURS:
            if w > L:
                break
            pcurve[w] = round(max(map(operator.sub, ps[w:], ps[:-w])) / w)
        if not np_ and L >= 60:
            r30 = [(ps[i + 30] - ps[i]) / 30.0 for i in range(0, L - 30)]
            if r30:
                np_ = (sum(x ** 4 for x in r30) / len(r30)) ** 0.25

    # ---- Bestzeiten Laufen (Zwei-Zeiger über Distanz/Bewegungszeit)
    bests = {}
    if group == "run" and n > 10:
        td = []
        mt = 0.0
        prev = None
        for t, d in zip(ts, dist):
            if d is None:
                continue
            if prev is not None:
                dtt, dd = t - prev[0], d - prev[1]
                if dd < 0:
                    continue
                mt += dtt if (dtt <= 15 or dd / dtt > 0.8) else 1
            td.append((mt, d))
            prev = (t, d)
        for target, label in RUN_BESTS:
            if not td or td[-1][1] - td[0][1] < target:
                continue
            best = None
            j = 0
            for i in range(len(td)):
                while j + 1 <= i and td[i][1] - td[j + 1][1] >= target:
                    j += 1
                if td[i][1] - td[j][1] >= target:
                    tt = td[i][0] - td[j][0]
                    if best is None or tt < best:
                        best = tt
            if best and target / best < 6.8:  # Plausibilität (< ~24 km/h)
                bests[str(target)] = round(best)

    # ---- Geschwindigkeit
    lim = {"ride": 25.0, "run": 8.5, "swim": 3.0, "hike": 5.0, "winter": 35.0}.get(group, 20.0)
    sv = [s for s in spd if s is not None and s <= lim]
    max_spd = max((min(sv[i], sv[i + 1], sv[i + 2]) for i in range(len(sv) - 2)), default=None)
    if max_spd is None:
        ms = smax("enhanced_max_speed") or smax("max_speed")
        max_spd = ms if ms and ms <= lim else None

    # ---- Indoor / virtuelle Welt
    gps = [p for p in pos if p]
    indoor = sub in INDOOR_SUBS or bool(VIRTUAL_RE.search(name))
    world = None
    if indoor and gps:
        la, lo = gps[len(gps) // 2]
        world = "Virtuelle Welt"
        for wn, a1, a2, o1, o2 in ZWIFT_WORLDS:
            if a1 <= la <= a2 and o1 <= lo <= o2:
                world = wn
                break

    # ---- Route, Höhenprofil, höchster Punkt
    route, start_pt, far_pt, far_km, hi_pt = None, None, None, 0.0, None
    if gps and not indoor:
        route = simplify_route(gps)
        start_pt = [round(gps[0][0], 5), round(gps[0][1], 5)]
        for p in route:
            dk = haversine(start_pt, p)
            if dk > far_km:
                far_km, far_pt = dk, p
    av = [(a, p) for a, p in zip(alt, pos) if a is not None]
    max_alt = max((a for a, _ in av), default=None)
    if max_alt is not None and not indoor:
        hp = max((x for x in av if x[1]), key=lambda x: x[0], default=None)
        if hp:
            hi_pt = [round(hp[1][0], 5), round(hp[1][1], 5)]
    profile = None
    pa = [(d, a) for d, a in zip(dist, alt) if d is not None and a is not None]
    if len(pa) > 20 and pa[-1][0] > 500:
        step = max(1, len(pa) // 140)
        profile = [[round(d / 1000, 2), round(a)] for d, a in pa[::step]]
    climb = biggest_climb(dist, alt) if group in ("ride", "run", "hike", "winter") else None
    tops = summit_candidates(dist, alt, pos) if group in ("ride", "run", "hike", "winter") and not indoor else []
    tv = [x for x in temp if x is not None]

    swim_pool = group == "swim" and (not gps or "becken" in name.lower() or sub == "lap_swimming")

    return {
        "id": aid, "name": name or GROUPS[group]["label"], "sport": sport, "sub": sub, "g": group,
        "start_utc": start_utc, "off": off, "date": local.strftime("%Y-%m-%d"),
        "time": local.strftime("%H:%M"), "hour": local.hour + local.minute / 60.0,
        "wd": local.weekday(),
        "dur": round(timer), "el": round(max(elapsed, timer)), "dist": round(distance or 0, 1),
        "asc": round(asc) if asc else 0, "desc": round(desc) if desc else 0,
        "hr": round(avg_hr) if avg_hr else None, "mhr": round(max_hr) if max_hr else None,
        "pw": round(avg_pw) if avg_pw else None, "mpw": round(max_pw) if max_pw else None,
        "np": round(np_) if np_ else None, "ftp": round(ftp) if ftp else None,
        "tss": round(tss, 1) if tss else None, "if": round(if_, 3) if if_ else None,
        "kj": round(work / 1000) if work else None, "kcal": round(calories) if calories else None,
        "mspd": round(max_spd, 2) if max_spd else None,
        "cad": round(swavg("avg_cadence")) if swavg("avg_cadence") else None,
        "revs": round(revs), "beats": round(beats), "hrh": sorted(hr_hist.items()), "pz": pz,
        "pc": pcurve, "bests": bests, "laps": laps, "indoor": indoor, "world": world,
        "route": route, "start": start_pt, "far": far_pt, "far_km": round(far_km, 2),
        "hi": hi_pt, "maxalt": round(max_alt) if max_alt is not None else None,
        "profile": profile, "climb": climb, "tops": tops,
        "pwh": sorted(pwh.items()), "dec": dec,
        "tmin": min(tv) if tv else None, "tmax": max(tv) if tv else None,
        "tavg": round(sum(tv) / len(tv), 1) if tv else None,
        "weight": prof.get("weight"), "rhr": prof.get("resting_heart_rate"),
        "athlete": prof.get("friendly_name"), "pool": swim_pool, "altfix": alt_fixed,
    }


# --------------------------------------------------------------------------------------
# Formatierung (deutsch)
# --------------------------------------------------------------------------------------


def fnum(x, dec=0):
    if x is None:
        return "–"
    s = "{:,.{d}f}".format(x, d=dec)
    if LANG == "en":
        return s
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def fdur(sec):
    sec = int(round(sec or 0))
    h, m = sec // 3600, (sec % 3600) // 60
    return "%d:%02d h" % (h, m) if h else "%d min" % m


def fhms(sec):
    sec = int(round(sec or 0))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def fhm_py(hours):
    return fdur(hours * 3600)


def fpace(sec_per_km):
    return "%d:%02d /km" % (int(sec_per_km) // 60, int(round(sec_per_km)) % 60)


MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
             "October", "November", "December"]
MONTHS_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
             "Oktober", "November", "Dezember"]
WD_DE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


def fdate(iso):
    d = dt.date.fromisoformat(iso)
    if LANG == "en":
        return "%d %s" % (d.day, MONTHS_EN[d.month - 1])
    return "%d. %s" % (d.day, MONTHS_DE[d.month - 1])


# --------------------------------------------------------------------------------------
# Reverse-Geocoding (OpenStreetMap Nominatim, mit Cache)
# --------------------------------------------------------------------------------------


class Geocoder:
    def __init__(self, cache_path, enabled=True, limit=80):
        self.path = cache_path
        self.enabled = enabled
        self.limit = limit
        self.requests = 0
        self.last = 0.0
        self.failed = False
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                self.cache = json.load(f)
        except Exception:
            self.cache = {}

    @staticmethod
    def key(lat, lon):
        return "%.2f,%.2f" % (lat, lon)

    def lookup(self, lat, lon, fetch=True):
        k = self.key(lat, lon)
        if k in self.cache:
            return self.cache[k]
        if not (fetch and self.enabled) or self.failed or self.requests >= self.limit:
            return None
        wait = 1.1 - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.requests += 1
        self.last = time.time()
        q = urllib.parse.urlencode({"format": "jsonv2", "lat": "%.4f" % lat, "lon": "%.4f" % lon,
                                    "zoom": 12, "accept-language": "de", "addressdetails": 1})
        try:
            req = urllib.request.Request(GEOCODE_URL + "?" + q, headers={"User-Agent": GEOCODE_UA})
            with urllib.request.urlopen(req, timeout=12) as resp:
                js = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(L("   ⚠️  Geocoding nicht möglich (%s) – fahre ohne Ortsnamen fort.", "   ⚠️  Geocoding not possible (%s) – continuing without place names.") % e)
            self.failed = True
            return None
        ad = js.get("address", {}) or {}
        name = (ad.get("city") or ad.get("town") or ad.get("village") or ad.get("hamlet")
                or ad.get("suburb") or ad.get("municipality") or js.get("name") or "")
        res = {"name": name, "county": ad.get("county", ""), "state": ad.get("state", ""),
               "country": ad.get("country", ""), "cc": (ad.get("country_code") or "").upper()}
        self.cache[k] = res
        return res

    def nearest(self, lat, lon, max_km=6.0):
        best, bd = None, max_km
        for k, v in self.cache.items():
            if not v or not v.get("name"):
                continue
            a, b = map(float, k.split(","))
            d = haversine((lat, lon), (a, b))
            if d < bd:
                best, bd = v, d
        return best

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.cache, f, ensure_ascii=False, indent=0)
        except Exception:
            pass


def flag(cc):
    if not cc or len(cc) != 2:
        return "🏳️"
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in cc.upper())


def fix_umlauts(name, words):
    def repl(m):
        w = m.group(0)
        return words.get(w, w)
    return re.sub(r"[A-Za-z]+", repl, name)


# --------------------------------------------------------------------------------------
# Jahresauswertung
# --------------------------------------------------------------------------------------


def is_race(a):
    if a["id"] in MANUAL_NO_RACE_IDS:
        return False
    return a["id"] in MANUAL_RACE_IDS or bool(IV.get("acts", {}).get(a["id"], {}).get("race"))


IV_TYPES = {
    "ride": ("Ride", "GravelRide", "MountainBikeRide", "EBikeRide", "EMountainBikeRide", "VirtualRide", "Velomobile", "Handcycle", "TrackRide"),
    "run": ("Run", "TrailRun", "VirtualRun"),
    "swim": ("Swim", "OpenWaterSwim"),
    "strength": ("WeightTraining",),
    "hike": ("Hike", "Walk"),
    "yoga": ("Yoga", "Pilates"),
    "winter": ("NordicSki", "AlpineSki", "BackcountrySki", "Snowboard", "Snowshoe", "IceSkate", "VirtualSki"),
    "water": ("Rowing", "VirtualRow", "Kayaking", "Canoeing", "StandUpPaddling", "Surfing", "Kitesurf", "Windsurf", "Sail"),
    "fitness": ("Workout", "Crossfit", "HighIntensityIntervalTraining", "Elliptical", "StairStepper", "RockClimbing"),
}
IV_GROUP = {t: g for g, ts in IV_TYPES.items() for t in ts}


def _iv_req(url, auth, method="GET", timeout=60):
    req = urllib.request.Request(url, method=method, headers={"Authorization": "Basic " + auth, "User-Agent": GEOCODE_UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _iv_get(url, auth):
    return json.loads(_iv_req(url, auth).decode("utf-8"))


def _iv_meta(a):
    g = a.get("gear") or {}
    return {"race": bool(a.get("race") or a.get("sub_type") == "RACE"), "name": a.get("name") or "",
            "type": a.get("type") or "", "rpe": a.get("icu_rpe") or a.get("perceived_exertion"),
            "feel": a.get("feel"), "gear": g.get("id"), "gear_name": g.get("name"),
            "eftp": a.get("icu_rolling_ftp") or a.get("icu_pm_ftp_watts"),
            "ctl": a.get("icu_ctl"), "atl": a.get("icu_atl")}


def fetch_intervals_meta(athlete, key, years, cache_dir, offline=False, prefetched=None):
    """Holt aus intervals.icu: Race-Flag, Name, Typ, RPE, Gefühl, Material, eFTP je Aktivität sowie
    Wellness-Daten und die Material-Liste. Alles wird in .recap_cache/ gecacht (der Key nicht)."""
    import base64
    path = os.path.join(cache_dir, "intervals_meta_%s.json" % athlete)
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {}
    if cache and "v" not in cache:  # altes Format: nur Aktivitäten
        cache = {"v": 2, "acts": cache, "wellness": {}, "gear": []}
    cache = cache or {"v": 2, "acts": {}, "wellness": {}, "gear": []}
    if key and not offline:
        auth = base64.b64encode(("API_KEY:%s" % key).encode()).decode()
        base = INTERVALS_BASE + "/api/v1/athlete/%s" % athlete
        try:
            for a in prefetched or []:
                if a.get("id") and a.get("type"):
                    cache["acts"][str(a["id"])] = _iv_meta(a)
            for y in sorted(years):
                if prefetched is None:
                    q = urllib.parse.urlencode({"oldest": "%d-01-01" % y, "newest": "%d-12-31T23:59:59" % y})
                    for a in _iv_get(INTERVALS_API % athlete + "?" + q, auth):
                        if a.get("id"):
                            cache["acts"][str(a["id"])] = _iv_meta(a)
                try:
                    q = urllib.parse.urlencode({"oldest": "%d-01-01" % y, "newest": "%d-12-31" % y})
                    for w in _iv_get(base + "/wellness?" + q, auth):
                        if w.get("id"):
                            cache["wellness"][w["id"]] = {k: w.get(k) for k in (
                                "restingHR", "hrv", "sleepSecs", "sleepScore", "weight", "vo2max", "ctl", "atl",
                                "steps", "mood", "fatigue", "soreness", "stress", "readiness")}
                except Exception as e:
                    print(L("   (Wellness-Daten nicht verfügbar: %s)", "   (Wellness data not available: %s)") % e)
            try:
                cache["gear"] = [{k: g.get(k) for k in ("id", "name", "type", "distance", "time", "activities", "retired", "purchased")}
                                 for g in _iv_get(base + "/gear", auth)]
            except Exception as e:
                print(L("   (Material-Liste nicht verfügbar: %s)", "   (Gear list not available: %s)") % e)
            os.makedirs(cache_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False)
            A = cache["acts"]
            print(L("🏁 intervals.icu: %d Aktivitäten (%d Races, %d mit Gefühl/RPE), %d Wellness-Tage, %d Material-Einträge",
                     "🏁 intervals.icu: %d activities (%d races, %d with feel/RPE), %d wellness days, %d gear items") % (
                len(A), sum(1 for v in A.values() if v.get("race")), sum(1 for v in A.values() if v.get("rpe") or v.get("feel")),
                len(cache["wellness"]), len(cache["gear"])))
        except urllib.error.HTTPError as e:
            print(L("   ⚠️  intervals.icu-API: HTTP %s – API-Key/Athleten-ID prüfen. Nutze Cache (%d Einträge).",
                     "   ⚠️  intervals.icu API: HTTP %s – check API key/athlete ID. Using cache (%d entries).") % (e.code, len(cache["acts"])))
        except Exception as e:
            print(L("   ⚠️  intervals.icu-API nicht erreichbar (%s). Nutze Cache (%d Einträge).",
                     "   ⚠️  intervals.icu API not reachable (%s). Using cache (%d entries).") % (e, len(cache["acts"])))
    elif not cache["acts"]:
        print(L("ℹ️  Ohne intervals.icu-API-Key fehlen Wettkämpfe, Gefühl/RPE, Material und Wellness – diese Folien entfallen.",
                "ℹ️  Without an intervals.icu API key there are no races, feel/RPE, gear or wellness – those slides are skipped."))
    return cache


def apply_intervals_meta(acts, meta):
    for a in acts:
        m = meta.get(a["id"])
        if m:
            for k in ("rpe", "feel", "gear", "gear_name", "eftp", "ctl", "atl"):
                if m.get(k) is not None:
                    a[k] = m[k]
        if not m:
            continue
        if m.get("name"):
            a["name"] = re.sub(r"\s+", " ", m["name"]).strip()
            a["name_fixed"] = True
        g = IV_GROUP.get(m.get("type"))
        if g and g != a["g"]:
            a["g"] = g
        if m.get("type", "").startswith("Virtual"):
            a["indoor"] = True


# --------------------------------------------------------------------------------------
# intervals.icu als Hauptquelle (mit API-Key): Profil, alle Aktivitäten, FIT-Dateien
# --------------------------------------------------------------------------------------

API_FIELDS = ("id,name,type,sub_type,race,start_date,start_date_local,moving_time,elapsed_time,distance,"
              "total_elevation_gain,total_elevation_loss,average_heartrate,max_heartrate,icu_average_watts,"
              "icu_weighted_avg_watts,icu_ftp,icu_training_load,icu_intensity,icu_joules,calories,max_speed,"
              "average_cadence,trainer,average_temp,min_temp,max_temp,max_altitude,icu_lap_count,icu_weight,"
              "icu_resting_hr,source,file_type,stream_types,icu_rpe,perceived_exertion,feel,gear,icu_rolling_ftp,"
              "icu_pm_ftp_watts,icu_ctl,icu_atl,pool_length,decoupling")


def _iv_auth(key):
    import base64
    return base64.b64encode(("API_KEY:%s" % key).encode()).decode()


def _fetch_avatar(url):
    """Profilbild als data:-URI (funktioniert offline und im Share-Studio ohne CORS-Probleme)."""
    import base64
    if not url:
        return None
    if url.startswith("/"):
        url = INTERVALS_BASE + url
    try:
        req = urllib.request.Request(url, headers={"User-Agent": GEOCODE_UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            data, ctype = r.read(2_000_001), (r.headers.get("Content-Type") or "").split(";")[0].strip()
    except Exception:
        return None
    if len(data) > 2_000_000 or not data:
        return None
    if not ctype.startswith("image/"):
        ctype = "image/png" if data[:4] == b"\x89PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
    return "data:%s;base64,%s" % (ctype, base64.b64encode(data).decode())


def fetch_api_data(athlete, key, cache_dir, offline=False):
    """Profil + komplette Aktivitätsliste aus intervals.icu. Ohne Key: zuletzt gespeicherte Daten."""
    os.makedirs(cache_dir, exist_ok=True)
    ptr = os.path.join(cache_dir, "api_last.json")
    if not key or offline:
        try:
            with open(ptr, encoding="utf-8") as f:
                last = json.load(f)["id"]
            with open(os.path.join(cache_dir, "api_%s.json" % last), encoding="utf-8") as f:
                data = json.load(f)
            print(L("💾 Nutze gespeicherte intervals.icu-Daten vom %s.", "💾 Using saved intervals.icu data from %s.") % data.get("fetched", "?"))
            return data
        except Exception:
            return None
    auth = _iv_auth(key)
    print(L("🔗 Verbinde mit intervals.icu …", "🔗 Connecting to intervals.icu …"))
    prof = _iv_get("%s/api/v1/athlete/%s" % (INTERVALS_BASE, athlete or "0"), auth)
    aid = str(prof.get("id") or athlete or "0")
    profile = {"id": aid, "name": (prof.get("firstname") or prof.get("name") or "").strip(),
               "full_name": prof.get("name"), "timezone": prof.get("timezone"), "city": prof.get("city"),
               "country": prof.get("country"), "avatar_url": prof.get("profile_medium"),
               "sports": [{k: s.get(k) for k in ("types", "ftp", "lthr", "max_hr", "hr_zones", "hr_zone_names", "power_zones",
                                                 "power_zone_names", "threshold_pace")} for s in prof.get("sportSettings") or []]}
    newest = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    try:
        q = urllib.parse.urlencode({"oldest": "1990-01-01", "newest": newest, "fields": API_FIELDS})
        acts = _iv_get(INTERVALS_API % aid + "?" + q, auth)
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
        q = urllib.parse.urlencode({"oldest": "1990-01-01", "newest": newest})
        acts = _iv_get(INTERVALS_API % aid + "?" + q, auth)
    profile["avatar"] = _fetch_avatar(profile["avatar_url"])
    data = {"profile": profile, "acts": acts, "fetched": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    with open(os.path.join(cache_dir, "api_%s.json" % aid), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    with open(ptr, "w", encoding="utf-8") as f:
        json.dump({"id": aid}, f)
    data["auth"] = auth
    usable = sum(1 for a in acts if a.get("type") and a.get("start_date_local"))
    print(L("✅ intervals.icu: %s · %d Aktivitäten%s", "✅ intervals.icu: %s · %d activities%s") % (
        profile["full_name"] or profile["name"] or aid, usable, L(" · Profilbild ✓", " · profile photo ✓") if profile["avatar"] else ""))
    return data


def _fit_cache_path(fit_dir, iid):
    return os.path.join(fit_dir, "%s_.fit.gz" % iid)


def _store_fit_blob(data, fit_dir, ids):
    """Speichert eine FIT-Datei bzw. eine ZIP voller FIT-Dateien im Cache. Liefert die gespeicherten IDs."""
    def put(iid, raw):
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        if len(raw) < 14 or raw[8:12] != b".FIT":
            return False
        with open(_fit_cache_path(fit_dir, iid), "wb") as f:
            f.write(gzip.compress(raw, 6))
        return True
    got = set()
    if data[:2] == b"PK":
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for nm in z.namelist():
                base = os.path.basename(nm)
                iid = next((i for i in ids if base == i or base.startswith(i + "_") or base.startswith(i + ".")), None)
                if iid and put(iid, z.read(nm)):
                    got.add(iid)
    elif len(ids) == 1 and put(ids[0], data):
        got.add(ids[0])
    return got


def download_fits(athlete, auth, ids, fit_dir, offline=False):
    """Lädt die (von intervals.icu erzeugten) FIT-Dateien – gebündelt als ZIP, sonst einzeln – in den Cache."""
    from concurrent.futures import ThreadPoolExecutor
    os.makedirs(fit_dir, exist_ok=True)
    nofile_path = os.path.join(fit_dir, "_nofile.json")
    try:
        with open(nofile_path, encoding="utf-8") as f:
            nofile = set(json.load(f))
    except Exception:
        nofile = set()
    todo = [i for i in ids if i not in nofile and not os.path.exists(_fit_cache_path(fit_dir, i))]
    if todo and auth and not offline:
        print(L("⬇️  Lade %d Aktivitäten aus intervals.icu (einmalig, danach im Cache) …",
                "⬇️  Downloading %d activities from intervals.icu (once, cached afterwards) …") % len(todo))
        base = INTERVALS_BASE + "/api/v1/athlete/%s" % athlete

        def single(iid):
            try:
                if _store_fit_blob(_iv_req(INTERVALS_BASE + "/api/v1/activity/%s/fit-file" % iid, auth, timeout=120), fit_dir, [iid]):
                    return iid, True
                return iid, False
            except urllib.error.HTTPError as e:
                return iid, False if e.code in (400, 404, 422) else None
            except Exception:
                return iid, None
        done, CH = 0, 40
        for k in range(0, len(todo), CH):
            chunk = todo[k:k + CH]
            got = set()
            try:
                q = urllib.parse.urlencode([("ids", i) for i in chunk])
                got = _store_fit_blob(_iv_req(base + "/download-fit-files?" + q, auth, method="POST", timeout=300), fit_dir, chunk)
            except Exception:
                pass
            rest = [i for i in chunk if i not in got]
            if rest:
                with ThreadPoolExecutor(max_workers=4) as ex:
                    for iid, ok in ex.map(single, rest):
                        if ok is False:
                            nofile.add(iid)
            done += len(chunk)
            print("   %d/%d" % (done, len(todo)), end="\r", flush=True)
        print()
        with open(nofile_path, "w", encoding="utf-8") as f:
            json.dump(sorted(nofile), f)
    return [_fit_cache_path(fit_dir, i) for i in ids if os.path.exists(_fit_cache_path(fit_dir, i))]


def _iso_dt(s):
    return dt.datetime.strptime(str(s).replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S")


def activity_from_api(a, athlete_name=None):
    """Aktivität nur aus der intervals.icu-Zusammenfassung (ohne Streams) – für Vergleichsjahre & manuelle Einträge."""
    t = a.get("type") or ""
    g = IV_GROUP.get(t) or ("multi" if t in ("Triathlon", "Duathlon") else "other")
    loc = _iso_dt(a["start_date_local"])
    utc = _iso_dt(a["start_date"]) if a.get("start_date") else loc
    start_utc = int((utc - dt.datetime(1970, 1, 1)).total_seconds())
    off = int(round((loc - utc).total_seconds() / 900.0) * 900)
    dur = a.get("moving_time") or a.get("elapsed_time") or 0
    el = max(a.get("elapsed_time") or 0, dur)
    virtual = t.startswith("Virtual")
    indoor = bool(a.get("trainer")) or virtual
    sport = {"ride": "cycling", "run": "running", "swim": "swimming", "hike": "walking", "strength": "training",
             "winter": "cross_country_skiing", "water": "rowing"}.get(g, "generic")
    sub = "virtual_activity" if virtual else ("indoor_cycling" if indoor and g == "ride" else "generic")
    hr, mhr, cad = a.get("average_heartrate"), a.get("max_heartrate"), a.get("average_cadence")
    pw, np_, ftp = a.get("icu_average_watts"), a.get("icu_weighted_avg_watts"), a.get("icu_ftp")
    intensity = a.get("icu_intensity")
    if_ = intensity / 100.0 if intensity and intensity > 3 else intensity
    asc = 0 if g == "swim" else (a.get("total_elevation_gain") or 0)
    mspd = a.get("max_speed")
    lim = {"ride": 25.0, "run": 8.5, "swim": 3.0, "hike": 5.0, "winter": 35.0}.get(g, 20.0)
    name = re.sub(r"\s+", " ", a.get("name") or "").strip()
    return {
        "id": str(a["id"]), "name": name or GROUPS[g]["label"], "sport": sport, "sub": sub, "g": g,
        "start_utc": start_utc, "off": off, "date": loc.strftime("%Y-%m-%d"), "time": loc.strftime("%H:%M"),
        "hour": loc.hour + loc.minute / 60.0, "wd": loc.weekday(),
        "dur": round(dur), "el": round(el), "dist": round(a.get("distance") or 0, 1),
        "asc": round(asc), "desc": round(a.get("total_elevation_loss") or 0) if g != "swim" else 0,
        "hr": round(hr) if hr else None, "mhr": round(mhr) if mhr else None,
        "pw": round(pw) if pw else None, "mpw": None, "np": round(np_) if np_ else None,
        "ftp": round(ftp) if ftp else None, "tss": round(a["icu_training_load"], 1) if a.get("icu_training_load") else None,
        "if": round(if_, 3) if if_ else None, "kj": round(a["icu_joules"] / 1000) if a.get("icu_joules") else None,
        "kcal": round(a["calories"]) if a.get("calories") else None,
        "mspd": round(mspd, 2) if mspd and mspd <= lim else None, "cad": round(cad) if cad else None,
        "revs": round(cad * dur / 60.0) if cad and g in ("ride", "run") else 0,
        "beats": round(hr * dur / 60.0) if hr else 0, "hrh": [], "pz": [0] * 7, "pc": {}, "bests": {},
        "laps": a.get("icu_lap_count") or 1, "indoor": indoor, "world": "Virtuelle Welt" if virtual else None,
        "route": None, "start": None, "far": None, "far_km": 0.0, "hi": None,
        "maxalt": round(a["max_altitude"]) if a.get("max_altitude") is not None and not indoor else None,
        "profile": None, "climb": None, "tops": [],
        "tmin": a.get("min_temp"), "tmax": a.get("max_temp"), "tavg": a.get("average_temp"),
        "weight": a.get("icu_weight"), "rhr": a.get("icu_resting_hr"), "athlete": athlete_name,
        "pool": g == "swim" and (bool(a.get("pool_length")) or indoor), "altfix": False, "src": "api",
        "dec": a.get("decoupling"), "pwh": [],
    }


def parse_sources(srcs, workers=0):
    """Liest FIT-Quellen (parallel) ein und entfernt Duplikate."""
    results = []
    workers = workers or min(8, os.cpu_count() or 1)
    if workers > 1 and len(srcs) >= 8:
        try:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=workers) as ex:
                for i, r in enumerate(ex.map(analyze_source, srcs, chunksize=4)):
                    results.append(r)
                    if (i + 1) % 25 == 0 or i + 1 == len(srcs):
                        print("   %d/%d" % (i + 1, len(srcs)), end="\r", flush=True)
            print()
        except Exception as e:
            print(L("   (Parallelisierung nicht möglich: %s – arbeite seriell)", "   (Parallel processing not possible: %s – running serially)") % e)
            results = []
    if not results:
        for i, s in enumerate(srcs):
            results.append(analyze_source(s))
            if (i + 1) % 10 == 0 or i + 1 == len(srcs):
                print("   %d/%d" % (i + 1, len(srcs)), end="\r", flush=True)
        if srcs:
            print()
    acts, seen = [], set()
    for r in results:
        if not r:
            continue
        if "error" in r:
            print(L("   ⚠️  Übersprungen: %s (%s)", "   ⚠️  Skipped: %s (%s)") % (r["file"], r["error"]))
            continue
        key = (r["id"], r["start_utc"])
        if key in seen:
            continue
        seen.add(key)
        acts.append(r)
    return acts


def choose_years(years, args, interactive):
    this_year = dt.date.today().year
    default_year = this_year if this_year in years else years[-1]
    if args.all_years:
        return list(years)
    if args.year:
        if args.year not in years:
            raise SystemExit(L("Keine Aktivitäten im Jahr %d. Verfügbar: %s", "No activities in %d. Available: %s") % (args.year, ", ".join(map(str, years))))
        return [args.year]
    if len(years) > 1 and interactive:
        ans = ask(L("📅 Verfügbare Jahre: %s – welches Jahr? [Enter = %d, 'alle' = alle] ",
                    "📅 Years available: %s – which year? [Enter = %d, 'all' = all] ") %
                  (", ".join(map(str, years)), default_year)).lower()
        if ans in ("alle", "all", "a"):
            return list(years)
        if ans.isdigit() and int(ans) in years:
            return [int(ans)]
        if ans:
            print(L("   Unbekannte Eingabe – nehme %d.", "   Unknown input – using %d.") % default_year)
    return [default_year]


def est_kcal(a, weight):
    if a.get("kcal"):
        return a["kcal"]
    if a["g"] == "ride" and a.get("kj"):
        return a["kj"] * 1.0  # Wirkungsgrad ~24 % ≈ 1 kJ mechanisch -> 1 kcal
    h = a["dur"] / 3600.0
    if a["g"] == "run":
        return weight * a["dist"] / 1000.0 * 1.0
    met = {"swim": 7.0, "strength": 5.0, "hike": 5.5, "winter": 7.0, "water": 6.0, "yoga": 3.0,
           "fitness": 6.0, "ride": 7.5, "multi": 9.0}.get(a["g"], 5.0)
    if a.get("if"):
        met *= max(0.6, min(1.4, a["if"] / 0.7))
    return met * weight * h


def build_report(acts_all, year, geo, args):
    acts = sorted([a for a in acts_all if a["date"].startswith(str(year))], key=lambda a: a["start_utc"])
    today = dt.date.today()
    prev_ytd = year == today.year
    cut = "%d-%s" % (year - 1, today.strftime("%m-%d"))
    prev = [a for a in acts_all if a["date"].startswith(str(year - 1)) and (not prev_ytd or a["date"] <= cut)]
    if not acts:
        raise SystemExit(L("Keine Aktivitäten im Jahr %s gefunden.", "No activities found in %s.") % year)

    weights = [a["weight"] for a in acts if a.get("weight")]
    weight = args.weight or (sorted(weights)[len(weights) // 2] if weights else 75.0)
    names = Counter(a["athlete"] for a in acts if a.get("athlete"))
    athlete = args.name or (names.most_common(1)[0][0] if names else "Athlet:in")
    ftps = [a["ftp"] for a in acts if a.get("ftp")]
    ftp = args.ftp or (ftps[-1] if ftps else None)
    hrs = sorted(a["mhr"] for a in acts if a.get("mhr") and a["mhr"] < 230)
    maxhr = args.maxhr or (hrs[-1] if hrs else 190)
    rhrs = [a["rhr"] for a in acts if a.get("rhr")]

    for a in acts:
        a["kcal_est"] = round(est_kcal(a, weight))
        a["race"] = is_race(a)
        a["url"] = "https://intervals.icu/activities/%s" % a["id"] if a["id"].startswith("i") else ""
        tss = a.get("tss")
        if not tss:
            tss = a["dur"] / 3600.0 * {"strength": 30, "yoga": 15, "hike": 35}.get(a["g"], 50)
        a["load"] = tss

    real = [a for a in acts if a.get("start") and not a["indoor"]]

    # ---- Home-Base
    cells = Counter((round(a["start"][0] / 0.02) * 0.02, round(a["start"][1] / 0.02) * 0.02) for a in real)
    home = None
    if cells:
        hc = cells.most_common(1)[0][0]
        pts = [a["start"] for a in real
               if (round(a["start"][0] / 0.02) * 0.02, round(a["start"][1] / 0.02) * 0.02) == hc]
        home = [sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)]

    # ---- Score für "Epic"-Touren
    mult = {"ride": 0.45, "run": 2.5, "hike": 1.6, "swim": 12, "winter": 0.8, "water": 1.2}
    for a in acts:
        a["score"] = a["load"] + a["asc"] / 25.0 + a["dist"] / 1000.0 * mult.get(a["g"], 1.0)

    # ---- Geocoding (nach Priorität)
    if geo:
        todo = []
        if home:
            todo.append(home)
        todo += [a["start"] for a in real if a["race"]]
        top = sorted(real, key=lambda a: -a["score"])[:10]
        todo += [a["start"] for a in top] + [a["far"] for a in top if a.get("far")]
        todo += [list(c) for c, _ in cells.most_common()]
        todo += [a["far"] for a in real if a.get("far") and a["far_km"] > 3]
        seen = set()
        uncached = sum(1 for p in todo if geo.key(*p) not in geo.cache)
        if geo.enabled and uncached:
            print(L("📍 Schlage Ortsnamen nach (OpenStreetMap, max. %d Anfragen) …", "📍 Looking up place names (OpenStreetMap, max. %d requests) …") % geo.limit)
        for p in todo:
            k = geo.key(*p)
            if k in seen:
                continue
            seen.add(k)
            geo.lookup(p[0], p[1])
        geo.save()

        def place_of(p):
            if not p:
                return None
            r = geo.lookup(p[0], p[1], fetch=False) or geo.nearest(p[0], p[1])
            return r if r and r.get("name") else None

        words = {}
        for v in geo.cache.values():
            if not v:
                continue
            for field in ("name", "county", "state", "country"):
                for w in re.findall(r"\w+", v.get(field, "") or ""):
                    s = re.sub(r"[^A-Za-z]", "", w)
                    if s != w and len(s) >= 3:
                        words.setdefault(s, w)
        for w in UMLAUT_WORDS:
            s = re.sub(r"[^A-Za-z]", "", w)
            if s != w:
                words.setdefault(s, w)
        for a in acts:
            if not a.get("name_fixed"):
                a["name"] = fix_umlauts(a["name"], words)
            sp, fp = place_of(a.get("start")), place_of(a.get("far"))
            a["place"] = sp["name"] if sp else None
            a["region"] = (sp.get("state") or sp.get("county")) if sp else None
            a["cc"] = sp["cc"] if sp else None
            a["dest"] = fp["name"] if fp and fp["name"] != a["place"] and a["far_km"] > 3 else None
            a["dest_cc"] = fp["cc"] if fp else None
        home_place = place_of(home)
    else:
        home_place = None
        for a in acts:
            a["place"] = a["region"] = a["cc"] = a["dest"] = a["dest_cc"] = None

    # ---- Totale
    def totals(lst):
        return {
            "count": len(lst), "hours": sum(a["dur"] for a in lst) / 3600.0,
            "km": sum(a["dist"] for a in lst) / 1000.0, "ascent": sum(a["asc"] for a in lst),
            "kcal": sum(a.get("kcal_est") or est_kcal(a, weight) for a in lst),
            "tss": sum(a["load"] if "load" in a else (a.get("tss") or 0) for a in lst),
            "kj": sum(a.get("kj") or 0 for a in lst if a["g"] == "ride"),
            "beats": sum(a["beats"] for a in lst),
            "active_days": len({a["date"] for a in lst}),
        }

    T = totals(acts)
    first_day = dt.date(year, 1, 1)
    last_day = min(dt.date(year, 12, 31), max(dt.date.today(), dt.date.fromisoformat(acts[-1]["date"])))
    span_days = (last_day - first_day).days + 1
    T["days_pct"] = T["active_days"] / span_days * 100
    T["pause_h"] = sum(max(0, a["el"] - a["dur"]) for a in acts) / 3600.0
    T["indoor_h"] = sum(a["dur"] for a in acts if a["indoor"]) / 3600.0
    P = totals(prev) if prev else None

    # ---- Sportarten
    by = defaultdict(list)
    for a in acts:
        by[a["g"]].append(a)
    by_sport = []
    for g, lst in by.items():
        t = totals(lst)
        by_sport.append({"g": g, "count": t["count"], "hours": round(t["hours"], 2), "km": round(t["km"], 1),
                         "asc": t["ascent"], "share": round(t["hours"] / max(T["hours"], 1e-9) * 100, 1)})
    by_sport.sort(key=lambda s: -s["hours"])

    # ---- Monate
    months = []
    for mth in range(1, 13):
        lst = [a for a in acts if int(a["date"][5:7]) == mth]
        gs = {}
        for g in by:
            sub = [a for a in lst if a["g"] == g]
            if sub:
                gs[g] = {"h": round(sum(a["dur"] for a in sub) / 3600, 2),
                         "km": round(sum(a["dist"] for a in sub) / 1000, 1),
                         "tss": round(sum(a["load"] for a in sub)), "n": len(sub)}
        hl = max(lst, key=lambda a: a["score"]) if lst else None
        top_g = max(gs.items(), key=lambda kv: kv[1]["h"])[0] if gs else None
        months.append({"m": mth, "g": gs, "h": round(sum(a["dur"] for a in lst) / 3600, 2),
                       "km": round(sum(a["dist"] for a in lst) / 1000, 1), "n": len(lst),
                       "tss": round(sum(a["load"] for a in lst)), "asc": sum(a["asc"] for a in lst),
                       "days": len({a["date"] for a in lst}), "hl": hl["id"] if hl else None, "top": top_g})
    best_month = max(months, key=lambda m: (m["tss"], m["h"]))

    # ---- Tage, Streaks, Wochen
    days = defaultdict(list)
    for a in acts:
        days[a["date"]].append(a)
    day_map = {d: [round(sum(a["load"] for a in l)), round(sum(a["dur"] for a in l) / 3600, 2),
                   [a["id"] for a in l]] for d, l in days.items()}
    active = sorted(dt.date.fromisoformat(d) for d in days)
    longest = {"len": 0}
    run_s = None
    for i, d in enumerate(active):
        if i == 0 or (d - active[i - 1]).days != 1:
            run_s = d
        ln = (d - run_s).days + 1
        if ln > longest["len"]:
            longest = {"len": ln, "start": run_s.isoformat(), "end": d.isoformat()}
    pause = {"len": 0}
    for i in range(1, len(active)):
        gap = (active[i] - active[i - 1]).days - 1
        if gap > pause["len"]:
            pause = {"len": gap, "start": (active[i - 1] + dt.timedelta(1)).isoformat(),
                     "end": (active[i] - dt.timedelta(1)).isoformat()}
    doubles = sum(1 for l in days.values() if len(l) >= 2)
    week0 = first_day - dt.timedelta(days=first_day.weekday())
    weeks = defaultdict(lambda: {"h": 0.0, "km": 0.0, "tss": 0.0, "n": 0})
    for a in acts:
        wi = (dt.date.fromisoformat(a["date"]) - week0).days // 7
        w = weeks[wi]
        w["h"] += a["dur"] / 3600
        w["km"] += a["dist"] / 1000
        w["tss"] += a["load"]
        w["n"] += 1
    best_week_i = max(weeks, key=lambda k: weeks[k]["h"])
    bw = weeks[best_week_i]
    best_week = {"start": (week0 + dt.timedelta(weeks=best_week_i)).isoformat(),
                 "kw": (week0 + dt.timedelta(weeks=best_week_i, days=3)).isocalendar()[1],
                 "h": round(bw["h"], 2), "km": round(bw["km"], 1), "tss": round(bw["tss"]), "n": bw["n"]}
    active_weeks = len(weeks)
    total_weeks = (last_day - week0).days // 7 + 1

    # ---- Rhythmus
    weekday = [{"n": 0, "h": 0.0} for _ in range(7)]
    hours = [{"n": 0, "h": 0.0} for _ in range(24)]
    for a in acts:
        weekday[a["wd"]]["n"] += 1
        weekday[a["wd"]]["h"] += a["dur"] / 3600
        hours[int(a["hour"]) % 24]["n"] += 1
        hours[int(a["hour"]) % 24]["h"] += a["dur"] / 3600
    dayparts = [("Frühaufsteher:in", "🌅", "morgens", 4, 10), ("Mittagspausen-Athlet:in", "🥪", "mittags", 10, 14),
                ("Nachmittags-Genießer:in", "☀️", "nachmittags", 14, 17),
                ("Feierabend-Held:in", "🌆", "abends", 17, 21), ("Nachteule", "🦉", "nachts", 21, 28)]
    dp_counts = []
    for title, emo, word, h1, h2 in dayparts:
        c = sum(1 for a in acts if h1 <= (a["hour"] if a["hour"] >= 4 else a["hour"] + 24) < h2)
        dp_counts.append(c)
    dpi = max(range(len(dayparts)), key=lambda i: dp_counts[i])
    fav_wd = max(range(7), key=lambda i: (weekday[i]["n"], weekday[i]["h"]))
    weekend_share = (weekday[5]["h"] + weekday[6]["h"]) / max(T["hours"], 1e-9) * 100
    rhythm = {"title": dayparts[dpi][0], "emoji": dayparts[dpi][1], "word": dayparts[dpi][2],
              "share": round(dp_counts[dpi] / len(acts) * 100), "fav_wd": WD_DE[fav_wd],
              "weekend": round(weekend_share),
              "avg_start": "%02d:%02d" % divmod(int(sum(a["hour"] for a in acts) / len(acts) * 60), 60)}

    # ---- Form (CTL/ATL/TSB)
    form = {"d": [], "ctl": [], "atl": [], "tsb": [], "load": []}
    ctl = atl = 0.0
    d = first_day
    while d <= last_day:
        load = sum(a["load"] for a in days.get(d.isoformat(), []))
        tsb = ctl - atl
        ctl += (load - ctl) / 42.0
        atl += (load - atl) / 7.0
        form["d"].append(d.isoformat())
        form["ctl"].append(round(ctl, 1))
        form["atl"].append(round(atl, 1))
        form["tsb"].append(round(tsb, 1))
        form["load"].append(round(load))
        d += dt.timedelta(1)
    pi = max(range(len(form["ctl"])), key=lambda i: form["ctl"][i])
    form["peak"] = {"date": form["d"][pi], "ctl": form["ctl"][pi]}
    fi = max(range(len(form["tsb"])), key=lambda i: form["tsb"][i] if form["ctl"][i] >= 0.3 * form["peak"]["ctl"] else -999)
    form["fresh"] = {"date": form["d"][fi], "tsb": form["tsb"][fi]}

    # ---- Touren
    tour_pool = [a for a in acts if a.get("route") and not a["indoor"]] or acts
    top_tours = [a["id"] for a in sorted(tour_pool, key=lambda a: -a["score"])[:3]]
    clusters = defaultdict(list)
    for a in real:
        if a["dist"] < 1000:
            continue
        end = a["route"][-1] if a.get("route") else a["start"]
        key = (a["g"], round(a["start"][0], 2), round(a["start"][1], 2), round(end[0], 2), round(end[1], 2),
               round(math.log(a["dist"] / 1000.0) / math.log(1.15)),
               round(a["far"][0], 2) if a.get("far") else 0, round(a["far"][1], 2) if a.get("far") else 0)
        clusters[key].append(a)
    homeloop = None
    if clusters:
        ck, cl = max(clusters.items(), key=lambda kv: (len(kv[1]), kv[1][-1]["start_utc"]))
        if len(cl) >= 2:
            fastest = min(cl, key=lambda a: a["dur"] / max(a["dist"], 1))
            homeloop = {"ids": [a["id"] for a in cl], "n": len(cl), "rep": cl[-1]["id"],
                        "fastest": fastest["id"], "km": round(sum(a["dist"] for a in cl) / len(cl) / 1000, 1),
                        "avg": round(sum(a["dur"] for a in cl) / len(cl))}
    nm = defaultdict(list)
    for a in acts:
        nm[a["name"].strip().lower()].append(a)
    top_names = sorted(nm.values(), key=lambda l: (-len(l), -sum(a["dur"] for a in l)))[:5]
    top_names = [{"name": l[-1]["name"], "n": len(l), "h": round(sum(a["dur"] for a in l) / 3600, 1),
                  "g": Counter(a["g"] for a in l).most_common(1)[0][0], "last": l[-1]["id"]} for l in top_names]

    # ---- Orte
    places = {}
    for a in acts:
        for nm_, cc, is_start in ((a.get("place"), a.get("cc"), True), (a.get("dest"), a.get("dest_cc"), False)):
            if not nm_ or a["indoor"]:
                continue
            p = places.setdefault(nm_, {"name": nm_, "cc": cc, "n": 0, "visits": 0, "h": 0.0, "pt": None})
            p["visits"] += 1
            if is_start:
                p["n"] += 1
                p["h"] += a["dur"] / 3600
                p["pt"] = p["pt"] or a["start"]
            else:
                p["pt"] = p["pt"] or a["far"]
    places = sorted(places.values(), key=lambda p: (-p["visits"], -p["h"]))
    for p in places:
        p["h"] = round(p["h"], 1)
        p["flag"] = flag(p["cc"])
    countries = sorted({(a.get("cc") or "") for a in acts if a.get("cc")} |
                       {(a.get("dest_cc") or "") for a in acts if a.get("dest_cc")})
    farthest = None
    if home and real:
        fa = max(real, key=lambda a: haversine(home, a["far"] or a["start"]))
        farthest = {"id": fa["id"], "km": round(haversine(home, fa["far"] or fa["start"]))}
    extremes = {}
    if real:
        allpts = [(p, a) for a in real for p in (a.get("route") or [])]
        if allpts:
            for key, fn in (("north", lambda x: x[0][0]), ("south", lambda x: -x[0][0]),
                            ("east", lambda x: x[0][1]), ("west", lambda x: -x[0][1])):
                p, a = max(allpts, key=fn)
                extremes[key] = {"pt": p, "id": a["id"]}

    # ---- Wettkämpfe & harte Einheiten
    races = [a["id"] for a in acts if a["race"]]

    # ---- Meilensteine
    milestones = []
    cum = defaultdict(float)
    thresholds = {
        "km": ([100, 250, 500, 1000, 2000, 2500, 5000, 7500, 10000, 15000, 20000, 25000], "🛣️", "{} km gesamt"),
        "h": ([10, 25, 50, 100, 150, 200, 300, 400, 500, 750], "⏱️", "{} Stunden Training"),
        "asc": ([1000, 5000, 8849, 10000, 25000, 50000, 75000, 100000, 150000], "🏔️", "{} Höhenmeter"),
        "n": ([1, 10, 25, 50, 100, 150, 200, 250, 300, 365, 400, 500], "🎯", "{}. Aktivität"),
        "ride": ([100, 500, 1000, 2500, 5000, 7500, 10000, 15000], "🚴", "{} km auf dem Rad"),
        "run": ([42.195, 100, 250, 500, 1000, 1500, 2000, 3000], "🏃", "{} km gelaufen"),
        "swim": ([1, 5, 10, 25, 50, 100], "🏊", "{} km geschwommen"),
    }
    texts = {8849: "8.849 Höhenmeter – einmal auf den Mount Everest!", 42.195: "Marathon-Distanz gelaufen (kumuliert)",
             365: "365. Aktivität – rechnerisch eine pro Tag!"}
    firsts = [
        ("ride", lambda a: a["dist"] >= 100000, "💯", "Erste 100-km-Ausfahrt"),
        ("ride", lambda a: a["dist"] >= 150000, "🔥", "Erste 150-km-Ausfahrt"),
        ("ride", lambda a: a["dist"] >= 200000, "🦾", "Erste 200-km-Ausfahrt"),
        ("run", lambda a: a["dist"] >= 10000, "🏃", "Erster 10-km-Lauf"),
        ("run", lambda a: a["dist"] >= 21097, "🥈", "Erster Halbmarathon"),
        ("run", lambda a: a["dist"] >= 42195, "🥇", "Erster Marathon"),
        ("swim", lambda a: a["dist"] >= 1000, "🌊", "Erster Kilometer am Stück geschwommen"),
        ("swim", lambda a: a["dist"] >= 3000, "🐬", "Erste 3 km Schwimmen"),
        (None, lambda a: a["asc"] >= 1000, "⛰️", "Erstmals 1.000 Hm in einer Einheit"),
        (None, lambda a: a["asc"] >= 2000, "🗻", "Erstmals 2.000 Hm in einer Einheit"),
        (None, lambda a: a["dur"] >= 3 * 3600, "⌛", "Erste Einheit über 3 Stunden"),
        (None, lambda a: a["dur"] >= 5 * 3600, "🫠", "Erste Einheit über 5 Stunden"),
        (None, lambda a: a["race"], "🏁", "Erster Wettkampf des Jahres"),
    ]
    done_first = set()
    for a in acts:
        before = dict(cum)
        cum["km"] += a["dist"] / 1000
        cum["h"] += a["dur"] / 3600
        cum["asc"] += a["asc"]
        cum["n"] += 1
        if a["g"] in ("ride", "run", "swim"):
            cum[a["g"]] += a["dist"] / 1000
        for key, (ths, emo, tpl) in thresholds.items():
            for th in ths:
                if before.get(key, 0) < th <= cum[key]:
                    label = tpl.format(fnum(th, 0 if th == int(th) else 1))
                    milestones.append({"date": a["date"], "emoji": emo, "title": texts.get(th, label) if key != "n" or th == 365 else label,
                                       "text": "mit „%s“" % a["name"], "id": a["id"], "key": key,
                                       "imp": 3 if th == 8849 else (2 if key == "n" and th == 1 else 1)})
        for i, (g, cond, emo, title) in enumerate(firsts):
            if i in done_first or (g and a["g"] != g):
                continue
            if cond(a):
                done_first.add(i)
                milestones.append({"date": a["date"], "emoji": emo, "title": title,
                                   "text": "„%s“ – %s" % (a["name"], (fnum(a["dist"] / 1000, 1) + " km") if a["dist"] else fdur(a["dur"])),
                                   "id": a["id"], "imp": 3})
    if longest["len"] >= 3:
        milestones.append({"date": longest["end"], "emoji": "🔗", "title": "%d Tage Streak" % longest["len"],
                           "text": "Längste Serie: %s – %s" % (fdate(longest["start"]), fdate(longest["end"])), "id": None, "imp": 3})
    milestones.sort(key=lambda m: m["date"])
    last_of = {}
    for i, m in enumerate(milestones):
        if m.get("key"):
            last_of[m["key"]] = i
    for i in last_of.values():
        milestones[i]["imp"] = max(milestones[i]["imp"], 3)
    rank = sorted(range(len(milestones)), key=lambda i: (-milestones[i]["imp"], milestones[i]["date"]))
    keep_ms = set(rank[:10])
    ms_more = [m for i, m in enumerate(milestones) if i not in keep_ms]
    milestones = [m for i, m in enumerate(milestones) if i in keep_ms]
    for m in milestones + ms_more:
        m["big"] = m["imp"] >= 3

    # ---- Rekorde
    records = []

    def rec(emoji, title, value, a, sub=""):
        if a:
            records.append({"emoji": emoji, "title": title, "value": value, "id": a["id"], "sub": sub or a["name"]})

    def best(lst, key, cond=lambda a: True):
        c = [a for a in lst if cond(a) and a.get(key)]
        return max(c, key=lambda a: a[key]) if c else None

    a = best(acts, "dur")
    rec("⏱️", "Längste Einheit", fdur(a["dur"]) if a else "", a)
    for g, title, emo in (("ride", "Weiteste Radfahrt", "🚴"), ("run", "Längster Lauf", "🏃"),
                          ("swim", "Längste Schwimmeinheit", "🏊"), ("hike", "Längste Wanderung", "🥾")):
        a = best(by.get(g, []), "dist")
        if a:
            rec(emo, title, ("%s m" % fnum(a["dist"])) if g == "swim" else "%s km" % fnum(a["dist"] / 1000, 1), a)
    a = best(acts, "asc")
    rec("⛰️", "Meiste Höhenmeter", "%s Hm" % fnum(a["asc"]) if a else "", a)
    a = best(acts, "load")
    rec("🔥", "Höchster Training Load", "%s TSS" % fnum(a["load"]) if a else "", a)
    a = best(acts, "np")
    rec("⚡", "Höchste Normalized Power", "%s W" % fnum(a["np"]) if a else "", a)
    a = best(acts, "mhr")
    rec("💓", "Höchster Puls", "%s bpm" % a["mhr"] if a else "", a)
    a = best(by.get("ride", []), "mspd", lambda a: not a["indoor"])
    rec("💨", "Top-Speed", "%s km/h" % fnum(a["mspd"] * 3.6, 1) if a else "", a)
    c = [a for a in by.get("ride", []) if not a["indoor"] and a["dist"] >= 30000]
    if c:
        a = max(c, key=lambda a: a["dist"] / a["dur"])
        rec("🏎️", "Schnellster Rad-Schnitt (≥ 30 km)", "%s km/h" % fnum(a["dist"] / a["dur"] * 3.6, 1), a)
    c = [a for a in by.get("run", []) if a["dist"] >= 5000]
    if c:
        a = min(c, key=lambda a: a["dur"] / a["dist"])
        rec("🐆", "Schnellste Lauf-Pace (≥ 5 km)", fpace(a["dur"] / a["dist"] * 1000), a)
    c = [a for a in acts if a.get("climb")]
    if c:
        a = max(c, key=lambda a: a["climb"]["gain"])
        rec("🧗", "Längster Anstieg am Stück", "%s Hm" % fnum(a["climb"]["gain"]), a,
            "%s km mit Ø %s %% – %s" % (fnum(a["climb"]["len"], 1), fnum(a["climb"]["grade"], 1), a["name"]))
    a = best([x for x in acts if not x["indoor"]], "maxalt")
    rec("🗻", "Höchster Punkt", "%s m ü. NN" % fnum(a["maxalt"]) if a else "", a)
    a = best(acts, "kcal_est")
    rec("🍝", "Größter Kalorienverbrauch", "%s kcal" % fnum(a["kcal_est"]) if a else "", a)

    # ---- Power-Kurve & Lauf-Bestzeiten
    pcurve = []
    for w in PC_DURS:
        c = [(a["pc"].get(w) or a["pc"].get(str(w)), a) for a in acts if a.get("pc")]
        c = [x for x in c if x[0]]
        if c:
            v, a = max(c, key=lambda x: x[0])
            pcurve.append({"d": w, "w": v, "id": a["id"], "date": a["date"], "wkg": round(v / weight, 2)})
    est_ftp = None
    p20 = next((p["w"] for p in pcurve if p["d"] == 1200), None)
    if p20:
        est_ftp = round(p20 * 0.95)
    run_bests = []
    for target, label in RUN_BESTS:
        c = [(a["bests"].get(str(target)), a) for a in acts if a.get("bests")]
        c = [x for x in c if x[0]]
        if c:
            s, a = min(c, key=lambda x: x[0])
            run_bests.append({"label": label, "dist": target, "sec": s, "time": fhms(s),
                              "pace": fpace(s / target * 1000), "id": a["id"], "date": a["date"]})

    # ---- Herz & Zonen
    hr_hist = Counter()
    for a in acts:
        for b, s in a["hrh"]:
            hr_hist[b] += s
    zdefs = [("Z1 · Regeneration", 0, 0.60), ("Z2 · Grundlage", 0.60, 0.70), ("Z3 · Tempo", 0.70, 0.80),
             ("Z4 · Schwelle", 0.80, 0.90), ("Z5 · VO2max", 0.90, 2.0)]
    hzones = []
    for lab, lo, hi in zdefs:
        sec = sum(s for b, s in hr_hist.items() if lo * maxhr <= b < hi * maxhr)
        hzones.append({"label": lab, "sec": sec, "range": "%d–%d bpm" % (lo * maxhr, min(hi, 1.0) * maxhr)})
    pzl = ["Z1 · Aktive Erholung", "Z2 · Grundlage", "Z3 · Tempo", "Z4 · Schwelle", "Z5 · VO2max",
           "Z6 · Anaerob", "Z7 · Neuromuskulär"]
    pzsum = [sum(a["pz"][i] for a in acts) for i in range(7)]
    pzones = [{"label": pzl[i], "sec": pzsum[i]} for i in range(7)] if sum(pzsum) else []
    hr_acts = [a for a in acts if a.get("hr")]
    heart = {"beats": T["beats"], "max": maxhr, "zones": hzones,
             "rest": round(sum(rhrs) / len(rhrs)) if rhrs else None,
             "avg": round(sum(a["hr"] * a["dur"] for a in hr_acts) / max(1, sum(a["dur"] for a in hr_acts))) if hr_acts else None,
             "calm": min(hr_acts, key=lambda a: a["hr"])["id"] if hr_acts else None}

    # ---- Virtuelle Welten
    worlds = defaultdict(lambda: {"n": 0, "km": 0.0, "h": 0.0})
    for a in acts:
        if a.get("world"):
            w = worlds[a["world"]]
            w["n"] += 1
            w["km"] += a["dist"] / 1000
            w["h"] += a["dur"] / 3600
    worlds = [{"name": k, "n": v["n"], "km": round(v["km"], 1), "h": round(v["h"], 1)}
              for k, v in sorted(worlds.items(), key=lambda kv: -kv[1]["km"])]

    # ---- Fun Facts
    ff = []

    def fact(c, emoji, value, label, text):
        ff.append({"c": c, "emoji": emoji, "value": value, "label": label, "text": text})

    minutes = T["hours"] * 60
    if T["beats"]:
        blood = T["beats"] * 0.09
        fact("body", "🩸", "%s l" % fnum(blood), "Blut gepumpt",
             "Bei ca. 90 ml pro Schlag hat dein Herz im Training %s Badewannen (150 l) Blut durch den Körper gejagt." % fnum(blood / 150, 1))
    sweat = T["hours"] * 0.8
    fact("body", "💦", "%s l" % fnum(sweat), "Schweiß (geschätzt)",
         "Rund 0,8 Liter pro Trainingsstunde – das sind %s große Wasserflaschen (1,5 l) 💧." % fnum(sweat / 1.5))
    revs_ride = sum(a["revs"] for a in by.get("ride", []))
    if revs_ride:
        fact("body", "⚙️", fnum(revs_ride), "Kurbelumdrehungen", "Deine Pedale haben sich %s Mal gedreht – im Schnitt %s pro Ausfahrt." %
             (fnum(revs_ride), fnum(revs_ride / len(by["ride"]))))
    steps = sum(a["revs"] for a in by.get("run", []))
    if steps:
        fact("body", "👟", fnum(steps), "Laufschritte", "Das sind ca. %s Schritte pro Laufkilometer." %
             fnum(steps / max(1, sum(a["dist"] for a in by["run"]) / 1000)))
    if T["km"] > 0:
        if T["km"] >= 40075:
            fact("world", "🌍", "%s×" % fnum(T["km"] / 40075, 2), "um die Erde", "%s km – du hast den Äquator mehr als einmal umrundet!" % fnum(T["km"]))
        else:
            fact("world", "🌍", "%s %%" % fnum(T["km"] / 40075 * 100, 1), "der Erdumrundung",
                 "%s km – noch %s km bis einmal um den Äquator." % (fnum(T["km"]), fnum(40075 - T["km"])))
        fact("world", "🌙", "%s %%" % fnum(T["km"] / 384400 * 100, 2), "der Strecke zum Mond",
             "Bei diesem Tempo bist du in %s Jahren am Mond." % fnum(384400 / max(T["km"], 1), 0))
        fact("world", "🏅", "%s×" % fnum(T["km"] / 42.195, 1), "Marathon-Distanz",
             "Alle deine Kilometer zusammen ergeben so viele Marathons.")
    ride_km = sum(a["dist"] for a in by.get("ride", [])) / 1000
    if ride_km > 20:
        fact("world", "🇫🇷", "%s %%" % fnum(ride_km / 3400 * 100), "der Tour de France",
             "%s Rad-km – die Tour hat ca. 3.400 km in 21 Etappen." % fnum(ride_km))
    swim_m = sum(a["dist"] for a in by.get("swim", []))
    if swim_m:
        fact("world", "🏊", fnum(swim_m / 25), "Bahnen à 25 m", "%s m im Wasser – %s %% einer Durchquerung des Ärmelkanals (34 km)." %
             (fnum(swim_m), fnum(swim_m / 34000 * 100, 1)))
    out_km = sum(a["dist"] for a in real if a["g"] in ("ride", "run", "hike")) / 1000
    if out_km > 5:
        fact("world", "🌱", "%s kg" % fnum(out_km * 0.15), "CO₂ (Auto-Vergleich)",
             "So viel CO₂ hätte ein Auto auf deinen %s Outdoor-Kilometern ausgestoßen." % fnum(out_km))
    fact("time", "☕", fdur(T["pause_h"] * 3600), "Pausenzeit", "Ampeln, Kaffee, Fotostopps: so lange stand deine Uhr auf Pause.")
    fact("time", "🎬", "%s×" % fnum(T["hours"] / 11.4, 1), "Herr der Ringe (Extended)", "So oft hättest du die komplette Trilogie in deiner Trainingszeit schauen können.")
    fact("time", "✈️", "%s×" % fnum(T["hours"] / 8.5, 1), "Transatlantikflüge", "So viele 8,5-Stunden-Flüge über den Atlantik passen in deine Trainingszeit.")
    out_h = sum(a["dur"] for a in acts if not a["indoor"] and a["g"] not in ("strength", "yoga", "fitness", "swim")) / 3600
    if out_h:
        fact("time", "🌳", fhm_py(out_h), "an der frischen Luft", "%s %% deiner Trainingszeit warst du draußen unterwegs." % fnum(out_h / max(T["hours"], 1e-9) * 100))
    mon = sum(1 for a in acts if a["wd"] == 0)
    fact("time", "💪", "%d×" % mon, "Montags-Motivation", "So oft hast du die Woche direkt mit Sport begonnen.")
    early = min(acts, key=lambda a: a["hour"] if a["hour"] >= 3 else a["hour"] + 24)
    fact("time", "🌅", early["time"] + " Uhr", "frühester Start", "„%s“ am %s." % (early["name"], fdate(early["date"])))
    late = max(acts, key=lambda a: (a["hour"] + a["el"] / 3600) % 24 if a["hour"] >= 3 else a["hour"] + 24)
    end_h = (late["hour"] + late["el"] / 3600) % 24
    fact("time", "🌙", "%02d:%02d Uhr" % (int(end_h), int(end_h * 60) % 60), "spätestes Ende", "„%s“ am %s." % (late["name"], fdate(late["date"])))
    tc = [a for a in acts if a.get("tavg") is not None and not a["indoor"]]
    if tc:
        cold = min(tc, key=lambda a: a["tavg"])
        hot = max(tc, key=lambda a: a["tavg"])
        fact("time", "🥶", "%s °C" % fnum(cold["tavg"], 1), "kälteste Einheit", "„%s“ am %s (Tiefstwert %s °C)." % (cold["name"], fdate(cold["date"]), fnum(cold["tmin"])))
        if hot is not cold:
            fact("time", "🥵", "%s °C" % fnum(hot["tavg"], 1), "heißeste Einheit", "„%s“ am %s (bis %s °C)." % (hot["name"], fdate(hot["date"]), fnum(hot["tmax"])))
    sp = [a for a in acts if a.get("mspd") and not a["indoor"]]
    if sp:
        a = max(sp, key=lambda a: a["mspd"])
        v = a["mspd"] * 3.6
        cmp_ = [(30, "eine Hauskatze im Sprint 🐈"), (44.7, "Usain Bolt 🏃‍♂️"), (50, "innerorts erlaubt 🚗"),
                (65, "ein Windhund 🐕"), (88, "ein galoppierendes Rennpferd 🐎")]
        what = [c for c in cmp_ if v > c[0]]
        fact("tech", "💨", "%s km/h" % fnum(v, 1), "Spitzengeschwindigkeit",
             ("Schneller als %s – " % what[-1][1] if what else "") + "bei „%s“." % a["name"])
    if T["kj"]:
        fact("tech", "🔋", fnum(T["kj"] / 54), "Smartphone-Akkus", "%s kJ mechanische Arbeit hast du in die Pedale gedrückt – genug, um %s Liter Wasser zum Kochen zu bringen." %
             (fnum(T["kj"]), fnum(T["kj"] / 335)))
    if worlds:
        fact("tech", "🖥️", "%s km" % fnum(sum(w["km"] for w in worlds)), "virtuelle Kilometer",
             "Unterwegs in: " + ", ".join("%s (%d×)" % (w["name"], w["n"]) for w in worlds[:4]) + ".")
    fact("tech", "🔁", fnum(sum(a["laps"] for a in acts)), "Runden & Intervalle", "So oft hast du die Lap-Taste gedrückt (bzw. dein Workout für dich).")

    # ---- Persönlichkeit
    sh = {s["g"]: s["share"] for s in by_sport}
    ride_h = sum(a["dur"] for a in by.get("ride", [])) / 3600
    virt_share = sum(a["dur"] for a in by.get("ride", []) if a["indoor"]) / 3600 / ride_h * 100 if ride_h else 0
    km_out = sum(a["dist"] for a in real) / 1000
    asc_per_km = sum(a["asc"] for a in real) / km_out if km_out > 5 else 0
    avg_if = [a["if"] for a in acts if a.get("if") and a["g"] in ("ride", "run")]
    avg_if = sum(avg_if) / len(avg_if) if avg_if else 0
    consistency = active_weeks / max(1, total_weeks) * 100
    cands = []
    if sh.get("swim", 0) >= 8 and sh.get("ride", 0) >= 15 and sh.get("run", 0) >= 10:
        cands.append((100, "Der Triathlet", "🔱", "Schwimmen, Radfahren, Laufen – du kannst einfach alles. Wechselzone ist dein zweites Zuhause."))
    if len([v for v in sh.values() if v >= 8]) >= 4:
        cands.append((90, "Der Allrounder", "🦄", "Kein Sport ist vor dir sicher. Abwechslung ist dein Trainingsprinzip."))
    if asc_per_km >= 14:
        cands.append((85, "Die Bergziege", "🐐", "Flach? Kennst du nicht. Mit %s Hm pro km suchst du jeden Anstieg." % fnum(asc_per_km)))
    if virt_share >= 50 and ride_h > 5:
        cands.append((80, "Der Pixel-Pedaleur", "🎮", "%s %% deiner Radstunden fanden in virtuellen Welten statt. Ride On! 👍" % fnum(virt_share)))
    if avg_if >= 0.82:
        cands.append((75, "Der Intensitäts-Junkie", "⚡", "Ø IF %s – locker ist für dich ein Fremdwort." % fnum(avg_if, 2)))
    if consistency >= 85 and total_weeks >= 8:
        cands.append((70, "Die Maschine", "🤖", "In %s %% aller Wochen aktiv. Konstanz ist deine Superkraft." % fnum(consistency)))
    top = by_sport[0]["g"]
    base = {"ride": ("Der Kilometerfresser", "🚴", "Das Rad ist dein Zuhause – %s km sprechen für sich."),
            "run": ("Der Lauf-Junkie", "🏃", "Laufschuhe an, Kopf aus. %s km zu Fuß!"),
            "swim": ("Der Wassermann", "🐬", "Chlor ist dein Parfüm – %s km geschwommen."),
            "strength": ("Der Eisen-Bieger", "🏋️", "Hanteln statt Kilometer – %s Kraft-Einheiten."),
            "hike": ("Der Gipfelstürmer", "🥾", "Immer auf Achse – %s km zu Fuß unterwegs.")}
    if top in base:
        t_, e_, x_ = base[top]
        val = len(by[top]) if top == "strength" else fnum(sum(a["dist"] for a in by[top]) / 1000)
        cands.append((50, t_, e_, x_ % val))
    cands.append((10, "Der Diesel", "🚂", "Gleichmäßig, ausdauernd, unaufhaltsam. Du läufst und läufst und läufst."))
    cands.sort(key=lambda c: -c[0])
    tags = ["%s %s" % (rhythm["emoji"], rhythm["title"])]
    if any(a.get("tmin") is not None and a["tmin"] <= 2 and not a["indoor"] for a in acts):
        tags.append("🧊 Kälteresistent")
    if homeloop and homeloop["n"] >= 3:
        tags.append("🔁 Gewohnheitstier")
    if weekend_share >= 45:
        tags.append("📅 Wochenend-Krieger:in")
    if doubles >= 3:
        tags.append("✌️ Doppel-Einheiten-Fan")
    if worlds:
        tags.append("🖥️ Zwift-Pendler:in")
    if races:
        tags.append("🏁 Wettkampftyp")
    if asc_per_km >= 10:
        tags.append("⛰️ Höhenmeter-Sammler:in")
    if T["hours"] / max(1, total_weeks) >= 8:
        tags.append("🔋 Viel-Trainierer:in")
    persona = {"title": cands[0][1], "emoji": cands[0][2], "text": cands[0][3], "tags": tags[:6],
               "alt": [c[1] for c in cands[1:3]]}

    # ---- Quiz
    quiz = []

    def nice(v):
        if v <= 0:
            return 0
        mag = 10 ** max(0, int(math.floor(math.log10(v))) - 1)
        return round(v / mag) * mag

    fsets = [(0.45, 0.7, 0.85), (0.6, 0.8, 1.4), (0.7, 1.3, 1.7), (0.75, 1.35, 2.1), (1.3, 1.6, 2.2)]

    def num_quiz(k, q, correct, fmt, x, as_int=False, act=None):
        if not correct or correct <= 0:
            return
        fs = fsets[(int(correct) + len(k) * 3) % len(fsets)]
        r = (lambda v: max(1, int(round(v)))) if as_int else nice
        vals = [r(correct)] + [r(correct * f) for f in fs]
        for i in range(1, 4):
            while vals[i] in vals[:i]:
                vals[i] = vals[i] + max(1, nice(vals[i] * 0.15))
        order = sorted(range(4), key=lambda i: vals[i])
        quiz.append({"k": k, "q": q, "o": [fmt(vals[i]) for i in order], "a": order.index(0), "x": x, "id": act})

    def pick_quiz(k, q, correct, decoys, x, act=None):
        o = [correct] + [d for d in decoys if d != correct][:3]
        if len(o) < 3:
            return
        rot = (year + len(k)) % len(o)
        o = o[rot:] + o[:rot]
        quiz.append({"k": k, "q": q, "o": o, "a": o.index(correct), "x": x, "id": act})

    la = max(acts, key=lambda a: a["dur"])
    spq = [a for a in acts if a.get("mspd") and not a["indoor"] and a["g"] != "swim"]
    fa_ = max(spq, key=lambda a: a["mspd"]) if spq else None
    bt_ = max(acts, key=lambda a: a["beats"])
    used_q = {x["id"] for x in (la, fa_, bt_) if x}

    def uniq(cands):
        for a in cands:
            if a["id"] not in used_q:
                used_q.add(a["id"])
                return a["id"]
        return None

    far_a = max(acts, key=lambda a: a["dist"])
    num_quiz("km", "Wie viele Kilometer hast du %d zurückgelegt?" % year, T["km"], lambda v: "%s km" % fnum(v),
             "Es waren %s km – %s %% einer Erdumrundung 🌍 Am meisten Strecke an einem Stück:" % (fnum(T["km"]), fnum(T["km"] / 40075 * 100, 1)),
             act=uniq(sorted([a for a in acts if a["dist"]], key=lambda a: -a["dist"])))
    num_quiz("asc", "Wie viele Höhenmeter hast du %d gesammelt?" % year, T["ascent"], lambda v: "%s Hm" % fnum(v),
             "Genau %s Hm – das ist %s× der Mount Everest! 🏔️ Die meisten davon hier:" % (fnum(T["ascent"]), fnum(T["ascent"] / 8849, 2)),
             act=uniq(sorted([a for a in acts if a["asc"]], key=lambda a: -a["asc"])))
    lab = lambda g: "%s %s" % (GROUPS[g]["emoji"], GROUPS[g]["label"])
    top_s = by_sport[0]
    decoys = [lab(s["g"]) for s in by_sport[1:]] + [lab(g) for g in ("run", "ride", "swim", "strength", "hike", "yoga") if g not in by]
    pick_quiz("sport", "Welche Sportart hast du am meisten betrieben (nach Zeit)?", lab(top_s["g"]), decoys,
              "%s – %s %% deiner Trainingszeit (%s). Dein Highlight darin:" % (lab(top_s["g"]), fnum(top_s["share"]), fhm_py(top_s["hours"])),
              act=uniq(sorted(by[top_s["g"]], key=lambda a: -a["score"])))
    m_with = [m for m in months if m["n"]]
    if len(m_with) >= 2:
        cand = [best_month] + [m for m in sorted(months, key=lambda m: -m["tss"]) if m is not best_month][:3]
        cand.sort(key=lambda m: (m["m"] * 5) % 7)
        quiz.append({"k": "month", "q": "Was war dein stärkster Monat?", "o": [MONTHS_DE[m["m"] - 1] for m in cand],
                     "a": cand.index(best_month),
                     "x": "%s! %s Stunden, %s Einheiten, %s TSS. Das Highlight des Monats:" % (MONTHS_DE[best_month["m"] - 1], fnum(best_month["h"], 1), best_month["n"], fnum(best_month["tss"])),
                     "id": uniq(sorted([a for a in acts if int(a["date"][5:7]) == best_month["m"]], key=lambda a: -a["score"]))})
    if longest["len"] >= 2:
        num_quiz("streak", "Wie viele Tage am Stück warst du maximal aktiv?", longest["len"], lambda v: "%d Tage" % v,
                 "%d Tage in Folge (%s – %s)! 🔗" % (longest["len"], fdate(longest["start"]), fdate(longest["end"])), as_int=True)
    quiz.append({"k": "tod", "q": "Zu welcher Tageszeit warst du am häufigsten aktiv?",
                 "o": ["🌅 Morgens", "🥪 Mittags", "☀️ Nachmittags", "🌆 Abends", "🦉 Nachts"], "a": dpi,
                 "x": "Du bist %s %s – %s %% deiner Einheiten starteten %s." % (rhythm["emoji"], rhythm["title"], rhythm["share"], rhythm["word"])})
    num_quiz("longest", "Wie lange dauerte deine längste Einheit?", la["dur"] / 60, lambda v: fdur(v * 60),
             "%s – das war diese Einheit:" % fdur(la["dur"]), as_int=True, act=la["id"])
    starts = [p for p in places if p["n"]]
    if starts and len(places) >= 3:
        hp_ = starts[0]
        pick_quiz("place", "Von wo bist du am häufigsten gestartet?", "%s %s" % (hp_["flag"], hp_["name"]),
                  ["%s %s" % (p["flag"], p["name"]) for p in places if p is not hp_],
                  "%s – %d Starts. Deine Home-Base! 🏠 Die größte Tour von dort:" % (hp_["name"], hp_["n"]),
                  act=uniq(sorted([a for a in acts if a.get("place") == hp_["name"]] or acts, key=lambda a: -a["score"])))
    if fa_:
        num_quiz("speed", "Wie schnell warst du maximal unterwegs?", fa_["mspd"] * 3.6, lambda v: "%s km/h" % fnum(v),
                 "%s km/h 💨 – erreicht bei:" % fnum(fa_["mspd"] * 3.6, 1), as_int=True, act=fa_["id"])
    num_quiz("beats", "Wie oft hat dein Herz beim Training geschlagen?", T["beats"], lambda v: "%s Schläge" % fnum(v),
             "%s Schläge – rund %s pro Trainingsminute ❤️ Die meisten in einer Einheit:" % (fnum(T["beats"]), fnum(T["beats"] / max(1, T["hours"] * 60))),
             act=bt_["id"] if bt_ is not la else None)

    # ---- Fortschritt im Jahresverlauf
    progress = build_progress(by)
    if any(p["k"] == "eftp" for p in progress):
        progress = [p for p in progress if p["k"] != "p20"]
    wellness = build_wellness(IV.get("wellness", {}), year)
    if wellness.get("ctl"):
        wc = wellness.pop("ctl")
        last = (None, None)
        for i, d_ in enumerate(form["d"]):
            v = wc.get(d_)
            if v and v[0] is not None:
                last = v
            if last[0] is not None:
                form["ctl"][i], form["atl"][i] = round(last[0], 1), round(last[1] or 0, 1)
                form["tsb"][i] = round(last[0] - (last[1] or 0), 1)
        pi = max(range(len(form["ctl"])), key=lambda i: form["ctl"][i])
        form["peak"] = {"date": form["d"][pi], "ctl": form["ctl"][pi]}
        fi = max(range(len(form["tsb"])), key=lambda i: form["tsb"][i] if form["ctl"][i] >= 0.3 * form["peak"]["ctl"] else -999)
        form["fresh"] = {"date": form["d"][fi], "tsb": form["tsb"][fi]}
        form["src"] = "intervals.icu"
    else:
        wellness.pop("ctl", None)
    gear = build_gear(acts, IV.get("gear", []))
    feel = build_feel(acts)
    summits = find_summits(real)
    if not getattr(args, "show_all", False):
        records = [r for r in records if r["title"] in RECORDS_SHOWN]
        ff = [f for f in ff if f["label"] in FUNFACTS_SHOWN]

    # ---- Highlight je Sportart
    sport_hl = []
    for s_ in by_sport:
        lst = by[s_["g"]]
        if s_["g"] == "other" or len(sport_hl) >= 6:
            continue
        pool = [a for a in lst if a.get("route") and not a["indoor"]] if s_["g"] in ("ride", "run", "hike", "swim", "winter", "water") else []
        a = max(pool or lst, key=lambda a: a["score"])
        adj = []
        if a is max(lst, key=lambda x: x["dist"]) and a["dist"]:
            adj.append("weiteste")
        if a is max(lst, key=lambda x: x["dur"]):
            adj.append("längste")
        if a is max(lst, key=lambda x: x["load"]):
            adj.append("härteste")
        why = " & ".join(adj[:2]) + " Einheit" if adj else ""
        why = why[:1].upper() + why[1:]
        if a is max(lst, key=lambda x: x["asc"]) and a["asc"] > 50:
            why = (why + " · meiste Höhenmeter") if why else "Meiste Höhenmeter"
        sport_hl.append({"g": s_["g"], "id": a["id"], "n": len(lst), "why": why or "Dein Highlight"})

    adventures = find_adventures(acts, acts_all, home, year)

    # ---- Triathlon / Road to Ironman
    tri = build_tri(acts, by, year, args)

    # ---- Kompakte Aktivitätsliste
    keep = ["id", "name", "g", "sport", "sub", "date", "time", "wd", "dur", "el", "dist", "asc", "hr", "mhr", "pw",
            "np", "mpw", "tss", "if", "kj", "kcal_est", "mspd", "cad", "indoor", "world", "place", "dest", "region",
            "cc", "race", "url", "maxalt", "climb", "tmin", "tmax", "tavg", "laps", "far_km", "start", "pool", "load"]
    out_acts = []
    for a in acts:
        o = {k: a.get(k) for k in keep}
        o["score"] = round(a["score"], 1)
        out_acts.append(o)

    meta = {"year": year, "name": athlete, "generated": dt.datetime.now().strftime("%d.%m.%Y %H:%M"),
            "first": acts[0]["date"], "last": acts[-1]["date"], "weight": weight, "ftp": ftp, "est_ftp": est_ftp,
            "maxhr": maxhr, "home": home, "home_place": home_place, "span_days": span_days,
            "total_weeks": total_weeks, "active_weeks": active_weeks, "prev_ytd": prev_ytd,
            "hide": [] if getattr(args, "show_all", False) else HIDE_SLIDES,
            "years": sorted({int(a["date"][:4]) for a in acts_all})}
    tt = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in T.items()}
    pp = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in P.items()} if P else None
    return {
        "meta": meta, "groups": GROUPS, "totals": tt, "prev": pp, "bySport": by_sport, "months": months,
        "bestMonth": best_month["m"], "days": day_map, "streak": {"longest": longest, "pause": pause, "doubles": doubles},
        "bestWeek": best_week, "weekday": weekday, "hours": hours, "rhythm": rhythm, "form": form,
        "acts": out_acts, "routes": {a["id"]: a["route"] for a in acts if a.get("route")},
        "profiles": {a["id"]: a["profile"] for a in acts if a.get("profile")},
        "topTours": top_tours, "homeloop": homeloop, "topNames": top_names, "places": places[:40],
        "countries": [{"cc": c, "flag": flag(c)} for c in countries], "farthest": farthest, "extremes": extremes,
        "races": races, "sportHl": sport_hl, "adventures": adventures, "milestones": milestones, "milestonesMore": ms_more, "records": records,
        "powerCurve": pcurve, "runBests": run_bests, "heart": heart, "pzones": pzones, "worlds": worlds,
        "funfacts": ff, "persona": persona, "quiz": quiz, "tri": tri, "progress": progress, "wellness": wellness, "gear": gear, "feel": feel, "summits": summits[:12],
        "history": year_history(acts_all, year, weight),
    }


PROGRESS = [
    # (Sport, Schlüssel, Titel, Einheit, Filter, Wert je Einheit, Aggregation, kleiner ist besser)
    ("run", "pace", "Lauf-Pace", "/km", lambda a: a["dist"] >= 3000 and not a["indoor"] and 150 <= a["dur"] / a["dist"] * 1000 <= 600, lambda a: a["dur"] / a["dist"] * 1000, "median", True),
    ("run", "dist", "Distanz pro Lauf", "km", lambda a: a["dist"] >= 1000, lambda a: a["dist"] / 1000, "mean", False),
    ("swim", "pace", "Schwimm-Pace", "/100 m", lambda a: a["dist"] >= 300 and 60 <= a["dur"] / a["dist"] * 100 <= 240, lambda a: a["dur"] / a["dist"] * 100, "median", True),
    ("swim", "dist", "Distanz pro Einheit", "km", lambda a: a["dist"] >= 100, lambda a: a["dist"] / 1000, "mean", False),
    ("ride", "eftp", "eFTP (intervals.icu)", "W", lambda a: bool(a.get("eftp")), lambda a: a["eftp"], "max", False),
    ("ride", "p20", "Beste 20-min-Leistung", "W", lambda a: bool(a.get("pc")), lambda a: a["pc"].get(1200) or a["pc"].get("1200"), "max", False),
    ("ride", "dist", "Distanz pro Ausfahrt", "km", lambda a: a["dist"] >= 5000 and not a["indoor"], lambda a: a["dist"] / 1000, "mean", False),
]


def build_progress(by):
    """Monatswerte je Sport-Kennzahl inkl. Vergleich Jahresanfang ↔ Jahresende (nur Monate mit ≥ 2 Einheiten)."""
    out = []
    for g, key, title, unit, flt, val, agg, lower in PROGRESS:
        months = [[] for _ in range(12)]
        for a in by.get(g, []):
            if flt(a):
                v = val(a)
                if v:
                    months[int(a["date"][5:7]) - 1].append(v)
        c = _series_card(g, key, title, unit, months, agg, lower)
        if c:
            out.append(c)
    return out


def _series_card(g, key, title, unit, months, agg, lower, min_n=2, neutral=False):
    series = []
    for vals in months:
        if len(vals) < min_n:
            series.append(None)
        elif agg == "median":
            series.append(_median(vals))
        elif agg == "max":
            series.append(max(vals))
        else:
            series.append(sum(vals) / len(vals))
    idx = [i for i, v in enumerate(series) if v is not None]
    if len(idx) < 3:
        return None
    k = 2 if len(idx) >= 5 else 1
    start = sum(series[i] for i in idx[:k]) / k
    end = sum(series[i] for i in idx[-k:]) / k
    pct = (end - start) / start * 100 if start else 0
    return {"g": g, "k": key, "title": title, "unit": unit, "lower": lower, "neutral": neutral,
            "s": [round(v, 2) if v is not None else None for v in series], "start": round(start, 2), "end": round(end, 2),
            "m0": idx[0], "m1": idx[-1], "pct": round(pct, 1), "better": (pct < 0) if lower else (pct > 0),
            "n": sum(len(m) for m in months)}


WELLNESS = [("restingHR", "Ruhepuls", "bpm", True, 1, False), ("hrv", "HRV", "ms", False, 1, False),
            ("sleepSecs", "Schlaf pro Nacht", "h", False, 1 / 3600.0, False), ("weight", "Gewicht", "kg", True, 1, True),
            ("vo2max", "VO2max", "", False, 1, False)]


def build_wellness(well, year):
    """Monatsverläufe aus den intervals.icu-Wellness-Daten (mind. 5 Messtage pro Monat)."""
    days = {d: v for d, v in well.items() if d.startswith(str(year))}
    out = {"cards": [], "ctl": {d: (v.get("ctl"), v.get("atl")) for d, v in days.items() if v.get("ctl") is not None}}
    if not days:
        return out
    for k, title, unit, lower, f, neutral in WELLNESS:
        months = [[] for _ in range(12)]
        for d, v in days.items():
            x = v.get(k)
            if x:
                months[int(d[5:7]) - 1].append(x * f)
        c = _series_card("well", k, title, unit, months, "mean", lower, min_n=5, neutral=neutral)
        if c:
            c["avg"] = round(sum(sum(m) for m in months) / max(1, sum(len(m) for m in months)), 1)
            out["cards"].append(c)
    sl = [v["sleepSecs"] / 3600 for v in days.values() if v.get("sleepSecs")]
    st_ = [v["steps"] for v in days.values() if v.get("steps")]
    out["sleep_total"] = round(sum(sl)) if sl else None
    out["steps"] = sum(st_) if st_ else None
    out["days"] = len(days)
    return out


def build_gear(acts, gear_list):
    """Kilometer pro Rad/Schuh im Jahr + Gesamtlaufleistung aus intervals.icu."""
    info = {g.get("id"): g for g in gear_list if g.get("id")}
    use = {}
    for a in acts:
        gid = a.get("gear")
        if not gid:
            continue
        u = use.setdefault(gid, {"id": gid, "name": a.get("gear_name") or info.get(gid, {}).get("name") or gid,
                                 "km": 0.0, "h": 0.0, "n": 0, "g": Counter(), "first": a["date"], "best": None})
        u["km"] += a["dist"] / 1000
        u["h"] += a["dur"] / 3600
        u["n"] += 1
        u["g"][a["g"]] += 1
        if not u["best"] or a["dist"] > A_dist(u["best"], acts):
            u["best"] = a["id"]
    out = []
    for u in sorted(use.values(), key=lambda u: -u["km"])[:6]:
        g = info.get(u["id"], {})
        typ = (g.get("type") or "").lower()
        sport = u["g"].most_common(1)[0][0]
        kind = "shoe" if "shoe" in typ or (not typ and sport in ("run", "hike")) else "bike" if "bike" in typ or sport == "ride" else "other"
        total = (g.get("distance") or 0) / 1000
        out.append({"name": u["name"], "kind": kind, "g": sport, "km": round(u["km"], 1), "h": round(u["h"], 1), "n": u["n"],
                    "total": round(total) if total else None, "retired": bool(g.get("retired")), "best": u["best"]})
    return out


def A_dist(aid, acts):
    for a in acts:
        if a["id"] == aid:
            return a["dist"]
    return 0


FEEL = {1: ("💪", "Stark"), 2: ("🙂", "Gut"), 3: ("😐", "Normal"), 4: ("😕", "Schlecht"), 5: ("😫", "Sehr schlecht")}


def build_feel(acts):
    """Gefühl (intervals.icu: 1 = stark … 5 = sehr schlecht) und RPE (1–10)."""
    fa = [a for a in acts if a.get("feel") in FEEL]
    ra = [a for a in acts if a.get("rpe")]
    if len(fa) + len(ra) < 5:
        return None
    out = {"n_feel": len(fa), "n_rpe": len(ra),
           "dist": [{"v": k, "emoji": FEEL[k][0], "label": FEEL[k][1], "n": sum(1 for a in fa if a["feel"] == k)} for k in sorted(FEEL)]}
    if ra:
        out["avg_rpe"] = round(sum(a["rpe"] for a in ra) / len(ra), 1)
        out["hardest"] = max(ra, key=lambda a: (a["rpe"], a["load"]))["id"]
        easy = [a for a in ra if a["rpe"] <= 4]
        if easy:
            out["sneaky"] = max(easy, key=lambda a: a["load"])["id"]
        by_g = defaultdict(list)
        for a in ra:
            by_g[a["g"]].append(a["rpe"])
        out["by_sport"] = sorted([{"g": g, "rpe": round(sum(v) / len(v), 1), "n": len(v)} for g, v in by_g.items() if len(v) >= 3],
                                 key=lambda x: -x["rpe"])
        months = [[] for _ in range(12)]
        for a in ra:
            months[int(a["date"][5:7]) - 1].append(a["rpe"])
        out["series"] = _series_card("feel", "rpe", "Ø RPE", "", months, "mean", True)
    good = [a for a in fa if a["feel"] <= 2]
    if good:
        out["best"] = max(good, key=lambda a: a["load"])["id"]
    if fa:
        md = defaultdict(list)
        for a in fa:
            md[int(a["date"][5:7]) - 1].append(a["feel"])
        mm = [(m, sum(v) / len(v)) for m, v in md.items() if len(v) >= 3]
        if mm:
            out["best_month"] = min(mm, key=lambda x: x[1])[0]
    return out


def year_history(acts_all, upto_year, weight):
    """Kennzahlen + kumulierte Tageskurven für das gewählte Jahr und bis zu 5 Vorjahre."""
    today = dt.date.today()
    years = sorted({int(a["date"][:4]) for a in acts_all if int(a["date"][:4]) <= upto_year})[-6:]
    out = []
    for y in years:
        lst = [a for a in acts_all if a["date"].startswith(str(y))]
        g = defaultdict(float)
        day = defaultdict(lambda: [0.0, 0.0, 0.0])
        for a in lst:
            g[a["g"]] += a["dur"] / 3600
            d = day[dt.date.fromisoformat(a["date"]).timetuple().tm_yday - 1]
            d[0] += a["dist"] / 1000
            d[1] += a["dur"] / 3600
            d[2] += a["asc"]
        partial = y == today.year
        last = min(365, today.timetuple().tm_yday - 1) if partial else (365 if y % 4 == 0 else 364)
        cum = {"km": [], "hours": [], "ascent": []}
        acc = [0.0, 0.0, 0.0]
        for i in range(last + 1):
            if i in day:
                acc = [acc[j] + day[i][j] for j in range(3)]
            cum["km"].append(round(acc[0], 1))
            cum["hours"].append(round(acc[1], 1))
            cum["ascent"].append(round(acc[2]))
        load = sum(a.get("load") or a.get("tss") or a["dur"] / 3600.0 * 50 for a in lst)
        out.append({"year": y, "count": len(lst), "hours": round(sum(a["dur"] for a in lst) / 3600, 1),
                    "km": round(sum(a["dist"] for a in lst) / 1000, 1), "ascent": sum(a["asc"] for a in lst),
                    "active_days": len({a["date"] for a in lst}), "tss": round(load),
                    "kcal": round(sum(est_kcal(a, weight) for a in lst)),
                    "g": {k: round(v, 1) for k, v in g.items()}, "cum": cum, "partial": partial, "doy": last})
    return out


SUB_NEW = {"open_water": ("🌊", "Erstes Freiwasserschwimmen"), "trail": ("⛰️", "Erster Traillauf"),
           "gravel_cycling": ("🪨", "Erste Gravel-Tour"), "mountain": ("🚵", "Erste MTB-Tour"),
           "cyclocross": ("🥾", "Erstes Cyclocross"), "track": ("🏟️", "Erstes Bahntraining"),
           "backcountry": ("🎿", "Erste Skitour"), "skate_skiing": ("⛷️", "Erstes Skating"),
           "resort": ("🎿", "Erster Pistentag"), "indoor_climbing": ("🧗", "Erstes Klettern"), "bouldering": ("🧗", "Erstes Bouldern")}
JUMP_MIN = {"dist": {"ride": 40000, "run": 8000, "swim": 1000, "hike": 8000, "winter": 10000, "water": 5000},
            "dur": 5400, "asc": 400}


def find_adventures(acts, acts_all, home, year):
    """Ausreißer: Dinge, die du dich zum ersten Mal getraut hast."""
    hist = sorted(acts_all, key=lambda a: a["start_utc"])
    y0 = "%d-01-01" % year
    prior_all = sum(1 for a in hist if a["date"] < y0)
    seen_g, seen_sub, starts = set(), set(), []
    best = defaultdict(lambda: {"dist": 0.0, "dur": 0.0, "asc": 0.0, "n": 0})
    cand = []
    for a in hist:
        cur = a["date"].startswith(str(year))
        g = a["g"]
        if cur:
            lab = GROUPS[g]["label"]
            if g not in seen_g and g not in ("other",) and prior_all >= 20:
                cand.append((95, "new", {"emoji": GROUPS[g]["emoji"], "title": "Zum ersten Mal: %s" % lab,
                                         "text": "Eine ganz neue Sportart in deinem Repertoire."}, a))
            sk = (g, a["sub"])
            if a["sub"] in SUB_NEW and sk not in seen_sub and (prior_all >= 20 or best[g]["n"] >= 5):
                e, t = SUB_NEW[a["sub"]]
                cand.append((80, "new", {"emoji": e, "title": t, "text": "Raus aus der Komfortzone – neues Terrain für dich."}, a))
            b = best[g]
            if b["n"] >= 5:
                jumps = []
                for m in ("dist", "dur", "asc"):
                    mn = JUMP_MIN[m].get(g, 10 ** 9) if m == "dist" else JUMP_MIN[m]
                    if a[m] >= mn and b[m] > 0 and a[m] >= b[m] * 1.25:
                        jumps.append((a[m] / b[m], m, b[m]))
                if jumps:
                    r, m, pv = max(jumps)
                    fmt = {"dist": lambda v: (fnum(v) + " m") if g == "swim" else (fnum(v / 1000, 1) + " km"),
                           "dur": fdur, "asc": lambda v: fnum(v) + " Hm"}[m]
                    word = {"dist": "weiter", "dur": "länger", "asc": "mehr Höhenmeter"}[m]
                    cand.append((50 + min(40, (r - 1) * 45), "jump",
                                 {"emoji": "🚀", "title": "%s: %s" % (lab, fmt(a[m])),
                                  "text": "%s %% %s als je zuvor (bisher max. %s)." % (fnum((r - 1) * 100), word, fmt(pv))}, a))
            if a.get("start") and not a["indoor"] and len(starts) >= 15:
                d = min(haversine(a["start"], p) for p in starts)
                dh = haversine(a["start"], home) if home else d
                if d >= 30 and dh >= 30:
                    cand.append((55 + min(35, d / 8), "place",
                                 {"emoji": "🧭", "title": "Neues Revier: %s" % (a.get("place") or "unbekanntes Terrain"),
                                  "text": "%s km von allen bisherigen Startorten entfernt%s." % (
                                      fnum(d), (" (" + flag(a["cc"]) + ")") if a.get("cc") and a.get("cc") != "DE" else "")}, a))
        seen_g.add(g)
        seen_sub.add((g, a["sub"]))
        b = best[g]
        b["n"] += 1
        for m in ("dist", "dur", "asc"):
            b[m] = max(b[m], a[m])
        if a.get("start") and not a["indoor"]:
            starts.append(a["start"])
    cand.sort(key=lambda c: -c[0])
    out, used, kinds = [], set(), Counter()
    for sc, kind, item, a in cand:
        if a["id"] in used or kinds[kind] >= 3 or len(out) >= 6:
            continue
        used.add(a["id"])
        kinds[kind] += 1
        item.update({"id": a["id"], "date": a["date"], "kind": kind})
        out.append(item)
    return sorted(out, key=lambda i: i["date"])


IRONMAN = {"swim": 3800.0, "ride": 180000.0, "run": 42195.0}
IRONMAN_HALF = {"swim": 1900.0, "ride": 90000.0, "run": 21097.5}


def build_tri(acts, by, year, args):
    """Kennzahlen für die Triathlon-Folie: Weg vom ersten Lauf zur Langdistanz."""
    race_date = getattr(args, "race_date", None)
    if not race_date:
        return None
    try:
        rd = dt.date.fromisoformat(race_date)
    except ValueError:
        raise SystemExit(L("--goal-date muss im Format JJJJ-MM-TT sein, z. B. 2027-07-04", "--goal-date must be YYYY-MM-DD, e.g. 2027-07-04"))
    disc = {g: by.get(g, []) for g in ("swim", "ride", "run")}
    if sum(1 for v in disc.values() if v) < 2:
        return None
    min_len = {"swim": 300, "ride": 15000, "run": 3000}
    plausible = {"swim": (0.8, 4.0), "ride": (0.06, 0.3), "run": (0.15, 0.6)}  # Sekunden pro Meter
    half = bool(re.search(r"70\.3|half|halb|mittel", args.race_name or "", re.I))
    goal = IRONMAN_HALF if half else IRONMAN
    out = {"race": args.race_name or "Saisonziel", "date": race_date, "disc": {},
           "full": {g: round(goal[g] / 1000, 1) for g in goal}}
    for g, lst in disc.items():
        if not lst:
            out["disc"][g] = None
            continue
        mon = [0.0] * 12
        for a in lst:
            mon[int(a["date"][5:7]) - 1] += a["dur"] / 3600.0
        longest = max(lst, key=lambda a: a["dist"])
        lo, hi = plausible[g]
        paces = [a["dur"] / a["dist"] for a in lst
                 if a["dist"] >= min_len[g] and a["dur"] > 0 and not (g == "ride" and a["indoor"])]
        paces = [p for p in paces if lo <= p <= hi]
        k = min(5, len(paces) // 2)
        early, late = (_median(paces[:k]), _median(paces[-k:])) if k >= 2 else (None, None)
        steady = lst[0]["date"]
        for prev_a, next_a in zip(lst, lst[1:]):
            if (dt.date.fromisoformat(next_a["date"]) - dt.date.fromisoformat(prev_a["date"])).days > 30:
                steady = next_a["date"]
        km = sum(a["dist"] for a in lst) / 1000.0
        out["disc"][g] = {
            "n": len(lst), "km": round(km, 1), "h": round(sum(a["dur"] for a in lst) / 3600.0, 1),
            "first": lst[0]["date"], "firstId": lst[0]["id"], "steady": steady, "mon": [round(x, 1) for x in mon],
            "longest": {"id": longest["id"], "dist": longest["dist"], "date": longest["date"],
                        "pct": round(min(100.0, longest["dist"] / goal[g] * 100), 1)},
            "early": early, "late": late,
            "ironmans": round(km * 1000 / goal[g], 1),
        }
    days = defaultdict(set)
    weeks = defaultdict(set)
    for g, lst in disc.items():
        for a in lst:
            days[a["date"]].add(g)
            weeks[dt.date.fromisoformat(a["date"]).isocalendar()[:2]].add(g)
    out["bricks"] = sum(1 for s in days.values() if {"ride", "run"} <= s)
    out["triWeeks"] = sum(1 for s in weeks.values() if len(s) == 3)
    out["multiWeeks"] = sum(1 for s in weeks.values() if len(s) >= 2)
    return out


# --------------------------------------------------------------------------------------
# Hauptprogramm
# --------------------------------------------------------------------------------------


LEAFLET_CDNS = ["https://unpkg.com/leaflet@1.9.4/dist/", "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/",
                "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/"]


def leaflet_tags(cache_dir, offline=False):
    """Lädt Leaflet einmalig herunter (Cache) und bettet es ein – die Karten funktionieren dann ohne CDN."""
    files = {}
    for fn in ("leaflet.css", "leaflet.js"):
        path = os.path.join(cache_dir, fn)
        if not os.path.exists(path) and not offline:
            for base in LEAFLET_CDNS:
                try:
                    req = urllib.request.Request(base + fn, headers={"User-Agent": GEOCODE_UA})
                    with urllib.request.urlopen(req, timeout=15) as r:
                        data = r.read()
                    if len(data) > 5000:
                        os.makedirs(cache_dir, exist_ok=True)
                        with open(path, "wb") as f:
                            f.write(data)
                        break
                except Exception:
                    continue
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                files[fn] = f.read()
    css, js = files.get("leaflet.css"), files.get("leaflet.js")
    css_tag = ("<style>%s</style>" % css.replace("url(images/", "url(%simages/" % LEAFLET_CDNS[0])) if css else \
        '<link rel="stylesheet" href="%sleaflet.css">' % LEAFLET_CDNS[0]
    if js:
        js_tag = "<script>%s</script>" % js.replace("</script", "<\\/script")
    else:
        js_tag = '<script src="%sleaflet.js"></script>' % LEAFLET_CDNS[0] + "".join(
            "<script>window.L||document.write('<script src=\"%sleaflet.js\"><\\/script>')</script>" % b for b in LEAFLET_CDNS[1:])
    return css_tag, js_tag


def out_name(year):
    base = ("Year_in_Review_%d" if LANG == "en" else "Jahresrueckblick_%d") % year
    return base + ("_" + DESIGN["name"] if DESIGN.get("name") else "") + ".html"


def find_sources(paths):
    srcs = []
    for p in paths:
        if os.path.isfile(p):
            if p.lower().endswith(".zip"):
                with zipfile.ZipFile(p) as z:
                    srcs += [(p, nm) for nm in z.namelist() if nm.lower().endswith((".fit", ".fit.gz"))]
            elif p.lower().endswith((".fit", ".fit.gz")):
                srcs.append(p)
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in sorted(files):
                fp = os.path.join(root, f)
                if f.lower().endswith((".fit", ".fit.gz")):
                    srcs.append(fp)
                elif f.lower().endswith(".zip"):
                    srcs += find_sources([fp])
    return srcs


def default_paths(script_dir):
    cands = [os.path.join(script_dir, d) for d in sorted(os.listdir(script_dir))
             if "fit" in d.lower() and not d.startswith(".") and
             (os.path.isdir(os.path.join(script_dir, d)) or d.lower().endswith(".zip"))]
    return cands or [script_dir]


def ask(prompt):
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def setup_console():
    """Emojis & Umlaute auch in der Windows-Konsole."""
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def choose_language_and_design(args, interactive, ask_design=True):
    global LANG
    lang = (args.lang or os.environ.get("RECAP_LANG") or LANGUAGE).lower()
    LANG = "de" if lang.startswith("de") else "en"
    if interactive and not args.lang and not os.environ.get("RECAP_LANG"):
        default = "2" if LANG == "de" else "1"
        ans = ask("🌍 Language / Sprache:  [1] English  [2] Deutsch   (Enter = %s) " % default).lower()
        if ans in ("2", "de", "d", "deutsch", "german"):
            LANG = "de"
        elif ans in ("1", "en", "e", "english", "englisch"):
            LANG = "en"
    design = (args.design or os.environ.get("RECAP_DESIGN") or DEFAULT_DESIGN).lower()
    names = list(DESIGNS)
    if design not in DESIGNS and design != "all":
        design = "classic"
    if interactive and ask_design and not args.design and not os.environ.get("RECAP_DESIGN"):
        print(L("🎨 Welches Design?", "🎨 Which design?"))
        for i, k in enumerate(names, 1):
            print("   [%d] %-10s %s" % (i, DESIGNS[k]["label"], DESIGNS[k][LANG]))
        print("   [%d] %s" % (len(names) + 1, L("Alle (je eine Datei)", "All of them (one file each)")))
        ans = ask(L("   Auswahl (Enter = %s): ", "   Choice (Enter = %s): ") % DESIGNS.get(design, {"label": "All"})["label"]).lower()
        if ans.isdigit() and 1 <= int(ans) <= len(names):
            design = names[int(ans) - 1]
        elif ans.isdigit() and int(ans) == len(names) + 1 or ans in ("all", "alle"):
            design = "all"
        elif ans in DESIGNS:
            design = ans
    return names if design == "all" else [design]


def load_data(args, interactive, script_dir, pick_years=True, detail_since=None):
    """Gemeinsamer Datenteil (auch für intervals_training.py): API-Key-Abfrage, intervals.icu bzw. FIT-Dateien
    einlesen, Metadaten anwenden. pick_years = Jahr(e) abfragen; detail_since = FIT-Details ab diesem Datum laden."""
    MANUAL_RACE_IDS.extend(x.strip() for x in args.race.split(",") if x.strip())
    MANUAL_NO_RACE_IDS.extend(x.strip() for x in args.no_race.split(",") if x.strip())
    paths = args.sources or default_paths(script_dir)
    srcs = find_sources(paths)
    api_key = args.api_key.strip()
    cache_dir = os.path.join(script_dir, ".recap_cache")
    athlete = args.athlete
    if not athlete:
        m = re.search(r"(i\d{3,})_fit", " ".join(os.path.basename(str(p)) for p in paths))
        athlete = m.group(1) if m else ""
    has_api_cache = os.path.exists(os.path.join(cache_dir, "api_last.json"))
    if not api_key and not args.offline and interactive:
        print(L("🔑 Am besten mit deinem intervals.icu-API-Key: Dann werden alle Aktivitäten direkt geladen (kein Export nötig),\n"
                "   inkl. Wettkämpfe, Gefühl/RPE, Material, Wellness und Profilbild. (intervals.icu › Settings › Developer Settings)",
                "🔑 Best with your intervals.icu API key: all activities are loaded directly (no export needed),\n"
                "   incl. races, feel/RPE, gear, wellness and your profile photo. (intervals.icu › Settings › Developer Settings)"))
        try:
            import getpass
            api_key = getpass.getpass(L("   API-Key (Eingabe unsichtbar, Enter = %s): ", "   API key (input hidden, Enter = %s): ") % (
                L("FIT-Dateien nutzen", "use FIT files") if srcs else
                L("gespeicherte Daten nutzen", "use saved data") if has_api_cache else L("überspringen", "skip"))).strip()
        except (EOFError, KeyboardInterrupt):
            api_key = ""
            print()

    # 1) intervals.icu-API bevorzugt, 2) sonst FIT-Dateien
    api = None
    if api_key or not srcs:
        try:
            api = fetch_api_data(athlete, api_key, cache_dir, offline=args.offline)
        except urllib.error.HTTPError as e:
            print(L("   ⚠️  intervals.icu-API: HTTP %s – API-Key prüfen.%s", "   ⚠️  intervals.icu API: HTTP %s – check your API key.%s") % (
                e.code, L(" Nutze die FIT-Dateien.", " Using the FIT files.") if srcs else ""))
        except Exception as e:
            print(L("   ⚠️  intervals.icu nicht erreichbar (%s).%s", "   ⚠️  intervals.icu not reachable (%s).%s") % (
                e, L(" Nutze die FIT-Dateien.", " Using the FIT files.") if srcs else ""))
    if api is None and not srcs:
        raise SystemExit(L("❌ Keine Daten: Gib deinen intervals.icu-API-Key ein (empfohlen) oder lege deinen FIT-Export (ZIP)\n"
                           "   in diesen Ordner: %s", "❌ No data: enter your intervals.icu API key (recommended) or put your FIT export (ZIP)\n"
                           "   into this folder: %s") % script_dir)

    t0 = time.time()
    avatar = None
    if api:
        prof = api.get("profile") or {}
        athlete = prof.get("id") or athlete or "0"
        avatar = prof.get("avatar")
        if prof.get("name") and not args.name:
            args.name = prof["name"]
        if prof.get("timezone") and not DEFAULT_TZ:
            globals()["DEFAULT_TZ"] = prof["timezone"]
        usable = [a for a in api["acts"] if a.get("type") and a.get("start_date_local") and a.get("id")]
        skipped = len(api["acts"]) - len(usable)
        if not usable and not srcs:
            raise SystemExit(L("❌ In intervals.icu wurden keine lesbaren Aktivitäten gefunden.", "❌ No readable activities found in intervals.icu."))
        years = sorted({int(a["start_date_local"][:4]) for a in usable})
        targets = choose_years(years, args, interactive) if years and pick_years else []
        since = detail_since or "9999"
        want = [str(a["id"]) for a in usable if int(a["start_date_local"][:4]) in targets or a["start_date_local"][:10] >= since]
        fit_files = download_fits(athlete, api.get("auth"), want, os.path.join(cache_dir, "fit_%s" % athlete), args.offline)
        if fit_files or srcs:
            print(L("🔎 Analysiere %d FIT-Dateien …", "🔎 Analysing %d FIT files …") % (len(fit_files) + len(srcs)))
        parsed = parse_sources(fit_files + srcs, args.workers)
        by_id = {}
        for r in parsed:
            by_id.setdefault(r["id"], r)
        acts, starts = [], set()
        for a in usable:
            r = by_id.pop(str(a["id"]), None) or activity_from_api(a, args.name)
            acts.append(r)
            starts.add(r["start_utc"] // 120)
        extra = [r for r in by_id.values() if not ({r["start_utc"] // 120 - 1, r["start_utc"] // 120, r["start_utc"] // 120 + 1} & starts)]
        acts += extra
        n_sum = sum(1 for a in acts if a.get("src") == "api")
        print(L("✅ %d Aktivitäten (%d mit allen Details%s) in %.1f s", "✅ %d activities (%d with full detail%s) in %.1f s") % (
            len(acts), len(acts) - n_sum, L(", %d aus lokalen FIT-Dateien", ", %d from local FIT files") % len(extra) if extra else "", time.time() - t0))
        if skipped:
            print(L("   ℹ️  %d Aktivität(en) (z. B. von Strava importiert) gibt die API nicht heraus – lege dafür einen FIT-Export\n"
                    "       neben das Skript, dann werden sie ergänzt.",
                    "   ℹ️  %d activity(ies) (e.g. imported from Strava) aren't available via the API – put a FIT export next to\n"
                    "       the script to include them.") % skipped)
    else:
        print(L("🔎 %d FIT-Dateien gefunden – analysiere …", "🔎 Found %d FIT files – analysing …") % len(srcs))
        acts = parse_sources(srcs, args.workers)
        print(L("✅ %d Aktivitäten eingelesen in %.1f s", "✅ Read %d activities in %.1f s") % (len(acts), time.time() - t0))
        athlete = athlete or "0"
    if not acts:
        raise SystemExit(L("Keine auswertbaren Aktivitäten gefunden.", "No usable activities found."))

    IV.update(fetch_intervals_meta(athlete, api_key, {int(a["date"][:4]) for a in acts}, cache_dir, offline=args.offline,
                                   prefetched=api["acts"] if api and api_key else None))
    apply_intervals_meta(acts, IV.get("acts", {}))
    SUMMITS.update(cache_dir=cache_dir, offline=args.offline)

    years = sorted({int(a["date"][:4]) for a in acts})
    if not pick_years:
        targets = []
    else:
        if not api:
            targets = choose_years(years, args, interactive)
        targets = [y for y in targets if y in years] or [years[-1]]
    return argparse.Namespace(acts=acts, api=api, api_key=api_key, athlete=athlete, avatar=avatar, years=years,
                              targets=targets, cache_dir=cache_dir,
                              sports=(api or {}).get("profile", {}).get("sports") if api else None)


def add_common_args(ap):
    ap.add_argument("sources", nargs="*", help="Folders, ZIP or FIT files (default: *fit* folders/ZIPs next to the script)")
    ap.add_argument("--lang", choices=["en", "de"], help="Language: en (default) or de (also: env RECAP_LANG)")
    ap.add_argument("--name", help="Display name")
    ap.add_argument("--ftp", type=int, help="FTP in watts (overrides file values)")
    ap.add_argument("--maxhr", type=int, help="Max heart rate (for HR zones)")
    ap.add_argument("--weight", type=float, help="Body weight in kg")
    ap.add_argument("--api-key", default=os.environ.get("INTERVALS_API_KEY", ""),
                    help="intervals.icu API key (loads all activities, races, feel/RPE, gear, wellness; asked at start if omitted; never stored)")
    ap.add_argument("--athlete", default=os.environ.get("INTERVALS_ATHLETE_ID", ""),
                    help="intervals.icu athlete ID, e.g. i123456 (default: from file names, else 0 = your own account)")
    ap.add_argument("--race", default="", help="Comma-separated activity IDs that should also count as races")
    ap.add_argument("--no-race", default="", help="Comma-separated activity IDs that are not races")
    ap.add_argument("--offline", action="store_true", help="Don't look anything up online (place names, summits, API)")
    ap.add_argument("--geocode-limit", type=int, default=80, help="Max. new geocoding requests (1/s)")
    ap.add_argument("--workers", type=int, default=0, help="Parallel processes (0 = auto)")
    ap.add_argument("--no-open", action="store_true", help="Don't open the HTML automatically")
    ap.add_argument("--no-menu", action="store_true", help="Don't ask anything, use defaults (for scripts/Colab)")


def open_in_browser(paths):
    try:
        import pathlib
        for p_ in paths:
            webbrowser.open(pathlib.Path(p_).resolve().as_uri())
    except Exception:
        pass


def main():
    setup_console()
    ap = argparse.ArgumentParser(description="Creates an interactive, animated year in review (HTML) from intervals.icu or FIT files.")
    add_common_args(ap)
    ap.add_argument("--design", choices=list(DESIGNS) + ["all"], help="Design: %s or all (default: %s)" % ("/".join(DESIGNS), DEFAULT_DESIGN))
    ap.add_argument("--year", type=int, help="Year of the review (default: current year)")
    ap.add_argument("--all-years", action="store_true", help="Create one review per year found in the data")
    ap.add_argument("--out", help="Output file (default: Year_in_Review_<year>.html next to the script)")
    ap.add_argument("--goal-date", "--race-date", dest="race_date", default="",
                    help="Date of your triathlon season goal (YYYY-MM-DD) – enables the 'Road to …' slide")
    ap.add_argument("--goal", "--race-name", dest="race_name", default="", help="Name of the season goal, e.g. 'IRONMAN 70.3 Kraichgau'")
    ap.add_argument("--show-all", action="store_true", help="Show all slides and tiles (no curation)")
    args = ap.parse_args()
    interactive = sys.stdin.isatty() and not args.no_menu
    designs = choose_language_and_design(args, interactive)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    data = load_data(args, interactive, script_dir, pick_years=True)
    acts, years, targets, avatar = data.acts, data.years, data.targets, data.avatar
    written = []

    geo = Geocoder(os.path.join(script_dir, ".recap_geocache.json"), enabled=not args.offline,
                   limit=args.geocode_limit)
    css_tag, js_tag = leaflet_tags(os.path.join(script_dir, ".recap_cache"), offline=args.offline)
    out_dir = os.path.dirname(os.path.abspath(args.out)) if args.out and len(targets) == 1 and len(designs) == 1 else script_dir
    global DESIGN
    for year in targets:
        report = build_report(acts, year, geo, args)
        report["meta"]["lang"] = LANG
        if LANG == "en":
            report = en_report(report)
        report["meta"]["avatar"] = avatar
        for dz in designs:
            DESIGN = DESIGNS[dz]
            siblings = {}
            for y in years:
                fn = out_name(y)
                if y in targets or os.path.exists(os.path.join(out_dir, fn)):
                    siblings[str(y)] = fn
            report["meta"]["siblings"] = siblings
            payload = json.dumps(report, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
            html = HTML_TEMPLATE.replace("__TITLE__", "%s · %s %d" % (report["meta"]["name"], "Year in Review" if LANG == "en" else "Jahresrückblick", year))
            if LANG == "en":
                html = en_html(html, js_segments)
            cfg = dict(DESIGN.get("config") or {}, name=DESIGN.get("name") or "classic")
            html = html.replace("<!--__DESIGN_HEAD__-->", DESIGN.get("head", "")).replace("/*__DESIGN_CSS__*/", DESIGN.get("css", ""))
            html = html.replace("__DESIGN_CFG__", json.dumps(cfg, ensure_ascii=False)).replace("<!--__DESIGN_JS__-->", DESIGN.get("js", ""))
            html = html.replace("__LEAFLET_CSS__", css_tag).replace("__LEAFLET_JS__", js_tag).replace("__DATA__", payload)
            out = args.out if (args.out and len(targets) == 1 and len(designs) == 1) else os.path.join(out_dir, out_name(year))
            with open(out, "w", encoding="utf-8") as f:
                f.write(html)
            written.append(out)
        T = report["totals"]
        print(L("\n🎉 Jahresrückblick %d für %s", "\n🎉 Year in review %d for %s") % (year, report["meta"]["name"]))
        print(L("   %s Aktivitäten · %s h · %s km · %s Hm", "   %s activities · %s h · %s km · %s m elevation") % (T["count"], fnum(T["hours"], 1), fnum(T["km"]), fnum(T["ascent"])))
        print(L("   Wettkämpfe: %d · Meilensteine: %d · Orte: %d · Vergleichsjahre: %d", "   Races: %d · Milestones: %d · Places: %d · Comparison years: %d") % (
            len(report["races"]), len(report["milestones"]) + len(report["milestonesMore"]), len(report["places"]),
            len(report["history"]) - 1))
        for out in written[-len(designs):]:
            print(L("💾 Gespeichert: %s (%s KB)", "💾 Saved: %s (%s KB)") % (out, fnum(os.path.getsize(out) / 1024)))
        miss = [lab for key, lab in (("feel", L("Gefühl & RPE", "Feel & RPE")), ("gear", L("Material", "Gear")), ("wellness", L("Erholung & Körper", "Recovery & body")))
                if not (report.get(key) and (report[key].get("cards") if key == "wellness" else True))]
        if not report.get("races"):
            miss.append(L("Wettkämpfe", "Races"))
        if miss:
            print(L("   ℹ️  Ohne Daten (daher ausgeblendet): %s – benötigt den intervals.icu-API-Key bzw. Einträge dort.",
                    "   ℹ️  No data (so hidden): %s – needs the intervals.icu API key or entries there.") % ", ".join(miss))
    if len(years) > 1 and not args.all_years:
        print(L("\nℹ️  Andere Jahre: beim Start ein anderes Jahr wählen oder --year <JAHR> bzw. --all-years",
                "\nℹ️  Other years: pick another year at the start, or use --year <YEAR> / --all-years"))
    if not args.no_open and written:
        open_in_browser([written[-1]])


# Minimaler JS-Lexer: trennt Code von String-/Template-Literal-Text (für die Übersetzung)
def js_segments(js):
    """Liefert (is_text, chunk) – Text = Inhalt von String-/Template-Literalen (ohne ${...})."""
    out=[];i=0;n=len(js);buf=[];stack=[]  # stack: 'tpl' or 'expr' with brace depth
    def flush(kind):
        nonlocal buf
        if buf: out.append((kind,''.join(buf)));buf=[]
    mode='code';depth=0;q=None
    while i<n:
        c=js[i]
        if mode=='code':
            if c in '\'"':
                flush(False);out.append((False,c));mode='str';q=c;i+=1;continue
            if c=='`':
                flush(False);out.append((False,c));stack.append(('code',depth));mode='tpl';i+=1;continue
            if c=='/' and i+1<n and js[i+1]=='/':
                j=js.find('\n',i);j=n if j<0 else j;buf.append(js[i:j]);i=j;continue
            if c=='/' and i+1<n and js[i+1]=='*':
                j=js.find('*/',i)+2;buf.append(js[i:j]);i=j;continue
            if c=='/' :
                # Regex-Literal heuristisch: nach ( , = : [ ! & | ? { } ; return
                k=len(''.join(buf).rstrip()) if buf else 0
                prev=(''.join(buf).rstrip()[-1:] if buf else (out[-1][1].rstrip()[-1:] if out else ''))
                if prev in '(,=:[!&|?{};' or prev=='':
                    j=i+1;cls=False
                    while j<n:
                        if js[j]=='\\':j+=2;continue
                        if js[j]=='[':cls=True
                        elif js[j]==']':cls=False
                        elif js[j]=='/' and not cls:break
                        j+=1
                    j+=1
                    while j<n and js[j].isalpha():j+=1
                    buf.append(js[i:j]);i=j;continue
            if c=='{':depth+=1
            if c=='}':
                if stack and stack[-1][0]=='expr' and depth==stack[-1][1]:
                    buf.append(c);flush(False);stack.pop();mode='tpl';i+=1;continue
                depth-=1
            buf.append(c);i+=1;continue
        if mode=='str':
            if c=='\\':buf.append(js[i:i+2]);i+=2;continue
            if c==q:flush(True);out.append((False,c));mode='code';i+=1;continue
            buf.append(c);i+=1;continue
        if mode=='tpl':
            if c=='\\':buf.append(js[i:i+2]);i+=2;continue
            if c=='`':flush(True);out.append((False,c));st=stack.pop();mode='code';depth=st[1];i+=1;continue
            if c=='$' and i+1<n and js[i+1]=='{':
                flush(True);buf.append('${');stack.append(('expr',depth));depth+=0;mode='code';i+=2;continue
            buf.append(c);i+=1;continue
    flush(mode!='code')
    return out


# --------------------------------------------------------------------------------------
# Englische Übersetzung (--lang en)
# --------------------------------------------------------------------------------------

EN_JS = {
    "Am": "On", "am": "on", "Di": "Tu", "Do": "Th", "Mi": "We", "So": "Su", "Dez": "Dec", "Mai": "May", "Mär": "Mar",
    "Okt": "Oct", "Hm.": "m.", "Hm": "m", "Ort": "Place", "Rad": "Bike", "Uhr": "", ":00 Uhr": ":00", "auf": "over",
    "aus": "from", "die": "the", "von": "of", "oft": "often", "seit": "since", "mehr": "more", "Alle": "All",
    "Herz": "Heart", "Hm ·": "m ·", "Juli": "July", "Juni": "June", "Land": "country", "Min.": "min", "März": "March",
    "Orte": "places", "Pass": "pass", "Sek.": "sec", "Tage": "days", "Ziel": "Finish", "Ø HF": "Avg HR", "(Form": "(form",
    "Datum": "Date", "Dauer": "Duration", "Deine": "Your", "Frage": "Question", "Heute": "Today", "Jahre": "years",
    "Karte": "Card", "Motiv": "Layout", "Pässe": "passes", "Tempo": "Pace", "neu ✨": "new ✨", "Arbeit": "Work",
    "Gefühl": "Feel", "Gipfel": "peaks", "Januar": "January", "Laufen": "Running", "Monate": "Months", "Runden": "Laps",
    "Teilen": "Share", "Wochen": "weeks", "anders": "counted", "selten": "rarely", "warten": "await", "Hm · Ø": "m · avg",
    "km · Ø": "km · avg", "Ø Puls": "Avg HR", "Ø RPE:": "Avg RPE:", "60 Min.": "60 min", "Das war": "That was",
    "Distanz": "Distance", "Du bist": "You are", "Februar": "February", "Gesamt:": "Total:", "Ländern": "countries",
    "Oktober": "October", "Rekorde": "Records", "Stunden": "Hours", "gefühlt": "", "· Ø RPE": "· avg RPE",
    "× Start": "× start", "🌍 Alles": "🌍 Everything", "Das sind": "That is", "Dezember": "December", "Erholung": "Recovery",
    "Farbwelt": "Colours", "Kalender": "Calendar", "Material": "Gear", "Rhythmus": "Rhythm", "Seit dem": "Since",
    "Starts ·": "starts ·", "Tage bis": "days until", "Weiter ↓": "Next ↓", "gemacht.": ".", "km bei „": "km on “",
    "Ø Kadenz": "Avg cadence", "🌑 Dunkel": "🌑 Dark", "📈 Monate": "📈 Months", "📤 Teilen": "📤 Share",
    "🚩 Gipfel": "🚩 Summit", "Bestwerte": "Bests", "Einheiten": "sessions", "Hausrunde": "Home loop",
    "In Zahlen": "In numbers", "Kilometer": "Kilometres", "Max. Puls": "Max HR", "Mein Jahr": "My year",
    "SPORT-MIX": "SPORT MIX", "Schwimmen": "Swimming", "Stunden ·": "hours ·", "Top-Speed": "Top speed",
    "Vergleich": "Comparison", "Wettkampf": "Race", "dein Jahr": "your year", "erreicht.": "reached.",
    "gerechnet": "differently", "langsamer": "slower", "läufst du": "you have been running", "schneller": "faster",
    "⏳ läuft …": "⏳ playing …", "❤️ Körper": "❤️ Body", "🥇 Rekorde": "🥇 Records", "-Distanz (": " distance (",
    "/10 · aber": "/10 · but", "Bestzeiten": "Best times", "Gesamtzeit": "Elapsed time", "Höhenmeter": "metres climbed",
    "Kennzahlen": "Stats", "Quiz-Score": "Quiz score", "Sportarten": "Sports", "Tages-Load": "Daily load",
    "Temperatur": "Temperature", "Und jetzt:": "And now:", "Wettkämpfe": "Races", "erklommen.": ".",
    "erkundet ·": "explored ·", "in Zahlen.": "in numbers.", "km Rad und": "km bike and", "km gesamt)": "km total)",
    "umdrehen ↻": "flip ↻", "· Ermüdung": "· Fatigue", "Ø Leistung": "Avg power", "↑ Von vorn": "↑ Restart",
    "⚙️ Technik": "⚙️ Tech", "⛰️ Bergauf": "⛰️ Uphill", "🎉 Richtig!": "🎉 Correct!", "🏆 Top-Tour": "🏆 Top ride",
    "(bis heute)": "(year to date)", ") erreichte": ") reached", "Aktive Tage": "Active days", "Aktivitäten": "Activities",
    "Einheiten ·": "sessions ·", "Erstellt am": "Created on", "Fortschritt": "Progress", "Herzschläge": "Heartbeats",
    "Höhenprofil": "Elevation profile", "Langdistanz": "long distance", "Power-Kurve": "power curve",
    "Quadrat 1:1": "Square 1:1", "Startzeiten": "Start times", "Wettkampf ·": "Race ·", "jedem Sport": "every sport",
    "Ø pro Woche": "Avg per week", "Überstunden": "overtime", "✨ Enthüllen": "✨ Reveal", "🍩 Sport-Mix": "🍩 Sport mix",
    "🏁 Wettkampf": "🏁 Race", "🏆 Bestzeit:": "🏆 Best time:", "📊 Übersicht": "📊 Overview", "🛰️ Satellit": "🛰️ Satellite",
    "🤔 Quiz-Time": "🤔 Quiz time", "Dauerbrenner": "evergreens", "Deine Spuren": "Your tracks",
    "Herz & Zonen": "Heart & zones", "Kilokalorien": "Kilocalories", "Los geht's ↓": "Let's go ↓",
    "Meilensteine": "Milestones", "Neues Revier": "New territory", "Neues gewagt": "New ventures",
    "Trampelpfade": "beaten paths", "Wochen aktiv": "weeks active", "aktive Tage.": "active days.",
    "ausgemustert": "retired", "im Vergleich": "compared", "nie vergisst": "never forget", "scrollen · ↓": "scroll · ↓",
    "starkes Jahr": "strong year", "· Ruhepuls ~": "· resting HR ~", "× gespielt ·": "× played ·",
    "× · erstmals": "× · first", "🌍 Vergleiche": "🌍 Comparisons", "🏆 TOP-TOUR ·": "🏆 TOP RIDE ·",
    "💪 Bester Tag": "💪 Best day", "Danke für ein": "Thanks for a", "Dein Herz hat": "Your heart worked",
    "Dein Rhythmus": "Your rhythm", "FIT-Dateien (": "FIT files (", "Längste Serie": "Longest streak",
    "Längster Lauf": "Longest run", "Max. Leistung": "Max power", "Neues getraut": "tried new things",
    "Tage erfasst)": "days logged)", "Treppenstufen": "stair steps", "km Schwimmen,": "km swim,", "· hinterlegt:": "· set:",
    "🏃 Erster Lauf": "🏃 First run", "Dein Sport-Mix": "Your sport mix", "Everest-Faktor": "Everest factor",
    "Höchster Punkt": "Highest point", "Kalorien (ca.)": "Calories (est.)", "Persönlichkeit": "Personality",
    "Pässe & Gipfel": "Passes & peaks", "Stunden Schlaf": "hours of sleep", "Verglichen mit": "Compared with",
    "Ø Anstrengung:": "Avg effort:", "🎨 Share-Studio": "🎨 Share studio", "🏆 Meilensteine": "🏆 Milestones",
    "🏠 Heimatrevier": "🏠 Home turf", "Alle umdrehen ↻": "Flip all ↻", "Dein Jahr – mal": "Your year,",
    "Gefühl: stark ·": "Feel: strong ·", "Intensität (IF)": "Intensity (IF)", "Jeder Tag zählt": "Every day counts",
    "Lieblingstouren": "Favourite rides", "Längste Einheit": "Longest session", "Längste Pause ·": "Longest break ·",
    "Längste Serie ·": "Longest streak ·", "Monat für Monat": "Month by month", "STÄRKSTER MONAT": "STRONGEST MONTH",
    "am Stück aktiv.": "active in a row.", "größten Momente": "biggest moments", "· Bester Monat:": "· Best month:",
    "⏰ Zeit & Wetter": "⏰ Time & weather", "🎲 Nächster Fakt": "🎲 Next fact", "🏊 Ab ins Wasser": "🏊 Into the water",
    "🛰️ Meine Spuren": "🛰️ My tracks", "🧰 Dein Material": "🧰 Your gear", "% davon indoor 🏠": "% of it indoors 🏠",
    "Alle Aktivitäten": "All activities", "Außerdem in dir:": "Also in you:", "Deine Top-Touren": "Your top rides",
    "Formhöhepunkt am": "Peak form on", "Sport-Highlights": "Sport highlights", "Strecken-Heatmap": "Route heatmap",
    "Stunden Training": "Hours of training", "Weiteste Einheit": "Longest distance", "mit RPE bewertet": "rated with RPE",
    "▶ Jahr abspielen": "▶ Play the year", "✨ Persönlichkeit": "✨ Personality", "🗻 Höchster Punkt": "🗻 Highest point",
    "😅 Knapp daneben!": "😅 Close, but no!", "Am weitesten weg:": "Furthest away:", "Grenze verschoben": "Limit pushed",
    "Hier hast du dich": "Here you", "Längste Einheit ·": "Longest session ·", "STUNDEN PRO MONAT": "HOURS PER MONTH",
    "🏔️ Pässe & Gipfel": "🏔️ Passes & peaks", "📊 Jahresvergleich": "📊 Year comparison",
    "🔁 Deine Hausrunde": "🔁 Your home loop", "Bestzeit ansehen →": "View best time →",
    "Deine Fitness (CTL": "Your fitness (CTL", "Die Touren, die du": "The rides you", "Schritte im Alltag": "everyday steps",
    "Stärkste Woche (KW": "Strongest week (wk", "dieselbe Hausrunde": "same home loop",
    "mehr Kilometer als": "more kilometres than", "⚡ Leistung & Tempo": "⚡ Power & pace",
    "📈 Dein Fortschritt": "📈 Your progress", "(gleicher Zeitraum)": "(same period)",
    "Aktivitäts-Explorer": "Activity explorer", "Dein Jahr in Zahlen": "Your year in numbers",
    "Eiffeltürme (330 m)": "Eiffel Towers (330 m)", "Einheiten zusammen.": "sessions together.",
    "Vom ersten Lauf zur": "From the first run to the", "– Gipfel um Gipfel:": "– summit after summit:",
    "↻ Nochmal abspielen": "↻ Play again", "📸 PNG herunterladen": "📸 Download PNG",
    "🛌 Erholung & Körper": "🛌 Recovery & body", ", laut intervals.icu": ", per intervals.icu",
    "Dein größter Sprung:": "Your biggest leap:", "Export nicht möglich": "Export not possible",
    "Gestalte deine Karte": "Design your card", "Kumuliert übers Jahr": "Cumulative over the year",
    "Treuester Begleiter:": "Most loyal companion:", "🎧 Deine Top-Workouts": "🎧 Your top workouts",
    "🏆 Neuer Bestwert in:": "🏆 New best in:", "🏊 🚴 🏃 Nächstes Ziel:": "🏊 🚴 🏃 Next goal:",
    "Auf ein noch besseres": "Here's to an even better", "Dein bester Moment in": "Your best moment in",
    "Dein stärkster Monat:": "Your strongest month:", "Einheiten mit Gefühl,": "sessions with feel,",
    "Kacheln à 500 × 500 m": "tiles of 500 × 500 m", "MEIN JAHR IN BEWEGUNG": "MY YEAR IN MOTION",
    "Meistens hast du dich": "Mostly you felt", "Wo du unterwegs warst": "Where you went",
    "bpm im Training · Max": "bpm in training · max", "mit GPS aufgezeichnet": "recorded with GPS",
    "▶ Als Story abspielen": "▶ Play as story", "Ermüdung (ATL, 7 Tage)": "Fatigue (ATL, 7 days)",
    "Fitness (CTL, 42 Tage)": "Fitness (CTL, 42 days)", "bis zum gleichen Tag (": "up to the same day (",
    "– du hast abgeliefert.": "– you delivered.", "⚡ Leistungszonen (Rad)": "⚡ Power zones (bike)",
    "% weniger Kilometer als": "% fewer kilometres than", "⭐ Highlight je Sportart": "⭐ Highlight per sport",
    "% deiner Trainingszeit ·": "% of your training time ·", "Was für ein Typ bist du?": "What type are you?",
    "war deine Nummer&nbsp;1.": "was your number&nbsp;1.", "😵 Am härtesten empfunden": "😵 Felt hardest",
    "🛰️ Lade Satellitenbild …": "🛰️ Loading satellite image …", "🛰️ Satellit (ohne Namen)": "🛰️ Satellite (no labels)",
    "Fitness · Ermüdung · Form": "Fitness · Fatigue · Form", "Herzschläge beim Training": "heartbeats while training",
    "Minuten pro aktivem Tag ·": "minutes per active day ·", "– Zeit für neue Schuhe? 👀": "– time for new shoes? 👀",
    "Auf intervals.icu öffnen ↗": "Open on intervals.icu ↗", "Geschätzte FTP aus 20 min:": "Estimated FTP from 20 min:",
    "Trainingsstunden pro Monat": "Training hours per month", "🧗 Größter Anstieg am Stück": "🧗 Biggest continuous climb",
    "🧭 Raus aus der Komfortzone": "🧭 Out of the comfort zone", "Persönliche Jahresbestwerte": "Personal bests of the year",
    "Richtwert Laufschuh ~800 km": "Running shoe guideline ~800 km", "So hast du dich entwickelt.": "Here's how you developed.",
    "der Mount Everest (8.849 m)": "Mount Everest (8,849 m)", "💭 Wie es sich angefühlt hat": "💭 How it felt",
    "🧗 Größter Anstieg am Stück:": "🧗 Biggest continuous climb:", "100 % an der frischen Luft 🌳": "100 % outdoors 🌳",
    "Doppel-Tage mit 2+ Einheiten": "double days with 2+ sessions", "Rate mit, bevor wir auflösen!": "Guess along before we reveal!",
    "weitere Meilensteine anzeigen": "more milestones", "⛰️ Meiste Hm in einer Einheit": "⛰️ Most elevation in one session",
    "% deiner Einheiten startest du": "% of your sessions start", "Dein bestes Jahr bisher bleibt": "Your best year so far remains",
    "Deine Trainings-Persönlichkeit": "Your training personality", "MEINE TRAININGS-PERSÖNLICHKEIT": "MY TRAINING PERSONALITY",
    "– mehr als in jedem der letzten": "– more than in any of the last", "🤫 Gefühlt locker, objektiv hart": "🤫 Felt easy, objectively hard",
    "· Farbintensität = Training Load": "· colour intensity = training load",
    "Wochen mit allen drei Disziplinen": "weeks with all three disciplines",
    "km Laufen. So weit bist du schon:": "km run. Here's how far you've come:",
    "ziehst du regelmäßig deine Bahnen": "you've been swimming regularly",
    "– so weit bist du schon gekommen:": "– here's how far you've come:",
    "Punkte. Am frischesten warst du am": "points. You were freshest on",
    "% aller Tage seit dem 1. Januar · Ø": "% of all days since 1 January · avg",
    "). Fahr mit der Maus über die Kurve!": "). Hover over the curve!",
    "Ortsnamen nicht verfügbar (offline).": "Place names unavailable (offline).",
    "intervals.icu · Dein Jahresrückblick": "intervals.icu · Your year in review",
    "🏃 Lauf-Bestzeiten (beste Abschnitte)": "🏃 Running bests (best segments)",
    "Koppeltraining Rad + Lauf am selben Tag": "brick sessions (bike + run on the same day)",
    "Abgeglichen mit OpenStreetMap. Ganz oben:": "Matched with OpenStreetMap. Highest:",
    "Aus deinen Wellness-Daten in intervals.icu (": "From your intervals.icu wellness data (",
    "Klick auf einen Punkt, um die Einheit zu öffnen.": "Click a point to open the session.",
    "Tippe rechts = weiter, links = zurück · P = Pause": "Tap right = next, left = back · P = pause",
    "Startnummer dran, Puls hoch, alles gegeben. Hier warst du am Start:": "Bib on, heart rate up, all in. Here's where you lined up:",
    "Klick auf eine Route für Details – oder spiel dein Jahr Tour für Tour ab.": "Click a route for details – or replay your year ride by ride.",
    "% deiner Trainingszeit fällt aufs Wochenende. Durchschnittliche Startzeit:": "% of your training time falls on weekends. Average start time:",
    "Gewertet nach Länge, Höhenmetern und Anstrengung. Klick für Karte & Details.": "Ranked by length, elevation and effort. Click for map & details.",
    "Tiles © Esri, Maxar, Earthstar Geographics, HERE, Garmin, © OpenStreetMap-Mitwirkende": "Tiles © Esri, Maxar, Earthstar Geographics, HERE, Garmin, © OpenStreetMap contributors",
    "Die wichtigsten Meilensteine deines Jahres – auf der Zeitachse von Januar bis Dezember.": "The key milestones of your year – on a timeline from January to December.",
    "Jahresanfang vs. Jahresende – gewertet werden nur Monate mit mindestens zwei Einheiten.": "Start vs. end of year – only months with at least two sessions count.",
    ") · Satellitenbilder © Esri, Maxar, Earthstar Geographics · Ortsnamen © OpenStreetMap (Nominatim)": ") · Satellite imagery © Esri, Maxar, Earthstar Geographics · Place names © OpenStreetMap (Nominatim)",
    "GPS-Routen übereinander gelegt. Je heller eine Linie leuchtet, desto öfter warst du dort unterwegs.": "GPS routes layered. The brighter a line, the more often you were there.",
    "! Ein ganzes Jahr Schweiß, Kilometer und Glücksmomente – verpackt in Karten, Kurven und ein paar Quizfragen.": "! A whole year of sweat, kilometres and happy moments – wrapped in maps, curves and a few quiz questions.",
    "Keine Routine, sondern Ausreißer: Premieren, neue Reviere und Einheiten, die deine bisherige Bestmarke deutlich übertroffen haben.": "No routine, but outliers: firsts, new territory and sessions that clearly beat your previous best.",
    "de-DE": "en-GB", "Ab ins Wasser": "Into the water", "Premiere": "First", "Grenze verschoben": "Limit pushed",
}

EN_EXACT = {
    "Radfahren": "Cycling", "Laufen": "Running", "Schwimmen": "Swimming", "Kraft": "Strength",
    "Wandern & Gehen": "Hiking & walking", "Wintersport": "Winter sports", "Wassersport": "Water sports",
    "Sonstiges": "Other", "Stark": "Strong", "Gut": "Good", "Schlecht": "Poor", "Sehr schlecht": "Very poor",
    "Lauf-Pace": "Run pace", "Distanz pro Lauf": "Distance per run", "Schwimm-Pace": "Swim pace",
    "Distanz pro Einheit": "Distance per session", "Beste 20-min-Leistung": "Best 20-min power",
    "Distanz pro Ausfahrt": "Distance per ride", "Ruhepuls": "Resting HR", "Schlaf pro Nacht": "Sleep per night",
    "Gewicht": "Weight", "Ø RPE": "Avg RPE", "Halbmarathon": "Half marathon", "Saisonziel": "Season goal",
    "Z1 · Regeneration": "Z1 · Recovery", "Z2 · Grundlage": "Z2 · Endurance", "Z4 · Schwelle": "Z4 · Threshold",
    "Z1 · Aktive Erholung": "Z1 · Active recovery", "Z6 · Anaerob": "Z6 · Anaerobic", "Z7 · Neuromuskulär": "Z7 · Neuromuscular",
    "Virtuelle Welt": "Virtual world", "Längster Lauf": "Longest run", "Längste Einheit": "Longest session", "Top-Speed": "Top speed", "Höchster Punkt": "Highest point", "Dein Highlight": "Your highlight", "Athlet:in": "Athlete",
    "morgens": "in the morning", "mittags": "at midday", "nachmittags": "in the afternoon", "abends": "in the evening",
    "nachts": "at night", "🌅 Morgens": "🌅 Morning", "🥪 Mittags": "🥪 Midday", "☀️ Nachmittags": "☀️ Afternoon",
    "🌆 Abends": "🌆 Evening", "🦉 Nachts": "🦉 Night",
}

EN_PATTERNS = [
    (r"^(.+) km gesamt$", r"\1 km total"), (r"^(.+) Stunden Training$", r"\1 hours of training"),
    (r"^8\.849 Höhenmeter – einmal auf den Mount Everest!$", "8,849 m climbed – once up Mount Everest!"),
    (r"^(.+) Höhenmeter$", r"\1 m climbed"), (r"^365\. Aktivität – rechnerisch eine pro Tag!$", "365th activity – one a day on average!"),
    (r"^(\d+)\. Aktivität$", r"Activity #\1"), (r"^(.+) km auf dem Rad$", r"\1 km on the bike"),
    (r"^Marathon-Distanz gelaufen \(kumuliert\)$", "Marathon distance run (cumulative)"),
    (r"^(.+) km gelaufen$", r"\1 km run"), (r"^(.+) km geschwommen$", r"\1 km swum"),
    (r"^Erste (\d+)-km-Ausfahrt$", r"First \1 km ride"), (r"^Erster (\d+)-km-Lauf$", r"First \1 km run"),
    (r"^Erster Halbmarathon$", "First half marathon"), (r"^Erster Marathon$", "First marathon"),
    (r"^Erster Kilometer am Stück geschwommen$", "First continuous kilometre swum"), (r"^Erste 3 km Schwimmen$", "First 3 km swim"),
    (r"^Erstmals (\d)\.000 Hm in einer Einheit$", r"First \1,000 m climb in one session"),
    (r"^Erste Einheit über (\d) Stunden$", r"First session over \1 hours"), (r"^Erster Wettkampf des Jahres$", "First race of the year"),
    (r"^mit „(.+)“$", r"with „\1“"), (r"^(\d+) Tage Streak$", r"\1-day streak"),
    (r"^Längste Serie: (.+) – (.+)$", r"Longest streak: \1 – \2"),
    (r"^Weiteste Radfahrt$", "Longest ride"), (r"^Längste Schwimmeinheit$", "Longest swim"), (r"^Längste Wanderung$", "Longest hike"),
    (r"^Meiste Höhenmeter$", "Most elevation"), (r"^Höchster Training Load$", "Highest training load"),
    (r"^Höchste Normalized Power$", "Highest normalized power"), (r"^Höchster Puls$", "Highest heart rate"),
    (r"^Schnellster Rad-Schnitt \(≥ 30 km\)$", "Fastest ride average (≥ 30 km)"),
    (r"^Schnellste Lauf-Pace \(≥ 5 km\)$", "Fastest run pace (≥ 5 km)"), (r"^Längster Anstieg am Stück$", "Longest continuous climb"),
    (r"^Größter Kalorienverbrauch$", "Most calories"), (r"^(.+) m ü\. NN$", r"\1 m a.s.l."),
    (r"^(.+) km mit Ø (.+) % – (.+)$", r"\1 km at avg \2 % – \3"),
    (r"^Bei ca\. 90 ml pro Schlag hat dein Herz im Training (.+) Badewannen \(150 l\) Blut durch den Körper gejagt\.$",
     r"At ~90 ml per beat your heart pumped \1 bathtubs (150 l) of blood through your body while training."),
    (r"^Rund 0,8 Liter pro Trainingsstunde – das sind (.+) große Wasserflaschen \(1,5 l\) 💧\.$",
     r"About 0.8 litres per training hour – that's \1 large water bottles (1.5 l) 💧."),
    (r"^Deine Pedale haben sich (.+) Mal gedreht – im Schnitt (.+) pro Ausfahrt\.$", r"Your pedals turned \1 times – \2 per ride on average."),
    (r"^Das sind ca\. (.+) Schritte pro Laufkilometer\.$", r"That's about \1 steps per running kilometre."),
    (r"^(.+) km – du hast den Äquator mehr als einmal umrundet!$", r"\1 km – you've circled the equator more than once!"),
    (r"^(.+) km – noch (.+) km bis einmal um den Äquator\.$", r"\1 km – \2 km to go for a full lap of the equator."),
    (r"^Bei diesem Tempo bist du in (.+) Jahren am Mond\.$", r"At this rate you'll reach the Moon in \1 years."),
    (r"^Alle deine Kilometer zusammen ergeben so viele Marathons\.$", "All your kilometres add up to this many marathons."),
    (r"^(.+) Rad-km – die Tour hat ca\. 3\.400 km in 21 Etappen\.$", r"\1 bike km – the Tour covers about 3,400 km in 21 stages."),
    (r"^(.+) m im Wasser – (.+) % einer Durchquerung des Ärmelkanals \(34 km\)\.$", r"\1 m in the water – \2 % of an English Channel crossing (34 km)."),
    (r"^So viel CO₂ hätte ein Auto auf deinen (.+) Outdoor-Kilometern ausgestoßen\.$", r"That's the CO₂ a car would have emitted over your \1 outdoor kilometres."),
    (r"^Ampeln, Kaffee, Fotostopps: so lange stand deine Uhr auf Pause\.$", "Traffic lights, coffee, photo stops: your watch was paused this long."),
    (r"^So oft hättest du die komplette Trilogie in deiner Trainingszeit schauen können\.$", "That's how often you could have watched the whole trilogy in your training time."),
    (r"^So viele 8,5-Stunden-Flüge über den Atlantik passen in deine Trainingszeit\.$", "That many 8.5-hour flights across the Atlantic fit into your training time."),
    (r"^(.+) % deiner Trainingszeit warst du draußen unterwegs\.$", r"\1 % of your training time was spent outside."),
    (r"^So oft hast du die Woche direkt mit Sport begonnen\.$", "That's how often you started the week with exercise."),
    (r"^(\d\d:\d\d) Uhr$", r"\1"), (r"^„(.+?)“ am (.+) \(Tiefstwert (.+) °C\)\.$", r"„\1“ on \2 (low of \3 °C)."),
    (r"^„(.+?)“ am (.+) \(bis (.+) °C\)\.$", r"„\1“ on \2 (up to \3 °C)."), (r"^„(.+?)“ am (.+)\.$", r"„\1“ on \2."),
    (r"^Schneller als (.+) – bei „(.+?)“\.$", r"Faster than \1 – on „\2“."), (r"^bei „(.+?)“\.$", r"on „\1“."),
    (r"^(.+) kJ mechanische Arbeit hast du in die Pedale gedrückt – genug, um (.+) Liter Wasser zum Kochen zu bringen\.$",
     r"You pushed \1 kJ of mechanical work into the pedals – enough to boil \2 litres of water."),
    (r"^Unterwegs in: (.+)\.$", r"Riding in: \1."),
    (r"^So oft hast du die Lap-Taste gedrückt \(bzw\. dein Workout für dich\)\.$", "That's how often you hit the lap button (or your workout did it for you)."),
    (r"^Schwimmen, Radfahren, Laufen – du kannst einfach alles\. Wechselzone ist dein zweites Zuhause\.$", "Swim, bike, run – you can do it all. Transition is your second home."),
    (r"^Kein Sport ist vor dir sicher\. Abwechslung ist dein Trainingsprinzip\.$", "No sport is safe from you. Variety is your training principle."),
    (r"^Flach\? Kennst du nicht\. Mit (.+) Hm pro km suchst du jeden Anstieg\.$", r"Flat? Never heard of it. With \1 m per km you hunt every climb."),
    (r"^(.+) % deiner Radstunden fanden in virtuellen Welten statt\. Ride On! 👍$", r"\1 % of your riding hours happened in virtual worlds. Ride On! 👍"),
    (r"^Ø IF (.+) – locker ist für dich ein Fremdwort\.$", r"Avg IF \1 – easy is not in your vocabulary."),
    (r"^In (.+) % aller Wochen aktiv\. Konstanz ist deine Superkraft\.$", r"Active in \1 % of all weeks. Consistency is your superpower."),
    (r"^Das Rad ist dein Zuhause – (.+) km sprechen für sich\.$", r"The bike is your home – \1 km speak for themselves."),
    (r"^Laufschuhe an, Kopf aus\. (.+) km zu Fuß!$", r"Shoes on, mind off. \1 km on foot!"),
    (r"^Chlor ist dein Parfüm – (.+) km geschwommen\.$", r"Chlorine is your perfume – \1 km swum."),
    (r"^Hanteln statt Kilometer – (.+) Kraft-Einheiten\.$", r"Dumbbells instead of kilometres – \1 strength sessions."),
    (r"^Immer auf Achse – (.+) km zu Fuß unterwegs\.$", r"Always on the move – \1 km on foot."),
    (r"^Gleichmäßig, ausdauernd, unaufhaltsam\. Du läufst und läufst und läufst\.$", "Steady, enduring, unstoppable. You just keep going and going."),
    (r"^Wie viele Kilometer hast du (\d+) zurückgelegt\?$", r"How many kilometres did you cover in \1?"),
    (r"^Es waren (.+) km – (.+) % einer Erdumrundung 🌍 Am meisten Strecke an einem Stück:$", r"It was \1 km – \2 % of a lap around the Earth 🌍 Most distance in one go:"),
    (r"^Wie viele Höhenmeter hast du (\d+) gesammelt\?$", r"How much elevation did you gain in \1?"),
    (r"^Genau (.+) Hm – das ist (.+)× der Mount Everest! 🏔️ Die meisten davon hier:$", r"Exactly \1 m – that's \2× Mount Everest! 🏔️ Most of it here:"),
    (r"^Welche Sportart hast du am meisten betrieben \(nach Zeit\)\?$", "Which sport did you do most (by time)?"),
    (r"^(.+) – (.+) % deiner Trainingszeit \((.+)\)\. Dein Highlight darin:$", r"\1 – \2 % of your training time (\3). Your highlight:"),
    (r"^Was war dein stärkster Monat\?$", "What was your strongest month?"),
    (r"^(.+)! (.+) Stunden, (.+) Einheiten, (.+) TSS\. Das Highlight des Monats:$", r"\1! \2 hours, \3 sessions, \4 TSS. Highlight of the month:"),
    (r"^Wie viele Tage am Stück warst du maximal aktiv\?$", "What was your longest streak of active days?"),
    (r"^(\d+) Tage$", r"\1 days"), (r"^(\d+) Tage in Folge \((.+) – (.+)\)! 🔗$", r"\1 days in a row (\2 – \3)! 🔗"),
    (r"^Zu welcher Tageszeit warst du am häufigsten aktiv\?$", "At what time of day were you most often active?"),
    (r"^Du bist (.+?) (.+) – (.+) % deiner Einheiten starteten (.+)\.$", r"You're \1 \2 – \3 % of your sessions started \4."),
    (r"^Wie lange dauerte deine längste Einheit\?$", "How long was your longest session?"),
    (r"^(.+) – das war diese Einheit:$", r"\1 – this was the session:"),
    (r"^Von wo bist du am häufigsten gestartet\?$", "Where did you start from most often?"),
    (r"^(.+) – (\d+) Starts\. Deine Home-Base! 🏠 Die größte Tour von dort:$", r"\1 – \2 starts. Your home base! 🏠 The biggest ride from there:"),
    (r"^Wie schnell warst du maximal unterwegs\?$", "What was your top speed?"),
    (r"^(.+) km/h 💨 – erreicht bei:$", r"\1 km/h 💨 – reached on:"),
    (r"^Wie oft hat dein Herz beim Training geschlagen\?$", "How many times did your heart beat while training?"),
    (r"^(.+) Schläge – rund (.+) pro Trainingsminute ❤️ Die meisten in einer Einheit:$", r"\1 beats – about \2 per training minute ❤️ Most in one session:"),
    (r"^(.+) Schläge$", r"\1 beats"),
    (r"^Zum ersten Mal: (.+)$", r"First time: \1"), (r"^Eine ganz neue Sportart in deinem Repertoire\.$", "A brand-new sport in your repertoire."),
    (r"^Raus aus der Komfortzone – neues Terrain für dich\.$", "Out of the comfort zone – new terrain for you."),
    (r"^(.+) % weiter als je zuvor \(bisher max\. (.+)\)\.$", r"\1 % farther than ever before (previous max \2)."),
    (r"^(.+) % länger als je zuvor \(bisher max\. (.+)\)\.$", r"\1 % longer than ever before (previous max \2)."),
    (r"^(.+) % mehr Höhenmeter als je zuvor \(bisher max\. (.+)\)\.$", r"\1 % more elevation than ever before (previous max \2)."),
    (r"^Neues Revier: (.+)$", r"New territory: \1"), (r"^(.+) km von allen bisherigen Startorten entfernt(.*)\.$", r"\1 km from all previous start points\2."),
    (r"^(.+) Hm$", r"\1 m"),
]

EN_WORDS = [
    ("Erstes Freiwasserschwimmen", "First open-water swim"), ("Erster Traillauf", "First trail run"), ("Erste Gravel-Tour", "First gravel ride"),
    ("Erste MTB-Tour", "First MTB ride"), ("Erstes Cyclocross", "First cyclocross"), ("Erstes Bahntraining", "First track session"),
    ("Erste Skitour", "First ski tour"), ("Erstes Skating", "First skate skiing"), ("Erster Pistentag", "First day on the slopes"),
    ("Erstes Klettern", "First climbing session"), ("Erstes Bouldern", "First bouldering"), ("unbekanntes Terrain", "unknown terrain"),
    ("meiste Höhenmeter", "most elevation"), ("Meiste Höhenmeter", "Most elevation"), ("Einheit", "session"),
    ("Weiteste", "Farthest"), ("weiteste", "farthest"), ("Längste", "Longest"), ("längste", "longest"), ("Härteste", "Hardest"),
    ("härteste", "hardest"), ("Mittagspausen-Athlet:in", "Lunch-Break Athlete"), ("Nachmittags-Genießer:in", "Afternoon Enjoyer"),
    ("Feierabend-Held:in", "After-Work Hero"), ("Frühaufsteher:in", "Early Bird"), ("Nachteule", "Night Owl"),
    ("Kälteresistent", "Cold-proof"), ("Gewohnheitstier", "Creature of Habit"), ("Wochenend-Krieger:in", "Weekend Warrior"),
    ("Doppel-Einheiten-Fan", "Double-Session Fan"), ("Zwift-Pendler:in", "Zwift Commuter"), ("Wettkampftyp", "Racer"),
    ("Höhenmeter-Sammler:in", "Elevation Collector"), ("Viel-Trainierer:in", "High-Volume Trainer"),
    ("Der Triathlet", "The Triathlete"), ("Der Allrounder", "The All-Rounder"), ("Die Bergziege", "The Mountain Goat"),
    ("Der Pixel-Pedaleur", "The Pixel Pedaller"), ("Der Intensitäts-Junkie", "The Intensity Junkie"), ("Die Maschine", "The Machine"),
    ("Der Kilometerfresser", "The Kilometre Muncher"), ("Der Lauf-Junkie", "The Running Junkie"), ("Der Wassermann", "The Water Baby"),
    ("Der Eisen-Bieger", "The Iron Bender"), ("Der Gipfelstürmer", "The Summit Seeker"), ("Der Diesel", "The Diesel"),
    ("Blut gepumpt", "blood pumped"), ("Schweiß (geschätzt)", "sweat (estimated)"), ("Kurbelumdrehungen", "pedal strokes"),
    ("Laufschritte", "running steps"), ("um die Erde", "around the Earth"), ("der Erdumrundung", "of a lap around the Earth"),
    ("der Strecke zum Mond", "of the way to the Moon"), ("Marathon-Distanz", "marathon distances"), ("der Tour de France", "of the Tour de France"),
    ("Bahnen à 25 m", "25 m lengths"), ("CO₂ (Auto-Vergleich)", "CO₂ (vs. driving)"), ("Pausenzeit", "paused time"),
    ("Herr der Ringe (Extended)", "Lord of the Rings (Extended)"), ("Transatlantikflüge", "transatlantic flights"),
    ("an der frischen Luft", "outdoors"), ("Montags-Motivation", "Monday motivation"), ("frühester Start", "earliest start"),
    ("spätestes Ende", "latest finish"), ("kälteste Einheit", "coldest session"), ("heißeste Einheit", "hottest session"),
    ("Spitzengeschwindigkeit", "top speed"), ("Smartphone-Akkus", "smartphone charges"), ("virtuelle Kilometer", "virtual kilometres"),
    ("Runden & Intervalle", "laps & intervals"), ("eine Hauskatze im Sprint", "a sprinting house cat"),
    ("innerorts erlaubt", "the urban speed limit"), ("ein galoppierendes Rennpferd", "a galloping racehorse"), ("ein Windhund", "a greyhound"),
    ("Radfahren", "Cycling"), ("Laufen", "Running"), ("Schwimmen", "Swimming"), ("Wandern & Gehen", "Hiking & walking"),
    ("Wintersport", "Winter sports"), ("Wassersport", "Water sports"), ("Sonstiges", "Other"), ("Kraft", "Strength"),
    ("Januar", "January"), ("Februar", "February"), ("März", "March"), ("Mai", "May"), ("Juni", "June"), ("Juli", "July"),
    ("Oktober", "October"), ("Dezember", "December"), ("Montag", "Monday"), ("Dienstag", "Tuesday"), ("Mittwoch", "Wednesday"),
    ("Donnerstag", "Thursday"), ("Freitag", "Friday"), ("Samstag", "Saturday"), ("Sonntag", "Sunday"),
    ("morgens", "in the morning"), ("nachmittags", "in the afternoon"), ("mittags", "at midday"), ("abends", "in the evening"), ("nachts", "at night"),
]

EN_SKIP_KEYS = {"name", "place", "dest", "region", "url", "id", "ids", "date", "time", "sub", "sport", "g", "cc", "flag", "k",
                "kind", "first", "last", "start", "hl", "rep", "fastest", "best", "hardest", "sneaky", "athlete", "generated",
                "siblings", "hide", "race", "unit", "emoji", "color", "d", "world", "pt", "home_place", "lang", "c", "src"}
_EN_WORD_RE = None


def en_text(s):
    global _EN_WORD_RE
    if not s or not isinstance(s, str):
        return s
    if s in EN_EXACT:
        return EN_EXACT[s]
    masks = []

    def mask(m):
        masks.append(m.group(1))
        return "„\x00%d\x00“" % (len(masks) - 1)
    s = re.sub(r"„(.+?)“", mask, s)
    for pat, rp in EN_PATTERNS:
        s2 = re.sub(pat, rp, s)
        if s2 != s:
            s = s2
            break
    if _EN_WORD_RE is None:
        words = sorted(EN_WORDS, key=lambda w: -len(w[0]))
        _EN_WORD_RE = (re.compile("|".join(r"(?<![\wäöüÄÖÜß])%s(?![\wäöüÄÖÜß])" % re.escape(w) for w, _ in words)), dict(words))
    rx, mp = _EN_WORD_RE
    s = rx.sub(lambda m: mp[m.group(0)], s)
    s = re.sub(r"\x00(\d+)\x00", lambda m: masks[int(m.group(1))], s)
    return re.sub(r"„(.*?)“", r"“\1”", s)


def en_report(obj, key=None):
    if isinstance(obj, dict):
        return {k: (v if k in EN_SKIP_KEYS and not isinstance(v, (dict, list)) else en_report(v, k)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [en_report(v, key) for v in obj]
    if isinstance(obj, str) and key not in EN_SKIP_KEYS:
        return en_text(obj)
    return obj


def en_html(html, jslex):
    """Übersetzt nur Textstellen (String-/Template-Literale) im App-Skript sowie wenige feste HTML-Texte."""
    keys = sorted(EN_JS, key=len, reverse=True)
    rx = re.compile("|".join(r"(?<![\wäöüÄÖÜß])%s(?![\wäöüÄÖÜß])" % re.escape(k) for k in keys))
    marker = "<script>\n(function(){"
    a = html.index(marker) + len("<script>\n")
    b = html.index("</script>", a)
    out, prev = [], ""
    for is_text, chunk in jslex(html[a:b]):
        if is_text:
            q = prev[-1:] if prev[-1:] in ("'", '"') else "`"
            esc_ = (lambda t: t.replace("'", "\\'")) if q == "'" else (lambda t: t.replace('"', '\\"')) if q == '"' else (lambda t: t.replace("`", "\\`"))
            chunk = rx.sub(lambda m: esc_(EN_JS[m.group(0)]), chunk)
        else:
            prev = chunk
        out.append(chunk)
    head = html[:a].replace('<html lang="de">', '<html lang="en">').replace('aria-label="Schließen"', 'aria-label="Close"')
    return head + "".join(out) + html[b:]


# --------------------------------------------------------------------------------------
# Design-Varianten (--design classic|aurora|editorial|bold|all)
# --------------------------------------------------------------------------------------

_AURORA_HEAD = """<link href="https://fonts.googleapis.com/css2?family=Geist:wght@300..900&family=Geist+Mono:wght@400..700&display=swap" rel="stylesheet">"""

_AURORA_CSS = r"""
/* ===== Design: Aurora ===== */
@property --aa{syntax:'<angle>';inherits:false;initial-value:0deg}
:root{--display:'Geist','Inter Tight',system-ui,sans-serif;--mono:'Geist Mono',ui-monospace,monospace;--radius:26px;
  --muted:rgba(235,238,248,.58);--line:rgba(255,255,255,.085);--ease:cubic-bezier(.16,.84,.24,1)}
html{background:#030307}
body{font-family:'Geist',Inter,system-ui,sans-serif;letter-spacing:-.012em}
.slide .bg{background:radial-gradient(120% 75% at 50% 118%,color-mix(in oklab,var(--c2) 26%,#030307),#030307 62%)}
.slide .bg::after{opacity:.55;-webkit-mask-image:none;mask-image:none;background-size:auto;
  background-image:radial-gradient(1px 1px at 12% 22%,#fff8,transparent),radial-gradient(1px 1px at 33% 71%,#fff6,transparent),radial-gradient(1.4px 1.4px at 58% 18%,#fff9,transparent),
  radial-gradient(1px 1px at 76% 62%,#fff5,transparent),radial-gradient(1px 1px at 88% 30%,#fff7,transparent),radial-gradient(1.2px 1.2px at 45% 88%,#fff5,transparent),radial-gradient(1px 1px at 5% 80%,#fff6,transparent)}
.blob{border-radius:48% 52% 60% 40%/42% 38% 62% 58%;mix-blend-mode:screen;filter:blur(70px)}
.b1{width:125vmax;height:34vmax;top:-12vmax;left:-14vmax;opacity:.5;background:conic-gradient(from var(--aa),var(--c1),var(--c2),var(--c3),var(--c1));
  animation:auSpin 46s linear infinite,auWave1 21s ease-in-out infinite alternate}
.b2{width:95vmax;height:26vmax;bottom:-9vmax;right:-18vmax;opacity:.42;background:conic-gradient(from var(--aa),var(--c3),var(--c1),var(--c2),var(--c3));
  animation:auSpin 58s linear infinite reverse,auWave2 25s ease-in-out infinite alternate}
.b3{width:38vmax;height:38vmax;top:28%;left:36%;opacity:.12;background:radial-gradient(circle,var(--c3),transparent 65%);filter:blur(40px);animation:auPulse 9s ease-in-out infinite alternate}
@keyframes auSpin{to{--aa:360deg}}
@keyframes auWave1{0%{transform:rotate(-9deg) skewX(-14deg)}100%{transform:rotate(7deg) skewX(16deg) translateY(7vh)}}
@keyframes auWave2{0%{transform:rotate(8deg) skewX(12deg)}100%{transform:rotate(-6deg) skewX(-10deg) translateY(-6vh)}}
@keyframes auPulse{to{transform:scale(1.25);opacity:.2}}
.pt{background:#fff;box-shadow:0 0 6px #fff;opacity:.5}
.content{perspective:1600px}

/* Typo */
.kicker{font-family:var(--mono);font-weight:500;font-size:.7rem;letter-spacing:.16em;padding:7px 14px 7px 12px;border-radius:99px;
  border:1px solid rgba(255,255,255,.1);background:rgba(255,255,255,.035);backdrop-filter:blur(12px);color:rgba(255,255,255,.82)}
.kicker::before{width:6px;height:6px;border-radius:50%;background:var(--c3);box-shadow:0 0 12px var(--c3);opacity:1}
.big{font-weight:600;letter-spacing:-.05em;line-height:1.02}
.big .w{background:linear-gradient(180deg,#fff 30%,rgba(255,255,255,.62));-webkit-background-clip:text;background-clip:text;color:transparent}
.big .hl .w,.hl .w{background:linear-gradient(100deg,var(--c3),color-mix(in oklab,var(--c1) 70%,#fff),var(--c3));background-size:220% auto;
  -webkit-background-clip:text;background-clip:text;color:transparent;animation:shimmer 7s linear infinite}
.lead{color:var(--muted);font-weight:400;letter-spacing:-.01em}
.lead b{color:#fff;font-weight:600}
.mega{font-weight:700;letter-spacing:-.07em}
.mega span{background:linear-gradient(180deg,#fff 20%,color-mix(in oklab,var(--c3) 55%,#fff));-webkit-background-clip:text;background-clip:text;color:transparent;
  animation:auRise calc(1.6s*var(--tm)) var(--ease) both;animation-delay:calc(var(--i)*.16s*var(--tm) + .3s)}
@keyframes auRise{from{transform:translateY(.45em) rotateX(60deg);opacity:0;filter:blur(18px)}}
.big,.mid,.stat .num,.donut-center .num,.rec .v,.hnum,.persona h3{font-family:var(--display)}
.stat .num{font-weight:600;letter-spacing:-.055em;text-shadow:none;filter:drop-shadow(0 0 20px color-mix(in srgb,var(--c3) 30%,transparent))}
.floaters{display:none!important}
.stat .unit{font-family:var(--mono);font-weight:500;letter-spacing:.04em;font-size:.78rem}
.chart text,.ms-m,.date{font-family:var(--mono)}

/* Glas-Karten */
.card,.stat,.tablewrap{background:linear-gradient(155deg,rgba(255,255,255,.085),rgba(255,255,255,.018) 42%,rgba(255,255,255,.035));
  backdrop-filter:blur(26px) saturate(1.6);-webkit-backdrop-filter:blur(26px) saturate(1.6);border:1px solid rgba(255,255,255,.085);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.16),inset 0 -1px 0 rgba(255,255,255,.03),0 40px 90px -45px rgba(0,0,0,.95)}
.stat::before{opacity:.2;filter:blur(50px)}
.au-sheen{position:absolute;inset:0;border-radius:inherit;overflow:hidden;pointer-events:none;z-index:2}
.au-sheen::before{content:"";position:absolute;top:-10%;bottom:-10%;width:38%;left:-70%;transform:skewX(-20deg);
  background:linear-gradient(100deg,transparent,rgba(255,255,255,.18) 45%,rgba(255,255,255,.04) 60%,transparent)}
.in .au-sheen::before{animation:auSheen calc(1.5s*var(--tm)) var(--ease) forwards;animation-delay:calc(var(--d,0s) + .7s*var(--tm))}
@keyframes auSheen{to{left:140%}}

/* Bewegung: Tiefe statt Schieben */
.reveal{opacity:0;transform:translateY(64px) rotateX(16deg) scale(.95);transform-origin:50% 100%;filter:blur(14px)}
.pop{opacity:0;transform:scale(.6) translateZ(-120px);filter:blur(10px);transition:opacity calc(.9s*var(--tm)) var(--ease) var(--d,0s),transform calc(1.3s*var(--tm)) cubic-bezier(.3,1.35,.4,1) var(--d,0s),filter calc(1s*var(--tm)) var(--ease) var(--d,0s)}
.in .reveal,.in .pop{opacity:1;transform:none;filter:none}
.w{transform:translateY(105%) rotateX(-70deg);transform-origin:50% 100% -20px;filter:blur(6px);transition:transform calc(1.15s*var(--tm)) var(--ease) calc(var(--bd,0s) + var(--wi)*.085s*var(--tm)),filter calc(1s*var(--tm)) var(--ease) calc(var(--bd,0s) + var(--wi)*.085s*var(--tm))}
.in .w{transform:none;filter:none}
.bar{height:6px;background:rgba(255,255,255,.06)}
.bar i{box-shadow:0 0 14px color-mix(in srgb,var(--c3) 60%,transparent)}
.chart .ln{filter:drop-shadow(0 0 8px color-mix(in srgb,var(--c3) 55%,transparent))}

/* UI */
.chip,.btn{background:rgba(255,255,255,.045);border-color:rgba(255,255,255,.1);backdrop-filter:blur(14px)}
.chip.on{background:#fff;color:#07070b}
.cta{background:linear-gradient(180deg,#fff,#dfe3ee);color:#07070b;box-shadow:0 0 0 1px rgba(255,255,255,.4),0 18px 50px -12px color-mix(in srgb,var(--c3) 70%,transparent)}
.opt{background:rgba(255,255,255,.045);border-color:rgba(255,255,255,.1);backdrop-filter:blur(18px)}
#progress{height:2px;background:linear-gradient(90deg,#7b2ff7,#00e5ff,#7cffcb);box-shadow:0 0 14px #00e5ff}
#dots a{background:rgba(255,255,255,.22)}
#dots a.on{background:linear-gradient(180deg,#fff,#9be7ff);box-shadow:0 0 12px rgba(155,231,255,.7)}
#glow{background:radial-gradient(circle,rgba(170,200,255,.09),transparent 60%)}
.au-idx{position:fixed;left:22px;bottom:18px;z-index:40;font-family:var(--mono);font-size:.7rem;letter-spacing:.14em;text-transform:uppercase;color:rgba(255,255,255,.5);
  display:flex;gap:10px;align-items:center;pointer-events:none}
.au-idx b{color:#fff;font-weight:600}
.au-idx i{width:28px;height:1px;background:rgba(255,255,255,.35)}
.au-idx span{display:inline-block;transition:opacity .5s,transform .6s var(--ease)}
.au-idx.sw span{opacity:0;transform:translateY(8px)}
body.story .au-idx{display:none}
"""

_AURORA_JS = r"""<script>(function(){
const secs=[...document.querySelectorAll('.slide')];
secs.forEach(s=>s.querySelectorAll('.card,.stat').forEach(c=>{if(c.closest('.studio,.modal')||c.querySelector('.leaflet-container'))return;
  if(getComputedStyle(c).position==='static')c.style.position='relative';const i=document.createElement('i');i.className='au-sheen';c.appendChild(i)}));
const ix=document.createElement('div');ix.className='au-idx';ix.innerHTML='<span><b>01</b></span><i></i><span>–</span>';document.body.appendChild(ix);
const tl=[...document.querySelectorAll('#dots a')].map(a=>a.dataset.t);const pad=n=>String(n).padStart(2,'0');let last=-1;
const io=new IntersectionObserver(es=>es.forEach(e=>{if(!e.isIntersecting)return;const i=+e.target.dataset.i;if(i===last)return;last=i;ix.classList.add('sw');
  setTimeout(()=>{const sp=ix.querySelectorAll('span');sp[0].innerHTML='<b>'+pad(i+1)+'</b> / '+pad(secs.length);sp[1].textContent=tl[i]||'';ix.classList.remove('sw')},350)}),{rootMargin:'-50% 0px -50% 0px'});
secs.forEach(s=>io.observe(s));
})();</script>"""

_EDITORIAL_HEAD = """<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter+Tight:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;700&display=swap" rel="stylesheet">"""

_EDITORIAL_CSS = r"""
/* ===== Design: Editorial ===== */
:root{--display:'Instrument Serif',Georgia,'Times New Roman',serif;--mono:'JetBrains Mono',ui-monospace,monospace;--ink:#0f0e0c;--paper:#efe7d6;
  --fg:#efe7d6;--muted:rgba(239,231,214,.6);--line:rgba(239,231,214,.17);--card:transparent;--radius:0px;--ease:cubic-bezier(.16,.84,.24,1)}
.slide{--acc:color-mix(in oklab,var(--c3) 58%,#efe7d6);--acc2:color-mix(in oklab,var(--c1) 55%,#efe7d6)}
html{background:var(--ink)}
body{font-family:'Inter Tight',Inter,system-ui,sans-serif;color:var(--fg);letter-spacing:-.005em}
.slide .bg{background:radial-gradient(70% 60% at 88% 8%,color-mix(in oklab,var(--c1) 13%,transparent),transparent 70%),
  radial-gradient(60% 50% at 0% 100%,color-mix(in oklab,var(--c2) 10%,transparent),transparent 70%),var(--ink)}
.blob,.pt,.floaters{display:none!important}
.slide .bg::after{opacity:.11;-webkit-mask-image:none;mask-image:none;background-size:180px 180px;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='3'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E")}
.slide:not(.in) .bg{filter:none}

/* Typo */
.big,.mid,.mega,.stat .num,.donut-center .num,.sport-row .pct,.mini-stats .card b,.mcard h4,.trow .no,.tour .rank,.rec .v,.hnum,.face.front .v,.persona h3{
  font-family:var(--display);font-weight:400;letter-spacing:-.022em}
.big{font-size:clamp(2.7rem,6.8vw,6.2rem);line-height:.96;margin-bottom:30px}
.mid{font-size:clamp(1.7rem,3.4vw,2.8rem)}
.hl,.hl .w,.big .hl .w{background:none!important;-webkit-background-clip:border-box!important;background-clip:border-box!important;color:var(--acc)!important;
  -webkit-text-fill-color:var(--acc);animation:none!important;text-shadow:none!important;font-style:italic}
.kicker{font-family:var(--mono);font-weight:500;font-size:.68rem;letter-spacing:.22em;color:var(--acc)}
.kicker::before{content:"§";width:auto;height:auto;background:none;opacity:.9;font-family:var(--display);font-size:1.1rem;letter-spacing:0}
.lead{font-family:var(--display);font-size:clamp(1.3rem,2.1vw,1.75rem);line-height:1.3;color:var(--muted);max-width:820px}
.lead b,.note b{font-weight:400;font-style:italic;color:var(--fg)}
.note{font-family:var(--mono);font-size:.74rem;letter-spacing:.04em;line-height:1.7}
.mega{font-style:italic;letter-spacing:-.05em;font-size:clamp(8rem,31vw,25rem);line-height:.82}
.mega span{background:none!important;-webkit-background-clip:border-box!important;background-clip:border-box!important;color:var(--fg)!important;-webkit-text-fill-color:currentColor;text-shadow:none}
.mega span:last-child{color:var(--acc)!important}
.mega span{animation:edRise calc(1.8s*var(--tm)) var(--ease) both;animation-delay:calc(var(--i)*.14s*var(--tm) + .3s)}
@keyframes edRise{from{transform:translateY(.5em);opacity:0;clip-path:inset(0 0 100% 0)}to{clip-path:inset(-10% -10% -10% -10%)}}
.stat .num{font-size:clamp(3rem,5.6vw,4.8rem);line-height:.95}
.stat .unit,.stat .lbl,.chart text,.ms-m,.date,.meta,.delta,.tag,.badge{font-family:var(--mono);letter-spacing:.03em}
.stat .unit{color:var(--acc);font-size:.72rem;text-transform:uppercase}
.stat .lbl{font-size:.78rem;text-transform:uppercase;letter-spacing:.08em}

/* Karten = Spalten mit Haarlinie */
.card,.stat,.tablewrap{background:none;backdrop-filter:none;-webkit-backdrop-filter:none;border:0;border-radius:0;box-shadow:none;
  padding:20px 4px 10px;background-image:linear-gradient(var(--fg),var(--fg)),linear-gradient(var(--line),var(--line));background-repeat:no-repeat;
  background-size:0% 1px,100% 1px;background-position:0 0,0 0;transition:background-size calc(1.8s*var(--tm)) var(--ease) var(--d,0s)}
.in .card,.in .stat,.in .tablewrap{background-size:34% 1px,100% 1px}
.stat::before,.stat::after,.card.clickable::after{display:none}
.card.clickable:hover{background-color:rgba(239,231,214,.035)}
.bar{height:2px;border-radius:0;background:var(--line)}
.bar i{border-radius:0}
.chart .grid line{stroke:rgba(239,231,214,.08)}
.donut{filter:saturate(.75)}

/* Bewegung: Druckzeilen hinter Masken */
.reveal{opacity:0;transform:translateY(38px);filter:none;clip-path:inset(0 0 100% 0);
  transition:opacity calc(.9s*var(--tm)) var(--ease) var(--d,0s),transform calc(1.4s*var(--tm)) var(--ease) var(--d,0s),
  clip-path calc(1.4s*var(--tm)) var(--ease) var(--d,0s),background-size calc(1.9s*var(--tm)) var(--ease) calc(var(--d,0s) + .3s)}
.in .reveal{opacity:1;transform:none;clip-path:inset(-30% -30% -30% -30%)}
.pop{opacity:0;transform:translateY(20px)}
.in .pop{opacity:1;transform:none}
.w{transform:translateY(112%);transition:transform calc(1.2s*var(--tm)) var(--ease) calc(var(--bd,0s) + var(--wi)*.07s*var(--tm))}
.in .w{transform:none}

/* UI */
.chip,.btn,.cta,.opt,.storybtn{border-radius:0!important}
.storybtn{font-family:var(--mono);font-weight:500;font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;background:transparent;border:1px solid var(--line)}
.avatar{padding:3px}.avatar::before{background:var(--fg);animation:none}.avatar::after{display:none}.avatar img{border-color:var(--ink);filter:grayscale(.25) contrast(1.05)}
.chip,.btn{font-family:var(--mono);font-weight:500;font-size:.72rem;letter-spacing:.08em;text-transform:uppercase;background:transparent;border:1px solid var(--line)}
.chip.on{background:var(--fg);color:var(--ink);border-color:var(--fg)}
.cta{background:var(--fg);color:var(--ink);font-family:var(--mono);font-weight:700;font-size:.8rem;letter-spacing:.16em;text-transform:uppercase;box-shadow:none;padding:18px 34px}
.opt{background:transparent;border:1px solid var(--line);font-family:var(--display);font-weight:400;font-size:1.45rem}
.opt:hover{background:rgba(239,231,214,.06)}
#progress{height:1px;background:var(--fg);box-shadow:none}
#dots a{width:14px;height:1px;border-radius:0;background:rgba(239,231,214,.3)}
#dots a.on{width:28px;height:1px;background:var(--fg);transform:translateX(-14px)}
.scrollhint{font-family:var(--mono);letter-spacing:.2em;text-transform:uppercase;font-size:.66rem}

/* Magazin-Elemente */
.ed-mast{position:absolute;top:26px;left:6vw;right:6vw;display:flex;justify-content:space-between;gap:20px;font-family:var(--mono);font-size:.64rem;
  letter-spacing:.2em;text-transform:uppercase;color:var(--muted);padding-bottom:10px;z-index:2;pointer-events:none}
.ed-mast::after{content:"";position:absolute;left:0;right:0;bottom:0;height:1px;background:var(--line);transform:scaleX(0);transform-origin:0 50%;
  transition:transform calc(1.6s*var(--tm)) var(--ease) .2s}
.in .ed-mast::after{transform:none}
.ed-mast span{opacity:0;transition:opacity calc(1s*var(--tm)) ease .5s}
.in .ed-mast span{opacity:1}
.ed-mast b{color:var(--fg);font-weight:700}
.ed-no{position:absolute;right:3vw;bottom:-7vh;font-family:var(--display);font-style:italic;font-size:46vh;line-height:1;color:transparent;
  -webkit-text-stroke:1px rgba(239,231,214,.1);translate:0 calc(var(--p,0)*-140px);opacity:0;transform:translateY(60px);
  transition:opacity calc(2s*var(--tm)) ease .3s,transform calc(2.4s*var(--tm)) var(--ease) .3s;pointer-events:none;user-select:none}
.in .ed-no{opacity:1;transform:none}
.ed-foot{position:absolute;bottom:22px;left:6vw;right:6vw;display:flex;justify-content:space-between;font-family:var(--mono);font-size:.6rem;
  letter-spacing:.2em;text-transform:uppercase;color:rgba(239,231,214,.35);pointer-events:none}
body.story .ed-mast{top:34px}
@media (max-width:700px){.ed-mast span:last-child,.ed-foot{display:none}.ed-no{font-size:26vh}}
"""

_EDITORIAL_JS = r"""<script>(function(){
const D=JSON.parse(document.getElementById('data').textContent),M=D.meta||{};
const en=document.documentElement.lang==='en';
const secs=[...document.querySelectorAll('.slide')],tl=[...document.querySelectorAll('#dots a')].map(a=>a.dataset.t||'');
const pad=n=>String(n).padStart(2,'0');
secs.forEach((s,i)=>{
  const bg=s.querySelector('.bg');const no=document.createElement('div');no.className='ed-no';no.textContent=pad(i+1);bg.appendChild(no);
  const h=document.createElement('header');h.className='ed-mast';
  h.innerHTML=`<span><b>${en?'Year in Review':'Jahresrückblick'}</b> · ${M.year||''}</span><span>Nº ${pad(i+1)} — ${tl[i]}</span>`;s.insertBefore(h,s.firstChild);
  const f=document.createElement('footer');f.className='ed-foot';f.innerHTML=`<span>${(M.name||'').replace(/[<>&]/g,'')} · intervals.icu</span><span>${pad(i+1)} / ${pad(secs.length)}</span>`;s.appendChild(f);
});
})();</script>"""

_BOLD_HEAD = """<link href="https://fonts.googleapis.com/css2?family=Unbounded:wght@500;700;800;900&family=Space+Grotesk:wght@400;500;600;700&display=swap" rel="stylesheet">"""

_BOLD_CSS = r"""
/* ===== Design: Bold ===== */
:root{--display:'Unbounded','Inter Tight',system-ui,sans-serif;--radius:22px;--muted:rgba(255,255,255,.8);--line:rgba(255,255,255,.16);
  --ink:#0b0b0d;--ease:cubic-bezier(.2,.8,.2,1);--bounce:cubic-bezier(.34,1.56,.64,1)}
html{background:#0b0b0d}
body{font-family:'Space Grotesk',Inter,system-ui,sans-serif;letter-spacing:-.01em}
.slide .bg{background:color-mix(in oklab,var(--c2) 80%,#000)}
.slide .bg::after{opacity:.22;-webkit-mask-image:none;mask-image:none;background-image:radial-gradient(rgba(0,0,0,.55) 1.2px,transparent 1.8px);background-size:15px 15px}
.blob{filter:none;mix-blend-mode:normal;scale:0;transition:scale calc(1.3s*var(--tm)) var(--bounce)}
.slide.in .blob{scale:1}
.b1{width:40vmax;height:40vmax;top:-15vmax;left:-13vmax;opacity:1;background:var(--c1);border-radius:0;
  clip-path:polygon(50% 0,61% 26%,85% 15%,74% 39%,100% 50%,74% 61%,85% 85%,61% 74%,50% 100%,39% 74%,15% 85%,26% 61%,0 50%,26% 39%,15% 15%,39% 26%);
  animation:boSpin 50s linear infinite;transition-delay:.1s}
.b2{width:30vmax;height:30vmax;bottom:-11vmax;right:-8vmax;opacity:1;background:var(--c3);border-radius:22%;animation:boSpin 38s linear infinite reverse;transition-delay:.35s}
.b3{width:15vmax;height:15vmax;top:auto;bottom:9vh;left:-4vmax;opacity:.95;background:transparent;border:2.6vmax solid var(--ink);border-radius:50%;animation:boBob 7s ease-in-out infinite alternate;transition-delay:.6s}
@keyframes boSpin{to{transform:rotate(360deg)}}
@keyframes boBob{to{transform:translate(-3vw,-4vh)}}
.pt,.floaters{display:none!important}
.slide:not(.in) .bg{filter:none}

/* Typo */
.big,.mid,.mega,.stat .num,.donut-center .num,.sport-row .pct,.mini-stats .card b,.mcard h4,.trow .no,.tour .rank,.rec .v,.hnum,.face.front .v,.persona h3{
  font-family:var(--display);font-weight:800;letter-spacing:-.04em}
.big{font-size:clamp(1.9rem,4.5vw,3.9rem);line-height:1.06;text-shadow:4px 4px 0 var(--ink)}
.hl,.hl .w,.big .hl .w{background:none!important;-webkit-background-clip:border-box!important;background-clip:border-box!important;color:var(--ink)!important;
  -webkit-text-fill-color:var(--ink);animation:none!important;text-shadow:none!important}
.big .hl{position:relative;z-index:0;padding:0 .14em;margin:0 .02em;white-space:nowrap}
.big .hl::before{content:"";position:absolute;inset:.06em 0 -.02em;background:var(--c3);border-radius:.12em;z-index:-1;box-shadow:4px 4px 0 var(--ink);
  transform:scaleX(0) rotate(-2deg);transform-origin:0 50%;transition:transform calc(.8s*var(--tm)) cubic-bezier(.7,0,.2,1) calc(var(--bd,0s) + .25s*var(--tm))}
.in .big .hl::before{transform:scaleX(1) rotate(-2deg)}
.kicker{font-family:var(--display);font-weight:700;font-size:.66rem;letter-spacing:.14em;background:var(--ink);color:var(--c3);padding:9px 14px;border-radius:99px;
  transform:rotate(-2.5deg);box-shadow:3px 3px 0 color-mix(in oklab,var(--c3) 60%,#000)}
.kicker::before{content:"✦";width:auto;height:auto;background:none;opacity:1}
.lead{color:#fff;font-weight:500;text-shadow:0 2px 0 rgba(0,0,0,.35)}
.lead b{color:var(--c3)}
.mega{font-weight:900;letter-spacing:-.07em;text-shadow:8px 8px 0 var(--ink)}
.mega span{animation:boDrop calc(1.2s*var(--tm)) var(--bounce) both;animation-delay:calc(var(--i)*.15s*var(--tm) + .2s)}
.mega span{background:none!important;-webkit-background-clip:border-box!important;background-clip:border-box!important;color:#fff!important;-webkit-text-fill-color:currentColor}
.mega span:nth-child(even){color:var(--c3)!important}
@keyframes boDrop{from{transform:translateY(-1.2em) rotate(-18deg) scale(.6);opacity:0}}
.stat .num{color:#fff}
.stat .unit{color:var(--c3);font-weight:700;text-transform:uppercase;letter-spacing:.08em;font-size:.74rem}

/* Karten mit harten Schatten */
.card,.stat,.tablewrap{background:#111114;backdrop-filter:none;-webkit-backdrop-filter:none;border:2px solid var(--ink);border-radius:22px;
  box-shadow:8px 8px 0 var(--ink),inset 0 0 0 1px rgba(255,255,255,.06)}
.stat{border-top:8px solid var(--c3)}
.stat::before{display:none}
.card.clickable{transition:transform .25s var(--bounce),box-shadow .25s var(--bounce)}
.card.clickable:hover{transform:translate(-4px,-4px) rotate(-.6deg);box-shadow:13px 13px 0 var(--ink)}
.bar{height:12px;background:rgba(255,255,255,.1);border:2px solid var(--ink)}
.chart .ln{stroke-width:4.5}
.donut circle{stroke-linecap:butt}

/* Bewegung: Federn & Kippen */
.reveal{opacity:0;transform:translateY(110px) rotate(-5deg) scale(.82);filter:none;
  transition:opacity calc(.5s*var(--tm)) ease var(--d,0s),transform calc(1.1s*var(--tm)) var(--bounce) var(--d,0s)}
.reveal:nth-child(even){transform:translateY(110px) rotate(5deg) scale(.82)}
.in .reveal,.in .reveal:nth-child(even){opacity:1;transform:none}
.pop{opacity:0;transform:scale(0) rotate(-25deg)}
.in .pop{opacity:1;transform:none}
.w{transform:translateY(115%) rotate(10deg);transition:transform calc(.9s*var(--tm)) var(--bounce) calc(var(--bd,0s) + var(--wi)*.08s*var(--tm))}
.in .w{transform:none}

/* UI */
.chip,.btn{background:var(--ink);border:2px solid var(--ink);color:#fff;font-weight:700}
.chip.on{background:var(--c3);color:var(--ink);border-color:var(--ink)}
.cta{background:var(--c3);color:var(--ink);font-family:var(--display);font-weight:800;border:2.5px solid var(--ink);box-shadow:6px 6px 0 var(--ink)}
.cta:hover{transform:translate(-2px,-2px);box-shadow:9px 9px 0 var(--ink)}
.opt{background:#111114;border:2px solid var(--ink)!important;box-shadow:6px 6px 0 var(--ink);font-family:var(--display);font-weight:700;font-size:1.05rem;border-radius:18px}
.opt:hover{transform:translate(-3px,-3px)!important;box-shadow:9px 9px 0 var(--ink)}
#progress{height:6px;background:repeating-linear-gradient(90deg,#ff4d6d 0 40px,#ffd60a 40px 80px,#3ec1ff 80px 120px,#1ed760 120px 160px);box-shadow:none}
#dots a{width:9px;height:9px;background:rgba(0,0,0,.45);border:2px solid rgba(255,255,255,.5)}
#dots a.on{background:#fff;height:9px;border-radius:50%;transform:scale(1.5);box-shadow:2px 2px 0 var(--ink)}

/* Laufband & Sticker */
.bo-mq{position:absolute;left:-4vw;right:-4vw;bottom:2.6vh;transform:rotate(-2deg);background:var(--ink);color:var(--c3);font-family:var(--display);font-weight:800;
  font-size:.86rem;letter-spacing:.08em;white-space:nowrap;overflow:hidden;padding:11px 0;border-block:2px solid var(--c3);z-index:1;pointer-events:none;
  opacity:0;translate:0 30px;transition:opacity calc(.6s*var(--tm)) ease .5s,translate calc(.9s*var(--tm)) var(--bounce) .5s}
.in .bo-mq{opacity:1;translate:0 0}
.bo-mq div{display:inline-block;animation:boMq 55s linear infinite}
.slide:not(.in) .bo-mq div{animation-play-state:paused}
@keyframes boMq{to{transform:translateX(-50%)}}
.bo-no{position:absolute;top:5.5vh;right:6vw;width:84px;height:84px;border-radius:50%;background:var(--c3);color:var(--ink);display:grid;place-items:center;
  font-family:var(--display);font-weight:900;font-size:1.25rem;border:2.5px solid var(--ink);box-shadow:4px 4px 0 var(--ink);z-index:2;pointer-events:none;
  transform:rotate(-40deg) scale(0);transition:transform calc(1s*var(--tm)) var(--bounce) calc(.4s*var(--tm))}
.bo-no small{display:block;font-size:.5rem;letter-spacing:.12em;margin-top:-2px;text-align:center}
.in .bo-no{transform:rotate(12deg) scale(1)}
body.story .bo-no{display:none}
.avatar{padding:0}.avatar::before{inset:-6px;background:var(--c3);border:3px solid var(--ink);box-shadow:6px 6px 0 var(--ink);animation:none}.avatar::after{display:none}.avatar img{border:3px solid var(--ink)}
.storybtn{font-family:var(--display);font-weight:700;background:var(--ink);border:2px solid var(--ink);box-shadow:4px 4px 0 rgba(0,0,0,.5)}
@media (max-width:700px){.bo-no{width:62px;height:62px;font-size:1rem;top:4vh}.b1{width:60vmax;height:60vmax}}
"""

_BOLD_JS = r"""<script>(function(){
const D=JSON.parse(document.getElementById('data').textContent),M=D.meta||{},T=D.totals||{};
const en=document.documentElement.lang==='en',loc=en?'en-US':'de-DE';
const f=x=>Math.round(x||0).toLocaleString(loc);
const parts=[(M.name||'').toUpperCase(),String(M.year||''),f(T.count)+(en?' ACTIVITIES':' AKTIVITÄTEN'),f(T.km)+' KM',f(T.ascent)+(en?' M ELEVATION':' HÖHENMETER'),
  f(T.hours)+(en?' HOURS':' STUNDEN'),f(T.active_days)+(en?' ACTIVE DAYS':' AKTIVE TAGE')].filter(Boolean).map(t=>t.replace(/[<>&]/g,''));
const line=parts.join('  ✦  ')+'  ✦  ';
const secs=[...document.querySelectorAll('.slide')],pad=n=>String(n).padStart(2,'0');
secs.forEach((s,i)=>{
  const mq=document.createElement('div');mq.className='bo-mq';mq.innerHTML=`<div>${line.repeat(4)}${line.repeat(4)}</div>`;
  mq.firstChild.style.animationDuration=(48+(i%5)*6)+'s';s.querySelector('.bg').appendChild(mq);
  const no=document.createElement('div');no.className='bo-no';no.innerHTML=`<div>${pad(i+1)}<small>/ ${pad(secs.length)}</small></div>`;s.appendChild(no);
});
})();</script>"""

DESIGNS = {
    "classic": {"name": "", "label": "Classic", "en": "Colourful gradients, the original look", "de": "Farbverläufe, das ursprüngliche Design",
                "head": "", "css": "", "js": "", "config": {}},
    "aurora": {"name": "aurora", "label": "Aurora", "en": "Dark glass & northern lights, Apple-like", "de": "Dunkles Glas & Polarlicht, Apple-artig",
               "head": _AURORA_HEAD, "css": _AURORA_CSS, "js": _AURORA_JS,
               "config": {"tm": 2.0, "step": 0.24, "maxDelay": 4.8, "story": 1.45, "parallax": True, "tilt": True, "glow": True, "odometer": True}},
    "editorial": {"name": "editorial", "label": "Editorial", "en": "Sports magazine with serif typography", "de": "Sportmagazin mit Serifen-Typo",
               "head": _EDITORIAL_HEAD, "css": _EDITORIAL_CSS, "js": _EDITORIAL_JS,
               "config": {"tm": 2.1, "step": 0.26, "maxDelay": 5.2, "story": 1.5, "parallax": True, "tilt": False, "glow": False, "odometer": True}},
    "bold": {"name": "bold", "label": "Bold", "en": "Loud colours & shapes, Wrapped-style", "de": "Bunt & laut im Wrapped-Stil",
               "head": _BOLD_HEAD, "css": _BOLD_CSS, "js": _BOLD_JS,
               "config": {"tm": 1.7, "step": 0.2, "maxDelay": 4.4, "story": 1.35, "parallax": True, "tilt": False, "glow": False, "odometer": True}},
}


# --------------------------------------------------------------------------------------
# HTML-Template (Daten werden als JSON eingebettet)
# --------------------------------------------------------------------------------------

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@600;700;800;900&family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
__LEAFLET_CSS__
<!--__DESIGN_HEAD__-->
<style>
:root{--fg:#fff;--muted:rgba(255,255,255,.68);--card:rgba(255,255,255,.07);--line:rgba(255,255,255,.14);
  --display:'Inter Tight',Inter,system-ui,-apple-system,sans-serif;--ease:cubic-bezier(.2,.75,.2,1)}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-snap-type:y proximity;scroll-behavior:smooth;background:#07070c}
body{font-family:Inter,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:var(--fg);overflow-x:hidden;-webkit-font-smoothing:antialiased}
b,strong{font-weight:800}
a{color:inherit}
button{font:inherit;color:inherit;cursor:pointer;border:0;background:none}
#progress{position:fixed;top:0;left:0;height:4px;width:0;z-index:50;background:linear-gradient(90deg,#1ed760,#3ec1ff,#ff4d6d,#ffc53d);box-shadow:0 0 12px rgba(255,255,255,.4)}
#dots{position:fixed;right:18px;top:50%;transform:translateY(-50%);z-index:40;display:flex;flex-direction:column;gap:9px}
#dots a{width:10px;height:10px;border-radius:50%;background:rgba(255,255,255,.28);display:block;position:relative;transition:all .3s var(--ease)}
#dots a.on{background:#fff;transform:scale(1.45);box-shadow:0 0 10px #fff}
#dots a:hover::after{content:attr(data-t);position:absolute;right:20px;top:50%;transform:translateY(-50%);white-space:nowrap;background:rgba(0,0,0,.8);padding:4px 10px;border-radius:99px;font-size:.75rem;font-weight:600}
#tip{position:fixed;pointer-events:none;z-index:200;background:rgba(10,10,18,.94);border:1px solid var(--line);border-radius:12px;padding:8px 12px;font-size:.82rem;line-height:1.4;opacity:0;transform:translateY(6px);transition:opacity .15s,transform .15s;max-width:300px;backdrop-filter:blur(6px)}
#tip.on{opacity:1;transform:none}
#confetti{position:fixed;inset:0;pointer-events:none;z-index:150}
.slide{min-height:100vh;position:relative;overflow:hidden;display:flex;align-items:center;justify-content:center;padding:11vh 6vw 9vh;scroll-snap-align:start;isolation:isolate}
.slide .bg{position:absolute;inset:0;z-index:-1;background:var(--base);overflow:hidden}
.slide .bg::after{content:"";position:absolute;inset:0;opacity:.09;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='3'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E")}
.blob{position:absolute;border-radius:50%;filter:blur(70px);opacity:.55;will-change:transform}
.b1{width:55vmax;height:55vmax;background:var(--c1);top:-18vmax;left:-12vmax;animation:fl1 22s ease-in-out infinite alternate}
.b2{width:45vmax;height:45vmax;background:var(--c2);bottom:-20vmax;right:-10vmax;animation:fl2 26s ease-in-out infinite alternate}
.b3{width:30vmax;height:30vmax;background:var(--c3);top:40%;left:55%;opacity:.35;animation:fl3 18s ease-in-out infinite alternate}
@keyframes fl1{to{transform:translate(18vw,12vh) scale(1.15)}}
@keyframes fl2{to{transform:translate(-14vw,-16vh) scale(.9)}}
@keyframes fl3{to{transform:translate(-25vw,10vh) scale(1.3)}}
.content{width:min(1180px,100%);position:relative}
.center{text-align:center;display:flex;flex-direction:column;align-items:center}
.kicker{font-weight:800;letter-spacing:.22em;text-transform:uppercase;font-size:.78rem;color:var(--c3);margin-bottom:14px}
.big{font-family:var(--display);font-size:clamp(2.1rem,5.4vw,4.7rem);line-height:1.02;letter-spacing:-.01em;margin-bottom:22px}
.mid{font-family:var(--display);font-size:clamp(1.4rem,3vw,2.3rem);line-height:1.1;margin-bottom:14px}
.lead{font-size:clamp(1.05rem,1.6vw,1.3rem);color:var(--muted);max-width:760px;line-height:1.55}
.hl{color:var(--c3);text-shadow:0 0 40px color-mix(in srgb,var(--c3) 50%,transparent)}
.note{color:var(--muted);margin-top:20px;font-size:.95rem}
.reveal{opacity:0;transform:translateY(46px) scale(.97);filter:blur(6px);transition:opacity .9s var(--ease) var(--d,0s),transform 1s var(--ease) var(--d,0s),filter .9s var(--ease) var(--d,0s)}
.in .reveal{opacity:1;transform:none;filter:none}
.pop{opacity:0;transform:scale(.4) rotate(-8deg);transition:all .8s cubic-bezier(.3,1.6,.4,1) var(--d,0s)}
.in .pop{opacity:1;transform:none}
svg .pop{transform-box:fill-box;transform-origin:center}
.card{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:22px;backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px)}
.clickable{cursor:pointer;transition:transform .3s var(--ease),background .3s,border-color .3s}
.clickable:hover{transform:translateY(-5px);background:rgba(255,255,255,.12);border-color:rgba(255,255,255,.3)}
.grid{display:grid;gap:16px}
.g2{grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))}
.g3{grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr))}
.g4{grid-template-columns:repeat(auto-fill,minmax(min(100%,230px),1fr))}
.cta{margin-top:34px;padding:16px 34px;border-radius:99px;background:#fff;color:#111;font-weight:800;font-size:1.05rem;box-shadow:0 10px 40px rgba(255,255,255,.25);transition:transform .25s}
.cta:hover{transform:scale(1.06)}
.btn{display:inline-flex;align-items:center;gap:8px;padding:10px 18px;border-radius:99px;background:rgba(255,255,255,.12);border:1px solid var(--line);font-weight:700;font-size:.9rem;text-decoration:none;transition:background .2s}
.btn:hover{background:rgba(255,255,255,.24)}
.chip{padding:7px 14px;border-radius:99px;border:1px solid var(--line);font-weight:700;font-size:.85rem;background:rgba(255,255,255,.06);transition:all .2s;display:inline-flex;gap:6px;align-items:center}
.chip.on{background:#fff;color:#111}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 18px}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--c)}
/* Intro */
.mega{font-family:var(--display);font-size:clamp(5rem,22vw,17rem);line-height:.9;letter-spacing:-.03em;display:flex}
.mega span{display:inline-block;background:linear-gradient(180deg,#fff 30%,var(--c3));-webkit-background-clip:text;background-clip:text;color:transparent;animation:bounceIn 1.2s cubic-bezier(.3,1.6,.4,1) both;animation-delay:calc(var(--i)*.12s + .3s)}
@keyframes bounceIn{from{transform:translateY(80px) scale(.3) rotate(-12deg);opacity:0}}
.floaters span{position:absolute;font-size:2.4rem;animation:floatUp linear infinite;opacity:.0;bottom:-60px}
@keyframes floatUp{0%{transform:translateY(0) rotate(0);opacity:0}10%{opacity:.85}90%{opacity:.85}100%{transform:translateY(-115vh) rotate(40deg);opacity:0}}
.scrollhint{position:absolute;bottom:26px;left:50%;transform:translateX(-50%);font-size:.8rem;color:var(--muted);letter-spacing:.2em;text-transform:uppercase;animation:pulse 2s infinite}
@keyframes pulse{50%{opacity:.35}}
/* Stats */
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:16px;margin-top:10px}
.stat{padding:24px 24px 20px;border-radius:24px;background:var(--card);border:1px solid var(--line);position:relative;overflow:hidden}
.stat::before{content:"";position:absolute;inset:auto -30% -60% auto;width:160px;height:160px;border-radius:50%;background:var(--c1);opacity:.25;filter:blur(30px)}
.stat .num{font-family:var(--display);font-size:clamp(2.3rem,4.6vw,3.7rem);line-height:1}
.stat .unit{font-weight:800;color:var(--c3);margin-top:4px}
.stat .lbl{color:var(--muted);font-weight:600;margin-top:6px}
.delta{display:inline-block;margin-top:10px;font-size:.78rem;font-weight:800;padding:3px 9px;border-radius:99px;background:rgba(30,215,96,.2);color:#7dffb0}
.delta.neg{background:rgba(255,77,109,.2);color:#ff9fb1}
/* Quiz */
.quiz{display:flex;flex-direction:column;gap:12px;width:min(560px,100%);margin-top:10px}
.opt{padding:18px 24px;border-radius:18px;background:rgba(255,255,255,.1);border:2px solid var(--line);font-weight:800;font-size:1.2rem;text-align:left;transition:all .35s var(--ease)}
.opt:hover{background:rgba(255,255,255,.2);transform:translateX(6px)}
.opt.right{background:#1ed760;color:#06210f;border-color:#1ed760;transform:scale(1.04)}
.opt.wrong{background:rgba(255,77,109,.35);border-color:#ff4d6d;animation:shake .4s}
.quiz.done .opt:not(.right):not(.wrong){opacity:.4}
@keyframes shake{25%{transform:translateX(-8px)}75%{transform:translateX(8px)}}
.quiz-ans{margin-top:24px;font-size:1.25rem;font-weight:700;max-width:640px;opacity:0;transform:translateY(20px);transition:all .6s var(--ease)}
.quiz-ans.on{opacity:1;transform:none}
/* Donut */
.split{display:grid;grid-template-columns:minmax(260px,420px) 1fr;gap:48px;align-items:center}
@media(max-width:860px){.split{grid-template-columns:1fr}}
.donut-wrap{position:relative;aspect-ratio:1}
.donut{width:100%;height:100%;transform:rotate(-90deg);overflow:visible}
.donut circle{fill:none;stroke-width:30;transition:stroke-dasharray 1.6s var(--ease),stroke-width .3s;cursor:pointer}
.donut circle:hover{stroke-width:38}
.donut-center{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;pointer-events:none}
.donut-center .num{font-family:var(--display);font-size:3.4rem;line-height:1}
.sport-row{display:grid;grid-template-columns:52px 1fr auto;gap:14px;align-items:center;padding:12px 0;border-bottom:1px solid var(--line)}
.sport-row .emo{font-size:2rem;text-align:center}
.sport-row small{display:block;color:var(--muted);font-weight:600;margin-top:2px}
.sport-row .pct{font-family:var(--display);font-size:1.4rem}
.bar{height:8px;border-radius:99px;background:rgba(255,255,255,.1);margin-top:8px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:var(--c);border-radius:99px;transition:width 1.4s var(--ease) var(--d,.2s);box-shadow:0 0 14px var(--c)}
.in .bar i{width:var(--w)}
/* Monatschart */
.mchart{display:grid;grid-template-columns:repeat(12,1fr);gap:clamp(4px,1vw,14px);height:min(46vh,420px);align-items:end;margin-top:8px}
.mcol{height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:stretch;position:relative;cursor:pointer}
.mcol .stack{display:flex;flex-direction:column-reverse;border-radius:10px 10px 4px 4px;overflow:hidden;height:0;transition:height 1.2s var(--ease) var(--d,0s)}
.mcol .stack i{display:block;width:100%}
.mcol .lab{text-align:center;font-weight:800;font-size:.8rem;margin-top:8px;color:var(--muted)}
.mcol .val{text-align:center;font-weight:800;font-size:.78rem;margin-bottom:6px;opacity:0;transition:opacity .5s .9s}
.in .mcol .val{opacity:1}
.mcol.best .lab{color:var(--c3)}
.mcol.best .stack{box-shadow:0 0 30px var(--c3)}
.mcol:hover .stack{filter:brightness(1.25)}
/* Heatmap */
.heat-wrap{overflow-x:auto;padding-bottom:8px}
.heat{display:grid;grid-auto-flow:column;grid-template-rows:repeat(7,1fr);gap:3px;min-width:760px}
.heat i{aspect-ratio:1;border-radius:3px;background:rgba(255,255,255,.07);transform:scale(0);transition:transform .5s cubic-bezier(.3,1.6,.4,1) var(--d,0s)}
.in .heat i{transform:scale(1)}
.heat i.x{visibility:hidden}
.heat i:hover{outline:2px solid #fff;z-index:2}
.heat-months{display:grid;grid-auto-flow:column;gap:3px;min-width:760px;font-size:.72rem;color:var(--muted);font-weight:700;margin-bottom:6px}
.mini-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:14px;margin-top:22px}
.mini-stats .card b{display:block;font-family:var(--display);font-size:1.9rem;font-weight:400;line-height:1.1}
.mini-stats .card span{color:var(--muted);font-size:.88rem;font-weight:600}
/* Rhythmus */
.wd-row{display:grid;grid-template-columns:44px 1fr 70px;gap:12px;align-items:center;margin:9px 0;font-weight:800}
.wd-row .bar{height:22px;margin:0;border-radius:8px}
.wd-row .bar i{border-radius:8px}
.wd-row span:last-child{color:var(--muted);font-size:.85rem;text-align:right}
.clock{width:100%;max-width:420px;aspect-ratio:1;margin:auto;display:block}
.clock .sp{transform-origin:200px 200px;transform:scale(0);transition:transform 1s cubic-bezier(.3,1.5,.4,1) var(--d,0s)}
.in .clock .sp{transform:scale(1)}
/* Linien-Charts */
.chart{width:100%;height:auto;display:block;overflow:visible}
.chart .ln{fill:none;stroke-width:3;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:1;stroke-dashoffset:1;transition:stroke-dashoffset 2.6s var(--ease) var(--d,0s)}
.in .chart .ln{stroke-dashoffset:0}
.chart .area{opacity:0;transition:opacity 1.5s 1s}
.in .chart .area{opacity:1}
.chart text{fill:rgba(255,255,255,.6);font-size:12px;font-weight:600;font-family:Inter,system-ui}
.chart .grid line{stroke:rgba(255,255,255,.09)}
.legend{display:flex;flex-wrap:wrap;gap:16px;font-weight:700;font-size:.88rem;margin:6px 0 14px}
.legend span{display:flex;gap:8px;align-items:center}
/* Monats-Karussell */
.hscroll{display:flex;gap:16px;overflow-x:auto;scroll-snap-type:x mandatory;padding:6px 4px 20px;margin:0 -4px}
.hscroll::-webkit-scrollbar{height:8px}.hscroll::-webkit-scrollbar-thumb{background:rgba(255,255,255,.25);border-radius:9px}
.mcard{flex:0 0 min(78vw,270px);scroll-snap-align:start;min-height:310px;display:flex;flex-direction:column;gap:8px}
.mcard h4{font-family:var(--display);font-size:1.7rem;font-weight:400}
.mcard .kv{display:grid;grid-template-columns:1fr 1fr;gap:6px;font-size:.85rem;color:var(--muted)}
.mcard .kv b{color:#fff;font-size:1.05rem;display:block}
.mcard.empty{opacity:.45}
.spark{height:46px;display:flex;align-items:flex-end;gap:2px;margin-top:auto}
.spark i{flex:1;background:var(--c3);border-radius:2px 2px 0 0;min-height:2px;opacity:.85}
/* Touren */
.route{width:100%;height:100%;display:block}
.route path{fill:none;stroke:var(--rc,#fff);stroke-width:2.4;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:1;stroke-dashoffset:1;transition:stroke-dashoffset 2.4s var(--ease) var(--d,.2s);filter:drop-shadow(0 0 4px var(--rc,#fff))}
.in .route path,.modal .route path{stroke-dashoffset:0}
.route circle{fill:#fff}
.tour{display:flex;flex-direction:column;gap:12px;position:relative}
.tour .rbox{aspect-ratio:1.5;background:rgba(0,0,0,.25);border-radius:16px;padding:12px;display:flex;align-items:center;justify-content:center}
.tour .rank{position:absolute;top:10px;left:14px;font-family:var(--display);font-size:2.6rem;opacity:.9;-webkit-text-stroke:1px rgba(255,255,255,.6);color:transparent}
.tour h4{font-size:1.15rem;font-weight:800;line-height:1.25}
.meta{color:var(--muted);font-size:.85rem;font-weight:600}
.kpis{display:flex;flex-wrap:wrap;gap:6px 14px;font-weight:800;font-size:.92rem}
.kpis span{white-space:nowrap}
.noroute{font-size:4rem;opacity:.8}
/* Toplisten (Spotify-Style) */
.toplist{display:flex;flex-direction:column;gap:10px}
.trow{display:grid;grid-template-columns:44px 54px 1fr auto;align-items:center;gap:14px;padding:10px 14px;border-radius:16px;background:rgba(255,255,255,.05);transition:background .2s}
.trow:hover{background:rgba(255,255,255,.12)}
.trow .no{font-family:var(--display);font-size:1.6rem;text-align:center;color:var(--c3)}
.trow .cover{width:54px;height:54px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:1.7rem;background:linear-gradient(135deg,var(--c),rgba(0,0,0,.4))}
.trow small{display:block;color:var(--muted);font-weight:600}
/* Karte */
#bigmap{height:min(62vh,600px);border-radius:24px;overflow:hidden;border:1px solid var(--line);background:#0b1118}
.leaflet-container{background:#0b1118;font-family:Inter,system-ui}
.leaflet-tooltip{background:rgba(10,10,18,.92);color:#fff;border:1px solid var(--line);font-weight:600}
.leaflet-tooltip-top:before{border-top-color:rgba(10,10,18,.92)}
.anim-route{stroke-dasharray:2400;stroke-dashoffset:2400;animation:draw 3.2s var(--ease) forwards}
@keyframes draw{to{stroke-dashoffset:0}}
.leaflet-control-layers{background:rgba(10,10,18,.9)!important;color:#fff;border:1px solid var(--line)!important;border-radius:12px!important}.leaflet-control-layers-expanded{padding:8px 12px}
.map-pin{font-size:22px;text-shadow:0 2px 8px rgba(0,0,0,.6)}
.placelist{display:flex;flex-direction:column;gap:6px;max-height:min(62vh,600px);overflow:auto;padding-right:6px}
.place{display:flex;justify-content:space-between;gap:10px;padding:10px 14px;border-radius:12px;background:rgba(255,255,255,.05);font-weight:700;cursor:pointer}
.place:hover{background:rgba(255,255,255,.14)}
.place small{color:var(--muted)}
.maplayout{display:grid;grid-template-columns:1fr 300px;gap:16px}
@media(max-width:900px){.maplayout{grid-template-columns:1fr}}
/* Timeline */
.timeline{position:relative;margin-top:10px;padding-left:34px}
.timeline::before{content:"";position:absolute;left:12px;top:0;bottom:0;width:3px;border-radius:3px;background:linear-gradient(var(--c1),var(--c3))}
.tl{position:relative;margin-bottom:14px;padding-left:44px}.tl::after{content:"";position:absolute;left:14px;top:46px;bottom:-14px;width:2px;background:linear-gradient(var(--c3),transparent);opacity:.5}
.tl::before{content:attr(data-e);position:absolute;left:0;top:12px;width:30px;height:30px;border-radius:50%;background:#111;border:2px solid var(--c3);display:flex;align-items:center;justify-content:center;font-size:.95rem}
.tl.bigm .card{border-color:var(--c3);background:color-mix(in srgb,var(--c3) 14%,transparent)}
.tl .date{font-size:.75rem;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--c3)}
.tl h4{font-size:1.1rem;font-weight:800;margin:2px 0}
.mgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:0 22px}
/* Rekorde */
.rec .emo{font-size:2.2rem}
.rec .v{font-family:var(--display);font-size:1.9rem;line-height:1.1;margin:8px 0 4px}
.rec .t{font-weight:800;font-size:.85rem;letter-spacing:.08em;text-transform:uppercase;color:var(--c3)}
/* Rennen */
.race{display:grid;grid-template-columns:150px 1fr;gap:18px;align-items:center}
.race .rbox{aspect-ratio:1;background:rgba(0,0,0,.25);border-radius:16px;padding:10px;display:flex;align-items:center;justify-content:center}
@media(max-width:560px){.race{grid-template-columns:1fr}}
.badge{display:inline-block;padding:3px 10px;border-radius:99px;font-size:.72rem;font-weight:800;letter-spacing:.08em;text-transform:uppercase;background:var(--c3);color:#111}
/* Herz */
.hnum{font-family:var(--display);font-size:clamp(2.6rem,5vw,4rem);line-height:1;margin-top:14px}
.heart{font-size:clamp(6rem,16vw,11rem);display:inline-block;animation:beat 1s infinite;filter:drop-shadow(0 0 40px #ff1744)}
@keyframes beat{0%,100%{transform:scale(1)}15%{transform:scale(1.18)}30%{transform:scale(1)}45%{transform:scale(1.1)}}
.zone{display:grid;grid-template-columns:170px 1fr 120px;gap:12px;align-items:center;margin:10px 0;font-weight:700;font-size:.9rem}
.zone .bar{height:18px;margin:0}
.zone span:last-child{text-align:right;color:var(--muted)}
@media(max-width:600px){.zone{grid-template-columns:110px 1fr 70px;font-size:.78rem}}
/* Fun Facts (Flip) */
.flip{perspective:1000px;height:250px;cursor:pointer}
.flip-in{position:relative;width:100%;height:100%;transition:transform .8s var(--ease);transform-style:preserve-3d}
.flip.on .flip-in{transform:rotateY(180deg)}
.face{position:absolute;inset:0;backface-visibility:hidden;-webkit-backface-visibility:hidden;border-radius:22px;padding:22px;display:flex;flex-direction:column;justify-content:center;border:1px solid var(--line)}
.face.front{background:linear-gradient(145deg,rgba(255,255,255,.14),rgba(255,255,255,.03));align-items:center;text-align:center}
.face.front .emo{font-size:3.4rem}
.face.front .v{font-family:var(--display);font-size:1.9rem;margin-top:8px;line-height:1.1}
.face.front .l{color:var(--muted);font-weight:700}
.face.front .hint{position:absolute;bottom:12px;font-size:.7rem;color:var(--muted);letter-spacing:.15em;text-transform:uppercase}
.face.back{transform:rotateY(180deg);background:linear-gradient(145deg,var(--c1),var(--c2));font-weight:700;font-size:1.05rem;line-height:1.45;color:#062016}
/* Persona */
.persona{max-width:720px;padding:46px 36px;border-radius:34px;text-align:center;background:linear-gradient(150deg,rgba(255,255,255,.16),rgba(255,255,255,.04));border:1px solid rgba(255,255,255,.25);box-shadow:0 30px 90px rgba(0,0,0,.45)}
.persona .emo{font-size:7rem;display:inline-block;animation:wobble 3s ease-in-out infinite}
@keyframes wobble{50%{transform:rotate(8deg) scale(1.08)}}
.tags{display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin-top:22px}
.tags span{padding:8px 16px;border-radius:99px;background:rgba(0,0,0,.3);border:1px solid var(--line);font-weight:700}
.hidden-card{filter:blur(18px);transition:filter 1.2s var(--ease)}
.revealed .hidden-card{filter:none}
/* Explorer */
.tablewrap{max-height:62vh;overflow:auto;border-radius:18px;border:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-size:.86rem}
th,td{padding:10px 12px;text-align:left;white-space:nowrap}
th{position:sticky;top:0;background:#151a26;cursor:pointer;font-weight:800;user-select:none;z-index:1}
th:hover{color:var(--c3)}
tbody tr{border-top:1px solid rgba(255,255,255,.06);cursor:pointer}
tbody tr:hover{background:rgba(255,255,255,.08)}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.search{width:min(360px,100%);padding:12px 18px;border-radius:99px;border:1px solid var(--line);background:rgba(255,255,255,.08);color:#fff;font:inherit;font-weight:600;outline:none}
.search:focus{border-color:var(--c3)}
/* Modal */
.modal{position:fixed;inset:0;z-index:100;background:rgba(0,0,0,.7);backdrop-filter:blur(8px);display:flex;align-items:center;justify-content:center;padding:4vh 4vw;opacity:0;pointer-events:none;transition:opacity .3s}
.modal.open{opacity:1;pointer-events:auto}
.modal-card{width:min(920px,100%);max-height:92vh;overflow:auto;background:#10131c;border:1px solid var(--line);border-radius:26px;padding:26px;position:relative;transform:translateY(30px) scale(.97);transition:transform .4s var(--ease)}
.modal.open .modal-card{transform:none}
.close{position:absolute;top:14px;right:16px;font-size:1.6rem;width:42px;height:42px;border-radius:50%;background:rgba(255,255,255,.1);z-index:5}
.m-head{display:flex;gap:16px;align-items:center;margin-bottom:16px;padding-right:50px}
.m-head .emo{font-size:2.6rem}
.m-head h3{font-size:1.5rem;font-weight:900;line-height:1.2}
.m-map{height:340px;border-radius:18px;overflow:hidden;background:#0b1118;margin-bottom:16px;display:flex;align-items:center;justify-content:center}
.m-stats{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px;margin-bottom:16px}
.m-stats div{background:rgba(255,255,255,.06);border-radius:14px;padding:12px}
.m-stats b{display:block;font-size:1.15rem}
.m-stats span{color:var(--muted);font-size:.78rem;font-weight:600}
/* Share */
.share-prev{width:min(360px,80vw);border-radius:22px;box-shadow:0 30px 80px rgba(0,0,0,.5);margin:26px auto 0;display:block}
.footer{margin-top:40px;color:var(--muted);font-size:.8rem}
/* Strecken-Heatmap */
.heatbox{position:relative}
#heatmap{height:min(66vh,640px);border-radius:var(--radius);overflow:hidden;border:1px solid var(--line);background:#050608}
#heatmap .leaflet-tile-pane{filter:brightness(.62) saturate(0) contrast(1.1)}
#heatmap .leaflet-overlay-pane path{mix-blend-mode:screen}
.heat-legend{position:absolute;left:16px;bottom:14px;z-index:500;display:flex;align-items:center;gap:10px;padding:8px 14px;border-radius:99px;background:rgba(8,9,13,.78);border:1px solid var(--line);font-size:.75rem;font-weight:600;color:var(--muted);backdrop-filter:blur(8px)}
.heat-legend i{width:110px;height:6px;border-radius:99px;background:linear-gradient(90deg,rgba(255,77,26,.25),#ff7a2e,#ffc27a,#fff)}
/* Road to Ironman */
.tri-head{display:grid;grid-template-columns:1fr auto;gap:28px;align-items:end}
@media(max-width:860px){.tri-head{grid-template-columns:1fr}}
.countdown{text-align:right}
.countdown .n{font-family:var(--display);font-weight:900;font-size:clamp(3.4rem,8vw,6.4rem);line-height:.9;letter-spacing:-.05em;font-variant-numeric:tabular-nums;background:linear-gradient(180deg,#fff,var(--c3));-webkit-background-clip:text;background-clip:text;color:transparent}
.countdown .u{font-weight:700;color:var(--muted);font-size:.9rem;letter-spacing:.04em}
.tri-rings{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:16px;margin-top:26px}
.tri-ring{display:grid;grid-template-columns:104px 1fr;gap:18px;align-items:center}
.tri-ring svg{width:104px;height:104px;transform:rotate(-90deg)}
.tri-ring circle{fill:none;stroke-width:9;stroke-linecap:round}
.tri-ring .trk{stroke:rgba(255,255,255,.08)}
.tri-ring .val{transition:stroke-dashoffset 1.8s var(--ease) var(--d,.3s)}
.tri-ring .pctc{position:relative}
.tri-ring .pctc b{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-family:var(--display);font-weight:800;font-size:1.25rem;letter-spacing:-.03em}
.tri-ring h4{font-size:.78rem;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);font-weight:700}
.tri-ring .big2{font-family:var(--display);font-weight:800;font-size:1.5rem;letter-spacing:-.03em;margin:2px 0 4px;font-variant-numeric:tabular-nums}
.tri-ring .pace{margin-top:8px;font-size:.84rem;font-weight:600;color:var(--muted)}
.tri-ring .pace b{color:#fff}
.gain{display:inline-block;margin-left:6px;padding:1px 8px;border-radius:99px;font-size:.72rem;font-weight:800;background:rgba(52,211,153,.16);color:#6ee7b7}
.journey{position:relative;margin:34px 0 8px;height:92px}
.journey .rail{position:absolute;left:0;right:0;top:44px;height:4px;border-radius:99px;background:rgba(255,255,255,.08);overflow:hidden}
.journey .rail i{position:absolute;inset:0 auto 0 0;width:0;border-radius:99px;background:linear-gradient(90deg,#3ec1ff,#1ed760,#ffc53d,var(--c3));transition:width 2.2s var(--ease) .4s}
.in .journey .rail i{width:var(--w)}
.journey .mk{position:absolute;top:0;transform:translateX(-50%);text-align:center;white-space:nowrap;font-size:.74rem;font-weight:700;color:var(--muted)}
.journey .mk::after{content:"";display:block;width:12px;height:12px;border-radius:50%;margin:8px auto 0;background:#0b0d12;border:2px solid var(--mc,#fff)}
.journey .mk b{display:block;color:#fff;font-size:.8rem}
.journey .mk.goal::after{width:18px;height:18px;margin-top:5px;background:var(--c3);border-color:#fff;box-shadow:0 0 0 6px color-mix(in srgb,var(--c3) 25%,transparent)}
.journey .mk.lo{top:58px}.journey .mk.lo::after{position:absolute;top:-18px;left:50%;margin:0 0 0 -6px}
.journey .mk.goal::after{margin:5px -9px 0 auto}
.journey .ax{position:absolute;top:104px;font-size:.68rem;color:rgba(255,255,255,.35);font-weight:600;transform:translateX(-50%)}
.journey{height:124px}
.tri-mon{display:grid;grid-template-columns:repeat(12,1fr);grid-template-rows:1fr auto;gap:0 clamp(3px,.8vw,10px);height:170px}
.tri-mon .col{display:flex;flex-direction:column-reverse;height:100%;justify-content:flex-start;gap:2px}
.tri-mon .col i{display:block;border-radius:4px;height:0;transition:height 1.1s var(--ease) var(--d,0s)}
.tri-mon .lab{grid-row:2;text-align:center;font-size:.7rem;font-weight:700;color:var(--muted);margin-top:6px}
.chip.ghost{background:transparent}
/* ---- Modernes Grund-Design ---- */
:root{--card:linear-gradient(180deg,rgba(255,255,255,.065),rgba(255,255,255,.022));--line:rgba(255,255,255,.1);--muted:rgba(232,236,245,.62);--radius:20px}
html{background:#08090d}
body{letter-spacing:-.006em;font-feature-settings:'cv11','ss01'}
.big,.mid,.mega,.stat .num,.donut-center .num,.sport-row .pct,.mini-stats .card b,.mcard h4,.trow .no,.tour .rank,.rec .v,.hnum,.face.front .v,.persona h3{font-family:var(--display);font-weight:800;letter-spacing:-.035em;font-variant-numeric:tabular-nums}
.big{line-height:1.04}
.mega{font-weight:900;letter-spacing:-.065em}
.mega span{animation:riseIn 1.2s var(--ease) both;animation-delay:calc(var(--i)*.08s + .2s)}
@keyframes riseIn{from{transform:translateY(50px);opacity:0;filter:blur(10px)}}
.floaters{display:none}
.blob{opacity:.3;filter:blur(110px)}
.b3{opacity:.16}
.slide .bg::after{opacity:1;background-image:linear-gradient(rgba(255,255,255,.04) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.04) 1px,transparent 1px);background-size:56px 56px;-webkit-mask-image:radial-gradient(ellipse 75% 60% at 50% 35%,#000 10%,transparent 75%);mask-image:radial-gradient(ellipse 75% 60% at 50% 35%,#000 10%,transparent 75%)}
.kicker{display:inline-flex;align-items:center;gap:10px;font-size:.72rem;font-weight:700;letter-spacing:.18em}
.kicker::before{content:"";width:22px;height:1px;background:currentColor;opacity:.7}
.hl{text-shadow:none;background:linear-gradient(95deg,var(--c3),color-mix(in srgb,var(--c3) 45%,#fff));-webkit-background-clip:text;background-clip:text;color:transparent}
.card,.stat,.flip .face,.tablewrap{border-radius:var(--radius)}
.card,.stat{border-color:var(--line);box-shadow:inset 0 1px 0 rgba(255,255,255,.06),0 24px 60px -30px rgba(0,0,0,.7)}
.stat::before{opacity:.13;filter:blur(40px)}
.stat .unit{font-weight:700;letter-spacing:.02em}
.reveal{transform:translateY(26px);filter:blur(4px)}
.pop{transform:scale(.85)}
#progress{height:2px;background:linear-gradient(90deg,rgba(255,255,255,.5),#fff);box-shadow:none}
#dots{gap:10px}
#dots a{width:6px;height:6px;background:rgba(255,255,255,.25)}
#dots a.on{transform:none;height:22px;border-radius:99px;box-shadow:none}
.cta{font-weight:700;letter-spacing:-.01em;box-shadow:0 10px 30px -10px rgba(255,255,255,.45)}
.btn,.chip{font-weight:600}
.chip.on{background:#fff;color:#0b0b10;border-color:#fff}
.opt{border-width:1px;font-weight:700;border-radius:16px}
.persona .emo{animation:none}
.heart{filter:drop-shadow(0 0 28px rgba(255,23,68,.55))}
.modal-card{background:linear-gradient(180deg,#131621,#0c0e14)}
th{background:#11141c}
.scrollhint{display:none}
.pill{display:inline-flex;align-items:center;gap:10px;white-space:nowrap;max-width:100%;flex-wrap:wrap;justify-content:center;margin-top:22px;padding:9px 16px;border-radius:99px;border:1px solid var(--line);background:rgba(255,255,255,.05);font-size:.86rem;font-weight:600;color:var(--muted);backdrop-filter:blur(8px)}
.pill b{color:#fff}
/* ==== v3: Animationen ==== */
.reveal{transition:opacity 1.3s var(--ease) calc(var(--d,0s)*1.6 + .1s),transform 1.4s var(--ease) calc(var(--d,0s)*1.6 + .1s),filter 1.3s var(--ease) calc(var(--d,0s)*1.6 + .1s)}
.pop{transition:all 1.1s cubic-bezier(.3,1.5,.4,1) calc(var(--d,0s)*1.6 + .1s)}
.bar i{transition:width 2.2s var(--ease) calc(var(--d,.2s)*1.5 + .3s)}
.w{display:inline-block;opacity:0;transform:translateY(.6em) rotate(4deg);filter:blur(10px);transition:opacity 1s var(--ease),transform 1.1s var(--ease),filter 1s var(--ease);transition-delay:calc(var(--wi)*.1s + .15s)}
.in .w{opacity:1;transform:none;filter:none}
.hl{background-image:linear-gradient(95deg,var(--c3) 0%,color-mix(in srgb,var(--c3) 30%,#fff) 50%,var(--c3) 100%);background-size:200% auto;animation:shimmer 5s linear infinite}
.hl .w{background:inherit;background-size:200% auto;-webkit-background-clip:text;background-clip:text;color:transparent;animation:shimmer 5s linear infinite}
@keyframes shimmer{to{background-position:-200% center}}
.bump{animation:bump .7s cubic-bezier(.3,1.6,.4,1)}
@keyframes bump{40%{transform:scale(1.12)}}
.pt{position:absolute;bottom:-12px;width:var(--sz,3px);height:var(--sz,3px);border-radius:50%;background:var(--c3);box-shadow:0 0 10px var(--c3);opacity:0;animation:rise var(--dur,12s) linear var(--del,0s) infinite}
@keyframes rise{0%{transform:translate(0,0);opacity:0}12%{opacity:.55}85%{opacity:.3}100%{transform:translate(var(--dx,0),-108vh);opacity:0}}
.floaters{display:block!important}.floaters span{font-size:2rem;opacity:0}
.card,.stat{position:relative}
.card.clickable::after,.stat::after{content:"";position:absolute;inset:0;border-radius:inherit;pointer-events:none;background:radial-gradient(420px circle at var(--mx,50%) var(--my,50%),rgba(255,255,255,.14),transparent 45%);opacity:0;transition:opacity .35s}
.card.clickable:hover::after,.stat:hover::after{opacity:1}
.popin{animation:popin .6s cubic-bezier(.3,1.5,.4,1)}
@keyframes popin{from{transform:scale(.8);opacity:0}}
/* Satellitenkarten */
.sat{width:100%;height:100%;display:block;background:#0d1520}
.sat-box{padding:0!important;overflow:hidden;position:relative;border-radius:16px}
.sat .kb{transform-box:view-box;transform-origin:50% 50%}
.in .sat .kb{animation:kb 24s ease-in-out infinite alternate}
@keyframes kb{to{transform:scale(1.14) translate(-1.5%,1.2%)}}
.sat .cas,.sat .rt{fill:none;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:1;stroke-dashoffset:1}
.sat .cas{stroke:rgba(0,0,0,.55)}
.in .sat .cas,.in .sat .rt{animation:drawRt 4s var(--ease) .6s forwards}
.modal .sat .cas,.modal .sat .rt,.sat.now .cas,.sat.now .rt{animation:drawRt 2.6s var(--ease) forwards}
@keyframes drawRt{to{stroke-dashoffset:0}}
.sat .mk{stroke:#fff;stroke-width:2.5;opacity:0;transition:opacity .6s}
.in .sat .mk,.modal .sat .mk{opacity:1;transition-delay:3.6s}
.sat .runner{fill:#fff;opacity:0;filter:drop-shadow(0 0 6px #fff)}
.in .sat .runner,.modal .sat .runner{opacity:1;transition:opacity .6s 4.2s}
.msat{height:120px;border-radius:12px;overflow:hidden;margin-top:10px}
.tour .rbox.sat-box,.race .rbox.sat-box{background:#0d1520}
/* Karte */
.mapwrap{position:relative}
.mapdate{position:absolute;left:14px;bottom:30px;z-index:500;padding:10px 16px;border-radius:14px;background:rgba(8,9,13,.84);border:1px solid var(--line);font-weight:600;font-size:.9rem;backdrop-filter:blur(8px);opacity:0;transform:translateY(10px);transition:all .4s;max-width:78%;pointer-events:none}
.mapdate.on{opacity:1;transform:none}.mapdate small{margin-left:10px;color:var(--muted)}
.playbtn{position:absolute;left:58px;top:12px;z-index:500;padding:9px 16px;border-radius:99px;background:#fff;color:#111;font-weight:800;font-size:.85rem;box-shadow:0 8px 24px rgba(0,0,0,.4)}
.leaflet-control-layers-toggle{background-image:none!important;display:flex!important;align-items:center;justify-content:center;font-size:20px;text-decoration:none}
.leaflet-control-layers-toggle::after{content:'🗺️'}
.leaflet-control-layers label{color:#fff;font-weight:600}
/* Quiz */
.qprog{display:flex;gap:12px;align-items:center;justify-content:center;flex-wrap:wrap;margin-bottom:20px;font-weight:700;font-size:.85rem;color:var(--muted)}
.qprog b,.qprog .qscore{padding:6px 14px;border-radius:99px;background:rgba(255,255,255,.1);color:#fff}
.quiz{display:grid;grid-template-columns:1fr 1fr;gap:12px;width:min(780px,100%)}
.quiz.q5{grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}
@media(max-width:620px){.quiz{grid-template-columns:1fr}}
.opt{display:flex;gap:14px;align-items:center;opacity:0;transform:translateY(24px) scale(.96);transition:opacity .8s var(--ease) calc(var(--d,0s)*1.6 + .5s),transform .8s var(--ease) calc(var(--d,0s)*1.6 + .5s),background .3s,border-color .3s}
.in .opt{opacity:1;transform:none}
.in .opt:hover{transform:translateY(-3px);background:rgba(255,255,255,.18)}
.in .opt.right{transform:scale(1.04)}
.quiz.done .opt{transition-delay:0s!important}
.ol{width:34px;height:34px;flex:0 0 34px;border-radius:10px;display:flex;align-items:center;justify-content:center;background:rgba(255,255,255,.12);font-weight:800;font-size:.9rem}
.quiz-ans{text-align:center}
/* Höhenmeter */
.mtns{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-end;margin:24px 0 6px}
.mtn-w{width:clamp(86px,11vw,140px);text-align:center;font-weight:800;font-size:.85rem;color:var(--muted)}
.mtn{width:100%;display:block}
.mtn .fill{transform-box:fill-box;transform-origin:50% 100%;transform:scaleY(0);transition:transform 2s var(--ease) var(--d2,1s)}
.in .mtn .fill{transform:scaleY(var(--f))}
.mtn-more{font-family:var(--display);font-size:2rem;font-weight:800;padding:0 10px 30px}
/* Meilensteine */
.ms-track{position:relative;height:196px;margin:26px 0 18px}
.ms-line{position:absolute;left:0;right:0;top:86px;height:4px;border-radius:9px;background:rgba(255,255,255,.1);overflow:hidden}
.ms-line i{position:absolute;inset:0 auto 0 0;width:0;background:linear-gradient(90deg,var(--c1),var(--c3));box-shadow:0 0 16px var(--c3)}
.in .ms-line i{animation:msline 5s linear .6s forwards}
@keyframes msline{to{width:100%}}
.ms-m{position:absolute;top:176px;font-size:.68rem;color:var(--muted);font-weight:700;margin-left:2px}
.ms-pin{position:absolute;transform:translateX(-50%) scale(0);transition:transform .7s cubic-bezier(.3,1.6,.4,1) var(--t);cursor:pointer;z-index:2}
.ms-pin span{display:flex;width:42px;height:42px;border-radius:50%;align-items:center;justify-content:center;font-size:1.2rem;background:#16131d;border:2px solid var(--c3);box-shadow:0 0 18px color-mix(in srgb,var(--c3) 50%,transparent)}
.ms-pin.up{top:16px}.ms-pin.dn{top:116px}
.ms-pin::after{content:"";position:absolute;left:50%;width:2px;margin-left:-1px;background:var(--c3);opacity:.55}
.ms-pin.up::after{top:42px;height:28px}.ms-pin.dn::after{bottom:42px;height:28px}
.ms-tick{position:absolute;top:82px;width:10px;height:10px;margin-left:-5px;border-radius:50%;background:var(--c3);box-shadow:0 0 10px var(--c3);transform:scale(0);transition:transform .5s var(--ease) var(--t)}
.in .ms-tick{transform:scale(1)}
.in .ms-pin{transform:translateX(-50%) scale(1)}
.ms-pin:hover span{transform:scale(1.2)}
.ms-pin em{position:absolute;top:-6px;right:-8px;min-width:20px;height:20px;padding:0 5px;border-radius:99px;background:var(--c3);color:#111;font-style:normal;font-size:.7rem;font-weight:800;display:flex;align-items:center;justify-content:center}
.ms-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:12px}
.ms-card{display:grid;grid-template-columns:46px 1fr;gap:12px;align-items:center;padding:14px 16px;opacity:0;transform:translateY(24px);transition:opacity .8s var(--ease) var(--t),transform .8s var(--ease) var(--t)}
.in .ms-card{opacity:1;transform:none}
.ms-card.msbig{border-color:color-mix(in srgb,var(--c3) 60%,transparent)}
.ms-card h4{font-size:1rem;font-weight:800;margin:2px 0}
.ms-card .date{font-size:.72rem;font-weight:800;letter-spacing:.1em;text-transform:uppercase;color:var(--c3)}
.ms-emo{font-size:1.9rem;text-align:center}
.ms-more{margin-top:18px}.ms-more summary{cursor:pointer;font-weight:700;color:var(--muted);list-style:none}
.ms-more summary::before{content:"＋ "}.ms-more[open] summary::before{content:"－ "}
.ms-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}.ms-chips small{color:var(--muted);margin-left:4px}
/* Fun-Spotlight */
.spot{display:grid;grid-template-columns:1fr auto;gap:18px;align-items:center;overflow:hidden;margin-top:8px}
.spot-in{display:flex;gap:20px;align-items:center}
.spot-emo{font-size:3.6rem;flex:0 0 auto}
.spot-v{font-family:var(--display);font-weight:800;font-size:clamp(1.4rem,2.6vw,2.2rem);letter-spacing:-.03em}
.spot-t{color:var(--muted);font-weight:600;margin-top:4px}
.spot.swap .spot-in{animation:spotin .9s var(--ease)}
@keyframes spotin{from{opacity:0;transform:translateY(16px);filter:blur(6px)}}
.spot-bar{position:absolute;left:0;bottom:0;height:3px;width:0;background:var(--c3)}
.spot.swap .spot-bar{animation:spotbar 7s linear forwards}
@keyframes spotbar{to{width:100%}}
@media(max-width:700px){.spot{grid-template-columns:1fr}}
/* Vergleich */
.cmp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:14px;margin-top:8px}
.cmp .lbl{color:var(--muted);font-weight:700;font-size:.75rem;letter-spacing:.1em;text-transform:uppercase}
.cmp .v{font-family:var(--display);font-weight:800;font-size:2rem;letter-spacing:-.03em;margin:4px 0}
.cmp .v small{font-size:1rem;color:var(--muted)}
.cmp .pv{color:var(--muted);font-size:.85rem;font-weight:600;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.cmp .delta{margin:0}
.yb{display:flex;align-items:flex-end;gap:6px;height:70px;margin-top:12px}
.yb div{flex:1;display:flex;flex-direction:column;align-items:stretch;justify-content:flex-end;gap:4px;height:100%}
.yb i{display:block;border-radius:6px 6px 2px 2px;background:rgba(255,255,255,.22);height:0;transition:height 1.4s var(--ease) calc(var(--d,0s) + .4s)}
.yb i.cur{background:var(--c3);box-shadow:0 0 14px color-mix(in srgb,var(--c3) 60%,transparent)}
.in .yb i{height:var(--h)}
.yb span{font-size:.65rem;color:var(--muted);font-weight:700;text-align:center}
.in .cumc .ln{animation:drawRt 3s var(--ease) var(--d,0s) both}
.cumc .ln{fill:none;stroke-dasharray:1;stroke-dashoffset:1;stroke-linecap:round;stroke-linejoin:round}
.yearnav{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:18px}
.yearnav a{text-decoration:none}
/* Story-Modus */
#segs{position:fixed;top:8px;left:12px;right:12px;z-index:60;display:none;gap:4px}
#segs i{flex:1;height:3px;border-radius:3px;background:rgba(255,255,255,.25);overflow:hidden;position:relative}
#segs i b{position:absolute;inset:0;width:0;background:#fff}
#storyctl{position:fixed;top:20px;right:16px;z-index:61;display:none;gap:8px}
#storyctl button{width:40px;height:40px;border-radius:50%;background:rgba(0,0,0,.45);border:1px solid var(--line);font-size:1rem;backdrop-filter:blur(8px)}
body.story #segs,body.story #storyctl{display:flex}
body.story #dots,body.story #progress{display:none}
body.story .slide{scroll-snap-align:start}
.storybtn{margin-top:14px;padding:12px 26px;border-radius:99px;border:1px solid rgba(255,255,255,.35);font-weight:700;background:rgba(255,255,255,.08)}
.storyhint{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);z-index:61;padding:8px 16px;border-radius:99px;background:rgba(0,0,0,.6);font-size:.8rem;font-weight:700;opacity:0;transition:opacity .4s;pointer-events:none}
.storyhint.on{opacity:1}
/* Gefühl, Material, Gipfel */
.feelbar{display:grid;grid-template-columns:44px 110px 1fr 54px;gap:12px;align-items:center;margin:8px 0;font-weight:700}
.feelbar .e{font-size:1.7rem;text-align:center}
.feelbar .bar{height:16px;margin:0}
.feelbar span:last-child{text-align:right;color:var(--muted)}
.gear{padding:18px;display:flex;flex-direction:column;gap:8px}
.gear .e{font-size:2.4rem}
.gear h4{font-size:1.15rem;font-weight:800}
.gear .life{height:8px;border-radius:9px;background:rgba(255,255,255,.1);overflow:hidden;margin-top:4px}
.gear .life i{display:block;height:100%;width:0;background:linear-gradient(90deg,#1ed760,#ffc53d,#ff4d6d);transition:width 2s var(--ease) .6s}
.in .gear .life i{width:var(--w)}
.summit{display:grid;grid-template-columns:52px 1fr auto;gap:14px;align-items:center;padding:14px 16px}
.summit .e{font-size:2rem;text-align:center}
.summit h4{font-size:1.02rem;font-weight:800}
.summit .ele{font-family:var(--display);font-weight:800;font-size:1.3rem}
/* Fortschritt */
.prog-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:14px;margin-top:22px}
.prog{padding:18px 18px 12px}
.prog .t{display:flex;justify-content:space-between;align-items:center;gap:10px;font-weight:800;font-size:.8rem;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.prog .v{font-family:var(--display);font-weight:800;font-size:1.7rem;letter-spacing:-.03em;margin:8px 0 2px;display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.prog .v small{font-size:.95rem;color:var(--muted);font-weight:700}
.prog .v .arr{color:var(--muted);font-size:1.2rem}
.prog .delta{margin:0}
.prog svg{width:100%;height:auto;display:block;margin-top:8px;overflow:visible}
.prog .pl{fill:none;stroke-width:3;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:1;stroke-dashoffset:1}
.in .prog .pl{animation:drawRt 2.4s var(--ease) var(--d,.4s) forwards}
.prog .pd{opacity:0;transition:opacity .4s calc(var(--d,.4s) + 2s)}
.in .prog .pd{opacity:1}
.prog .ax{fill:rgba(255,255,255,.45);font-size:10px;font-weight:700;font-family:Inter,system-ui}
/* Quiz-Einheit */
.qact{display:grid;grid-template-columns:150px 1fr;gap:16px;align-items:center;text-align:left;margin:16px auto 0;max-width:560px;padding:12px}
.qact .sat-box,.qact .qemo{height:100px;border-radius:12px}
.qact .qemo{display:flex;align-items:center;justify-content:center;font-size:2.6rem;background:rgba(255,255,255,.06)}
.qact h4{font-size:1.05rem;font-weight:800}
@media(max-width:520px){.qact{grid-template-columns:1fr}}
/* Sport-Highlights & Abenteuer */
.shl{display:flex;flex-direction:column;gap:10px;padding:14px}
.shl .rbox{aspect-ratio:1.6;border-radius:14px;overflow:hidden;background:rgba(0,0,0,.25);display:flex;align-items:center;justify-content:center}
.shl .rbox.big-emo{font-size:3.6rem;background:linear-gradient(135deg,color-mix(in srgb,var(--sc) 45%,transparent),rgba(0,0,0,.3))}
.shl .tag{display:inline-flex;gap:6px;align-items:center;font-size:.72rem;font-weight:800;letter-spacing:.1em;text-transform:uppercase;color:var(--sc)}
.shl h4{font-size:1.08rem;font-weight:800;line-height:1.25}
.adv{display:grid;grid-template-columns:120px 1fr;gap:16px;align-items:center;padding:14px}
.adv .rbox{height:96px;border-radius:12px;overflow:hidden;display:flex;align-items:center;justify-content:center;background:rgba(255,255,255,.06);font-size:2.6rem}
.adv .k{font-size:.7rem;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--c3)}
.adv h4{font-size:1.05rem;font-weight:800;margin:3px 0}
@media(max-width:520px){.adv{grid-template-columns:1fr}}
/* Share-Studio */
.studio{display:grid;grid-template-columns:minmax(260px,400px) 1fr;gap:34px;align-items:start;margin-top:30px;text-align:left}
@media(max-width:900px){.studio{grid-template-columns:1fr}}
.studio-prev{position:relative;display:flex;justify-content:center}
.studio-prev canvas{width:auto;height:auto;max-width:100%;max-height:74vh;border-radius:22px;box-shadow:0 30px 80px rgba(0,0,0,.55)}
.studio-load{position:absolute;top:14px;left:50%;transform:translateX(-50%);padding:6px 14px;border-radius:99px;background:rgba(0,0,0,.7);font-size:.8rem;font-weight:700;opacity:0;transition:opacity .3s}
.studio-load.on{opacity:1}
.ctl{margin-bottom:16px}.ctl label{display:block;font-weight:800;font-size:.8rem;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);margin-bottom:8px}
.ctl .chips{margin:0}
.swatches{display:flex;gap:10px;flex-wrap:wrap}
.sw{width:42px;height:42px;border-radius:12px;border:2px solid transparent;transition:transform .2s}
.sw.on{border-color:#fff;transform:scale(1.1)}
.studio-actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:20px}
.studio-actions .cta{margin:0;text-decoration:none}

@media(max-width:700px){#dots{display:none}.slide{padding:10vh 5vw 8vh}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}.reveal,.pop{opacity:1;transform:none;filter:none}}
/* ==== Profilbild ==== */
.avatar{position:relative;width:120px;height:120px;border-radius:50%;margin:0 auto 22px;padding:5px;isolation:isolate;flex:none}
.avatar::before{content:"";position:absolute;inset:0;border-radius:50%;z-index:-1;background:conic-gradient(from 0deg,var(--c1),var(--c2),var(--c3),var(--c1));animation:avspin 7s linear infinite}
.avatar::after{content:"";position:absolute;inset:-18px;border-radius:50%;z-index:-2;background:radial-gradient(circle,color-mix(in srgb,var(--c3) 50%,transparent),transparent 68%);filter:blur(10px);animation:avglow 3.5s ease-in-out infinite alternate}
.avatar img{display:block;width:100%;height:100%;border-radius:50%;object-fit:cover;border:4px solid var(--base);background:var(--base)}
.avatar.sm{width:88px;height:88px;padding:4px;margin-bottom:16px}
@keyframes avspin{to{transform:rotate(360deg)}}
@keyframes avglow{from{opacity:.45;transform:scale(.92)}to{opacity:.9;transform:scale(1.06)}}
/* ==== Animations-Engine v4 ==== */
:root{--tm:1.8}
.reveal{transition:opacity calc(1.1s*var(--tm)) var(--ease) var(--d,0s),transform calc(1.3s*var(--tm)) var(--ease) var(--d,0s),filter calc(1.1s*var(--tm)) var(--ease) var(--d,0s),clip-path calc(1.3s*var(--tm)) var(--ease) var(--d,0s)}
.pop{transition:opacity calc(.9s*var(--tm)) var(--ease) var(--d,0s),transform calc(1.2s*var(--tm)) cubic-bezier(.3,1.45,.4,1) var(--d,0s)}
.bar i{transition:width calc(1.7s*var(--tm)) var(--ease) var(--d,.3s)}
.mcol .stack{transition:height calc(1.3s*var(--tm)) var(--ease) var(--d,0s)}
.chart .ln{transition:stroke-dashoffset calc(2.4s*var(--tm)) var(--ease) var(--d,0s)}
.chart .area{transition:opacity calc(1.4s*var(--tm)) var(--ease) calc(var(--d,0s) + 1s)}
.in .prog .pl{animation:drawRt calc(2.2s*var(--tm)) var(--ease) var(--d,.4s) forwards}
.donut circle{transition:stroke-dasharray calc(1.8s*var(--tm)) var(--ease) var(--d,0s),stroke-width .3s}
.heat i{transition:transform calc(.6s*var(--tm)) cubic-bezier(.3,1.6,.4,1) calc(var(--hd,0s) + var(--d,0s)*1.6)}
.clock .sp{transition:transform calc(1s*var(--tm)) cubic-bezier(.3,1.5,.4,1) calc(var(--hd,0s) + var(--d,0s)*1.5)}
.opt{transition:opacity calc(.8s*var(--tm)) var(--ease) var(--d,0s),transform calc(.9s*var(--tm)) var(--ease) var(--d,0s),background .3s,border-color .3s}
.wm{display:inline-block;overflow:hidden;vertical-align:bottom;padding:0 .05em .12em;margin:0 -.05em -.12em}
.w{display:inline-block;opacity:1;filter:none;transform:translateY(108%) rotate(5deg);transform-origin:0 100%;transition:transform calc(1.05s*var(--tm)) cubic-bezier(.2,.85,.2,1) calc(var(--bd,0s) + var(--wi)*.075s*var(--tm))}
.in .w{transform:none}
.od{display:inline-block;height:1.04em;overflow:hidden;vertical-align:top;line-height:1.04}
.odr{display:flex;flex-direction:column;transform:translateY(0);transition:transform calc(2.4s*var(--tm)) cubic-bezier(.16,.84,.24,1) var(--od,0s)}
.odr span{display:block;height:1.04em;line-height:1.04}
.odgo .odr{transform:translateY(calc(var(--n)*-1.04em))}
.ods{display:inline-block}
.dz-par .slide>.content{transform:translateY(calc(var(--p,0)*70px)) scale(calc(1 - var(--fo,0)*.08));opacity:calc(1 - var(--fo,0)*1.5);transition:none}
.dz-par .slide>.bg .blob{translate:0 calc(var(--p,0)*-160px)}
.tilting{transition:transform .2s ease-out!important;will-change:transform}
.big .hl{background:none;-webkit-background-clip:border-box;background-clip:border-box}
.big .hl .w{background-image:linear-gradient(95deg,var(--c3) 0%,color-mix(in srgb,var(--c3) 30%,#fff) 50%,var(--c3) 100%);background-size:200% auto;-webkit-background-clip:text;background-clip:text;color:transparent;animation:shimmer 5s linear infinite}
.w.ew,.hl .w.ew{background:none!important;-webkit-background-clip:border-box!important;background-clip:border-box!important;color:#fff!important;-webkit-text-fill-color:#fff!important;animation:none!important}
#glow{position:fixed;left:0;top:0;width:640px;height:640px;margin:-320px 0 0 -320px;border-radius:50%;pointer-events:none;z-index:3;background:radial-gradient(circle,rgba(255,255,255,.07),transparent 62%);mix-blend-mode:screen;transition:opacity .4s;opacity:0}
body.glow-on #glow{opacity:1}
.ms-card{transition:opacity calc(.8s*var(--tm)) var(--ease) var(--t),transform calc(.9s*var(--tm)) var(--ease) var(--t)}
.in .ms-line i{animation-duration:calc(5s*var(--tm)*.7);animation-delay:calc(.6s*var(--tm)*.7)}
.slide.in .bg .blob{animation-play-state:running}
.slide .bg{transition:filter calc(1.6s*var(--tm)) var(--ease)}
.slide:not(.in) .bg{filter:saturate(.6) brightness(.8)}
@media (prefers-reduced-motion:reduce){.w,.odr{transition:none!important;transform:none!important}.dz-par .slide>.content{transform:none;opacity:1}}
/*__DESIGN_CSS__*/
</style>
</head>
<body>
<div id="progress"></div><div id="segs"></div><div id="storyctl"><button id="storypause" title="Pause (P)">⏸</button><button id="storyexit" title="Beenden (Esc)">✕</button></div><div class="storyhint" id="storyhint"></div>
<nav id="dots"></nav>
<div id="tip"></div>
<canvas id="confetti"></canvas>
<main id="app"></main>
<div id="modal" class="modal"><div class="modal-card"><button class="close" aria-label="Schließen">×</button><div id="modal-body"></div></div></div>
<script>window.__DESIGN=__DESIGN_CFG__</script>
<script id="data" type="application/json">__DATA__</script>
__LEAFLET_JS__
<script>
(function(){
'use strict';
const D=JSON.parse(document.getElementById('data').textContent);
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>Array.from(r.querySelectorAll(s));
const G=D.groups,M=D.meta,T=D.totals,P=D.prev;
const A={};D.acts.forEach(a=>A[a.id]=a);
const MONTHS=['Januar','Februar','März','April','Mai','Juni','Juli','August','September','Oktober','November','Dezember'];
const MS=['Jan','Feb','Mär','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez'];
const WD=['Mo','Di','Mi','Do','Fr','Sa','So'];
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nf=(x,d=0)=>(x==null||isNaN(x))?'–':Number(x).toLocaleString('de-DE',{minimumFractionDigits:d,maximumFractionDigits:d});
const fdur=s=>{s=Math.round(s||0);const h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+':'+String(m).padStart(2,'0')+' h':m+' min'};
const fhm=h=>fdur(h*3600);
const mmss=s=>{s=Math.round(s);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
const fdate=(iso,o)=>new Date(iso+'T12:00:00').toLocaleDateString('de-DE',o||{day:'numeric',month:'long'});
const gc=g=>(G[g]||G.other).color,ge=g=>(G[g]||G.other).emoji,gl=g=>(G[g]||G.other).label;
const dist=a=>a.g==='swim'?nf(a.dist)+' m':nf(a.dist/1000,1)+' km';
const tempo=a=>{if(!a.dist||!a.dur)return null;if(a.g==='swim')return mmss(a.dur/a.dist*100)+' /100 m';if(a.g==='run'||a.g==='hike')return mmss(a.dur/a.dist*1000)+' /km';return nf(a.dist/a.dur*3.6,1)+' km/h'};
const hexA=(h,a)=>{h=h.replace('#','');const n=parseInt(h.length===3?h.split('').map(c=>c+c).join(''):h,16);return `rgba(${n>>16&255},${n>>8&255},${n&255},${a})`};
const isoD=d=>d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');
const ESRI='https://server.arcgisonline.com/ArcGIS/rest/services/';
const TS=256,mX=(lon,z)=>(lon+180)/360*TS*Math.pow(2,z),mY=(lat,z)=>{const s=Math.sin(Math.max(-85,Math.min(85,lat))*Math.PI/180);return(.5-Math.log((1+s)/(1-s))/(4*Math.PI))*TS*Math.pow(2,z)};
const satURL=(z,x,y)=>`${ESRI}World_Imagery/MapServer/tile/${z}/${y}/${x}`;
function satView(rs,W,H,pad){let a0=90,a1=-90,o0=180,o1=-180;rs.forEach(r=>r.forEach(p=>{if(p[0]<a0)a0=p[0];if(p[0]>a1)a1=p[0];if(p[1]<o0)o0=p[1];if(p[1]>o1)o1=p[1]}));
 let z=17;for(;z>3;z--){if(mX(o1,z)-mX(o0,z)<=W*(1-pad)&&mY(a0,z)-mY(a1,z)<=H*(1-pad))break}
 return{z,ox:(mX(o0,z)+mX(o1,z))/2-W/2,oy:(mY(a0,z)+mY(a1,z))/2-H/2}}
let satN=0;
function satSVG(ids0,W,H,o){o=o||{};const ids=ids0.filter(id=>D.routes[id]&&D.routes[id].length>1);
 if(!ids.length){const a=A[ids0[0]];return `<div class="noroute">${ge(a&&a.g)}</div>`}
 const rs=ids.map(id=>D.routes[id]),v=satView(rs,W,H,o.pad==null?.2:o.pad),n=Math.pow(2,v.z),u=++satN,att=o.eager?'href':'data-src';
 let tiles='';for(let x=Math.floor(v.ox/TS);x<=Math.floor((v.ox+W)/TS);x++)for(let y=Math.max(0,Math.floor(v.oy/TS));y<=Math.min(n-1,Math.floor((v.oy+H)/TS));y++)
  tiles+=`<image ${att}="${satURL(v.z,((x%n)+n)%n,y)}" x="${(x*TS-v.ox).toFixed(1)}" y="${(y*TS-v.oy).toFixed(1)}" width="${TS+1}" height="${TS+1}" preserveAspectRatio="none"/>`;
 const P=r=>r.map((p,i)=>(i?'L':'M')+(mX(p[1],v.z)-v.ox).toFixed(1)+' '+(mY(p[0],v.z)-v.oy).toFixed(1)).join('');
 const ds=ids.map(id=>[P(D.routes[id]),o.color||gc(A[id].g)]),sw=o.sw||Math.max(2.2,Math.min(4.5,W/150));
 let extra='';
 if(ids.length===1){const r=rs[0],q=p=>[(mX(p[1],v.z)-v.ox).toFixed(1),(mY(p[0],v.z)-v.oy).toFixed(1)],st=q(r[0]),en=q(r[r.length-1]),km=(A[ids[0]].dist||8000)/1000;
  extra=`<circle class="mk" cx="${en[0]}" cy="${en[1]}" r="${(sw*1.7).toFixed(1)}" fill="#ff4d6d"/><circle class="mk" cx="${st[0]}" cy="${st[1]}" r="${(sw*1.7).toFixed(1)}" fill="#1ed760"/><circle class="runner" r="${(sw*1.5).toFixed(1)}"><animateMotion dur="${Math.max(7,Math.min(18,km/3)).toFixed(1)}s" repeatCount="indefinite" path="${ds[0][0]}"/></circle>`}
 return `<svg class="sat${o.cls?' '+o.cls:''}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice"><defs><radialGradient id="vg${u}" r=".75"><stop offset=".5" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".6"/></radialGradient></defs><rect width="${W}" height="${H}" fill="#0d1520"/><g class="kb">${tiles}<rect width="${W}" height="${H}" fill="rgba(5,10,20,.2)"/>${ds.map(d=>`<path class="cas" d="${d[0]}" pathLength="1" style="stroke-width:${sw+4}"/><path class="rt" d="${d[0]}" pathLength="1" style="stroke:${d[1]};stroke-width:${sw}"/>`).join('')}${extra}</g><rect width="${W}" height="${H}" fill="url(#vg${u})" pointer-events="none"/></svg>`}
function splitWords(root){$$('.big',root).forEach(h=>{if(h.dataset.split)return;h.dataset.split=1;h.classList.remove('reveal');let wi=0;
 const walk=n=>{Array.from(n.childNodes).forEach(c=>{if(c.nodeType===3){const f=document.createDocumentFragment();c.textContent.split(/(\s+)/).forEach(t=>{if(!t)return;if(/^\s+$/.test(t)){f.appendChild(document.createTextNode(t));return}const m=document.createElement('span');m.className='wm';const sp=document.createElement('span');sp.className='w';if(/\p{Extended_Pictographic}|\p{Regional_Indicator}/u.test(t))sp.classList.add('ew');sp.style.setProperty('--wi',wi++);sp.textContent=t;m.appendChild(sp);f.appendChild(m)});c.replaceWith(f)}else if(c.nodeType===1&&!c.hasAttribute('data-count'))walk(c)})};walk(h)})}
const THEMES={
 intro:['#7b2ff7','#f107a3','#00e5ff','#0d0221'],numbers:['#1ed760','#0b7a3b','#c6ff00','#04130a'],
 quiz:['#ff9a00','#ff3d00','#ffe259','#1a0800'],sports:['#00c6ff','#0072ff','#7cffcb','#020b1a'],
 months:['#f72585','#7209b7','#4cc9f0','#10002b'],calendar:['#2fe39a','#00916e','#c3f73a','#03140f'],
 rhythm:['#ffb703','#fb8500','#ffd166','#170b00'],form:['#4361ee','#3a0ca3','#4cc9f0','#05051a'],
 mcards:['#ff5e62','#ff9966','#ffd166','#1a0505'],tours:['#11998e','#38ef7d','#00f5d4','#02130f'],
 home:['#8e2de2','#4a00e0','#ff4ecd','#0b0217'],map:['#00b4d8','#0077b6','#90e0ef','#020c14'],
 races:['#ff0844','#ff6a00','#ffd60a','#1a0006'],miles:['#f59e0b','#fb7185','#fcd34d','#1a1203'],
 records:['#f9d423','#ff4e50','#fc913a','#1a0a03'],power:['#ff00cc','#333399','#00dbde','#0a0018'],
 heart:['#ff1744','#c51162','#ff8a80','#1a0007'],fun:['#43e97b','#38f9d7','#fa709a','#03120c'],
 well:['#14b8a6','#6366f1','#99f6e4','#03121a'],feel:['#f472b6','#8b5cf6','#fbcfe8','#12061a'],gear:['#94a3b8','#0ea5e9','#fde68a','#0a0d12'],summ:['#22d3ee','#166534','#bbf7d0','#03110c'],prog:['#22c55e','#0ea5e9','#86efac','#03110c'],shl:['#06b6d4','#7c3aed','#67e8f9','#050b18'],adv:['#f97316','#db2777','#fde047','#140608'],elev:['#38bdf8','#1e3a8a','#bae6fd','#030a17'],cmp:['#a78bfa','#4c1d95','#f0abfc','#0a0615'],heat:['#ff4d1a','#7c2d12','#ffb36b','#060608'],tri:['#e11d48','#1d4ed8','#fb923c','#09080c'],
 persona:['#fc466b','#3f5efb','#ffd166','#0a0620'],explorer:['#64748b','#334155','#22d3ee','#0b1120'],
 outro:['#7b2ff7','#f107a3','#ffd166','#0d0221']};
Object.assign(THEMES,(window.__DESIGN||{}).themes||{});
const S=[],QS={ok:0,n:0},QORDER=[];
const HIDE=new Set(M.hide||[]);
const slide=(id,title,theme,html,enter)=>{if(!HIDE.has(id))S.push({id,title,theme,html,enter})};

function delta(k){if(!P||!P[k])return'';const p=(T[k]-P[k])/P[k]*100;return `<span class="delta ${p<0?'neg':''}" title="${M.year-1}: ${nf(P[k])}${M.prev_ytd?' (gleicher Zeitraum)':''}">${p<0?'▼':'▲'} ${nf(Math.abs(p))} % vs. ${M.year-1}${M.prev_ytd?' (bis heute)':''}</span>`}
const stat=(v,l,u,dec,i,dk)=>`<div class="stat reveal" style="--d:${.15+i*.08}s"><div class="num" data-count="${v}" data-dec="${dec||0}">0</div><div class="unit">${u||'&nbsp;'}</div><div class="lbl">${l}</div>${dk?delta(dk):''}</div>`;
function kpis(a){const k=[`⏱ ${fdur(a.dur)}`];if(a.dist)k.push(`📏 ${dist(a)}`);if(a.asc)k.push(`⛰ ${nf(a.asc)} Hm`);if(a.load)k.push(`🔥 ${nf(a.load)} TSS`);return `<div class="kpis">${k.map(x=>`<span>${x}</span>`).join('')}</div>`}
const avatarHTML=c=>M.avatar?`<div class="avatar pop ${c}" style="--d:0s"><img src="${M.avatar}" alt=""></div>`:'';
const where=a=>a.world?'🖥️ Zwift · '+esc(a.world):a.place?'📍 '+esc(a.place)+(a.dest?' → '+esc(a.dest):''):a.indoor?'🏠 Indoor':'';

function routeSVG(id,color){
 const r=D.routes[id],a=A[id];
 if(!r||r.length<2)return `<div class="noroute">${ge(a&&a.g)}</div>`;
 const k=Math.cos(r[0][0]*Math.PI/180),Q=r.map(p=>[p[1]*k,-p[0]]);
 let x0=1e9,x1=-1e9,y0=1e9,y1=-1e9;Q.forEach(([x,y])=>{x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y)});
 const w=(x1-x0)||1e-6,h=(y1-y0)||1e-6,s=88/Math.max(w,h),ox=(100-w*s)/2,oy=(100-h*s)/2;
 const pt=p=>((p[0]-x0)*s+ox).toFixed(1)+' '+((p[1]-y0)*s+oy).toFixed(1);
 const d=Q.map((p,i)=>(i?'L':'M')+pt(p)).join('');const st=pt(Q[0]).split(' ');
 return `<svg class="route" viewBox="0 0 100 100" style="--rc:${color||gc(a.g)}"><path d="${d}" pathLength="1"/><circle cx="${st[0]}" cy="${st[1]}" r="2.4"/></svg>`;
}
function profileSVG(p,color){
 if(!p||p.length<2)return'';const W=600,H=130;const xm=p[p.length-1][0]||1;let a0=1e9,a1=-1e9;p.forEach(q=>{a0=Math.min(a0,q[1]);a1=Math.max(a1,q[1])});
 const rg=Math.max(a1-a0,20),X=v=>(v/xm*W).toFixed(1),Y=v=>(H-8-(v-a0)/rg*(H-26)).toFixed(1);
 const line=p.map((q,i)=>(i?'L':'M')+X(q[0])+' '+Y(q[1])).join('');
 return `<svg class="chart" viewBox="0 -4 ${W} ${H+22}" style="margin-top:6px"><defs><linearGradient id="pg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".55"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs><path d="${line}L${W} ${H}L0 ${H}Z" fill="url(#pg)"/><path d="${line}" fill="none" stroke="${color}" stroke-width="2.5"/><text x="0" y="${H+16}">0 km</text><text x="${W}" y="${H+16}" text-anchor="end">${nf(xm,1)} km</text><text x="4" y="12">${nf(a1)} m</text><text x="4" y="${H-12}">${nf(a0)} m</text></svg>`;
}

function yearNav(){const ys=M.years||[];if(ys.length<2)return'';const sib=M.siblings||{};return `<div class="yearnav reveal" style="--d:1.1s">${ys.map(y=>y===M.year?`<span class="chip on">${y}</span>`:sib[y]?`<a class="chip" href="${sib[y]}">${y}</a>`:`<span class="chip" style="opacity:.45" title="Erzeugen mit: python3 intervals_recap.py --year ${y}">${y}</span>`).join('')}</div>`}
/* ---------- 1. Intro ---------- */
{const em=[...new Set(D.bySport.map(s=>ge(s.g)))].concat(['🔥','💪','⚡','🏆']);
 const fl=Array.from({length:22},(_,i)=>`<span style="left:${(i*37)%100}%;animation-duration:${12+(i*7)%11}s;animation-delay:${(i*1.3)%9}s">${em[i%em.length]}</span>`).join('');
 slide('intro','Start','intro',`<div class="center">${avatarHTML('')}
  <div class="kicker reveal">intervals.icu · Dein Jahresrückblick</div>
  <h1 class="mega">${String(M.year).split('').map((c,i)=>`<span style="--i:${i}">${c}</span>`).join('')}</h1>
  <p class="lead reveal" style="--d:.7s">Hey <b>${esc(M.name)}</b>! Ein ganzes Jahr Schweiß, Kilometer und Glücksmomente – verpackt in Karten, Kurven und ein paar Quizfragen.<br>Rate mit, bevor wir auflösen!</p>
  <button class="cta reveal" style="--d:.9s" data-go="1">Los geht's ↓</button>
  <button class="storybtn reveal" style="--d:1s" id="storystart">▶ Als Story abspielen</button>
  ${yearNav()}
  ${D.tri?`<div class="pill reveal" style="--d:1.05s"><span>🏊 🚴 🏃 Nächstes Ziel:</span><b>${esc(D.tri.race)}</b><span>${fdate(D.tri.date,{day:'numeric',month:'long',year:'numeric'})}</span></div>`:''}</div>
  <div class="floaters" style="position:absolute;inset:0;z-index:-1;pointer-events:none">${fl}</div><div class="scrollhint">scrollen · ↓</div>`);}

quizSlide('km');
/* ---------- 2. Zahlen ---------- */
slide('numbers','In Zahlen','numbers',`
 <div class="kicker reveal">Dein Jahr in Zahlen</div>
 <h2 class="big reveal" style="--d:.08s">Das war <span class="hl">dein Jahr</span> in Zahlen.</h2>
 <div class="stats">${stat(T.count,'Aktivitäten','',0,0,'count')}${stat(T.hours,'Stunden Training','h',0,1,'hours')}${stat(T.km,'Kilometer','km',0,2,'km')}${stat(T.active_days,'Aktive Tage','Tage',0,3,'active_days')}${stat(T.tss,'Training Load','TSS',0,4,'tss')}${stat(T.hours/Math.max(1,M.total_weeks),'Ø pro Woche','h',1,5)}</div>
 <p class="note reveal" style="--d:.7s">Das sind ${nf(T.days_pct)} % aller Tage seit dem 1. Januar · Ø ${nf(T.hours*60/Math.max(1,T.active_days))} Minuten pro aktivem Tag · ${nf(M.active_weeks)} von ${nf(M.total_weeks)} Wochen aktiv</p>`);

/* ---------- Quiz ---------- */
function quizSlide(k){const i=D.quiz.findIndex(q=>q.k===k),q=D.quiz[i];if(i<0||HIDE.has('quiz-'+k))return;QORDER.push(i);
 slide('quiz-'+k,'Quiz','quiz',`<div class="center"><div class="qprog reveal"><span>🤔 Quiz-Time</span><b class="qnum" data-qi="${i}"></b><span class="qscore">⭐ <i class="qs">0/0</i></span></div>
 <h2 class="big" style="max-width:980px">${esc(q.q)}</h2>
 <div class="quiz${q.o.length>4?' q5':''}" data-q="${i}">${q.o.map((o,j)=>`<button class="opt" data-j="${j}" style="--d:${.4+j*.14}s"><span class="ol">${'ABCDE'[j]}</span><span>${esc(o)}</span></button>`).join('')}</div>
 <div class="quiz-ans" id="qa${i}"></div></div>`);}
function elevSlide(){if(!(T.ascent>0))return;const ev=T.ascent/8849,full=Math.floor(ev),n=Math.min(12,Math.max(1,Math.ceil(ev)));
 const out=D.acts.filter(a=>!a.indoor),hp=out.filter(a=>a.maxalt!=null).sort((a,b)=>b.maxalt-a.maxalt)[0],cl=D.acts.filter(a=>a.climb).sort((a,b)=>b.climb.gain-a.climb.gain)[0],ma=D.acts.slice().sort((a,b)=>b.asc-a.asc)[0];
 const MT='M0 100 L34 34 L46 46 L64 6 L80 30 L88 24 L120 100Z';
 const mtn=i=>{const f=i<full?1:ev-full;return `<div class="mtn-w pop" style="--d:${.3+i*.12}s"><svg viewBox="0 0 120 100" class="mtn"><defs><clipPath id="mcp${i}"><path d="${MT}"/></clipPath><linearGradient id="mg${i}" x1="0" x2="0" y1="1" y2="0"><stop offset="0" style="stop-color:var(--c2)"/><stop offset="1" style="stop-color:var(--c3)"/></linearGradient></defs><path d="${MT}" fill="rgba(255,255,255,.06)" stroke="rgba(255,255,255,.25)" stroke-width="1.2"/><g clip-path="url(#mcp${i})"><rect class="fill" x="0" y="0" width="120" height="100" fill="url(#mg${i})" style="--f:${f.toFixed(3)};--d2:${1+i*.45}s"/></g><path d="M56 20 L64 6 L72 20 L68 17 L64 22 L60 17Z" fill="#fff" opacity=".85"/></svg><span>${i<full?'🚩 Gipfel':nf(f*100)+' %'}</span></div>`};
 const cmp=[['🗼','Eiffeltürme (330 m)',T.ascent/330,0],['🏔️','× Zugspitze',T.ascent/2962,1],['🪜','Treppenstufen',T.ascent/.17,0]];
 const recs=[hp&&[hp,'🗻 Höchster Punkt',nf(hp.maxalt)+' m'],cl&&[cl,'🧗 Größter Anstieg am Stück',nf(cl.climb.gain)+' Hm · Ø '+nf(cl.climb.grade,1)+' %'],ma&&ma.asc&&[ma,'⛰️ Meiste Hm in einer Einheit',nf(ma.asc)+' Hm']].filter(Boolean);
 slide('elev','Höhenmeter','elev',`<div class="kicker reveal">⛰️ Bergauf</div>
 <h2 class="big"><span class="hl"><span data-count="${T.ascent}">0</span> Höhenmeter</span> erklommen.</h2>
 <p class="lead reveal" style="--d:.2s">Das sind <b>${nf(ev,2)}×</b> der Mount Everest (8.849 m)${ev>=1?' – Gipfel um Gipfel:':' – so weit bist du schon gekommen:'}</p>
 <div class="mtns">${Array.from({length:n},(_,i)=>mtn(i)).join('')}${Math.ceil(ev)>12?`<div class="mtn-more">+${Math.ceil(ev)-12}</div>`:''}</div>
 <div class="mini-stats">${cmp.map((c,i)=>`<div class="card reveal" style="--d:${.5+i*.08}s"><b>${c[0]} ${nf(c[2],c[3])}</b><span>${c[1]}</span></div>`).join('')}</div>
 ${recs.length?`<div class="grid g3" style="margin-top:16px">${recs.map((r,i)=>`<div class="card clickable reveal" style="--d:${.9+i*.1}s" data-act="${r[0].id}"><div class="meta">${r[1]}</div><div class="mid" style="margin:4px 0">${r[2]}</div><div class="meta">${ge(r[0].g)} ${esc(r[0].name)} · ${fdate(r[0].date,{day:'numeric',month:'short'})}</div></div>`).join('')}</div>`:''}`);}
quizSlide('asc');elevSlide();
if(D.summits&&D.summits.length){const SM=D.summits,np=SM.filter(x=>x.kind==='pass').length,nk=SM.length-np,hi=SM[0];
 slide('summ','Pässe & Gipfel','summ',`<div class="kicker reveal">🏔️ Pässe & Gipfel</div>
 <h2 class="big">${[np&&`<span class="hl">${np}</span> ${np>1?'Pässe':'Pass'}`,nk&&`<span class="hl">${nk}</span> ${nk>1?'Gipfel':'Gipfel'}`].filter(Boolean).join(' & ')} erreicht.</h2>
 <p class="lead reveal" style="--d:.2s">Abgeglichen mit OpenStreetMap. Ganz oben: <b>${esc(hi.name)}</b>${hi.ele?` auf ${nf(hi.ele)} m`:''}.</p>
 <div class="grid g3" style="margin-top:22px">${SM.map((x,i)=>`<div class="card summit clickable reveal" style="--d:${.25+i*.06}s" data-act="${x.id}"><div class="e">${x.kind==='pass'?'🛣️':'⛰️'}</div><div><h4>${esc(x.name)}</h4><div class="meta">${ge(x.g)} ${x.n>1?x.n+'× · erstmals ':''}${fdate(x.first,{day:'numeric',month:'short'})}</div></div><div class="ele">${x.ele?nf(x.ele)+' m':''}</div></div>`).join('')}</div>`);}
quizSlide('sport');

/* ---------- 3. Sportarten ---------- */
if(D.bySport.length){const top=D.bySport[0],C=2*Math.PI*70;let acc=0;
 const segs=D.bySport.map(s=>{const len=s.share/100*C;const o=`<circle r="70" cx="100" cy="100" stroke="${gc(s.g)}" stroke-dasharray="0 ${C}" stroke-dashoffset="${-acc}" data-len="${Math.max(.5,len-(D.bySport.length>1?2:0))}" data-c="${C}" data-tip="${ge(s.g)} <b>${gl(s.g)}</b><br>${fhm(s.hours)} · ${s.count} Einheiten · ${nf(s.share)} %"/>`;acc+=len;return o}).join('');
 slide('sports','Sportarten','sports',`<div class="kicker reveal">Dein Sport-Mix</div>
 <h2 class="big reveal" style="--d:.08s">${ge(top.g)} <span class="hl">${gl(top.g)}</span> war deine Nummer&nbsp;1.</h2>
 <div class="split"><div class="donut-wrap pop" style="--d:.2s"><svg viewBox="0 0 200 200" class="donut">${segs}</svg><div class="donut-center"><div class="num">${D.bySport.length}</div><div class="meta">Sportarten</div></div></div>
 <div>${D.bySport.map((s,i)=>`<div class="sport-row reveal" style="--d:${.25+i*.08}s"><span class="emo">${ge(s.g)}</span><div><b>${gl(s.g)}</b><small>${s.count}× · ${fhm(s.hours)}${s.km>=1?' · '+nf(s.km)+' km':''}${s.asc?' · '+nf(s.asc)+' Hm':''}</small><div class="bar"><i style="--w:${s.share}%;--c:${gc(s.g)};--d:${.4+i*.1}s"></i></div></div><span class="pct">${nf(s.share)}%</span></div>`).join('')}</div></div>
 <p class="note reveal" style="--d:.6s">${nf(top.share)} % deiner Trainingszeit · ${T.indoor_h>0?`${nf(T.indoor_h/T.hours*100)} % davon indoor 🏠`:'100 % an der frischen Luft 🌳'}</p>`,
 s=>$$('.donut circle',s).forEach(c=>c.setAttribute('stroke-dasharray',c.dataset.len+' '+c.dataset.c)));}

quizSlide('month');

/* ---------- 4. Monate ---------- */
const BM=D.months[D.bestMonth-1];
slide('months','Monate','months',`<div class="kicker reveal">Monat für Monat</div>
 <h2 class="big reveal" style="--d:.08s">Dein stärkster Monat: <span class="hl">${MONTHS[D.bestMonth-1]}</span></h2>
 <p class="lead reveal" style="--d:.15s">${fhm(BM.h)} · ${BM.n} Einheiten · ${nf(BM.km)} km · ${nf(BM.tss)} TSS</p>
 <div class="chips reveal" style="--d:.2s;margin-top:18px" id="mtoggle">${[['h','Stunden'],['km','Kilometer'],['tss','Training Load'],['n','Einheiten'],['asc','Höhenmeter']].map((m,i)=>`<button class="chip ${i?'':'on'}" data-m="${m[0]}">${m[1]}</button>`).join('')}</div>
 <div class="mchart reveal" style="--d:.25s" id="mchart"></div>
 <div class="legend reveal" style="--d:.3s;margin-top:14px">${D.bySport.map(s=>`<span><i class="dot" style="--c:${gc(s.g)}"></i>${gl(s.g)}</span>`).join('')}</div>`,
 ()=>renderMonths(($('#mtoggle .chip.on')||{dataset:{m:'h'}}).dataset.m));
function renderMonths(metric){
 const el=$('#mchart');const v=m=>metric==='asc'?m.asc:m[metric];const vals=D.months.map(v);const max=Math.max(...vals,1e-9);
 const fmt=x=>metric==='h'?nf(x,x<10?1:0):nf(x);const unit={h:'h',km:'km',tss:'TSS',n:'×',asc:'Hm'}[metric];
 el.innerHTML=D.months.map((m,i)=>{const segs=metric==='asc'?`<i style="height:100%;background:linear-gradient(${gc(m.top||'other')},#ffffff55)"></i>`:Object.entries(m.g).sort((a,b)=>b[1].h-a[1].h).map(([g,x])=>`<i style="height:${vals[i]?x[metric]/vals[i]*100:0}%;background:${gc(g)}"></i>`).join('');
  const tip=`<b>${MONTHS[i]}</b><br>${fhm(m.h)} · ${m.n} Einheiten<br>${nf(m.km)} km · ${nf(m.asc)} Hm · ${nf(m.tss)} TSS`+Object.entries(m.g).map(([g,x])=>`<br>${ge(g)} ${fhm(x.h)}`).join('');
  return `<div class="mcol ${m.m===D.bestMonth?'best':''}" data-tip="${esc(tip)}" data-act="${m.hl||''}"><div class="val">${vals[i]?fmt(vals[i]):''}</div><div class="stack" style="--d:${i*.06}s" data-r="${vals[i]/max}">${segs}</div><div class="lab">${MS[i]}</div></div>`}).join('');
 requestAnimationFrame(()=>requestAnimationFrame(()=>$$('.stack',el).forEach(s=>s.style.height=`calc((100% - 52px) * ${s.dataset.r})`)));
 el.dataset.unit=unit;
}

quizSlide('streak');
/* ---------- 5. Kalender ---------- */
{const y=M.year,first=new Date(y,0,1),off=(first.getDay()+6)%7,nd=Math.round((new Date(y+1,0,1)-first)/864e5),W=Math.ceil((off+nd)/7);
 let cells='',labels=new Array(W).fill('');
 for(let i=-off;i<W*7-off;i++){const d=new Date(y,0,1+i),k=isoD(d),col=Math.floor((i+off)/7);
  if(i<0||i>=nd){cells+='<i class="x"></i>';continue}
  if(d.getDate()===1)labels[col]=MS[d.getMonth()];
  const v=D.days[k];if(!v){cells+=`<i style="--d:${col*.012}s" data-tip="${fdate(k,{weekday:'short',day:'numeric',month:'short'})} · Ruhetag 😴"></i>`;continue}
  const acts=v[2].map(id=>A[id]).filter(Boolean),dom=acts.slice().sort((a,b)=>b.dur-a.dur)[0];
  const lv=v[0]<25?.35:v[0]<60?.55:v[0]<110?.78:1;
  const tip=`<b>${fdate(k,{weekday:'long',day:'numeric',month:'long'})}</b><br>`+acts.map(a=>`${ge(a.g)} ${esc(a.name)} · ${fdur(a.dur)}`).join('<br>')+`<br>🔥 ${nf(v[0])} TSS`;
  cells+=`<i style="--d:${col*.012}s;background:${hexA(gc(dom.g),lv)};${lv===1?'box-shadow:0 0 8px '+gc(dom.g):''}" data-tip="${esc(tip)}" data-act="${dom.id}"></i>`;}
 const L=D.streak.longest,Pz=D.streak.pause,BW=D.bestWeek;
 slide('calendar','Kalender','calendar',`<div class="kicker reveal">Jeder Tag zählt</div>
 <h2 class="big reveal" style="--d:.08s">${L.len>1?`<span class="hl">${L.len} Tage</span> am Stück aktiv.`:`${nf(T.active_days)} aktive Tage.`}</h2>
 <div class="card reveal" style="--d:.15s"><div class="heat-wrap"><div class="heat-months" style="grid-template-columns:repeat(${W},1fr)">${labels.map(l=>`<span>${l}</span>`).join('')}</div><div class="heat" style="grid-template-columns:repeat(${W},1fr)">${cells}</div></div>
 <div class="legend" style="margin:12px 0 0">${D.bySport.slice(0,6).map(s=>`<span><i class="dot" style="--c:${gc(s.g)}"></i>${gl(s.g)}</span>`).join('')}<span class="meta">· Farbintensität = Training Load</span></div></div>
 <div class="mini-stats">
  ${L.len?`<div class="card reveal" style="--d:.25s"><b>🔗 ${L.len} Tage</b><span>Längste Serie · ${fdate(L.start)} – ${fdate(L.end)}</span></div>`:''}
  ${Pz.len?`<div class="card reveal" style="--d:.32s"><b>😴 ${Pz.len} Tage</b><span>Längste Pause · ${fdate(Pz.start)} – ${fdate(Pz.end)}</span></div>`:''}
  <div class="card reveal" style="--d:.39s"><b>📈 ${fhm(BW.h)}</b><span>Stärkste Woche (KW ${BW.kw}) · ${BW.n} Einheiten · ${nf(BW.tss)} TSS</span></div>
  <div class="card reveal" style="--d:.46s"><b>✌️ ${D.streak.doubles}×</b><span>Doppel-Tage mit 2+ Einheiten</span></div>
 </div>`);}

quizSlide('tod');

/* ---------- 6. Rhythmus ---------- */
{const R=D.rhythm,mx=Math.max(...D.weekday.map(w=>w.n),1),hm=Math.max(...D.hours.map(h=>h.n),1);
 let sp='';D.hours.forEach((h,i)=>{if(!h.n)return;const a0=(i/24*360-90+1.5)*Math.PI/180,a1=((i+1)/24*360-90-1.5)*Math.PI/180,r0=62,r1=62+h.n/hm*118;
  const p=(r,a)=>(200+r*Math.cos(a)).toFixed(1)+' '+(200+r*Math.sin(a)).toFixed(1);
  const col=i<6||i>=21?'#7b8cff':i<11?'#ffd166':i<17?'#ffb703':'#ff6b6b';
  sp+=`<path class="sp" style="--d:${i*.04}s" d="M${p(r0,a0)}L${p(r1,a0)}A${r1} ${r1} 0 0 1 ${p(r1,a1)}L${p(r0,a1)}A${r0} ${r0} 0 0 0 ${p(r0,a0)}Z" fill="${col}" data-tip="<b>${i}:00 – ${i+1}:00 Uhr</b><br>${h.n} Starts · ${fhm(h.h)}"/>`});
 const lbl=[0,6,12,18].map(h=>{const a=(h/24*360-90)*Math.PI/180;return `<text x="${200+196*Math.cos(a)}" y="${204+196*Math.sin(a)}" text-anchor="middle" fill="rgba(255,255,255,.6)" font-size="14" font-weight="800">${h}h</text>`}).join('');
 slide('rhythm','Rhythmus','rhythm',`<div class="kicker reveal">Dein Rhythmus</div>
 <h2 class="big reveal" style="--d:.08s">Du bist ${R.emoji} <span class="hl">${R.title}</span></h2>
 <p class="lead reveal" style="--d:.14s">${R.share} % deiner Einheiten startest du ${R.word}. Dein Lieblingstag ist der <b>${R.fav_wd}</b>, ${R.weekend} % deiner Trainingszeit fällt aufs Wochenende. Durchschnittliche Startzeit: <b>${R.avg_start} Uhr</b>.</p>
 <div class="split" style="margin-top:24px"><div class="pop" style="--d:.2s"><svg class="clock" viewBox="-10 -10 420 420"><circle cx="200" cy="200" r="58" fill="rgba(255,255,255,.06)"/><text x="200" y="196" text-anchor="middle" font-size="34">${R.emoji}</text><text x="200" y="222" text-anchor="middle" fill="rgba(255,255,255,.7)" font-size="12" font-weight="700">Startzeiten</text>${sp}${lbl}</svg></div>
 <div>${D.weekday.map((w,i)=>`<div class="wd-row reveal" style="--d:${.2+i*.06}s"><span>${WD[i]}</span><div class="bar"><i style="--w:${w.n/mx*100}%;--c:${i>=5?'#ff6b6b':'#ffd166'};--d:${.3+i*.08}s"></i></div><span>${w.n}× · ${nf(w.h,1)} h</span></div>`).join('')}</div></div>`);}

/* ---------- 7. Form ---------- */
{const F0=D.form,fa=F0.load.findIndex(v=>v>0),cut=Math.max(0,(fa<0?0:fa)-10),F={};['d','ctl','atl','tsb','load'].forEach(k=>F[k]=F0[k].slice(cut));F.peak=F0.peak;F.fresh=F0.fresh;const n=F.d.length,W=1000,H=300,mx=Math.max(...F.ctl,...F.atl,10)*1.1,lm=Math.max(...F.load,1);
 const X=i=>(i/(n-1||1)*W).toFixed(1),Y=v=>(H-v/mx*H).toFixed(1);
 const path=arr=>arr.map((v,i)=>(i?'L':'M')+X(i)+' '+Y(v)).join('');
 const bars=F.load.map((v,i)=>v?`<rect x="${X(i)}" y="${H-v/lm*90}" width="${Math.max(1.5,W/n*.7)}" height="${v/lm*90}" fill="rgba(255,255,255,.22)"/>`:'').join('');
 const mlines=MS.map((m,i)=>{const idx=F.d.findIndex(d=>+d.slice(5,7)===i+1);return idx<0||(idx===0&&+F.d[0].slice(8)>20)?'':`<line x1="${X(idx)}" x2="${X(idx)}" y1="0" y2="${H}"/><text x="${+X(idx)+4}" y="${H+18}">${m}</text>`}).join('');
 const pk=F.d.indexOf(F.peak.date);
 slide('form','Form','form',`<div class="kicker reveal">Fitness · Ermüdung · Form</div>
 <h2 class="big reveal" style="--d:.08s">Formhöhepunkt am <span class="hl">${fdate(F.peak.date)}</span></h2>
 <p class="lead reveal" style="--d:.14s">Deine Fitness (CTL${D.form.src?', laut intervals.icu':''}) erreichte ${nf(F.peak.ctl)} Punkte. Am frischesten warst du am ${fdate(F.fresh.date)} (Form ${F.fresh.tsb>0?'+':''}${nf(F.fresh.tsb)}). Fahr mit der Maus über die Kurve!</p>
 <div class="legend reveal" style="--d:.18s;margin-top:18px"><span><i class="dot" style="--c:#4cc9f0"></i>Fitness (CTL, 42 Tage)</span><span><i class="dot" style="--c:#ff4d9d"></i>Ermüdung (ATL, 7 Tage)</span><span><i class="dot" style="--c:rgba(255,255,255,.4)"></i>Tages-Load</span></div>
 <div class="card reveal" style="--d:.2s;padding:18px 18px 8px"><svg class="chart" id="formchart" viewBox="0 -10 ${W} ${H+30}">
 <defs><linearGradient id="fg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#4cc9f0" stop-opacity=".45"/><stop offset="1" stop-color="#4cc9f0" stop-opacity="0"/></linearGradient></defs>
 <g class="grid">${mlines}</g>${bars}<path class="area" d="${path(F.ctl)}L${W} ${H}L0 ${H}Z" fill="url(#fg)"/>
 <path class="ln" d="${path(F.atl)}" stroke="#ff4d9d" pathLength="1" style="--d:.5s;stroke-width:2"/><path class="ln" d="${path(F.ctl)}" stroke="#4cc9f0" pathLength="1" style="--d:.3s"/>
 ${pk>=0?`<circle cx="${X(pk)}" cy="${Y(F.peak.ctl)}" r="7" fill="#fff" class="pop" style="--d:2.4s"/><text x="${X(pk)}" y="${Y(F.peak.ctl)-14}" text-anchor="middle" style="fill:#fff;font-weight:800">🏔 Peak</text>`:''}
 <line id="fhl" x1="0" x2="0" y1="0" y2="${H}" stroke="#fff" stroke-dasharray="4 4" opacity="0"/><rect id="fhov" x="0" y="0" width="${W}" height="${H}" fill="transparent"/></svg></div>`,
 s=>{const svg=$('#formchart'),r=$('#fhov'),l=$('#fhl');if(svg.dataset.bound)return;svg.dataset.bound=1;r.addEventListener('mousemove',e=>{const b=svg.getBoundingClientRect(),i=Math.max(0,Math.min(n-1,Math.round((e.clientX-b.left)/b.width*(n-1))));l.setAttribute('x1',X(i));l.setAttribute('x2',X(i));l.setAttribute('opacity',.6);
  const ids=(D.days[F.d[i]]||[0,0,[]])[2];showTip(e,`<b>${fdate(F.d[i],{weekday:'short',day:'numeric',month:'long'})}</b><br>Fitness ${nf(F.ctl[i])} · Ermüdung ${nf(F.atl[i])}<br>Form ${F.tsb[i]>0?'+':''}${nf(F.tsb[i])} · Load ${nf(F.load[i])}`+ids.map(id=>`<br>${ge(A[id].g)} ${esc(A[id].name)}`).join(''))});
  r.addEventListener('mouseleave',()=>{l.setAttribute('opacity',0);hideTip()})});}

/* ---------- 7a. Fortschritt ---------- */
function sparkCard(p,i,fmt,col){const W=300,H=86,vs=p.s.filter(v=>v!=null),lo=Math.min(...vs),hi=Math.max(...vs),rg=(hi-lo)||hi*.1||1;
 const X=m=>(m/11*W).toFixed(1),Y=v=>{const t=(v-lo)/rg;return(6+(p.lower?t:1-t)*(H-12)).toFixed(1)};
 const pts=p.s.map((v,m)=>v==null?null:[X(m),Y(v),v,m]).filter(Boolean),d=pts.map((q,j)=>(j?'L':'M')+q[0]+' '+q[1]).join('');
 const dl=p.neutral?`<span class="delta" style="background:rgba(255,255,255,.12);color:#fff">${p.pct>0?'+':'−'}${nf(Math.abs(p.pct),1)} %</span>`:`<span class="delta ${p.better?'':'neg'}">${p.better?'▲':'▼'} ${nf(Math.abs(p.pct))} %${p.k==='pace'?(p.better?' schneller':' langsamer'):''}</span>`;
 return `<div class="card prog reveal" style="--d:${.25+i*.07}s"><div class="t"><span>${p.g==='well'||p.g==='feel'?'':ge(p.g)+' '}${p.title}</span><span>${MS[p.m0]} → ${MS[p.m1]}</span></div>
 <div class="v">${fmt(p,p.start)} <span class="arr">→</span> ${fmt(p,p.end)} ${dl}</div>
 <svg viewBox="-6 0 ${W+12} ${H+16}"><line x1="0" x2="${W}" y1="${H}" y2="${H}" stroke="rgba(255,255,255,.12)"/>${[0,3,6,9,11].map(m=>`<text class="ax" x="${X(m)}" y="${H+13}" text-anchor="middle">${MS[m]}</text>`).join('')}
 <path class="pl" d="${d}" pathLength="1" style="stroke:${col};--d:${.4+i*.12}s"/>${pts.map(q=>`<circle class="pd" cx="${q[0]}" cy="${q[1]}" r="4" fill="${col}" stroke="#0b0d12" stroke-width="2" style="--d:${.4+i*.12}s" data-tip="<b>${MONTHS[q[3]]}</b>: ${fmt(p,q[2])}"/>`).join('')}</svg></div>`}
if(D.progress&&D.progress.length){const PG=D.progress;
 const fmtP=(p,v)=>p.k==='pace'?mmss(v)+' '+p.unit:p.unit==='W'?nf(v)+' W':nf(v,v<10?1:0)+' km';
 const gain=p=>p.lower?-p.pct:p.pct,best=PG.filter(p=>p.better).sort((a,b)=>gain(b)-gain(a))[0];
 slide('prog','Fortschritt','prog',`<div class="kicker reveal">📈 Dein Fortschritt</div>
 <h2 class="big">${best?`${ge(best.g)} ${best.title}: <span class="hl">${fmtP(best,best.start)} → ${fmtP(best,best.end)}</span>`:'So hast du dich entwickelt.'}</h2>
 <p class="lead reveal" style="--d:.2s">Jahresanfang vs. Jahresende – gewertet werden nur Monate mit mindestens zwei Einheiten. ${best?`Dein größter Sprung: <b>${nf(Math.abs(best.pct))} %</b> ${best.lower?'schneller':'mehr'}.`:''}</p>
 <div class="prog-grid">${PG.map((p,i)=>sparkCard(p,i,fmtP,gc(p.g))).join('')}</div>`);}
/* ---------- 7a2. Erholung & Körper (intervals.icu-Wellness) ---------- */
if(D.wellness&&D.wellness.cards&&D.wellness.cards.length){const WL=D.wellness,C=WL.cards,col={restingHR:'#ff4d6d',hrv:'#22d3ee',sleepSecs:'#a78bfa',weight:'#fbbf24',vo2max:'#1ed760'};
 const fmtW=(p,v)=>p.unit==='h'?fdur(v*3600):p.unit==='kg'?nf(v,1)+' kg':nf(v,p.k==='vo2max'?1:0)+(p.unit?' '+p.unit:'');
 const top=C.find(c=>c.k==='restingHR'&&c.better)||C.find(c=>c.k==='hrv'&&c.better)||C.find(c=>!c.neutral&&c.better)||C[0];
 slide('well','Erholung','well',`<div class="kicker reveal">🛌 Erholung & Körper</div>
 <h2 class="big">${top.title}: <span class="hl">${fmtW(top,top.start)} → ${fmtW(top,top.end)}</span></h2>
 <p class="lead reveal" style="--d:.2s">Aus deinen Wellness-Daten in intervals.icu (${WL.days} Tage erfasst)${WL.sleep_total?` · ${nf(WL.sleep_total)} Stunden Schlaf`:''}${WL.steps?` · ${nf(WL.steps)} Schritte im Alltag`:''}.</p>
 <div class="prog-grid">${C.map((p,i)=>sparkCard(p,i,fmtW,col[p.k]||'#fff')).join('')}</div>`);}

/* ---------- 7b. Jahresvergleich ---------- */
if(D.history&&D.history.length>1){const Hs=D.history,cu=Hs[Hs.length-1],pv=Hs[Hs.length-2];
 const MET=[['km','Kilometer','km'],['hours','Stunden','h'],['ascent','Höhenmeter','Hm'],['count','Aktivitäten',''],['active_days','Aktive Tage',''],['tss','Training Load','TSS']];
 const at=(h,k,i)=>h.cum[k][Math.min(i,h.cum[k].length-1)];
 const pvv=k=>cu.partial&&pv.cum[k]?at(pv,k,cu.doy):pv[k];
 const pct=(a,b)=>b?(a-b)/b*100:null,dk=pct(cu.km,pvv('km'));
 const records=MET.filter(m=>Hs.length>1&&Hs.every(h=>h[m[0]]<=cu[m[0]])).map(m=>m[1]);
 const cards=MET.map((m,i)=>{const c=cu[m[0]],p=['km','hours','ascent'].includes(m[0])?pvv(m[0]):pv[m[0]],d=pct(c,p),mx=Math.max(...Hs.map(h=>h[m[0]]),1e-9);
  return `<div class="card cmp reveal" style="--d:${.2+i*.07}s"><div class="lbl">${m[1]}</div><div class="v">${nf(c)} <small>${m[2]}</small></div><div class="pv">${pv.year}: ${nf(p)} ${m[2]}${d==null?'':` <span class="delta ${d<0?'neg':''}">${d<0?'▼':'▲'} ${nf(Math.abs(d))} %</span>`}</div>
  <div class="yb">${Hs.map((h,j)=>`<div data-tip="<b>${h.year}</b>: ${nf(h[m[0]])} ${m[2]}${h.partial?' (bis heute)':''}"><i class="${h.year===M.year?'cur':''}" style="--h:${h[m[0]]/mx*100}%;--d:${.3+j*.12}s"></i><span>${h.year}</span></div>`).join('')}</div></div>`}).join('');
 const gs=[...new Set([...Object.keys(cu.g),...Object.keys(pv.g)])].sort((a,b)=>(cu.g[b]||0)-(cu.g[a]||0)),gm=Math.max(...gs.map(g=>Math.max(cu.g[g]||0,pv.g[g]||0)),1e-9);
 const srows=gs.map((g,i)=>{const c=cu.g[g]||0,p=pv.g[g]||0,d=pct(c,p);return `<div class="sport-row reveal" style="--d:${.3+i*.07}s"><span class="emo">${ge(g)}</span><div><b>${gl(g)}</b><small>${M.year}: ${fhm(c)} · ${pv.year}: ${fhm(p)}</small><div class="bar"><i style="--w:${c/gm*100}%;--c:${gc(g)};--d:${.4+i*.08}s"></i></div><div class="bar" style="height:5px;margin-top:4px"><i style="--w:${p/gm*100}%;--c:rgba(255,255,255,.35);--d:${.5+i*.08}s"></i></div></div><span class="pct" style="font-size:1rem">${d==null?'neu ✨':(d<0?'▼ ':'▲ ')+nf(Math.abs(d))+' %'}</span></div>`}).join('');
 window.__cum=k=>{const W=1000,H=300,mx=Math.max(...Hs.map(h=>h.cum[k][h.cum[k].length-1]),1e-9)*1.08,X=i=>(i/365*W).toFixed(1),Y=v=>(H-v/mx*H).toFixed(1);
  const grid=MS.map((m,i)=>{const x=(new Date(2001,i,1)-new Date(2001,0,1))/864e5/365*W;return `<line x1="${x}" x2="${x}" y1="0" y2="${H}"/><text x="${x+4}" y="${H+18}">${m}</text>`}).join('');
  return `<g class="grid">${grid}</g>`+Hs.map((h,j)=>{const cur=h.year===M.year,a=h.cum[k],d=a.map((v,i)=>(i?'L':'M')+X(i)+' '+Y(v)).join(''),op=cur?1:.2+.45*(j/Math.max(1,Hs.length-2));
   return `<path class="ln" d="${d}" pathLength="1" style="stroke:${cur?'var(--c3)':'rgba(255,255,255,'+op.toFixed(2)+')'};stroke-width:${cur?4:2.2};--d:${.2+j*.25}s"/><text x="${Math.min(+X(a.length-1)+6,W-30)}" y="${+Y(a[a.length-1])+4}" style="fill:${cur?'#fff':'rgba(255,255,255,.65)'};font-weight:800">${h.year}</text>`}).join('')};
 const unit={km:'km',hours:'h',ascent:'Hm'};
 slide('cmp','Vergleich','cmp',`<div class="kicker reveal">📊 Jahresvergleich</div>
 <h2 class="big">${dk==null?`${M.year} im Vergleich`:dk>=0?`<span class="hl">+${nf(dk)} %</span> mehr Kilometer als ${pv.year}.`:`${nf(-dk)} % weniger Kilometer als ${pv.year}.`}</h2>
 <p class="lead reveal" style="--d:.2s">${cu.partial?`Verglichen mit ${pv.year} bis zum gleichen Tag (${fdate(isoD(new Date()))}). `:''}${records.length?`🏆 Neuer Bestwert in: <b>${records.join(', ')}</b>${Hs.length>2?` – mehr als in jedem der letzten ${Hs.length-1} Jahre`:''}!`:`Dein bestes Jahr bisher bleibt ${Hs.slice().sort((a,b)=>b.km-a.km)[0].year} (${nf(Hs.slice().sort((a,b)=>b.km-a.km)[0].km)} km).`}</p>
 <div class="cmp-grid">${cards}</div>
 <div class="grid g2" style="margin-top:18px;align-items:start"><div class="card reveal" style="--d:.5s"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px"><div class="kicker" style="margin:0">Kumuliert übers Jahr</div><div class="chips" id="cumtoggle" style="margin:0">${Object.keys(unit).map((k,i)=>`<button class="chip ${i?'':'on'}" data-k="${k}">${{km:'km',hours:'Stunden',ascent:'Höhenmeter'}[k]}</button>`).join('')}</div></div>
 <svg class="chart cumc" id="cumchart" viewBox="0 -10 1000 340" style="margin-top:12px">${window.__cum('km')}</svg></div>
 <div class="reveal" style="--d:.6s"><div class="kicker">Sportarten ${M.year} vs. ${pv.year}</div>${srows}</div></div>`);}
quizSlide('longest');
/* ---------- 8. Highlight je Sport ---------- */
function shlCard(h,i){const a=A[h.id];if(!a)return'';const sat=D.routes[a.id]&&!a.indoor;
 return `<div class="card shl clickable reveal" style="--d:${.2+i*.08}s;--sc:${gc(h.g)}" data-act="${a.id}"><div class="rbox ${sat?'sat-box':'big-emo'}">${sat?satSVG([a.id],480,300):ge(h.g)}</div>
 <span class="tag">${ge(h.g)} ${gl(h.g)} · ${h.n}×</span><h4>${esc(a.name)}</h4><div class="meta">${fdate(a.date,{weekday:'short',day:'numeric',month:'long'})}${a.place&&!a.indoor?' · 📍 '+esc(a.place):''} · ${esc(h.why)}</div>${kpis(a)}</div>`}
if(D.sportHl&&D.sportHl.length)slide('shl','Sport-Highlights','shl',`<div class="kicker reveal">⭐ Highlight je Sportart</div>
 <h2 class="big">Dein bester Moment in <span class="hl">jedem Sport</span>.</h2>
 <div class="grid g3" style="margin-top:22px">${D.sportHl.map(shlCard).join('')}</div>`);

quizSlide('place');
/* ---------- 9. Top-Touren ---------- */
if(D.topTours.length){slide('tours','Lieblingstouren','tours',`<div class="kicker reveal">Deine Top-Touren</div>
 <h2 class="big reveal" style="--d:.08s">Die Touren, die du <span class="hl">nie vergisst</span></h2>
 <p class="lead reveal" style="--d:.12s">Gewertet nach Länge, Höhenmetern und Anstrengung. Klick für Karte & Details.</p>
 <div class="grid g3" style="margin-top:24px">${D.topTours.map((id,i)=>{const a=A[id];return `<div class="card tour clickable reveal" style="--d:${.15+i*.08}s" data-act="${id}"><span class="rank">${i+1}</span><div class="rbox sat-box">${satSVG([id],600,400)}</div><div><h4>${ge(a.g)} ${esc(a.name)}</h4><div class="meta">${fdate(a.date,{weekday:'short',day:'numeric',month:'long'})} · ${where(a)}</div></div>${kpis(a)}</div>`}).join('')}</div>`);}

/* ---------- 10. Hausrunde & Top-Workouts ---------- */
{const H=D.homeloop;let left='';
 if(H){const r=A[H.rep],f=A[H.fastest];left=`<div class="card reveal" style="--d:.15s"><div class="kicker">🔁 Deine Hausrunde</div><div class="rbox sat-box" style="aspect-ratio:1.6">${satSVG([H.rep],640,400)}</div>
 <h3 class="mid" style="margin-top:12px"><span class="hl">${H.n}×</span> ${esc(r.name)}</h3><p class="meta">${r.place?'📍 '+esc(r.place)+' · ':''}Ø ${nf(H.km,1)} km · Ø ${fdur(H.avg)}</p>
 <p style="margin-top:10px;font-weight:700">🏆 Bestzeit: ${fdur(f.dur)} am ${fdate(f.date)} (${tempo(f)})</p><button class="btn" style="margin-top:12px" data-act="${f.id}">Bestzeit ansehen →</button></div>`}
 const right=`<div class="reveal" style="--d:.25s"><div class="kicker">🎧 Deine Top-Workouts</div><div class="toplist">${D.topNames.map((t,i)=>`<div class="trow clickable" data-act="${t.last}"><span class="no">${i+1}</span><span class="cover" style="--c:${gc(t.g)}">${ge(t.g)}</span><div><b>${esc(t.name)}</b><small>${t.n}× gespielt · ${nf(t.h,1)} h</small></div><span class="meta">▶</span></div>`).join('')}</div></div>`;
 slide('home','Hausrunde','home',`<div class="kicker reveal">On Repeat</div><h2 class="big reveal" style="--d:.08s">Deine <span class="hl">Dauerbrenner</span></h2>
 <div class="grid ${H?'g2':''}" style="margin-top:20px;align-items:start">${left}${right}</div>`);}

/* ---------- 10b. Neues gewagt ---------- */
if(D.adventures&&D.adventures.length){const K={new:'Premiere',jump:'Grenze verschoben',place:'Neues Revier'};
 slide('adv','Neues gewagt','adv',`<div class="kicker reveal">🧭 Raus aus der Komfortzone</div>
 <h2 class="big">Hier hast du dich <span class="hl">Neues getraut</span>.</h2>
 <p class="lead reveal" style="--d:.2s">Keine Routine, sondern Ausreißer: Premieren, neue Reviere und Einheiten, die deine bisherige Bestmarke deutlich übertroffen haben.</p>
 <div class="grid g2" style="margin-top:22px">${D.adventures.map((v,i)=>{const a=A[v.id];if(!a)return'';const sat=D.routes[a.id]&&!a.indoor;
  return `<div class="card adv clickable reveal" style="--d:${.25+i*.08}s" data-act="${a.id}"><div class="rbox ${sat?'sat-box':''}">${sat?satSVG([a.id],240,190):v.emoji}</div><div><div class="k">${v.emoji} ${K[v.kind]||''} · ${fdate(v.date,{day:'numeric',month:'short'})}</div><h4>${esc(v.title)}</h4><div class="meta">${esc(v.text)}</div><div class="meta" style="margin-top:4px">${ge(a.g)} ${esc(a.name)}</div></div></div>`}).join('')}</div>`);}

/* ---------- 10c. Material ---------- */
if(D.gear&&D.gear.length){const GR=D.gear,t=GR[0];
 slide('gear','Material','gear',`<div class="kicker reveal">🧰 Dein Material</div>
 <h2 class="big">Treuester Begleiter: <span class="hl">${esc(t.name)}</span></h2>
 <p class="lead reveal" style="--d:.2s">${nf(t.km)} km in ${M.year} – ${t.n} Einheiten zusammen.</p>
 <div class="grid g3" style="margin-top:22px">${GR.map((g,i)=>{const shoe=g.kind==='shoe',lim=shoe?800:null,pct=lim&&g.total?Math.min(100,g.total/lim*100):null;
  return `<div class="card gear reveal ${g.best?'clickable':''}" ${g.best?`data-act="${g.best}"`:''} style="--d:${.25+i*.08}s"><div class="e">${shoe?'👟':g.kind==='bike'?'🚲':'🧰'}</div><h4>${esc(g.name)}${g.retired?' <span class="badge" style="background:rgba(255,255,255,.2);color:#fff">ausgemustert</span>':''}</h4>
  <div class="kpis"><span>📏 ${nf(g.km)} km</span><span>⏱ ${nf(g.h,1)} h</span><span>${ge(g.g)} ${g.n}×</span></div>
  ${g.total?`<div class="meta">Gesamt: ${nf(g.total)} km${shoe&&g.total>=lim?' – Zeit für neue Schuhe? 👀':''}</div>${pct!=null?`<div class="life"><i style="--w:${pct}%"></i></div><div class="meta" style="font-size:.72rem">Richtwert Laufschuh ~800 km</div>`:''}`:''}</div>`}).join('')}</div>`);}

/* ---------- 11. Karte ---------- */
if(Object.keys(D.routes).length){const pl=D.places,cs=D.countries;
 slide('map','Karte','map',`<div class="kicker reveal">Wo du unterwegs warst</div>
 <h2 class="big reveal" style="--d:.08s">${pl.length?`<span class="hl">${pl.length}</span> Orte${cs.length?` in ${cs.length} ${cs.length>1?'Ländern':'Land'} ${cs.map(c=>c.flag).join(' ')}`:''}`:'Deine Spuren'}</h2>
 <p class="lead reveal" style="--d:.12s">${M.home_place?`Home-Base: <b>${esc(M.home_place.name)}</b>. `:''}${D.farthest&&D.farthest.km>5?`Am weitesten weg: ${D.farthest.km} km bei „${esc(A[D.farthest.id].name)}“.`:''} Klick auf eine Route für Details – oder spiel dein Jahr Tour für Tour ab.</p>
 <div class="chips reveal" id="mapchips" style="--d:.15s">${D.bySport.filter(s=>D.acts.some(a=>a.g===s.g&&D.routes[a.id])).map(s=>`<button class="chip on" data-g="${s.g}"><i class="dot" style="--c:${gc(s.g)}"></i>${gl(s.g)}</button>`).join('')}</div>
 <div class="maplayout reveal" style="--d:.2s"><div class="mapwrap"><div id="bigmap"></div><div class="mapdate" id="mapdate"></div><button class="playbtn" id="playyear">▶ Jahr abspielen</button></div><div class="placelist">${pl.map(p=>`<div class="place" data-pt="${p.pt?p.pt.join(','):''}"><span>${p.flag} ${esc(p.name)}</span><small>${p.n?p.n+'× Start':'Ziel'}${p.h?' · '+nf(p.h,1)+' h':''}</small></div>`).join('')||'<p class="meta">Ortsnamen nicht verfügbar (offline).</p>'}</div></div>`,initMap);}

/* ---------- 11b. Strecken-Heatmap ---------- */
const kmBetween=(p,q)=>Math.hypot((p[0]-q[0])*111.2,(p[1]-q[1])*111.2*Math.cos(p[0]*Math.PI/180));
function exploredCells(){const s=new Set(),st=.0045;Object.values(D.routes).forEach(r=>{for(let i=1;i<r.length;i++){const a=r[i-1],b=r[i],n=Math.max(1,Math.ceil(kmBetween(a,b)/.25));
 for(let j=0;j<=n;j++){const la=a[0]+(b[0]-a[0])*j/n,lo=a[1]+(b[1]-a[1])*j/n;s.add(Math.round(la/st)+':'+Math.round(lo*Math.cos(la*Math.PI/180)/st))}}});return s.size}
if(Object.keys(D.routes).length>=3){const ids=Object.keys(D.routes),gkm=ids.reduce((s,id)=>s+(A[id]?A[id].dist:0),0)/1000,cells=exploredCells();
 const sp=D.bySport.filter(s=>ids.some(id=>A[id]&&A[id].g===s.g));
 slide('heat','Heatmap','heat',`<div class="kicker reveal">Strecken-Heatmap</div>
 <h2 class="big reveal" style="--d:.08s">Deine <span class="hl">Trampelpfade</span></h2>
 <p class="lead reveal" style="--d:.12s">Alle ${ids.length} GPS-Routen übereinander gelegt. Je heller eine Linie leuchtet, desto öfter warst du dort unterwegs.</p>
 <div class="chips reveal" id="heatchips" style="--d:.15s"><button class="chip on" data-g="">Alle</button>${sp.map(s=>`<button class="chip" data-g="${s.g}">${ge(s.g)} ${gl(s.g)}</button>`).join('')}<button class="chip ghost" data-fit="home">🏠 Heimatrevier</button><button class="chip ghost" data-fit="all">🌍 Alles</button></div>
 <div class="heatbox reveal" style="--d:.2s"><div id="heatmap"></div><div class="heat-legend">selten <i></i> oft</div></div>
 <div class="mini-stats"><div class="card reveal" style="--d:.3s"><b>${nf(gkm)} km</b><span>mit GPS aufgezeichnet</span></div><div class="card reveal" style="--d:.36s"><b>≈ ${nf(cells*.25)} km²</b><span>erkundet · ${nf(cells)} Kacheln à 500 × 500 m</span></div>${D.homeloop?`<div class="card reveal" style="--d:.42s"><b>${D.homeloop.n}×</b><span>dieselbe Hausrunde</span></div>`:''}</div>`,initHeat);}

/* ---------- 12. Wettkämpfe ---------- */
{const R=D.races.map(id=>A[id]).filter(Boolean);
 const rc=(a,i,lab)=>`<div class="card race clickable reveal" style="--d:${.15+i*.08}s" data-act="${a.id}"><div class="rbox sat-box">${satSVG([a.id],400,400)}</div><div><span class="badge">${lab}</span><h4 class="mid" style="margin-top:8px">${ge(a.g)} ${esc(a.name)}</h4><div class="meta">${fdate(a.date,{weekday:'long',day:'numeric',month:'long'})} · ${a.time} Uhr</div><div class="meta" style="margin:4px 0 10px">${where(a)||'📍 –'}${a.cc?' '+D.countries.filter(c=>c.cc===a.cc).map(c=>c.flag).join(''):''}</div>
  <div class="kpis"><span>⏱ ${fdur(a.dur)}</span>${a.dist?`<span>📏 ${dist(a)}</span><span>⚡ ${tempo(a)}</span>`:''}${a.hr?`<span>💓 Ø ${a.hr} bpm</span>`:''}${a.np?`<span>🔋 NP ${a.np} W</span>`:''}${a.if?`<span>🎯 IF ${nf(a.if,2)}</span>`:''}</div></div></div>`;
 if(R.length)slide('races','Wettkämpfe','races',`<div class="kicker reveal">🏁 Race Day</div>
 <h2 class="big"><span class="hl">${R.length}</span> Wettkampf${R.length>1?'e':''} – du hast abgeliefert.</h2>
 <p class="lead reveal" style="--d:.2s">Startnummer dran, Puls hoch, alles gegeben. Hier warst du am Start:</p>
 <div class="grid g2" style="margin-top:22px">${R.map((a,i)=>rc(a,i,'Wettkampf · '+fdate(a.date,{day:'numeric',month:'short'}))).join('')}</div>`);}

/* ---------- 13. Meilensteine ---------- */
if(D.milestones.length){const ms=D.milestones,more=D.milestonesMore||[],y=M.year,t0=new Date(y,0,1),t1=new Date(y+1,0,1);
 const pos=iso=>Math.max(1,Math.min(99,(new Date(iso+'T12:00:00')-t0)/(t1-t0)*100)),tt=iso=>(pos(iso)/100*5+.6).toFixed(2);
 slide('miles','Meilensteine','miles',`<div class="kicker reveal">🏆 Meilensteine</div>
 <h2 class="big">Deine <span class="hl">${ms.length}</span> größten Momente</h2>
 <p class="lead reveal" style="--d:.2s">Die wichtigsten Meilensteine deines Jahres – auf der Zeitachse von Januar bis Dezember.</p>
 <div class="ms-track reveal" style="--d:.3s" id="mstrack"></div>
 <div class="ms-grid">${ms.map(m=>`<div class="ms-card card ${m.big?'msbig':''} ${m.id?'clickable':''}" ${m.id?`data-act="${m.id}"`:''} style="--t:${(+tt(m.date)+.3).toFixed(2)}s"><div class="ms-emo">${m.emoji}</div><div><div class="date">${fdate(m.date,{day:'numeric',month:'long'})}</div><h4>${esc(m.title)}</h4><div class="meta">${esc(m.text)}</div></div></div>`).join('')}</div>
 ${more.length?`<details class="ms-more reveal"><summary>${more.length} weitere Meilensteine anzeigen</summary><div class="ms-chips">${more.map(m=>`<span class="chip ${m.id?'clickable':''}" ${m.id?`data-act="${m.id}"`:''}>${m.emoji} ${esc(m.title)}<small>${fdate(m.date,{day:'numeric',month:'short'})}</small></span>`).join('')}</div></details>`:''}`,
 ()=>{msLayout();setTimeout(()=>{if($('#s-miles').classList.contains('in'))confetti(180)},5400)});
 window.msLayout=function(){const tr=$('#mstrack');if(!tr)return;const W=tr.clientWidth||800,PIN=48,last={up:-1e9,dn:-1e9},cl=[];
  ms.forEach(m=>{const x=pos(m.date)/100*W;const lane=x-last.up>=PIN?'up':x-last.dn>=PIN?'dn':null;
   if(lane){last[lane]=Math.max(x,PIN/2);cl.push({x:Math.max(x,PIN/2),lane,ms:[m]})}else{const c=cl.slice().reverse().find(c=>Math.abs(c.x-x)<PIN*1.5)||cl[cl.length-1];c.ms.push(m)}});
  tr.innerHTML=`<div class="ms-line"><i></i></div>${MS.map((m,i)=>`<span class="ms-m" style="left:${i/12*100}%">${m}</span>`).join('')}`+ms.map(m=>`<i class="ms-tick" style="left:${pos(m.date)}%;--t:${tt(m.date)}s"></i>`).join('')+
   cl.map(c=>{const m=c.ms[0];return `<div class="ms-pin ${c.lane}" style="left:${Math.min(c.x,W-PIN/2)}px;--t:${tt(m.date)}s" data-tip="${esc(c.ms.map(z=>`<b>${esc(z.title)}</b> · ${fdate(z.date,{day:'numeric',month:'short'})}`).join('<br>'))}" ${c.ms.length===1&&m.id?`data-act="${m.id}"`:''}><span>${m.emoji}</span>${c.ms.length>1?`<em>${c.ms.length}</em>`:''}</div>`}).join('')};
 let msRT=null;addEventListener('resize',()=>{clearTimeout(msRT);msRT=setTimeout(()=>window.msLayout(),200)});}

quizSlide('speed');
/* ---------- 14. Rekorde ---------- */
if(D.records.length)slide('records','Rekorde','records',`<div class="kicker reveal">Persönliche Jahresbestwerte</div>
 <h2 class="big reveal" style="--d:.08s">Deine <span class="hl">Rekorde</span> ${M.year}</h2>
 <div class="grid g4" style="margin-top:22px">${D.records.map((r,i)=>`<div class="card rec clickable reveal" style="--d:${.12+i*.05}s" data-act="${r.id}"><div class="emo">${r.emoji}</div><div class="t">${esc(r.title)}</div><div class="v">${esc(r.value)}</div><div class="meta">${esc(r.sub)} · ${fdate(A[r.id].date,{day:'numeric',month:'short'})}</div></div>`).join('')}</div>`);

/* ---------- 15. Power & Laufbestzeiten ---------- */
if(D.powerCurve.length||D.runBests.length){const pc=D.powerCurve;let svg='';
 if(pc.length>1){const W=1000,H=300,lx=v=>Math.log(v),x0=lx(pc[0].d),x1=lx(pc[pc.length-1].d),mw=Math.max(...pc.map(p=>p.w))*1.1;
  const X=d=>((lx(d)-x0)/(x1-x0||1)*W).toFixed(1),Y=w=>(H-w/mw*H).toFixed(1);const lab=d=>d<60?d+'s':d<3600?(d/60)+'min':(d/3600)+'h';
  const line=pc.map((p,i)=>(i?'L':'M')+X(p.d)+' '+Y(p.w)).join('');
  svg=`<div class="card reveal" style="--d:.2s;padding:18px"><svg class="chart" viewBox="-30 -20 ${W+60} ${H+50}"><defs><linearGradient id="pcg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#ff00cc" stop-opacity=".5"/><stop offset="1" stop-color="#00dbde" stop-opacity="0"/></linearGradient></defs>
  <g class="grid">${[.25,.5,.75,1].map(f=>`<line x1="0" x2="${W}" y1="${Y(mw*f/1.1)}" y2="${Y(mw*f/1.1)}"/><text x="-8" y="${+Y(mw*f/1.1)+4}" text-anchor="end">${nf(mw*f/1.1)}</text>`).join('')}</g>
  <path class="area" d="${line}L${W} ${H}L0 ${H}Z" fill="url(#pcg)"/><path class="ln" d="${line}" stroke="#ff4ecd" pathLength="1" style="stroke-width:4"/>
  ${pc.map((p,i)=>`<circle class="pop" style="--d:${1+i*.08}s;cursor:pointer" cx="${X(p.d)}" cy="${Y(p.w)}" r="7" fill="#fff" data-act="${p.id}" data-tip="<b>${lab(p.d)}: ${p.w} W</b> (${nf(p.wkg,2)} W/kg)<br>${esc(A[p.id].name)} · ${fdate(p.date)}"/><text x="${X(p.d)}" y="${H+24}" text-anchor="middle">${lab(p.d)}</text>`).join('')}</svg></div>`;}
 const key=[5,60,300,1200,3600].map(d=>pc.find(p=>p.d===d)).filter(Boolean);
 slide('power','Bestwerte','power',`<div class="kicker reveal">⚡ Leistung & Tempo</div>
 <h2 class="big reveal" style="--d:.08s">${pc.length?`Deine <span class="hl">Power-Kurve</span>`:`Deine <span class="hl">Bestzeiten</span>`}</h2>
 ${pc.length?`<p class="lead reveal" style="--d:.12s">${M.est_ftp?`Geschätzte FTP aus 20 min: <b>${M.est_ftp} W</b> (${nf(M.est_ftp/M.weight,2)} W/kg)${M.ftp?` · hinterlegt: ${M.ftp} W`:''}. `:''}Klick auf einen Punkt, um die Einheit zu öffnen.</p>`:''}
 ${svg}
 ${key.length?`<div class="mini-stats">${key.map((p,i)=>`<div class="card clickable reveal" style="--d:${.3+i*.06}s" data-act="${p.id}"><b>${p.w} W</b><span>${p.d<60?p.d+' Sek.':p.d<3600?(p.d/60)+' Min.':'60 Min.'} · ${nf(p.wkg,2)} W/kg</span></div>`).join('')}</div>`:''}
 ${D.runBests.length?`<h3 class="mid reveal" style="margin-top:34px">🏃 Lauf-Bestzeiten (beste Abschnitte)</h3><div class="mini-stats">${D.runBests.map((r,i)=>`<div class="card clickable reveal" style="--d:${.3+i*.06}s" data-act="${r.id}"><b>${r.time}</b><span>${r.label} · ${r.pace} · ${fdate(r.date,{day:'numeric',month:'short'})}</span></div>`).join('')}</div>`:''}`);}

quizSlide('beats');
/* ---------- 16. Herz ---------- */
{const H=D.heart,zs=H.zones,zt=zs.reduce((s,z)=>s+z.sec,0)||1,pz=D.pzones,pt=pz.reduce((s,z)=>s+z.sec,0)||1;
 const zc=['#7bdff2','#1ed760','#ffd166','#ff8c42','#ff1744','#c51162','#7b2ff7'];
 slide('heart','Herz','heart',`<div class="split"><div class="center reveal"><div class="heart">❤️</div><div class="hnum" data-count="${H.beats}">0</div><div class="meta" style="font-size:1rem">Herzschläge beim Training</div></div>
 <div><div class="kicker reveal">Herz & Zonen</div><h2 class="big reveal" style="--d:.08s;font-size:clamp(1.9rem,4vw,3.4rem)">Dein Herz hat <span class="hl">Überstunden</span> gemacht.</h2>
 <p class="lead reveal" style="--d:.12s">Ø ${H.avg||'–'} bpm im Training · Max ${H.max} bpm${H.rest?` · Ruhepuls ~${H.rest} bpm`:''}</p>
 <div class="reveal" style="--d:.2s;margin-top:18px">${zs.map((z,i)=>`<div class="zone"><span>${z.label}</span><div class="bar"><i style="--w:${z.sec/zt*100}%;--c:${zc[i]};--d:${.4+i*.1}s"></i></div><span>${nf(z.sec/zt*100)} % · ${fdur(z.sec)}</span></div>`).join('')}</div>
 ${pz.length?`<h3 class="mid reveal" style="margin-top:24px;font-size:1.3rem">⚡ Leistungszonen (Rad)</h3><div class="reveal" style="--d:.3s">${pz.map((z,i)=>`<div class="zone"><span>${z.label}</span><div class="bar"><i style="--w:${z.sec/pt*100}%;--c:${zc[i]};--d:${.5+i*.08}s"></i></div><span>${nf(z.sec/pt*100)} % · ${fdur(z.sec)}</span></div>`).join('')}</div>`:''}</div></div>`);}

/* ---------- 16b. Gefühl & RPE ---------- */
if(D.feel){const F=D.feel,mx=Math.max(...F.dist.map(d=>d.n),1),top=F.dist.slice().sort((a,b)=>b.n-a.n)[0];
 const mini=(id,label,why)=>{const a=A[id];if(!a)return'';const sat=D.routes[a.id]&&!a.indoor;return `<div class="card adv clickable reveal" data-act="${a.id}"><div class="rbox ${sat?'sat-box':''}">${sat?satSVG([a.id],240,190):ge(a.g)}</div><div><div class="k">${label}</div><h4>${ge(a.g)} ${esc(a.name)}</h4><div class="meta">${fdate(a.date,{day:'numeric',month:'short'})} · ${why(a)}</div></div></div>`};
 slide('feel','Gefühl','feel',`<div class="kicker reveal">💭 Wie es sich angefühlt hat</div>
 <h2 class="big">${F.n_feel&&top.n?`Meistens hast du dich <span class="hl">${top.label.toLowerCase()}</span> gefühlt ${top.emoji}`:`Ø Anstrengung: <span class="hl">${nf(F.avg_rpe,1)} / 10</span>`}</h2>
 <p class="lead reveal" style="--d:.2s">${F.n_feel} Einheiten mit Gefühl, ${F.n_rpe} mit RPE bewertet${F.avg_rpe?` · Ø RPE ${nf(F.avg_rpe,1)}/10`:''}${F.best_month!=null?` · Bester Monat: <b>${MONTHS[F.best_month]}</b>`:''}.</p>
 <div class="grid g2" style="margin-top:20px;align-items:start"><div class="reveal" style="--d:.3s">${F.n_feel?F.dist.map((d,i)=>`<div class="feelbar"><span class="e">${d.emoji}</span><span>${d.label}</span><div class="bar"><i style="--w:${d.n/mx*100}%;--c:${['#1ed760','#86efac','#fde047','#fb923c','#ff4d6d'][i]};--d:${.4+i*.1}s"></i></div><span>${d.n}×</span></div>`).join(''):''}
 ${F.by_sport&&F.by_sport.length?`<div class="meta" style="margin-top:16px">Ø RPE: ${F.by_sport.map(x=>`${ge(x.g)} ${nf(x.rpe,1)}`).join(' · ')}</div>`:''}</div>
 <div style="display:flex;flex-direction:column;gap:12px">${F.hardest?mini(F.hardest,'😵 Am härtesten empfunden',a=>`RPE ${a.rpe}/10 · ${fdur(a.dur)}`):''}${F.sneaky?mini(F.sneaky,'🤫 Gefühlt locker, objektiv hart',a=>`RPE ${a.rpe}/10 · aber ${nf(a.load)} TSS`):''}${F.best?mini(F.best,'💪 Bester Tag',a=>`Gefühl: stark · ${nf(a.load)} TSS`):''}</div></div>`);}

/* ---------- 17. Fun Facts ---------- */
{const FC=[['','Alle'],['body','❤️ Körper'],['world','🌍 Vergleiche'],['time','⏰ Zeit & Wetter'],['tech','⚙️ Technik']].filter(([k])=>!k||D.funfacts.some(f=>f.c===k));
 slide('fun','Fun Facts','fun',`<div class="kicker reveal">🤓 Fun Facts</div><h2 class="big">Dein Jahr – mal <span class="hl">anders</span> gerechnet</h2>
 <div class="spot card reveal" style="--d:.2s" id="spot"><div class="spot-in"><div class="spot-emo"></div><div><div class="spot-v"></div><div class="spot-t"></div></div></div><button class="btn" id="spotnext">🎲 Nächster Fakt</button><i class="spot-bar"></i></div>
 <div class="grid g4" id="fungrid">${D.funfacts.map((f,i)=>`<div class="flip reveal" data-c="${f.c||''}" style="--d:${.35+i*.05}s"><div class="flip-in"><div class="face front"><div class="emo">${f.emoji}</div><div class="v">${esc(f.value)}</div><div class="l">${esc(f.label)}</div><div class="hint">umdrehen ↻</div></div><div class="face back">${esc(f.text)}</div></div></div>`).join('')}</div>
 <p class="note reveal"><button class="btn" id="flipall">Alle umdrehen ↻</button></p>`,()=>{if(spotI<0)nextSpot()});}
let spotI=-1,spotT=null;
function nextSpot(){const ff=D.funfacts;if(!ff.length)return;spotI=(spotI+1+Math.floor(Math.random()*Math.max(1,ff.length-1)))%ff.length;const f=ff[spotI],el=$('#spot');el.classList.remove('swap');void el.offsetWidth;
 $('.spot-emo',el).textContent=f.emoji;$('.spot-v',el).textContent=f.value+' '+f.label;$('.spot-t',el).textContent=f.text;el.classList.add('swap');
 clearInterval(spotT);spotT=setInterval(()=>{if($('#s-fun').classList.contains('in'))nextSpot()},7000)}

/* ---------- 17b. Road to Ironman ---------- */
if(D.tri){const Tr=D.tri,DC=Tr.disc,y=M.year,race=new Date(Tr.date+'T07:00:00');
 const days=Math.max(0,Math.ceil((race-new Date())/864e5)),short=Tr.race;
 const FU=Tr.full||{swim:3.8,ride:180,run:42.2},DISC=[['swim','Schwimmen',nf(FU.swim,1)+' km','#3ec1ff'],['ride','Rad',nf(FU.ride)+' km','#ffc53d'],['run','Laufen',nf(FU.run,1)+' km','#1ed760']];
 const pace=(g,v)=>v==null?null:g==='swim'?mmss(v*100)+' /100 m':g==='run'?mmss(v*1000)+' /km':nf(3.6/v,1)+' km/h';
 const ld=(g,m)=>g==='ride'?nf(m/1000)+' km':nf(m/1000,1)+' km';
 const C=2*Math.PI*44;
 const rings=DISC.map(([g,l,full,col],i)=>{const d=DC[g];if(!d)return'';const L_=d.longest,gain=d.early&&d.late?Math.round((d.early-d.late)/d.early*100):null;
  return `<div class="card tri-ring clickable reveal" style="--d:${.2+i*.08}s" data-act="${L_.id}"><div class="pctc"><svg viewBox="0 0 104 104"><circle class="trk" cx="52" cy="52" r="44"/><circle class="val" cx="52" cy="52" r="44" stroke="${col}" stroke-dasharray="${C}" stroke-dashoffset="${C}" data-off="${C*(1-L_.pct/100)}" style="--d:${.4+i*.15}s"/></svg><b>${nf(L_.pct)}%</b></div>
  <div><h4>${ge(g)} ${l}</h4><div class="big2">${ld(g,L_.dist)} <span class="meta" style="font-size:.85rem">/ ${full}</span></div><div class="meta">Längste Einheit · ${fdate(L_.date,{day:'numeric',month:'short'})}</div>
  ${d.early&&d.late?`<div class="pace">Tempo <b>${pace(g,d.early)}</b> → <b>${pace(g,d.late)}</b>${gain>0?`<span class="gain">−${gain} %</span>`:''}</div>`:`<div class="pace">${d.n} Einheiten · ${nf(d.km,d.km<100?1:0)} km</div>`}</div></div>`}).join('');
 const t0=new Date(y,0,1),span=race-t0,pos=iso=>Math.max(0,Math.min(100,(new Date(iso+'T12:00:00')-t0)/span*100));
 const today=isoD(new Date()),mk=[];
 if(DC.run)mk.push([DC.run.first,'🏃 Erster Lauf',fdate(DC.run.first,{day:'numeric',month:'short'}),'#1ed760','']);
 if(DC.swim)mk.push([DC.swim.steady,'🏊 Ab ins Wasser',fdate(DC.swim.steady,{day:'numeric',month:'short'}),'#3ec1ff','lo']);
 const longRun=DC.run&&DC.run.longest;if(longRun&&longRun.dist>=15000)mk.push([longRun.date,'Längster Lauf',ld('run',longRun.dist),'#1ed760','lo']);
 mk.push([today<Tr.date?today:Tr.date,'Heute',fdate(today,{day:'numeric',month:'short'}),'#fff','']);
 const axis=[[y+'-01-01','Jan '+y],[y+'-07-01','Jul '+y],[(y+1)+'-01-01','Jan '+(y+1)]].filter(a=>a[0]<Tr.date).map(a=>`<span class="ax" style="left:${pos(a[0])}%">${a[1]}</span>`).join('');
 const journey=`<div class="journey reveal" style="--d:.5s"><div class="rail"><i style="--w:${pos(today)}%"></i></div>${mk.map(m=>`<div class="mk ${m[4]}" style="left:${pos(m[0])}%;--mc:${m[3]}"><b>${m[1]}</b>${m[2]}</div>`).join('')}<div class="mk goal" style="left:100%;transform:translateX(-100%);text-align:right"><b>🏁 ${esc(short)}</b>${fdate(Tr.date,{day:'numeric',month:'short',year:'numeric'})}</div>${axis}</div>`;
 const mx=Math.max(...MS.map((_,i)=>DISC.reduce((s,[g])=>s+(DC[g]?DC[g].mon[i]:0),0)),1);
 const bars=MS.map((m,i)=>`<div class="col" data-tip="<b>${MONTHS[i]}</b>${DISC.map(([g,l])=>DC[g]?`<br>${ge(g)} ${l}: ${fhm(DC[g].mon[i])}`:'').join('')}">${DISC.map(([g,,,col])=>DC[g]&&DC[g].mon[i]?`<i style="--h:${DC[g].mon[i]/mx*100}%;background:${col};--d:${.6+i*.05}s"></i>`:'').join('')}</div>`).join('')+MS.map(m=>`<span class="lab">${m}</span>`).join('');
 const rn=DC.run?`Seit dem ${fdate(DC.run.first)} läufst du`:'',sw=DC.swim?`seit ${MONTHS[+DC.swim.steady.slice(5,7)-1]} ziehst du regelmäßig deine Bahnen`:'';
 const im=DISC.filter(([g])=>DC[g]).map(([g,l])=>`<div class="card reveal" style="--d:.7s"><b>${nf(DC[g].ironmans,1)}×</b><span>die ${l}-Distanz (${DC[g].km>=100?nf(DC[g].km):nf(DC[g].km,1)} km gesamt)</span></div>`).join('');
 slide('tri','Road to Ironman','tri',`<div class="tri-head"><div><div class="kicker reveal">Road to ${esc(Tr.race)}</div>
 <h2 class="big reveal" style="--d:.08s">Vom ersten Lauf zur <span class="hl">Langdistanz</span>.</h2>
 <p class="lead reveal" style="--d:.14s">${[rn,sw].filter(Boolean).join(', ')}${rn||sw?'. ':''}Am ${fdate(Tr.date,{weekday:'long',day:'numeric',month:'long',year:'numeric'})} warten ${nf(FU.swim,1)} km Schwimmen, ${nf(FU.ride)} km Rad und ${nf(FU.run,1)} km Laufen. So weit bist du schon:</p></div>
 <div class="countdown reveal" style="--d:.2s"><div class="n" data-count="${days}">0</div><div class="u">Tage bis ${esc(short)} · ${nf(days/7)} Wochen</div></div></div>
 <div class="tri-rings">${rings}</div>
 ${journey}
 <div class="grid g2" style="margin-top:18px;align-items:stretch"><div class="card reveal" style="--d:.55s"><div class="kicker" style="margin-bottom:12px">Trainingsstunden pro Monat</div><div class="tri-mon">${bars}</div>
 <div class="legend" style="margin:12px 0 0">${DISC.filter(([g])=>DC[g]).map(([g,l,,col])=>`<span><i class="dot" style="--c:${col}"></i>${l}</span>`).join('')}</div></div>
 <div class="mini-stats" style="margin:0;align-content:start">${im}<div class="card reveal" style="--d:.75s"><b>${Tr.bricks}×</b><span>Koppeltraining Rad + Lauf am selben Tag</span></div><div class="card reveal" style="--d:.8s"><b>${Tr.triWeeks}</b><span>Wochen mit allen drei Disziplinen</span></div></div></div>`,
 s=>{$$('.tri-ring .val',s).forEach(c=>c.style.strokeDashoffset=c.dataset.off);requestAnimationFrame(()=>$$('.tri-mon i',s).forEach(i=>i.style.height=i.style.getPropertyValue('--h')))});}

/* ---------- 18. Persona ---------- */
{const Pp=D.persona;slide('persona','Persönlichkeit','persona',`<div class="center"><div class="kicker reveal">Deine Trainings-Persönlichkeit</div>
 <h2 class="big reveal" style="--d:.08s">Was für ein Typ bist du?</h2>
 <div class="persona pop" style="--d:.25s" id="persona"><div class="hidden-card"><div class="emo">${Pp.emoji}</div><h3 class="big" style="margin:10px 0 12px">${esc(Pp.title)}</h3><p class="lead" style="margin:auto">${esc(Pp.text)}</p>
 <div class="tags">${Pp.tags.map(t=>`<span>${esc(t)}</span>`).join('')}</div>${Pp.alt.length?`<p class="meta" style="margin-top:18px">Außerdem in dir: ${Pp.alt.map(esc).join(' · ')}</p>`:''}</div></div>
 <button class="cta reveal" style="--d:.4s" id="revealp">✨ Enthüllen</button></div>`);}

/* ---------- 19. Explorer ---------- */
slide('explorer','Alle Aktivitäten','explorer',`<div class="kicker reveal">Aktivitäts-Explorer</div><h2 class="big reveal" style="--d:.08s">Alle <span class="hl">${D.acts.length}</span> Einheiten</h2>
 <div class="reveal" style="--d:.12s;display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:6px"><input class="search" id="q" placeholder="🔍 Suchen (Name, Ort, Datum …)"><div class="chips" id="xchips" style="margin:0"><button class="chip on" data-g="">Alle</button>${D.bySport.map(s=>`<button class="chip" data-g="${s.g}">${ge(s.g)} ${gl(s.g)}</button>`).join('')}</div></div>
 <div class="tablewrap reveal" style="--d:.18s"><table><thead><tr>${[['date','Datum'],['name','Name'],['g','Sport'],['dur','Dauer'],['dist','Distanz'],['asc','Hm'],['hr','Ø HF'],['pw','Ø W'],['load','TSS'],['place','Ort']].map(c=>`<th data-k="${c[0]}">${c[1]}</th>`).join('')}</tr></thead><tbody id="xbody"></tbody></table></div>
 <p class="note reveal" id="xsum"></p>`,()=>renderTable());

/* ---------- 20. Outro / Share-Studio ---------- */
const PALS=[['Neon','#14052e','#7b2ff7','#f107a3','#ffd166'],['Sunset','#1f0a1e','#d53369','#ff8a3d','#ffe29a'],['Ocean','#03111f','#0077b6','#00b4d8','#a5f3fc'],['Forest','#03140f','#0b7a3b','#38ef7d','#d9f99d'],['Fire','#160206','#e11d48','#ff6a00','#ffd60a'],['Mono','#0a0b10','#2a2f3a','#525a6b','#ffffff']];
const LONGEST=D.acts.slice().sort((a,b)=>b.dur-a.dur)[0],FAR=D.acts.slice().sort((a,b)=>b.dist-a.dist)[0],FAST=D.acts.filter(a=>a.mspd&&!a.indoor&&a.g!=='swim').sort((a,b)=>b.mspd-a.mspd)[0];
const HPV=D.history&&D.history.length>1?D.history[D.history.length-2]:null;
const SST={count:['Aktivitäten',()=>nf(T.count)],hours:['Stunden',()=>nf(T.hours)],km:['Kilometer',()=>nf(T.km)],asc:['Höhenmeter',()=>nf(T.ascent)],days:['Aktive Tage',()=>nf(T.active_days)],tss:['Training Load',()=>nf(T.tss)],
 kcal:['Kilokalorien',()=>nf(T.kcal)],beats:['Herzschläge',()=>nf(T.beats)],streak:['Längste Serie',()=>D.streak.longest.len+' Tage'],longest:['Längste Einheit',()=>LONGEST?fdur(LONGEST.dur):'–'],
 far:['Weiteste Einheit',()=>FAR?dist(FAR):'–'],speed:['Top-Speed',()=>FAST?nf(FAST.mspd*3.6,1)+' km/h':'–'],everest:['Everest-Faktor',()=>nf(T.ascent/8849,2)+'×'],week:['Ø pro Woche',()=>fhm(T.hours/Math.max(1,M.total_weeks))],
 home:['Home-Base',()=>M.home_place?M.home_place.name:'–'],quiz:['Quiz-Score',()=>QS.n?QS.ok+' / '+QS.n:'–'],
 ...(HPV?{yoy:['km vs. '+HPV.year,()=>{const c=D.history[D.history.length-1],p=c.partial?HPV.cum.km[Math.min(c.doy,HPV.cum.km.length-1)]:HPV.km;return p?(c.km>=p?'+':'−')+nf(Math.abs((c.km-p)/p*100))+' %':'–'}]}:{})};
const hasR=Object.keys(D.routes).length>0;
const LAYS=[['overview','📊 Übersicht'],hasR&&['tracks','🛰️ Meine Spuren'],hasR&&['tour','🏆 Top-Tour'],['sports','🍩 Sport-Mix'],['months','📈 Monate'],D.records.length&&['records','🥇 Rekorde'],['persona','✨ Persönlichkeit']].filter(Boolean);
const FMTS=[['story','Story 9:16',1920],['post','Post 4:5',1350],['square','Quadrat 1:1',1080]];
const SH={fmt:'story',lay:hasR?'tracks':'overview',pal:0,stats:['count','hours','km','asc','days','streak'],name:true,persona:true};
slide('outro','Teilen','outro',`<div class="center">${avatarHTML('sm')}<div class="kicker reveal">Das war ${M.year}</div>
 <h2 class="big">Danke für ein <span class="hl">starkes Jahr</span>, ${esc(M.name)}!</h2>
 <p class="lead reveal" style="--d:.2s">${nf(T.count)} Einheiten · ${nf(T.hours)} Stunden · ${nf(T.km)} km · ${nf(T.ascent)} Hm.<br>${D.tri?`Und jetzt: ${esc(D.tri.race)}. Wir sehen uns an der Startlinie! 🏁`:`Auf ein noch besseres ${M.year+1}! 🚀`}</p>${yearNav()}</div>
 <div class="studio"><div class="studio-prev reveal" style="--d:.3s"><canvas id="sharecv" width="1080" height="1920"></canvas><div class="studio-load" id="shload">🛰️ Lade Satellitenbild …</div></div>
 <div class="studio-ctl reveal" style="--d:.4s"><div class="kicker">🎨 Share-Studio</div><h3 class="mid">Gestalte deine Karte</h3>
  <div class="ctl"><label>Format</label><div class="chips">${FMTS.map(f=>`<button class="chip ${f[0]===SH.fmt?'on':''}" data-sh="fmt" data-v="${f[0]}">${f[1]}</button>`).join('')}</div></div>
  <div class="ctl"><label>Motiv</label><div class="chips">${LAYS.map(l=>`<button class="chip ${l[0]===SH.lay?'on':''}" data-sh="lay" data-v="${l[0]}">${l[1]}</button>`).join('')}</div></div>
  <div class="ctl"><label>Farbwelt</label><div class="swatches">${PALS.map((p,i)=>`<button class="sw ${i===SH.pal?'on':''}" data-sh="pal" data-v="${i}" title="${p[0]}" style="background:linear-gradient(135deg,${p[1]},${p[2]} 45%,${p[3]} 80%,${p[4]})"></button>`).join('')}</div></div>
  <div class="ctl"><label>Kennzahlen <small id="shcount"></small></label><div class="chips">${Object.entries(SST).map(([k,v])=>`<button class="chip ${SH.stats.includes(k)?'on':''}" data-sh="stat" data-v="${k}">${v[0]}</button>`).join('')}</div></div>
  <div class="ctl"><label>Extras</label><div class="chips"><button class="chip on" data-sh="name">👤 Name</button><button class="chip on" data-sh="persona">✨ Persönlichkeit</button></div></div>
  <div class="studio-actions"><a class="cta" id="sharedl" download="Jahresrueckblick_${M.year}.png">📸 PNG herunterladen</a><button class="btn" id="sharenative">📤 Teilen</button><button class="btn" data-go="0">↑ Von vorn</button></div></div></div>
 <p class="footer" style="text-align:center">Erstellt am ${M.generated} aus ${D.acts.length} FIT-Dateien (${fdate(M.first)} – ${fdate(M.last)}) · Satellitenbilder © Esri, Maxar, Earthstar Geographics · Ortsnamen © OpenStreetMap (Nominatim)</p>`,()=>{if(!studioInit){studioInit=true;drawCard()}});
let studioInit=false,drawTok=0;const imgC={};
const loadImg=u=>imgC[u]||(imgC[u]=new Promise(res=>{const im=new Image();im.crossOrigin='anonymous';im.onload=()=>res(im);im.onerror=()=>res(null);setTimeout(()=>res(null),9000);im.src=u}));
function rr(x,X,Y,w,h,r){x.beginPath();x.moveTo(X+r,Y);x.arcTo(X+w,Y,X+w,Y+h,r);x.arcTo(X+w,Y+h,X,Y+h,r);x.arcTo(X,Y+h,X,Y,r);x.arcTo(X,Y,X+w,Y,r);x.closePath()}
function fitT(x,t,w){t=String(t);if(x.measureText(t).width<=w)return t;while(t.length>1&&x.measureText(t+'…').width>w)t=t.slice(0,-1);return t+'…'}
function sp(x,t,X,Y,ls){if('letterSpacing' in x){x.letterSpacing=ls+'px';x.fillText(t,X,Y);x.letterSpacing='0px'}else x.fillText(t,X,Y)}
const F=(w,s,disp)=>`${w} ${s}px ${disp?'"Inter Tight", ':''}Inter, system-ui, sans-serif`;
function statGrid(x,b,keys,cols){if(!keys.length)return 0;const rows=Math.ceil(keys.length/cols),cw=b.w/cols,ch=Math.min(cols>2?150:175,b.h/rows);
 keys.forEach((k,i)=>{const X=b.x+(i%cols)*cw,Y=b.y+Math.floor(i/cols)*ch,[lab,fn]=SST[k];x.fillStyle='rgba(255,255,255,.7)';x.font=F(700,cols>2?22:26);sp(x,fitT(x,lab.toUpperCase(),cw-30),X,Y+30,2);
  let fs=cols>2?58:78;const v=fn();x.font=F(800,fs,1);while(x.measureText(v).width>cw-24&&fs>28){fs-=4;x.font=F(800,fs,1)}x.fillStyle='#fff';x.fillText(v,X,Y+34+fs)});return rows*ch}
async function drawSat(x,ids,b,o){o=o||{};ids=ids.filter(i=>D.routes[i]);x.save();rr(x,b.x,b.y,b.w,b.h,30);x.clip();x.fillStyle='#0b1118';x.fillRect(b.x,b.y,b.w,b.h);
 if(ids.length){const rs=ids.map(i=>D.routes[i]),v=satView(rs,b.w,b.h,.12),n=Math.pow(2,v.z),jobs=[];
  for(let tx=Math.floor(v.ox/TS);tx<=Math.floor((v.ox+b.w)/TS);tx++)for(let ty=Math.max(0,Math.floor(v.oy/TS));ty<=Math.min(n-1,Math.floor((v.oy+b.h)/TS));ty++)jobs.push(loadImg(satURL(v.z,((tx%n)+n)%n,ty)).then(im=>({im,tx,ty})));
  (await Promise.all(jobs)).forEach(t=>{if(t.im)x.drawImage(t.im,b.x+t.tx*TS-v.ox,b.y+t.ty*TS-v.oy,TS+1,TS+1)});
  x.fillStyle=`rgba(0,0,0,${o.dim||0})`;x.fillRect(b.x,b.y,b.w,b.h);x.lineCap='round';x.lineJoin='round';const w=o.width||(ids.length>20?3:5);
  ids.forEach(id=>{const r=D.routes[id];x.beginPath();r.forEach((pt,i)=>{const X=b.x+mX(pt[1],v.z)-v.ox,Y=b.y+mY(pt[0],v.z)-v.oy;i?x.lineTo(X,Y):x.moveTo(X,Y)});
   x.shadowBlur=0;x.strokeStyle='rgba(0,0,0,.55)';x.lineWidth=w+4;x.stroke();x.strokeStyle=gc(A[id].g);x.shadowColor=gc(A[id].g);x.shadowBlur=o.glow?16:6;x.lineWidth=w;x.stroke()});x.shadowBlur=0}
 x.restore();x.strokeStyle='rgba(255,255,255,.25)';x.lineWidth=2;rr(x,b.x,b.y,b.w,b.h,30);x.stroke()}
function sportBars(x,b){x.fillStyle='rgba(255,255,255,.7)';x.font=F(700,24);sp(x,'SPORT-MIX',b.x,b.y+24,2);let y=b.y+44;
 D.bySport.slice(0,4).forEach(s=>{if(y+44>b.y+b.h)return;x.fillStyle='rgba(255,255,255,.14)';rr(x,b.x,y,b.w,44,12);x.fill();x.fillStyle=gc(s.g);rr(x,b.x,y,Math.max(24,b.w*s.share/100),44,12);x.fill();x.fillStyle='#fff';x.font=F(700,25);x.fillText(`${ge(s.g)} ${gl(s.g)} · ${nf(s.share)} % · ${fhm(s.hours)}`,b.x+16,y+31);y+=58});return y}
function monthBars(x,b,p){x.fillStyle='rgba(255,255,255,.7)';x.font=F(700,24);sp(x,'STUNDEN PRO MONAT',b.x,b.y+24,2);const top=b.y+44,hh=b.h-44-40,mx=Math.max(...D.months.map(m=>m.h),.1),cw=b.w/12;
 D.months.forEach((m,i)=>{let yy=top+hh;Object.entries(m.g).sort((a,c)=>c[1].h-a[1].h).forEach(([g,v])=>{const h=v.h/mx*hh;x.fillStyle=gc(g);x.fillRect(b.x+i*cw+5,yy-h,cw-10,h);yy-=h});
  x.fillStyle=m.m===D.bestMonth?p[4]:'rgba(255,255,255,.6)';x.font=F(700,21);x.textAlign='center';x.fillText(MS[i],b.x+i*cw+cw/2,top+hh+32);x.textAlign='left'})}
function wrapT(x,t,X,Y,w,lh,max){const ws=String(t).split(' ');let line='',n=0;for(const wd of ws){const tt=line?line+' '+wd:wd;if(x.measureText(tt).width>w&&line){x.fillText(line,X,Y+n*lh);n++;line=wd;if(n>=max)return n}else line=tt}if(line){x.fillText(line,X,Y+n*lh);n++}return n}
const trackIds=()=>{const all=Object.keys(D.routes);const near=M.home?all.filter(id=>A[id].start&&Math.hypot((A[id].start[0]-M.home[0])*111,(A[id].start[1]-M.home[1])*75)<40):[];return(near.length>=3?near:all).slice(-400)};
const LAY={
 overview:async(x,b,p)=>{const h=statGrid(x,b,SH.stats,2);let y=b.y+h+20;if(b.y+b.h-y>200)y=sportBars(x,{x:b.x,y,w:b.w,h:Math.min(280,b.y+b.h-y)})+20;if(b.y+b.h-y>240)monthBars(x,{x:b.x,y,w:b.w,h:Math.min(400,b.y+b.h-y)},p)},
 tracks:async(x,b)=>{const sh=SH.stats.length?160:0;await drawSat(x,trackIds(),{x:b.x,y:b.y,w:b.w,h:b.h-sh-(sh?24:0)},{dim:.42,glow:true});statGrid(x,{x:b.x,y:b.y+b.h-sh,w:b.w,h:sh},SH.stats.slice(0,3),3)},
 tour:async(x,b,p)=>{const id=D.topTours.find(i=>D.routes[i]),a=A[id],sh=SH.stats.length?160:0,mh=b.h-sh-190;await drawSat(x,[id],{x:b.x,y:b.y,w:b.w,h:mh},{dim:.08,width:7});let y=b.y+mh+52;
  x.fillStyle=p[4];x.font=F(700,24);sp(x,'🏆 TOP-TOUR · '+fdate(a.date,{day:'numeric',month:'long'}).toUpperCase(),b.x,y,2);y+=54;x.fillStyle='#fff';x.font=F(800,46,1);x.fillText(fitT(x,a.name,b.w),b.x,y);y+=46;
  x.fillStyle='rgba(255,255,255,.75)';x.font=F(600,28);x.fillText(fitT(x,[a.dist?dist(a):'',a.asc?nf(a.asc)+' Hm':'',fdur(a.dur),a.place||''].filter(Boolean).join('  ·  '),b.w),b.x,y);statGrid(x,{x:b.x,y:b.y+b.h-sh,w:b.w,h:sh},SH.stats.slice(0,3),3)},
 sports:async(x,b)=>{const r=Math.min(b.w*.5,b.h*.3),cx=b.x+b.w/2,cy=b.y+r+10;let a0=-Math.PI/2;D.bySport.forEach(s=>{const a1=a0+s.share/100*Math.PI*2;x.beginPath();x.arc(cx,cy,r*.82,a0+.015,a1-.015);x.strokeStyle=gc(s.g);x.lineWidth=r*.34;x.stroke();a0=a1});
  x.textAlign='center';x.fillStyle='#fff';x.font=F(800,r*.45);x.fillText(ge(D.bySport[0].g),cx,cy+r*.16);x.font=F(800,34,1);x.fillText(gl(D.bySport[0].g),cx,cy+r*.48);x.textAlign='left';
  let y=cy+r+60;D.bySport.slice(0,5).forEach(s=>{if(y>b.y+b.h-200)return;x.fillStyle=gc(s.g);x.beginPath();x.arc(b.x+14,y-10,12,0,7);x.fill();x.fillStyle='#fff';x.font=F(700,30);x.fillText(`${ge(s.g)} ${gl(s.g)}`,b.x+40,y);x.textAlign='right';x.fillStyle='rgba(255,255,255,.75)';x.fillText(`${fhm(s.hours)} · ${nf(s.share)} %`,b.x+b.w,y);x.textAlign='left';y+=50});
  statGrid(x,{x:b.x,y:b.y+b.h-160,w:b.w,h:160},SH.stats.slice(0,3),3)},
 months:async(x,b,p)=>{const sh=SH.stats.length?160:0,bm=D.months[D.bestMonth-1];x.fillStyle=p[4];x.font=F(700,24);sp(x,'STÄRKSTER MONAT',b.x,b.y+24,2);x.fillStyle='#fff';x.font=F(800,64,1);x.fillText(MONTHS[D.bestMonth-1],b.x,b.y+96);
  x.fillStyle='rgba(255,255,255,.75)';x.font=F(600,28);x.fillText(`${fhm(bm.h)} · ${bm.n} Einheiten · ${nf(bm.km)} km`,b.x,b.y+138);monthBars(x,{x:b.x,y:b.y+180,w:b.w,h:b.h-180-sh-30},p);statGrid(x,{x:b.x,y:b.y+b.h-sh,w:b.w,h:sh},SH.stats.slice(0,3),3)},
 records:async(x,b,p)=>{const rows=Math.max(3,Math.min(D.records.length,Math.floor(b.h/112)));let y=b.y;D.records.slice(0,rows).forEach(r=>{x.fillStyle='rgba(255,255,255,.08)';rr(x,b.x,y,b.w,96,22);x.fill();x.font=F(400,46);x.fillStyle='#fff';x.fillText(r.emoji,b.x+22,y+64);
  x.fillStyle='rgba(255,255,255,.7)';x.font=F(700,22);sp(x,fitT(x,r.title.toUpperCase(),b.w-420),b.x+96,y+38,1.5);x.fillStyle='#fff';x.font=F(600,24);x.fillText(fitT(x,r.sub,b.w-420),b.x+96,y+72);x.textAlign='right';x.font=F(800,40,1);x.fillStyle=p[4];x.fillText(r.value,b.x+b.w-24,y+62);x.textAlign='left';y+=112})},
 persona:async(x,b,p)=>{const Pp=D.persona,E=Math.min(200,b.h*.2);x.textAlign='center';const cx=b.x+b.w/2;x.font=F(400,E);x.fillText(Pp.emoji,cx,b.y+E);let y=b.y+E+70;
  x.fillStyle=p[4];x.font=F(700,24);sp(x,'MEINE TRAININGS-PERSÖNLICHKEIT',cx,y,2);y+=80;x.fillStyle='#fff';x.font=F(800,68,1);x.fillText(fitT(x,Pp.title,b.w),cx,y);y+=66;x.font=F(600,32);x.fillStyle='rgba(255,255,255,.8)';y+=wrapT(x,Pp.text,cx,y,b.w-60,44,4)*44;
  x.font=F(700,26);let tx=b.x,ty=y+40;x.textAlign='left';const tags=Pp.tags.slice(0,6),rowsW=[];let row=[],rw=0;tags.forEach(t=>{const w=x.measureText(t).width+44;if(rw+w>b.w&&row.length){rowsW.push([row,rw]);row=[];rw=0}row.push([t,w]);rw+=w+12});if(row.length)rowsW.push([row,rw]);
  rowsW.forEach(([row,w])=>{tx=b.x+(b.w-w+12)/2;row.forEach(([t,tw])=>{if(ty>b.y+b.h-200)return;x.fillStyle='rgba(255,255,255,.12)';rr(x,tx,ty,tw,56,28);x.fill();x.fillStyle='#fff';x.fillText(t,tx+22,ty+38);tx+=tw+12});ty+=70});
  statGrid(x,{x:b.x,y:b.y+b.h-160,w:b.w,h:160},SH.stats.slice(0,3),3)}};
async function drawAvatar(x,cx,cy,r,p){if(!SH.name||!M.avatar)return;const im=await loadImg(M.avatar);if(!im)return;x.save();
 const g=x.createLinearGradient(cx-r,cy-r,cx+r,cy+r);g.addColorStop(0,p[4]);g.addColorStop(1,p[2]);x.fillStyle=g;x.beginPath();x.arc(cx,cy,r+9,0,Math.PI*2);x.fill();
 x.fillStyle=p[1];x.beginPath();x.arc(cx,cy,r+3,0,Math.PI*2);x.fill();x.beginPath();x.arc(cx,cy,r,0,Math.PI*2);x.clip();
 const k=Math.max(2*r/im.width,2*r/im.height);x.drawImage(im,cx-im.width*k/2,cy-im.height*k/2,im.width*k,im.height*k);x.restore()}
async function drawCard(){const tok=++drawTok;try{await(document.fonts?document.fonts.ready:Promise.resolve())}catch(e){}
 const W=1080,H=FMTS.find(f=>f[0]===SH.fmt)[2],c=document.createElement('canvas');c.width=W;c.height=H;const x=c.getContext('2d'),p=PALS[SH.pal];
 $('#shload').classList.toggle('on',SH.lay==='tracks'||SH.lay==='tour');
 x.fillStyle=p[1];x.fillRect(0,0,W,H);const blob=(X,Y,r,col)=>{const g=x.createRadialGradient(X,Y,0,X,Y,r);g.addColorStop(0,col);g.addColorStop(1,'rgba(0,0,0,0)');x.fillStyle=g;x.fillRect(0,0,W,H)};
 blob(W*.92,H*.06,W*.9,hexA(p[2],.75));blob(W*.05,H*.95,W*.95,hexA(p[3],.5));blob(W*.95,H*.72,W*.45,hexA(p[4],.16));
 x.strokeStyle='rgba(255,255,255,.045)';x.lineWidth=1;for(let i=60;i<W;i+=60){x.beginPath();x.moveTo(i,0);x.lineTo(i,H);x.stroke()}for(let i=60;i<H;i+=60){x.beginPath();x.moveTo(0,i);x.lineTo(W,i);x.stroke()}
 x.strokeStyle='rgba(255,255,255,.16)';x.lineWidth=2;rr(x,36,36,W-72,H-72,36);x.stroke();
 const big=H>=1900?250:H>=1300?210:170;let y=SH.fmt==='square'?110:140;x.fillStyle=p[4];x.font=F(800,28);sp(x,'MEIN JAHR IN BEWEGUNG',80,y,5);
 y+=big*.9;x.fillStyle='#fff';x.font=F(900,big,1);x.fillText(String(M.year),68,y);await drawAvatar(x,W-80-Math.round(big*.4),y-big*.36,Math.round(big*.4),p);if(SH.name){y+=68;x.font=F(800,52,1);x.fillText(fitT(x,M.name,W-160),80,y)}y+=40;
 const foot=H-76;await LAY[SH.lay](x,{x:80,y:y+10,w:W-160,h:foot-80-(y+10)},p);if(tok!==drawTok)return;
 x.textAlign='left';x.fillStyle='#fff';x.font=F(800,32);if(SH.persona&&SH.lay!=='persona')x.fillText(fitT(x,`${D.persona.emoji} ${D.persona.title}`,W-560),80,foot);
 x.textAlign='right';x.fillStyle='rgba(255,255,255,.6)';x.font=F(600,24);x.fillText(`intervals.icu · Wrapped ${M.year}`,W-80,foot);x.textAlign='left';
 const cv=$('#sharecv');cv.width=W;cv.height=H;cv.getContext('2d').drawImage(c,0,0);$('#shload').classList.remove('on');$('#shcount').textContent=`(${SH.stats.length}/6)`;
 try{c.toBlob(bl=>{if(!bl||tok!==drawTok)return;const a=$('#sharedl');if(a.dataset.u)URL.revokeObjectURL(a.dataset.u);a.dataset.u=URL.createObjectURL(bl);a.href=a.dataset.u;a.download=`Jahresrueckblick_${M.year}_${SH.lay}_${SH.fmt}.png`;window.__shareBlob=bl},'image/png')}catch(e){console.warn('Export nicht möglich',e)}}
function shareCtl(b){const k=b.dataset.sh,v=b.dataset.v;
 if(k==='fmt'||k==='lay'||k==='pal'){SH[k]=k==='pal'?+v:v;$$(`[data-sh="${k}"]`).forEach(z=>z.classList.toggle('on',z===b))}
 else if(k==='stat'){const i=SH.stats.indexOf(v);if(i>=0)SH.stats.splice(i,1);else{if(SH.stats.length>=6)SH.stats.shift();SH.stats.push(v)}$$('[data-sh="stat"]').forEach(z=>z.classList.toggle('on',SH.stats.includes(z.dataset.v)))}
 else{SH[k]=!SH[k];b.classList.toggle('on',SH[k])}drawCard()}
async function shareNative(){const bl=window.__shareBlob;if(!bl)return;const f=new File([bl],`Jahresrueckblick_${M.year}.png`,{type:'image/png'});
 if(navigator.canShare&&navigator.canShare({files:[f]})){try{await navigator.share({files:[f],title:`Mein Jahr ${M.year}`})}catch(e){}}else $('#sharedl').click()}

/* ================= Rendering & Interaktion ================= */
const app=$('#app');
app.innerHTML=S.map((s,i)=>{const t=THEMES[s.theme]||THEMES.intro;return `<section class="slide" id="s-${s.id}" data-i="${i}" style="--c1:${t[0]};--c2:${t[1]};--c3:${t[2]};--base:${t[3]}"><div class="bg"><i class="blob b1"></i><i class="blob b2"></i><i class="blob b3"></i>${Array.from({length:12},(_,j)=>`<i class="pt" style="left:${(j*53+i*17)%100}%;--dur:${10+(j*7+i)%10}s;--del:-${((j*1.7+i)%10).toFixed(1)}s;--dx:${((j%5)-2)*20}px;--sz:${2+(j%3)}px"></i>`).join('')}</div><div class="content">${s.html}</div></section>`}).join('');
const secs=$$('.slide');
secs.forEach(s=>splitWords(s));
QORDER.forEach((qi,n)=>$$(`.qnum[data-qi="${qi}"]`).forEach(e=>e.textContent=`Frage ${n+1} von ${QORDER.length}`));
$('#dots').innerHTML=S.map((s,i)=>`<a href="#s-${s.id}" data-t="${esc(s.title)}" data-i="${i}"></a>`).join('');
const dots=$$('#dots a');let cur=0;
function setDot(i){cur=i;dots.forEach((d,j)=>d.classList.toggle('on',j===i))}
const DZ=Object.assign({tm:1.8,step:.22,maxDelay:4.6,story:1.35,parallax:true,tilt:true,odometer:true,glow:true},window.__DESIGN||{});
document.documentElement.style.setProperty('--tm',DZ.tm);document.body.classList.add('dz-'+DZ.name);if(DZ.parallax)document.body.classList.add('dz-par');
const BEAT='.kicker,.big,.lead,.note,.chips,.reveal,.pop,.qprog,.quiz,.mtns,.journey';
function choreo(s){const tm=DZ.tm;let t=.15*tm;const beats=$$(BEAT,s).filter(e=>{const p=e.parentElement&&e.parentElement.closest(BEAT);return !p||!s.contains(p)});
 beats.forEach(b=>{if(b.classList.contains('big')){b.style.setProperty('--bd',t.toFixed(2)+'s');b.dataset.t=t;t+=(.25+$$('.w',b).length*.075)*tm;return}
  if(b.classList.contains('quiz')){b.dataset.t=t;$$('.opt',b).forEach((o,j)=>o.style.setProperty('--d',(t+j*.16*tm).toFixed(2)+'s'));t+=.5*tm;return}
  b.style.setProperty('--d',t.toFixed(2)+'s');b.dataset.t=t;t=Math.min(t+DZ.step*tm,DZ.maxDelay*tm)});
 const at=el=>{const b=el.closest('[data-t]');return b&&s.contains(b)?+b.dataset.t:t};
 const seq=new Map();$$('.bar i,.mcol .stack,.chart .ln,.prog .pl,.donut circle,.sp,.heat i',s).forEach(el=>{const b0=at(el),k=seq.get(b0)||0;seq.set(b0,k+1);
  if(el.matches('.heat i'))el.style.setProperty('--hd',(b0+.3*tm).toFixed(2)+'s');else if(el.matches('.sp'))el.style.setProperty('--hd',(b0+.2*tm).toFixed(2)+'s');
  else el.style.setProperty('--d',(b0+(.35+Math.min(k,12)*.12)*tm).toFixed(2)+'s')});
 $$('.ms-card,.ms-tick',s).forEach(el=>{if(el.dataset.t0==null)el.dataset.t0=parseFloat(el.style.getPropertyValue('--t'))||0;el.style.setProperty('--t',(el.dataset.t0*tm*.7).toFixed(2)+'s')});
 s._at=at}
function odo(el,delay){const to=+el.dataset.count,dec=+el.dataset.dec||0,str=nf(to,dec);let di=0;const nd=(str.match(/\d/g)||[]).length;
 el.innerHTML=[...str].map(ch=>{if(!/\d/.test(ch))return `<span class="ods">${ch}</span>`;const i=di++,n=+ch+(i<nd-1?10:20);
  return `<span class="od"><span class="odr" style="--n:${n};--od:${(delay+i*.09*DZ.tm).toFixed(2)}s">${Array.from({length:n+1},(_,k)=>`<span>${k%10}</span>`).join('')}</span></span>`}).join('');
 el.classList.remove('odgo');void el.offsetWidth;requestAnimationFrame(()=>requestAnimationFrame(()=>el.classList.add('odgo')));
 const tok=el._tok={};setTimeout(()=>{if(el._tok===tok&&el.classList.contains('odgo')){el.textContent=str;el.classList.remove('bump');void el.offsetWidth;el.classList.add('bump')}},(delay+nd*.09*DZ.tm+2.4*DZ.tm)*1000+150)}
function countUp(root){if(DZ.odometer){$$('[data-count]',root).forEach(el=>odo(el,(root._at?root._at(el):.3)+.25*DZ.tm));return}
 $$('[data-count]',root).forEach(el=>{const to=+el.dataset.count,dec=+el.dataset.dec||0,t0=performance.now()+500,dur=2800;
 const st=t=>{const p=Math.max(0,Math.min(1,(t-t0)/dur)),e=1-Math.pow(1-p,4);el.textContent=nf(to*e,dec);if(p<1)requestAnimationFrame(st);else{el.classList.remove('bump');void el.offsetWidth;el.classList.add('bump')}};requestAnimationFrame(st)})}
const io=new IntersectionObserver(es=>es.forEach(e=>{if(!e.isIntersecting)return;const s=e.target,i=+s.dataset.i;setDot(i);
 if(!s.classList.contains('in')){choreo(s);s.classList.add('in');countUp(s);$$('image[data-src]',s).forEach(im=>{im.setAttribute('href',im.dataset.src);im.removeAttribute('data-src')});const f=S[i].enter;if(f)try{f(s)}catch(err){console.error(err)}}}),{rootMargin:'-38% 0px -38% 0px',threshold:0});
const io2=new IntersectionObserver(es=>es.forEach(e=>{if(!e.isIntersecting&&e.target.classList.contains('in'))resetSlide(e.target)}),{threshold:0});
function resetSlide(s){s.classList.remove('in');$$('.donut circle',s).forEach(c=>c.setAttribute('stroke-dasharray','0 '+c.dataset.c));$$('.mcol .stack',s).forEach(z=>z.style.height='0');
 $$('.tri-ring .val',s).forEach(c=>c.style.strokeDashoffset='');$$('.tri-mon i',s).forEach(z=>z.style.height='');$$('[data-count]',s).forEach(z=>{z._tok=null;z.classList.remove('odgo');z.textContent='0'})}
let parR=0;function par(){parR=0;const H=innerHeight;secs.forEach(s=>{const r=s.getBoundingClientRect();if(r.bottom<-H*.5||r.top>H*1.5)return;
 const p=r.height>H*1.2?(r.top>0?r.top/H:r.bottom<H?(r.bottom-H)/H:0):(r.top+r.height/2-H/2)/H,c=Math.max(-1,Math.min(1,p));
 s.style.setProperty('--p',c.toFixed(3));s.style.setProperty('--fo',Math.max(0,Math.abs(c)-.42).toFixed(3))})}
if(DZ.parallax){addEventListener('scroll',()=>{if(!parR)parR=requestAnimationFrame(par)},{passive:true});addEventListener('resize',par);par()}
if(DZ.tilt)document.addEventListener('mousemove',e=>{const c=e.target.closest&&e.target.closest('.card,.stat');$$('.tilting').forEach(x=>{if(x!==c){x.style.transform='';setTimeout(()=>x.classList.remove('tilting'),220)}});
 if(!c||c.closest('.studio,.modal')||c.querySelector('.leaflet-container')||!c.closest('.in'))return;const r=c.getBoundingClientRect(),x=(e.clientX-r.left)/r.width-.5,y=(e.clientY-r.top)/r.height-.5;
 c.classList.add('tilting');c.style.transform=`perspective(1000px) rotateX(${(-y*6).toFixed(2)}deg) rotateY(${(x*8).toFixed(2)}deg) translateY(-4px)`},{passive:true});
if(DZ.glow){const g=document.createElement('div');g.id='glow';document.body.appendChild(g);document.addEventListener('mousemove',e=>{g.style.transform=`translate(${e.clientX}px,${e.clientY}px)`;document.body.classList.add('glow-on')},{passive:true})}
secs.forEach(s=>{io.observe(s);io2.observe(s)});
document.addEventListener('mousemove',e=>{const c=e.target.closest&&e.target.closest('.card.clickable,.stat');if(!c)return;const r=c.getBoundingClientRect();c.style.setProperty('--mx',(e.clientX-r.left)+'px');c.style.setProperty('--my',(e.clientY-r.top)+'px')},{passive:true});
const go=i=>{i=Math.max(0,Math.min(secs.length-1,i));secs[i].scrollIntoView({behavior:'smooth'})};
addEventListener('scroll',()=>{const h=document.documentElement;$('#progress').style.width=(h.scrollTop/(h.scrollHeight-h.clientHeight)*100)+'%'},{passive:true});
addEventListener('keydown',e=>{if(e.target.tagName==='INPUT')return;if($('#modal').classList.contains('open')){if(e.key==='Escape')closeModal();return}
 if(['ArrowDown','PageDown'].includes(e.key)||(e.key===' '&&!e.shiftKey)){e.preventDefault();go(cur+1)}else if(['ArrowUp','PageUp'].includes(e.key)){e.preventDefault();go(cur-1)}else if(e.key==='Home'){e.preventDefault();go(0)}else if(e.key==='End'){e.preventDefault();go(secs.length-1)}});

/* Story-Modus */
const ST={on:false,i:-1,t0:0,dur:9000,paused:false,pauseAt:0};
const segs=$('#segs');segs.innerHTML=S.map(()=>'<i><b></b></i>').join('');const segB=$$('#segs b');
const storyDur=i=>{const id=S[i].id;return id.startsWith('quiz')?1e12:(['map','explorer','outro','miles','cmp','records'].includes(id)?15000:['intro'].includes(id)?6000:10000)*DZ.story};
function storyHint(t){const h=$('#storyhint');h.textContent=t;h.classList.add('on');clearTimeout(h._t);h._t=setTimeout(()=>h.classList.remove('on'),2200)}
function storyStart(){ST.on=true;ST.paused=false;document.body.classList.add('story');ST.i=-1;if(cur===0)go(1);storyHint('Tippe rechts = weiter, links = zurück · P = Pause');requestAnimationFrame(storyTick)}
function storyStop(){ST.on=false;document.body.classList.remove('story')}
function storyPause(p){ST.paused=p;$('#storypause').textContent=p?'▶':'⏸';if(p)ST.pauseAt=performance.now();else ST.t0+=performance.now()-ST.pauseAt}
function storyTick(t){if(!ST.on)return;if(ST.i!==cur){ST.i=cur;ST.t0=t;ST.dur=storyDur(cur)}
 const q=$('.quiz',secs[cur]);if(q&&q.classList.contains('done')&&ST.dur>1e11){ST.t0=t;ST.dur=9000*DZ.story}
 const p=ST.paused?(ST.pauseAt-ST.t0)/ST.dur:(t-ST.t0)/ST.dur;
 segB.forEach((b,j)=>b.style.width=(j<cur?100:j>cur?0:Math.min(100,Math.max(0,p*100)))+'%');
 if(!ST.paused&&p>=1){if(cur>=secs.length-1){storyStop();return}go(cur+1);ST.t0=t+99999}
 requestAnimationFrame(storyTick)}
document.addEventListener('click',e=>{if(!ST.on)return;if(e.target.closest('#storypause')){storyPause(!ST.paused);return}if(e.target.closest('#storyexit')){storyStop();return}
 if(e.target.closest('button,a,input,.card,.opt,.chip,.flip,.leaflet-container,table,[data-act],[data-tip],.modal,#storyctl,.studio,.hscroll'))return;
 e.stopImmediatePropagation();go(e.clientX<innerWidth*.35?cur-1:cur+1)},true);
addEventListener('keydown',e=>{if(!ST.on)return;if(e.key==='Escape'){storyStop();e.stopImmediatePropagation()}else if(e.key==='p'||e.key==='P')storyPause(!ST.paused)},true);

/* Tooltip */
const tip=$('#tip');
function showTip(e,html){tip.innerHTML=html;tip.classList.add('on');const w=tip.offsetWidth,h=tip.offsetHeight;let x=e.clientX+16,y=e.clientY+16;if(x+w>innerWidth-10)x=e.clientX-w-16;if(y+h>innerHeight-10)y=e.clientY-h-16;tip.style.left=x+'px';tip.style.top=y+'px'}
function hideTip(){tip.classList.remove('on')}
document.addEventListener('mousemove',e=>{const t=e.target.closest&&e.target.closest('[data-tip]');if(t)showTip(e,t.dataset.tip);else if(!e.target.closest('#formchart'))hideTip()});

/* Klicks (Delegation) */
document.addEventListener('click',e=>{
 const g=e.target.closest('[data-go]');if(g){go(+g.dataset.go);return}
 const fc=e.target.closest('#funchips .chip');if(fc){$$('#funchips .chip').forEach(c=>c.classList.toggle('on',c===fc));$$('#fungrid .flip').forEach(f=>{const show=!fc.dataset.c||f.dataset.c===fc.dataset.c;f.style.display=show?'':'none';if(show){f.classList.remove('popin');void f.offsetWidth;f.classList.add('popin')}});return}
 if(e.target.closest('#spotnext')){nextSpot();return}
 if(e.target.closest('#storystart')){storyStart();return}
 if(e.target.closest('#playyear')){playYear();return}
 const ct=e.target.closest('#cumtoggle .chip');if(ct){$$('#cumtoggle .chip').forEach(c=>c.classList.toggle('on',c===ct));$('#cumchart').innerHTML=window.__cum(ct.dataset.k);return}
 const shc=e.target.closest('[data-sh]');if(shc){shareCtl(shc);return}
 if(e.target.closest('#sharenative')){shareNative();return}
 const o=e.target.closest('.opt');if(o){answer(o);return}
 const mt=e.target.closest('#mtoggle .chip');if(mt){$$('#mtoggle .chip').forEach(c=>c.classList.toggle('on',c===mt));renderMonths(mt.dataset.m);return}
 const hc=e.target.closest('#heatchips .chip');if(hc){if(hc.dataset.fit){fitHeat(hc.dataset.fit);return}
  $$('#heatchips .chip[data-g]').forEach(c=>c.classList.toggle('on',c===hc));drawHeat(hc.dataset.g);fitHeat('home');return}
 const mc=e.target.closest('#mapchips .chip');if(mc){mc.classList.toggle('on');toggleLayer(mc.dataset.g,mc.classList.contains('on'));return}
 const xc=e.target.closest('#xchips .chip');if(xc){$$('#xchips .chip').forEach(c=>c.classList.toggle('on',c===xc));xf.g=xc.dataset.g;renderTable();return}
 const th=e.target.closest('th[data-k]');if(th){const k=th.dataset.k;xf.dir=xf.k===k?-xf.dir:(['name','g','place'].includes(k)?1:-1);xf.k=k;renderTable();return}
 const fl=e.target.closest('.flip');if(fl){fl.classList.toggle('on');return}
 if(e.target.closest('#flipall')){const all=$$('.flip'),on=all.every(f=>f.classList.contains('on'));all.forEach((f,i)=>setTimeout(()=>f.classList.toggle('on',!on),i*70));return}
 if(e.target.closest('#revealp')){$('#persona').parentElement.classList.add('revealed');e.target.closest('#revealp').style.visibility='hidden';confetti(260);return}
 const pl=e.target.closest('.place');if(pl&&bigMap&&pl.dataset.pt){const p=pl.dataset.pt.split(',').map(Number);bigMap.flyTo(p,12,{duration:1.2});return}
 if(e.target.closest('.close')||e.target===$('#modal')){closeModal();return}
 const ac=e.target.closest('[data-act]');if(ac&&ac.dataset.act){openAct(ac.dataset.act)}
});

/* Quiz */
function answer(o){const q=o.closest('.quiz');if(q.classList.contains('done'))return;const i=+q.dataset.q,Q=D.quiz[i],ok=+o.dataset.j===Q.a;q.classList.add('done');
 o.classList.add(ok?'right':'wrong');if(!ok)q.querySelectorAll('.opt')[Q.a].classList.add('right');
 QS.n++;if(ok)QS.ok++;$$('.qs').forEach(z=>z.textContent=QS.ok+'/'+QS.n);
 const sec=o.closest('.slide'),idx=+sec.dataset.i,an=$('#qa'+i);
 const qa=Q.id&&A[Q.id];let card='';
 if(qa){const sat=D.routes[qa.id]&&!qa.indoor;card=`<div class="card qact clickable" data-act="${qa.id}"><div class="${sat?'sat-box':'qemo'}">${sat?satSVG([qa.id],300,200,{eager:true,cls:'now'}):ge(qa.g)}</div><div><h4>${ge(qa.g)} ${esc(qa.name)}</h4><div class="meta">${fdate(qa.date,{weekday:'short',day:'numeric',month:'long'})}${qa.place&&!qa.indoor?' · 📍 '+esc(qa.place):''}</div>${kpis(qa)}</div></div>`}
 an.innerHTML=`<div>${ok?'🎉 Richtig!':'😅 Knapp daneben!'} ${esc(Q.x)}</div>${card}<button class="btn" data-go="${idx+1}" style="margin-top:16px">Weiter ↓</button>`;an.classList.add('on');if(ok)confetti(160)}

/* Konfetti */
const cv=$('#confetti'),cx=cv.getContext('2d');let parts=[],running=false;
function confetti(n){cv.width=innerWidth;cv.height=innerHeight;const cols=['#1ed760','#ff4d6d','#3ec1ff','#ffc53d','#b57bff','#ffffff','#ff8fd8'];
 for(let i=0;i<n;i++)parts.push({x:innerWidth*(.2+Math.random()*.6),y:innerHeight*.35,vx:(Math.random()-.5)*18,vy:-Math.random()*17-5,r:Math.random()*7+5,c:cols[i%cols.length],a:Math.random()*6,va:(Math.random()-.5)*.35,l:0});
 if(!running){running=true;requestAnimationFrame(tick)}}
function tick(){cx.clearRect(0,0,cv.width,cv.height);parts=parts.filter(p=>p.y<cv.height+40&&p.l<320);
 parts.forEach(p=>{p.l++;p.vy+=.38;p.vx*=.985;p.x+=p.vx;p.y+=p.vy;p.a+=p.va;cx.save();cx.translate(p.x,p.y);cx.rotate(p.a);cx.fillStyle=p.c;cx.fillRect(-p.r/2,-p.r/4,p.r,p.r/2);cx.restore()});
 if(parts.length)requestAnimationFrame(tick);else{running=false;cx.clearRect(0,0,cv.width,cv.height)}}

/* Karten */
const ATTR='Tiles © Esri, Maxar, Earthstar Geographics, HERE, Garmin, © OpenStreetMap-Mitwirkende';
function baseLayers(){const t=(n,o)=>L.tileLayer(ESRI+n+'/MapServer/tile/{z}/{y}/{x}',Object.assign({attribution:ATTR,maxNativeZoom:18,maxZoom:19},o||{}));
 return {'🛰️ Satellit':L.layerGroup([t('World_Imagery'),t('Reference/World_Boundaries_and_Places',{opacity:.9})]),'🛰️ Satellit (ohne Namen)':t('World_Imagery'),'🌑 Dunkel':L.layerGroup([t('Canvas/World_Dark_Gray_Base',{maxNativeZoom:16}),t('Canvas/World_Dark_Gray_Reference',{maxNativeZoom:16})]),'🗺️ Topo':t('World_Topo_Map')}}
let bigMap=null,played=false,playT=null;const layers={},RL=[];
function initMap(){const el=$('#bigmap');if(bigMap){setTimeout(()=>bigMap.invalidateSize(),300);return}
 if(!window.L){if(!el.dataset.done){el.dataset.done=1;el.innerHTML=satSVG(Object.keys(D.routes),1200,760,{eager:true,pad:.06,cls:'now'});$('#playyear').style.display='none'}return}
 bigMap=L.map(el,{scrollWheelZoom:false});const bl=baseLayers();bl['🛰️ Satellit'].addTo(bigMap);L.control.layers(bl,null,{position:'topright'}).addTo(bigMap);
 el.addEventListener('click',()=>bigMap.scrollWheelZoom.enable(),{once:true});
 const b=[];D.acts.forEach(a=>{const r=D.routes[a.id];if(!r)return;const w=a.race?4.5:3;
  const cas=L.polyline(r,{color:'#000',weight:w+3,opacity:.5,interactive:false,lineCap:'round',lineJoin:'round'}),pl=L.polyline(r,{color:gc(a.g),weight:w,opacity:.95,lineCap:'round',lineJoin:'round'});
  pl.bindTooltip(`${ge(a.g)} <b>${esc(a.name)}</b><br>${fdate(a.date)} · ${dist(a)}`,{sticky:true});pl.on('click',()=>openAct(a.id));
  pl.on('mouseover',()=>{pl.setStyle({weight:w+3});pl.bringToFront()});pl.on('mouseout',()=>pl.setStyle({weight:w}));
  const grp=(layers[a.g]=layers[a.g]||L.layerGroup().addTo(bigMap));grp.addLayer(cas);grp.addLayer(pl);RL.push({a,cas,pl,w});r.forEach(p=>b.push(p))});
 const pin=(e)=>L.divIcon({className:'map-pin',html:e,iconSize:[26,26],iconAnchor:[13,22]});
 if(M.home)L.marker(M.home,{icon:pin('🏠')}).addTo(bigMap).bindTooltip('Home-Base'+(M.home_place?': '+esc(M.home_place.name):''));
 D.races.forEach(id=>{const a=A[id];if(a.start)L.marker(a.start,{icon:pin('🏁')}).addTo(bigMap).bindTooltip(`🏁 ${esc(a.name)}<br>${fdate(a.date)}`).on('click',()=>openAct(id))});
 const fit=()=>{if(b.length)bigMap.fitBounds(b,{padding:[30,30]})};fit();
 setTimeout(()=>{bigMap.invalidateSize();fit();if(!played){played=true;setTimeout(playYear,700)}},700);
 addEventListener('resize',()=>bigMap.invalidateSize())}
function playYear(){if(!bigMap||!RL.length)return;clearInterval(playT);const list=RL.slice().sort((p,q)=>p.a.date<q.a.date?-1:p.a.date>q.a.date?1:0),lab=$('#mapdate'),btn=$('#playyear');
 list.forEach(o=>{o.cas.setStyle({opacity:0});o.pl.setStyle({opacity:0})});lab.classList.add('on');btn.textContent='⏳ läuft …';let i=0;const step=Math.max(60,Math.min(800,12000/list.length));
 playT=setInterval(()=>{if(i>=list.length){clearInterval(playT);btn.textContent='↻ Nochmal abspielen';setTimeout(()=>lab.classList.remove('on'),2500);return}
  const o=list[i++];o.cas.setStyle({opacity:.5});o.pl.setStyle({opacity:1,weight:o.w+4});o.pl.bringToFront();setTimeout(()=>o.pl.setStyle({weight:o.w}),700);
  lab.innerHTML=`<b>${fdate(o.a.date,{day:'numeric',month:'long'})}</b> · ${ge(o.a.g)} ${esc(o.a.name)}<small>${i} / ${list.length}</small>`},step)}
function toggleLayer(g,on){if(!bigMap||!layers[g])return;on?layers[g].addTo(bigMap):bigMap.removeLayer(layers[g])}
let heatMap=null,heatLayer=null,heatG='';
const heatActs=g=>D.acts.filter(a=>D.routes[a.id]&&(!g||a.g===g));
function initHeat(){const el=$('#heatmap');if(heatMap||el.dataset.done){if(heatMap)setTimeout(()=>heatMap.invalidateSize(),300);return}el.dataset.done=1;
 if(!window.L){el.innerHTML=allRoutesSVG(true);return}
 heatMap=L.map(el,{scrollWheelZoom:false,zoomControl:true,preferCanvas:false});
 L.tileLayer(ESRI+'Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}',{attribution:ATTR,maxZoom:16}).addTo(heatMap);
 el.addEventListener('click',()=>heatMap.scrollWheelZoom.enable(),{once:true});
 drawHeat('');fitHeat('home');setTimeout(()=>{heatMap.invalidateSize();fitHeat('home')},400)}
function drawHeat(g){if(!heatMap)return;heatG=g;if(heatLayer)heatMap.removeLayer(heatLayer);heatLayer=L.layerGroup();
 const acts=heatActs(g),k=Math.max(.12,Math.min(.4,6/Math.sqrt(acts.length)));
 acts.forEach(a=>{const r=D.routes[a.id];
  heatLayer.addLayer(L.polyline(r,{color:'#ff4d1a',weight:8,opacity:k*.22,interactive:false,lineCap:'round',lineJoin:'round'}));
  heatLayer.addLayer(L.polyline(r,{color:'#ffb36b',weight:2,opacity:k,interactive:false,lineCap:'round',lineJoin:'round'}))});
 heatLayer.addTo(heatMap)}
function fitHeat(mode){if(!heatMap)return;const acts=heatActs(heatG);
 const near=mode==='home'&&M.home?acts.filter(a=>a.start&&kmBetween(a.start,M.home)<40):[];const use=near.length>=5?near:acts,b=[];
 use.forEach(a=>D.routes[a.id].forEach(p=>b.push(p)));if(b.length)heatMap.fitBounds(b,{padding:[24,24]})}
function allRoutesSVG(heat){const ids=Object.keys(D.routes);let x0=1e9,x1=-1e9,y0=1e9,y1=-1e9;const k=Math.cos((M.home?M.home[0]:48)*Math.PI/180);
 ids.forEach(id=>D.routes[id].forEach(p=>{x0=Math.min(x0,p[1]*k);x1=Math.max(x1,p[1]*k);y0=Math.min(y0,-p[0]);y1=Math.max(y1,-p[0])}));
 const s=96/Math.max(x1-x0,y1-y0,1e-6);
 return `<svg class="route" viewBox="0 0 100 100" style="width:100%;height:100%">${ids.map(id=>`<path pathLength="1" style="stroke:${heat?'#ffb36b':gc(A[id].g)};stroke-width:${heat?.35:.5};stroke-dashoffset:0;${heat?'opacity:.3;mix-blend-mode:screen;filter:none':''}" d="${D.routes[id].map((p,i)=>(i?'L':'M')+((p[1]*k-x0)*s+2).toFixed(2)+' '+((-p[0]-y0)*s+2).toFixed(2)).join('')}"/>`).join('')}</svg>`}

/* Modal */
let mMap=null;
function openAct(id){const a=A[id];if(!a)return;hideTip();
 const st=[['Dauer',fdur(a.dur)],['Gesamtzeit',a.el>a.dur+60?fdur(a.el):null],['Distanz',a.dist?dist(a):null],['Tempo',tempo(a)],['Höhenmeter',a.asc?nf(a.asc)+' m':null],
  ['Ø Puls',a.hr?a.hr+' bpm':null],['Max. Puls',a.mhr?a.mhr+' bpm':null],['Ø Leistung',a.pw?a.pw+' W':null],['Normalized Power',a.np?a.np+' W':null],['Max. Leistung',a.mpw?a.mpw+' W':null],
  ['Training Load',a.load?nf(a.load)+' TSS':null],['Intensität (IF)',a.if?nf(a.if,2):null],['Arbeit',a.kj?nf(a.kj)+' kJ':null],['Kalorien (ca.)',nf(a.kcal_est)+' kcal'],
  ['Ø Kadenz',a.cad?a.cad+(a.g==='run'?' spm':' rpm'):null],['Top-Speed',a.mspd&&a.g!=='swim'?nf(a.mspd*3.6,1)+' km/h':null],['Höchster Punkt',a.maxalt!=null&&!a.indoor?nf(a.maxalt)+' m':null],
  ['Temperatur',a.tavg!=null?nf(a.tavg,1)+' °C':null],['Runden',a.laps>1?a.laps:null]].filter(x=>x[1]!=null);
 $('#modal-body').innerHTML=`<div class="m-head"><span class="emo">${ge(a.g)}</span><div><h3>${esc(a.name)} ${a.race?'<span class="badge" style="background:#ffd60a">🏁 Wettkampf</span>':''}</h3>
  <div class="meta">${fdate(a.date,{weekday:'long',day:'numeric',month:'long',year:'numeric'})} · ${a.time} Uhr ${where(a)?'· '+where(a):''}</div></div></div>
  ${D.routes[id]?'<div class="m-map" id="mmap"></div>':''}
  <div class="m-stats">${st.map(s=>`<div><b>${s[1]}</b><span>${s[0]}</span></div>`).join('')}</div>
  ${D.profiles[id]?`<div class="meta" style="font-weight:800">Höhenprofil</div>${profileSVG(D.profiles[id],gc(a.g))}`:''}
  ${a.climb?`<p class="meta" style="margin-top:8px">🧗 Größter Anstieg am Stück: <b>${a.climb.gain} Hm</b> auf ${nf(a.climb.len,1)} km (Ø ${nf(a.climb.grade,1)} %)</p>`:''}
  ${a.url?`<p style="margin-top:18px"><a class="btn" href="${a.url}" target="_blank" rel="noopener">Auf intervals.icu öffnen ↗</a></p>`:''}`;
 $('#modal').classList.add('open');document.body.style.overflow='hidden';
 if(D.routes[id]){const r=D.routes[id];if(window.L){if(mMap){mMap.remove();mMap=null}mMap=L.map('mmap');const bl=baseLayers();bl['🛰️ Satellit'].addTo(mMap);L.control.layers(bl,null,{position:'topright'}).addTo(mMap);
  L.polyline(r,{color:'#000',weight:8,opacity:.5,interactive:false}).addTo(mMap);const pl=L.polyline(r,{color:gc(a.g),weight:4.5,opacity:1}).addTo(mMap);mMap.fitBounds(pl.getBounds(),{padding:[24,24]});
  L.circleMarker(r[0],{radius:7,color:'#fff',fillColor:'#1ed760',fillOpacity:1}).addTo(mMap).bindTooltip('Start');
  L.circleMarker(r[r.length-1],{radius:7,color:'#fff',fillColor:'#ff4d6d',fillOpacity:1}).addTo(mMap).bindTooltip('Ziel');
  setTimeout(()=>{mMap.invalidateSize();mMap.fitBounds(pl.getBounds(),{padding:[24,24]})},380)}else $('#mmap').innerHTML=satSVG([id],900,340,{eager:true,cls:'now'})}}
function closeModal(){$('#modal').classList.remove('open');document.body.style.overflow='';if(mMap){setTimeout(()=>{if(mMap){mMap.remove();mMap=null}},300)}}

/* Explorer-Tabelle */
const xf={g:'',k:'date',dir:-1};
function renderTable(){const q=($('#q')||{}).value||'';const ql=q.toLowerCase();
 let rows=D.acts.filter(a=>(!xf.g||a.g===xf.g)&&(!ql||[a.name,a.place,a.dest,a.date,fdate(a.date),gl(a.g),a.world].join(' ').toLowerCase().includes(ql)));
 rows.sort((a,b)=>{const x=a[xf.k],y=b[xf.k];if(x==null)return 1;if(y==null)return -1;return(x>y?1:x<y?-1:0)*xf.dir});
 $('#xbody').innerHTML=rows.map(a=>`<tr data-act="${a.id}"><td>${fdate(a.date,{day:'2-digit',month:'2-digit'})} ${a.time}</td><td>${a.race?'🏁 ':''}${esc(a.name)}</td><td>${ge(a.g)} ${gl(a.g)}</td><td class="n">${fdur(a.dur)}</td><td class="n">${a.dist?dist(a):'–'}</td><td class="n">${a.asc?nf(a.asc):'–'}</td><td class="n">${a.hr||'–'}</td><td class="n">${a.pw||'–'}</td><td class="n">${nf(a.load)}</td><td>${a.world?'🖥️ '+esc(a.world):esc(a.place||'')}</td></tr>`).join('');
 const h=rows.reduce((s,a)=>s+a.dur,0),k=rows.reduce((s,a)=>s+a.dist,0);
 $('#xsum').textContent=`${rows.length} Einheiten · ${fdur(h)} · ${nf(k/1000)} km · ${nf(rows.reduce((s,a)=>s+a.asc,0))} Hm`;
 $$('th[data-k]').forEach(t=>t.textContent=t.textContent.replace(/ [▲▼]$/,'')+(t.dataset.k===xf.k?(xf.dir>0?' ▲':' ▼'):''))}
document.addEventListener('input',e=>{if(e.target.id==='q')renderTable()});

renderTable();
if(location.hash){const t=$(location.hash);if(t)setTimeout(()=>t.scrollIntoView(),50)}
})();
</script>
<!--__DESIGN_JS__-->
</body>
</html>
"""


if __name__ == "__main__":
    main()
