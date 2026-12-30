#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Intervals.icu Trainingsanalyse – Wochen & Monate (Triathlon)
============================================================

Erzeugt ein interaktives HTML-Dashboard für jede Woche und jeden Monat:
Pace, Herzfrequenz, Watt, NP, IF, FTP & W/kg, Effizienz, aerobe Entkopplung, HF-/Leistungs-/Pace-Zonen,
Intensitätsverteilung, CTL/ATL/TSB, Ramp-Rate, Monotonie, Bestwerte, Trends und Coach-Hinweise.

Datenquelle wie beim Jahresrückblick: bevorzugt direkt intervals.icu per API-Key, sonst FIT-Dateien neben dem Skript.
Benötigt intervals_recap.py im selben Ordner (gemeinsamer FIT-Parser & intervals.icu-Zugriff).

Benutzung:
    python3 intervals_training.py                 # fragt Sprache & API-Key
    python3 intervals_training.py --lang de       # deutsch
    python3 intervals_training.py --ftp 280 --lthr-run 172 --lthr-bike 165 --run-pace 4:50 --css 1:55

Optionen (siehe --help):
    --lang en|de            Sprache (Standard: Englisch, wie LANGUAGE in intervals_recap.py)
    --api-key KEY           intervals.icu-API-Key (sonst Abfrage beim Start): alle Aktivitäten, Sport-Settings (FTP, LTHR,
                            Zonen, Schwellenpace, CSS), Wellness, Profilbild
    --days N                Mit API-Key: Detaildaten (FIT) der letzten N Tage laden (Standard: 730)
    --ftp W, --lthr-run/--lthr-bike/--lthr-swim BPM, --run-pace M:SS, --css M:SS, --maxhr, --weight
                            Schwellenwerte überschreiben (sonst intervals.icu bzw. Schätzung aus den Daten)
    --out DATEI             Ausgabedatei (Standard: Training_Analysis.html bzw. Trainingsanalyse.html)
    --offline / --no-open / --no-menu

Keine externen Python-Pakete nötig (Python >= 3.8).
"""

import argparse
import datetime as dt
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import intervals_recap as R
except ImportError:
    raise SystemExit("intervals_recap.py not found – please keep it in the same folder as intervals_training.py.")
if not all(hasattr(R, f) for f in ("add_common_args", "load_data", "open_in_browser")):
    raise SystemExit("intervals_recap.py is outdated (%s) – please use the latest version together with intervals_training.py." % R.__file__)
from intervals_recap import GROUPS, IV_GROUP, PC_DURS, RUN_BESTS, L, fnum, fpace, is_race  # noqa: E402

TRAINING_DETAIL_DAYS = 730   # mit API-Key: Detaildaten (FIT) der letzten 2 Jahre laden

HR_PCT = {"ride": (0.81, 0.90, 0.94, 1.00), "run": (0.85, 0.90, 0.95, 1.00), "swim": (0.85, 0.90, 0.95, 1.00)}
COGGAN = (55, 75, 90, 105, 120, 150)


def _pctl(vals, q):
    v = sorted(x for x in vals if x)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))] if v else None


def _parse_pace(s):
    """'4:30' -> 270 Sekunden (None bei leer/ungültig)."""
    if not s:
        return None
    try:
        m, sec = str(s).strip().split(":")
        return int(m) * 60 + int(sec)
    except Exception:
        raise SystemExit(L("Pace bitte als M:SS angeben, z. B. 4:30", "Please give paces as M:SS, e.g. 4:30"))


def training_thresholds(acts, args, sports, weight):
    """Schwellenwerte & Zonen je Sportart: CLI > intervals.icu-Sport-Settings > Schätzung aus den Daten."""
    today = dt.date.today()
    c365, c90 = (today - dt.timedelta(365)).isoformat(), (today - dt.timedelta(90)).isoformat()
    ss = {}
    for s in sports or []:
        for t in s.get("types") or []:
            g = IV_GROUP.get(t)
            if g in ("ride", "run", "swim") and g not in ss:
                ss[g] = s
    recent = [a for a in acts if a["date"] >= c365] or acts
    gmax = _pctl([a["mhr"] for a in recent if a.get("mhr") and a["mhr"] < 230], 0.98) or 190
    hr_names = [L("Z1 Regeneration", "Z1 Recovery"), L("Z2 Grundlage", "Z2 Endurance"), "Z3 Tempo",
                L("Z4 Schwelle", "Z4 Threshold"), "Z5 VO2max"]
    out = {}
    for g in ("ride", "run", "swim"):
        s = ss.get(g, {})
        mx = [a["mhr"] for a in recent if a["g"] == g and a.get("mhr") and a["mhr"] < 230]
        maxhr = args.maxhr or s.get("max_hr") or _pctl(mx, 0.98) or gmax
        user = getattr(args, "lthr_" + g, None)
        lthr = user or s.get("lthr") or round(0.9 * maxhr)
        src = "user" if user else "icu" if s.get("lthr") else "est"
        zones, names = s.get("hr_zones"), s.get("hr_zone_names")
        if not user and zones and len(zones) >= 3:
            bounds = [int(z) for z in zones]
            names = names if names and len(names) == len(bounds) else ["Z%d" % (i + 1) for i in range(len(bounds))]
        else:
            bounds = [round(lthr * p) for p in HR_PCT[g]] + [max(maxhr, round(lthr * 1.06))]
            names = hr_names
        out[g] = {"maxhr": maxhr, "lthr": lthr, "src": src, "hrz": bounds, "hrn": names}

    # FTP
    rs = ss.get("ride", {})
    ftps = sorted((a["date"], a["ftp"]) for a in acts if a["g"] == "ride" and a.get("ftp"))
    b20 = max((a["pc"].get(1200) or 0 for a in acts if a["g"] == "ride" and a.get("pc") and a["date"] >= c90), default=0)
    if args.ftp:
        ftp, fsrc = args.ftp, "user"
    elif rs.get("ftp"):
        ftp, fsrc = rs["ftp"], "icu"
    elif ftps:
        ftp, fsrc = ftps[-1][1], "file"
    elif b20:
        ftp, fsrc = round(b20 * 0.95), "est"
    else:
        ftp, fsrc = None, "none"
    pz, pzn = rs.get("power_zones"), rs.get("power_zone_names")
    if not (pz and len(pz) >= 4):
        pz = list(COGGAN) + [999]
        pzn = [L("Z1 Regeneration", "Z1 Active recovery"), L("Z2 Grundlage", "Z2 Endurance"), "Z3 Tempo",
               L("Z4 Schwelle", "Z4 Threshold"), "Z5 VO2max", L("Z6 Anaerob", "Z6 Anaerobic"), L("Z7 Neuromuskulär", "Z7 Neuromuscular")]
    elif not (pzn and len(pzn) == len(pz)):
        pzn = ["Z%d" % (i + 1) for i in range(len(pz))]
    out["ftp"] = {"w": ftp, "src": fsrc, "b20": b20 or None, "wkg": round(ftp / weight, 2) if ftp and weight else None,
                  "pz": [float(x) for x in pz], "pzn": pzn}

    # Lauf-Schwellenpace (s/km) & Schwimm-CSS (s/100 m)
    run_s, swim_s = ss.get("run", {}), ss.get("swim", {})
    rp = _parse_pace(getattr(args, "run_pace", None))
    if rp:
        out["run"].update(tp=rp, tpsrc="user")
    elif run_s.get("threshold_pace"):
        out["run"].update(tp=round(1000.0 / run_s["threshold_pace"]), tpsrc="icu")
    else:
        fac = {"5000": 1.05, "10000": 1.01, "21097.5": 0.955, "42195": 0.9}
        cands = [t / (float(k) / 1000.0) * fac[k] for a in recent if a["g"] == "run" for k, t in (a.get("bests") or {}).items() if k in fac]
        out["run"].update(tp=round(min(cands)) if cands else None, tpsrc="est")
    css = _parse_pace(getattr(args, "css", None))
    if css:
        out["swim"].update(tp=css, tpsrc="user")
    elif swim_s.get("threshold_pace"):
        out["swim"].update(tp=round(100.0 / swim_s["threshold_pace"]), tpsrc="icu")
    else:
        sw = [a["dur"] / (a["dist"] / 100.0) for a in recent if a["g"] == "swim" and a["dist"] >= 400 and a["dur"] > 0]
        sw = [p for p in sw if 60 <= p <= 240]
        out["swim"].update(tp=round(min(sw)) if sw else None, tpsrc="est")
    return out


def _zone_secs(hist, bounds):
    z = [0] * len(bounds)
    for b, s in hist:
        i = next((k for k, ub in enumerate(bounds) if b <= ub), len(bounds) - 1)
        z[i] += s
    return [round(x) for x in z]


def build_training(acts_all, args, sports=None, wellness=None, avatar=None):
    acts = sorted(acts_all, key=lambda a: a["start_utc"])
    weights = [a["weight"] for a in acts if a.get("weight")]
    wl = sorted((d, w.get("weight")) for d, w in (wellness or {}).items() if w.get("weight"))
    weight = args.weight or (wl[-1][1] if wl else None) or (sorted(weights)[len(weights) // 2] if weights else 75.0)
    thr = training_thresholds(acts, args, sports, weight)
    names = Counter(a["athlete"] for a in acts if a.get("athlete"))
    name = args.name or (names.most_common(1)[0][0] if names else L("Athlet:in", "Athlete"))
    ftp_now = thr["ftp"]["w"]

    # Koppeltraining: Lauf startet max. 40 min nach Ende einer Radeinheit
    rides = [a for a in acts if a["g"] == "ride"]
    bricks = set()
    for r in [a for a in acts if a["g"] == "run"]:
        for b in rides:
            gap = r["start_utc"] - (b["start_utc"] + b["el"])
            if -300 <= gap <= 2400:
                bricks.update((r["id"], b["id"]))

    out = []
    for a in acts:
        tss = a.get("tss") or a["dur"] / 3600.0 * {"strength": 30, "yoga": 15, "hike": 35}.get(a["g"], 50)
        g = a["g"]
        o = {"id": a["id"], "d": a["date"], "t": a["time"], "g": g, "n": a["name"], "dur": a["dur"], "dist": round(a["dist"]),
             "asc": a.get("asc") or 0, "load": round(tss, 1)}
        for k, kk in (("hr", "hr"), ("mhr", "mhr"), ("pw", "pw"), ("np", "np"), ("cad", "cad"), ("dec", "dec"),
                      ("kj", "kj"), ("rpe", "rpe"), ("feel", "feel"), ("eftp", "eftp"), ("tavg", "tav")):
            if a.get(k) is not None:
                o[kk] = a[k]
        f = a.get("ftp") or (ftp_now if g == "ride" else None)
        if g == "ride" and f:
            if a.get("ftp"):
                o["ftp"] = a["ftp"]
            if a.get("if"):
                o["if"] = a["if"]
            elif a.get("np"):
                o["if"] = round(a["np"] / f, 3)
        if a.get("indoor"):
            o["in"] = 1
        if is_race(a):
            o["race"] = 1
        if a["id"] in bricks:
            o["brick"] = 1
        if a.get("pool"):
            o["pool"] = 1
        if a["id"].startswith("i"):
            o["url"] = "https://intervals.icu/activities/%s" % a["id"]
        if a.get("src") == "api":
            o["src"] = 1
        t = thr.get(g)
        if t and a.get("hrh"):
            o["z"] = _zone_secs(a["hrh"], t["hrz"])
            lt = t["lthr"]
            tri = [0, 0, 0]
            for b, s in a["hrh"]:
                tri[0 if b < 0.9 * lt else 1 if b < lt else 2] += s
            o["tri"] = [round(x) for x in tri]
        if g == "ride" and a.get("pwh") and f:
            pz = [0] * len(thr["ftp"]["pz"])
            for b, s in a["pwh"]:
                pct = (b * 10 + 5) / f * 100
                pz[next((k for k, ub in enumerate(thr["ftp"]["pz"]) if pct <= ub), len(pz) - 1)] += s
            o["pz"] = [round(x) for x in pz]
        if a.get("pc"):
            o["pc"] = [a["pc"].get(s) for s in PC_DURS]
        if a.get("bests"):
            o["b"] = a["bests"]
        out.append(o)

    # Tageswerte: Load, CTL, ATL, TSB (Form am Tagesbeginn)
    first = dt.date.fromisoformat(acts[0]["date"])
    last = max(dt.date.today(), dt.date.fromisoformat(acts[-1]["date"]))
    by_day = defaultdict(float)
    for o in out:
        by_day[o["d"]] += o["load"]
    days = {"start": first.isoformat(), "load": [], "ctl": [], "atl": [], "tsb": []}
    ctl = atl = 0.0
    d = first
    while d <= last:
        ld = by_day.get(d.isoformat(), 0.0)
        days["tsb"].append(round(ctl - atl, 1))
        ctl += (ld - ctl) / 42.0
        atl += (ld - atl) / 7.0
        days["load"].append(round(ld))
        days["ctl"].append(round(ctl, 1))
        days["atl"].append(round(atl, 1))
        d += dt.timedelta(1)

    well = {}
    for dd, w in (wellness or {}).items():
        v = [w.get("restingHR"), w.get("hrv"), round(w["sleepSecs"] / 3600.0, 2) if w.get("sleepSecs") else None, w.get("weight")]
        if any(x is not None for x in v):
            well[dd] = v

    return {"meta": {"name": name, "avatar": avatar, "lang": R.LANG, "today": dt.date.today().isoformat(),
                     "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "weight": weight, "pcd": PC_DURS,
                     "rbk": [[str(k), lab if k != 21097.5 else L("Halbmarathon", "Half marathon")] for k, lab in RUN_BESTS],
                     "emoji": {g: GROUPS[g]["emoji"] for g in GROUPS}},
            "thr": thr, "acts": out, "days": days, "well": well}


def write_training(acts, args, out_dir, sports=None, wellness=None, avatar=None):
    data = build_training(acts, args, sports, wellness, avatar)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    title = "%s · %s" % (data["meta"]["name"], L("Trainingsanalyse", "Training Analysis"))
    html = TRAINING_TEMPLATE.replace("__TITLE__", title).replace("__LANG__", R.LANG).replace("__DATA__", payload)
    out = getattr(args, "out", None) or os.path.join(out_dir, L("Trainingsanalyse.html", "Training_Analysis.html"))
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    th = data["thr"]
    print(L("\n📈 Trainingsanalyse für %s (%d Aktivitäten, Wochen & Monate)", "\n📈 Training analysis for %s (%d activities, weeks & months)") % (
        data["meta"]["name"], len(data["acts"])))
    print("   FTP %s W (%s) · LTHR %s/%s bpm · %s %s · CSS %s" % (
        th["ftp"]["w"] or "–", th["ftp"]["src"], th["ride"]["lthr"], th["run"]["lthr"],
        L("Schwellenpace", "threshold pace"), fpace(th["run"]["tp"]) if th["run"].get("tp") else "–",
        "%d:%02d/100 m" % divmod(th["swim"]["tp"], 60) if th["swim"].get("tp") else "–"))
    print(L("💾 Gespeichert: %s (%s KB)", "💾 Saved: %s (%s KB)") % (out, fnum(os.path.getsize(out) / 1024)))
    return out


TRAINING_TEMPLATE = r"""<!DOCTYPE html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
<style>
:root{--bg:#0a0c11;--bg2:#10131a;--card:#141821;--card2:#1a1f2a;--line:rgba(255,255,255,.075);--fg:#e8ecf4;--mut:#8a93a8;--acc:#7c9cff;
 --good:#2ee59d;--warn:#ffb547;--bad:#ff5d73;--swim:#3ec1ff;--ride:#ff4d6d;--run:#1ed760;--strength:#ffc53d;--other:#9aa0b8;
 --ctl:#5b8cff;--atl:#ff5fa2;--tsb:#ffd166;--r:16px;--grid:rgba(255,255,255,.07);--sh:0 10px 30px -18px rgba(0,0,0,.8)}
body.light{--bg:#f3f5f9;--bg2:#fff;--card:#fff;--card2:#eef1f6;--line:rgba(15,25,45,.09);--fg:#121722;--mut:#5b6477;--grid:rgba(15,25,45,.08);--sh:0 10px 30px -20px rgba(20,30,60,.35)}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth}
body{background:var(--bg);color:var(--fg);font:14px/1.45 Inter,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;-webkit-font-smoothing:antialiased;transition:background .3s,color .3s}
button,select{font:inherit;color:inherit;cursor:pointer;border:0;background:none}
a{color:inherit}
.num{font-family:'JetBrains Mono',ui-monospace,Menlo,monospace;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
header.top{position:sticky;top:0;z-index:30;background:color-mix(in srgb,var(--bg) 82%,transparent);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);border-bottom:1px solid var(--line)}
.bar{max-width:1360px;margin:0 auto;padding:10px 22px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.who{display:flex;gap:12px;align-items:center;margin-right:auto;min-width:220px}
.av{width:42px;height:42px;border-radius:50%;object-fit:cover;flex:none;background:linear-gradient(135deg,var(--swim),var(--ride),var(--run));display:grid;place-items:center;font-weight:800;color:#fff;box-shadow:0 0 0 2px var(--bg),0 0 0 4px color-mix(in srgb,var(--acc) 60%,transparent)}
.who h1{font-size:1.02rem;font-weight:800;letter-spacing:-.01em}
.who small{color:var(--mut);font-size:.78rem}
.seg{display:inline-flex;background:var(--card2);border:1px solid var(--line);border-radius:11px;padding:3px;gap:2px}
.seg button{padding:6px 13px;border-radius:8px;font-weight:600;color:var(--mut);font-size:.86rem;transition:all .2s}
.seg button:hover{color:var(--fg)}
.seg button.on{background:var(--card);color:var(--fg);box-shadow:0 1px 4px rgba(0,0,0,.3)}
.nav{display:flex;align-items:center;gap:4px}
.nav button{width:32px;height:32px;border-radius:9px;background:var(--card2);border:1px solid var(--line);font-weight:700}
.nav button:disabled{opacity:.35;cursor:default}
.nav select{height:32px;border-radius:9px;background:var(--card2);border:1px solid var(--line);padding:0 10px;font-weight:600;max-width:300px}
.icon{width:34px;height:34px;border-radius:9px;background:var(--card2);border:1px solid var(--line)}
main{max-width:1360px;margin:0 auto;padding:22px}
.sec{margin-bottom:16px}
.grid{display:grid;gap:14px}
.g2{grid-template-columns:repeat(2,minmax(0,1fr))}.g3{grid-template-columns:repeat(3,minmax(0,1fr))}.g32{grid-template-columns:minmax(0,3fr) minmax(0,2fr)}
@media (max-width:1000px){.g2,.g3,.g32{grid-template-columns:minmax(0,1fr)}}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:16px 18px;box-shadow:var(--sh);min-width:0;animation:rise .5s cubic-bezier(.2,.8,.2,1) both}
@keyframes rise{from{opacity:0;transform:translateY(10px)}}
.card h3{font-size:.74rem;text-transform:uppercase;letter-spacing:.09em;color:var(--mut);margin-bottom:12px;display:flex;gap:8px;align-items:center;font-weight:700}
.card h3 .sp{margin-left:auto;text-transform:none;letter-spacing:0;font-weight:500}
.hero{display:flex;gap:16px;align-items:flex-end;flex-wrap:wrap;margin-bottom:14px}
.hero h2{font-size:clamp(1.4rem,2.6vw,2.1rem);font-weight:800;letter-spacing:-.03em;line-height:1.1}
.hero .sub{color:var(--mut);font-weight:500}
.badge{display:inline-flex;gap:5px;align-items:center;padding:3px 9px;border-radius:99px;font-size:.72rem;font-weight:700;background:var(--card2);border:1px solid var(--line);color:var(--mut)}
.badge.live{color:var(--good);border-color:color-mix(in srgb,var(--good) 40%,transparent)}
.badge.live::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--good);animation:pulse 1.6s infinite}
@keyframes pulse{50%{opacity:.3}}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:13px 14px;position:relative;overflow:hidden;box-shadow:var(--sh);animation:rise .5s cubic-bezier(.2,.8,.2,1) both}
.kpi::after{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--c,var(--acc));opacity:.9}
.kpi .l{color:var(--mut);font-size:.74rem;font-weight:600;text-transform:uppercase;letter-spacing:.06em}
.kpi .v{font-size:1.55rem;font-weight:800;margin:3px 0 2px;letter-spacing:-.03em}
.kpi .v small{font-size:.8rem;color:var(--mut);font-weight:600;margin-left:3px;letter-spacing:0}
.kpi .cmp{font-size:.72rem;color:var(--mut);display:flex;gap:8px;flex-wrap:wrap}
.d{font-weight:700}.d.up{color:var(--good)}.d.dn{color:var(--bad)}.d.nu{color:var(--mut)}
.sport{border-top:3px solid var(--c)}
.sport .big{display:flex;gap:18px;align-items:baseline;margin-bottom:10px;flex-wrap:wrap}
.sport .big b{font-size:1.7rem;font-weight:800;letter-spacing:-.03em}
.sport .big span{color:var(--mut);font-weight:600}
.rows{display:grid;grid-template-columns:1fr auto auto;gap:0 10px;align-items:center}
.rows>div{padding:6px 0;border-bottom:1px dashed var(--line);font-size:.86rem}
.rows .k{color:var(--mut)}
.rows .v{font-weight:700;text-align:right}
.rows .dd{font-size:.72rem;text-align:right;min-width:52px}
.empty{color:var(--mut);font-size:.88rem;padding:18px 0;text-align:center}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.chip{padding:4px 10px;border-radius:99px;background:var(--card2);border:1px solid var(--line);font-size:.75rem;font-weight:600;color:var(--mut)}
.chip.on{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.pcs{display:grid;grid-template-columns:repeat(auto-fill,minmax(80px,1fr));gap:8px;margin-top:10px}
.pcs div{background:var(--card2);border-radius:10px;padding:7px 9px}
.pcs small{display:block;color:var(--mut);font-size:.68rem;font-weight:700;text-transform:uppercase}
.pcs b{font-size:1rem}
.pcs .pr{outline:1.5px solid var(--warn)}
svg.ch{width:100%;height:auto;display:block;overflow:visible}
svg.ch text{fill:var(--mut);font-size:11px;font-family:Inter,system-ui,sans-serif}
svg.ch .gl{stroke:var(--grid)}
svg.ch .hv{fill:transparent}
svg.ch .hv:hover{fill:color-mix(in srgb,var(--fg) 6%,transparent)}
svg.ch path.ln{fill:none;stroke-width:2.4;stroke-linejoin:round;stroke-linecap:round;stroke-dasharray:var(--len,0);animation:draw 1.4s ease forwards}
@keyframes draw{from{stroke-dashoffset:var(--len,0)}to{stroke-dashoffset:0}}
svg.ch rect.br{transform-box:fill-box;transform-origin:bottom;animation:grow .7s cubic-bezier(.2,.8,.2,1) both}
@keyframes grow{from{transform:scaleY(0)}}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:.76rem;color:var(--mut);margin-top:8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.zb{display:flex;height:14px;border-radius:7px;overflow:hidden;background:var(--card2);margin:6px 0 4px}
.zb i{display:block;height:100%;transition:width .8s cubic-bezier(.2,.8,.2,1)}
.zrow{margin-bottom:12px}
.zrow .zh{display:flex;justify-content:space-between;font-size:.8rem;font-weight:600}
.zrow .zh span{color:var(--mut);font-weight:500}
.zl{display:flex;gap:10px;flex-wrap:wrap;font-size:.7rem;color:var(--mut)}
.zl i{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:4px}
.ins{list-style:none;display:grid;gap:8px}
.ins li{display:flex;gap:10px;padding:10px 12px;border-radius:12px;background:var(--card2);font-size:.86rem;border-left:3px solid var(--mut)}
.ins li.good{border-color:var(--good)}.ins li.warn{border-color:var(--warn)}.ins li.bad{border-color:var(--bad)}.ins li.info{border-color:var(--acc)}
.ins li span:first-child{font-size:1.1rem;line-height:1.2}
.split{display:flex;height:26px;border-radius:9px;overflow:hidden;margin:4px 0 8px}
.split i{display:grid;place-items:center;font-style:normal;font-size:.72rem;font-weight:800;color:#0a0c11;min-width:0;overflow:hidden;white-space:nowrap}
.tbl{width:100%;border-collapse:collapse;font-size:.82rem}
.tbl th{text-align:left;color:var(--mut);font-weight:600;font-size:.72rem;text-transform:uppercase;letter-spacing:.05em;padding:8px 8px;border-bottom:1px solid var(--line);cursor:pointer;white-space:nowrap;user-select:none}
.tbl th:hover{color:var(--fg)}
.tbl td{padding:8px;border-bottom:1px solid var(--line);white-space:nowrap}
.tbl td.r,.tbl th.r{text-align:right}
.tbl tr:hover td{background:color-mix(in srgb,var(--fg) 3%,transparent)}
.tbl td.nm{max-width:260px;overflow:hidden;text-overflow:ellipsis}
.tbl a{text-decoration:none}.tbl a:hover{text-decoration:underline}
.scroll{overflow-x:auto}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
.thr{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px}
.thr .card b{font-size:1.5rem;font-weight:800;display:block;letter-spacing:-.02em}
.src{display:inline-block;font-size:.68rem;font-weight:700;padding:2px 8px;border-radius:99px;background:var(--card2);color:var(--mut);margin-top:8px}.thr .card span.num{display:block;color:var(--mut)}
.src.icu{color:var(--acc)}.src.user{color:var(--good)}.src.est{color:var(--warn)}
.note{color:var(--mut);font-size:.78rem;margin-top:10px;line-height:1.5}
#tip{position:fixed;z-index:100;pointer-events:none;background:color-mix(in srgb,var(--bg2) 94%,transparent);backdrop-filter:blur(8px);border:1px solid var(--line);border-radius:10px;padding:8px 11px;font-size:.78rem;line-height:1.5;opacity:0;transition:opacity .12s;box-shadow:0 10px 30px rgba(0,0,0,.35);max-width:300px}
#tip.on{opacity:1}
#tip b{font-weight:700}
footer{max-width:1360px;margin:10px auto 40px;padding:0 22px;color:var(--mut);font-size:.74rem}
</style>
</head>
<body>
<header class="top"><div class="bar">
 <div class="who" id="who"></div>
 <div class="seg" id="tabs"></div>
 <div class="seg" id="gran"></div>
 <div class="nav" id="nav"><button id="prev">‹</button><select id="per"></select><button id="next">›</button></div>
 <button class="icon" id="theme" title="Theme">◐</button>
</div></header>
<main id="view"></main>
<footer id="foot"></footer>
<div id="tip"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
(function(){
'use strict';
const D=JSON.parse(document.getElementById('data').textContent);
const M=D.meta,TH=D.thr,DE=M.lang==='de',LOC=DE?'de-DE':'en-GB';
const I=DE?{
 tabs:['Zeitraum','Trends','Zonen & Bestwerte'],week:'Woche',month:'Monat',kw:'KW',sub:'Trainingsanalyse · intervals.icu',live:'laufend',
 time:'Trainingszeit',load:'Load (TSS)',sessions:'Einheiten',dist:'Distanz',elev:'Höhenmeter',ctl:'Fitness (CTL)',atl:'Ermüdung (ATL)',tsb:'Form (TSB)',ramp:'Ramp-Rate',
 mono:'Monotonie',strain:'Strain',kj:'Arbeit',rest:'Ruhetage',vsprev:'vs. Vorperiode',avg4w:'Ø 4 Wo',avg4m:'Ø 3 Mon',perwk:'/Wo',
 swim:'Schwimmen',ride:'Rad',run:'Laufen',strength:'Kraft',other:'Sonstiges',
 pace:'Ø Pace',hr:'Ø Herzfrequenz',spm_sw:'Zugfrequenz',longest:'Längste Einheit',fastest:'Schnellste Einheit (≥400 m)',vsCss:'Ø Pace vs. CSS',
 pw:'Ø Leistung',np:'Ø NP',if:'Ø IF',ef:'Effizienz (EF)',dec:'Ø Entkopplung',cad:'Ø Trittfrequenz',indoor:'Indoor-Anteil',spd:'Ø Tempo (outdoor)',
 rspm:'Ø Schrittfrequenz',rpw:'Ø Laufleistung',lrun:'Längster Lauf',vsThr:'Ø Pace vs. Schwelle',bests:'Bestzeiten im Zeitraum',pbest:'Beste Leistungen im Zeitraum',
 noData:'Keine Einheiten in diesem Zeitraum',daily:'Tagesverlauf',dailyH:'Stunden je Sportart · CTL / ATL / TSB',insights:'Coach-Hinweise',
 intensity:'Intensitätsverteilung',lmh:['Locker','Mittel','Hart'],lmhD:['< 90 % LTHR','90–100 % LTHR','> LTHR'],hrz:'Herzfrequenz-Zonen',pzones:'Leistungszonen Rad',
 pcurve:'Power-Kurve',pcPer:'Zeitraum',pcPrev:'Vorperiode',pc90:'Beste 90 Tage',splitT:'Verteilung Swim · Bike · Run',
 sessT:'Einheiten',date:'Datum',name:'Name',dur:'Dauer',spdpace:'Pace / Tempo',tss:'TSS',rpe:'RPE',wellT:'Erholung & Körper',rhr:'Ruhepuls',hrv:'HRV',sleep:'Schlaf',weight:'Gewicht',
 range:'Zeitraum',all:'Alle',fitness:'Fitness & Form',volume:'Umfang je Periode',hours:'Stunden',runPace:'Laufen: Pace & Herzfrequenz',runEff:'Laufen: Effizienz & Entkopplung',
 bikeFtp:'Rad: FTP & Bestleistungen',bikeNp:'Rad: NP & Effizienz',swimT:'Schwimmen: Distanz & Pace',intT:'Intensitätsverteilung je Periode',wellTr:'Erholung im Verlauf',perT:'Perioden-Übersicht',
 thrT:'Schwellenwerte',ftp:'FTP',lthr:'Schwellen-HF (LTHR)',maxhr:'Max. HF',tpace:'Lauf-Schwellenpace',css:'Schwimm-CSS',src:{icu:'intervals.icu',user:'manuell',est:'geschätzt',file:'aus Dateien',none:'–'},
 zonesT:'Trainingszonen',hrzT:'Herzfrequenz',pwzT:'Leistung (Rad)',rpzT:'Pace (Laufen)',spzT:'Pace (Schwimmen)',bestT:'Persönliche Bestwerte',allTime:'Allzeit',y1:'Letzte 12 Monate',
 runB:'Laufen – Bestzeiten',bikeB:'Rad – Bestleistungen',ftpHist:'FTP-Verlauf',eftp:'eFTP',best20:'95 % beste 20 min',
 thrNote:'Geschätzte Werte stammen aus deinen Daten (LTHR ≈ 90 % der max. HF, Schwellenpace aus 5 km–Marathon-Bestzeiten, CSS aus der schnellsten Schwimmeinheit). Genauer wird es mit deinen Werten in intervals.icu (Settings › Sport Settings) oder per --ftp, --lthr-run, --lthr-bike, --run-pace 4:30, --css 1:45.',
 zr:['Regeneration','Grundlage','Tempo','Schwelle','VO2max'],sw:['Regeneration','Grundlage','Tempo','Schwelle','Sprint/VO2'],
 brick:'Koppeltraining',race:'Wettkampf',indoorL:'Indoor',estN:'geschätzt',
 i:{
  loadHi:(p,u)=>`Load ${p} % über deinem ${u} – Erholung einplanen (Faustregel: max. +10–20 % Steigerung).`,
  loadLo:(p,u)=>`Load ${p} % unter deinem ${u} – Entlastungs- oder Erholungsphase.`,
  loadOk:(p,u)=>`Load im gewohnten Rahmen (${p} vs. ${u}).`,
  rampHi:v=>`Fitness steigt sehr steil (+${v} CTL/Woche) – Verletzungs- & Übertrainingsrisiko.`,
  rampMid:v=>`Fitness steigt zügig (+${v} CTL/Woche) – gut, aber Erholung im Blick behalten.`,
  rampOk:v=>`Gesunder Aufbau: +${v} CTL/Woche.`,rampDn:v=>`Fitness sinkt (${v} CTL/Woche) – Tapering, Pause oder Krankheit?`,
  tsbBad:v=>`Form ${v}: sehr hohe Ermüdung – Ruhetag/leichte Woche einplanen.`,tsbProd:v=>`Form ${v}: produktiver Trainingsbereich.`,
  tsbNeu:v=>`Form ${v}: ausgeglichen.`,tsbFresh:v=>`Form +${v}: frisch – ideal für Wettkampf oder Leistungstest.`,tsbDet:v=>`Form +${v}: lange keine Reize – Fitness baut ab.`,
  pol:(l,h)=>`Gut verteilt: ${l} % locker, ${h} % hart (Ziel bei Ausdauer: ~75–80 % locker).`,grey:m=>`Viel Zeit im „Grauzonen“-Bereich: ${m} % mittel – lockere Einheiten lockerer, harte härter.`,
  easy:h=>`Fast nur locker (${h} % hart) – evtl. eine gezielte Intensitätseinheit ergänzen.`,hard:h=>`Hoher Intensitätsanteil: ${h} % über der Schwelle.`,
  mono:v=>`Monotonie ${v}: Belastung sehr gleichförmig – harte & lockere Tage klarer trennen.`,noRest:()=>`Kein Ruhetag in dieser Woche.`,
  missing:s=>`Kein ${s} in diesem Zeitraum.`,longRunHi:(k,p)=>`Langer Lauf ${k} km: +${p} % gegenüber den letzten 8 Wochen (Faustregel: max. +10 %).`,
  longRunNew:k=>`Längster Lauf seit über 8 Wochen: ${k} km.`,decOk:(s,v)=>`${s}: Entkopplung nur ${v} % – aerob stabil.`,decHi:(s,v)=>`${s}: Entkopplung ${v} % – Grundlage ausbaufähig (oder Hitze/Ermüdung).`,
  pr:t=>`Neue Bestleistung: ${t}`,bricks:n=>`${n}× Koppeltraining (Rad → Lauf).`,race:n=>`Wettkampf: ${n}`,rhrUp:v=>`Ruhepuls ${v} bpm über deinem Schnitt – auf Erholung achten.`,
  hrvDn:v=>`HRV ${v} % unter deinem Schnitt – Belastung ggf. reduzieren.`,sleepLo:v=>`Ø nur ${v} h Schlaf.`,
 },
 wd:['Mo','Di','Mi','Do','Fr','Sa','So']
}:{
 tabs:['Period','Trends','Zones & bests'],week:'Week',month:'Month',kw:'Week',sub:'Training analysis · intervals.icu',live:'in progress',
 time:'Training time',load:'Load (TSS)',sessions:'Sessions',dist:'Distance',elev:'Elevation',ctl:'Fitness (CTL)',atl:'Fatigue (ATL)',tsb:'Form (TSB)',ramp:'Ramp rate',
 mono:'Monotony',strain:'Strain',kj:'Work',rest:'Rest days',vsprev:'vs. previous',avg4w:'avg 4 wk',avg4m:'avg 3 mo',perwk:'/wk',
 swim:'Swim',ride:'Bike',run:'Run',strength:'Strength',other:'Other',
 pace:'Avg pace',hr:'Avg heart rate',spm_sw:'Stroke rate',longest:'Longest session',fastest:'Fastest session (≥400 m)',vsCss:'Avg pace vs. CSS',
 pw:'Avg power',np:'Avg NP',if:'Avg IF',ef:'Efficiency (EF)',dec:'Avg decoupling',cad:'Avg cadence',indoor:'Indoor share',spd:'Avg speed (outdoor)',
 rspm:'Avg step rate',rpw:'Avg running power',lrun:'Longest run',vsThr:'Avg pace vs. threshold',bests:'Best efforts in period',pbest:'Best powers in period',
 noData:'No sessions in this period',daily:'Day by day',dailyH:'Hours per sport · CTL / ATL / TSB',insights:'Coach notes',
 intensity:'Intensity distribution',lmh:['Easy','Moderate','Hard'],lmhD:['< 90 % LTHR','90–100 % LTHR','> LTHR'],hrz:'Heart-rate zones',pzones:'Bike power zones',
 pcurve:'Power curve',pcPer:'Period',pcPrev:'Previous',pc90:'Best 90 days',splitT:'Swim · Bike · Run split',
 sessT:'Sessions',date:'Date',name:'Name',dur:'Duration',spdpace:'Pace / speed',tss:'TSS',rpe:'RPE',wellT:'Recovery & body',rhr:'Resting HR',hrv:'HRV',sleep:'Sleep',weight:'Weight',
 range:'Range',all:'All',fitness:'Fitness & form',volume:'Volume per period',hours:'Hours',runPace:'Run: pace & heart rate',runEff:'Run: efficiency & decoupling',
 bikeFtp:'Bike: FTP & best powers',bikeNp:'Bike: NP & efficiency',swimT:'Swim: distance & pace',intT:'Intensity distribution per period',wellTr:'Recovery over time',perT:'Period overview',
 thrT:'Thresholds',ftp:'FTP',lthr:'Threshold HR (LTHR)',maxhr:'Max HR',tpace:'Run threshold pace',css:'Swim CSS',src:{icu:'intervals.icu',user:'manual',est:'estimated',file:'from files',none:'–'},
 zonesT:'Training zones',hrzT:'Heart rate',pwzT:'Power (bike)',rpzT:'Pace (run)',spzT:'Pace (swim)',bestT:'Personal bests',allTime:'All time',y1:'Last 12 months',
 runB:'Run – best efforts',bikeB:'Bike – best powers',ftpHist:'FTP history',eftp:'eFTP',best20:'95 % of best 20 min',
 thrNote:'Estimated values come from your data (LTHR ≈ 90 % of max HR, threshold pace from 5 km–marathon bests, CSS from your fastest swim). For exact zones set your values in intervals.icu (Settings › Sport Settings) or use --ftp, --lthr-run, --lthr-bike, --run-pace 4:30, --css 1:45.',
 zr:['Recovery','Endurance','Tempo','Threshold','VO2max'],sw:['Recovery','Endurance','Tempo','Threshold','Sprint/VO2'],
 brick:'Brick',race:'Race',indoorL:'Indoor',estN:'estimated',
 i:{
  loadHi:(p,u)=>`Load ${p} % above your ${u} – plan some recovery (rule of thumb: max. +10–20 %).`,
  loadLo:(p,u)=>`Load ${p} % below your ${u} – recovery or deload phase.`,
  loadOk:(p,u)=>`Load in your usual range (${p} vs. ${u}).`,
  rampHi:v=>`Fitness rising very steeply (+${v} CTL/week) – risk of injury & overtraining.`,
  rampMid:v=>`Fitness rising quickly (+${v} CTL/week) – good, but watch your recovery.`,
  rampOk:v=>`Healthy build: +${v} CTL/week.`,rampDn:v=>`Fitness dropping (${v} CTL/week) – taper, break or illness?`,
  tsbBad:v=>`Form ${v}: very high fatigue – plan a rest day / easy week.`,tsbProd:v=>`Form ${v}: productive training zone.`,
  tsbNeu:v=>`Form ${v}: balanced.`,tsbFresh:v=>`Form +${v}: fresh – ideal for a race or a test.`,tsbDet:v=>`Form +${v}: little stimulus for a while – fitness is fading.`,
  pol:(l,h)=>`Well distributed: ${l} % easy, ${h} % hard (endurance target: ~75–80 % easy).`,grey:m=>`Lots of "grey zone" time: ${m} % moderate – make easy sessions easier and hard ones harder.`,
  easy:h=>`Almost everything easy (${h} % hard) – consider adding a focused intensity session.`,hard:h=>`High intensity share: ${h} % above threshold.`,
  mono:v=>`Monotony ${v}: load very uniform – separate hard & easy days more clearly.`,noRest:()=>`No rest day this week.`,
  missing:s=>`No ${s} in this period.`,longRunHi:(k,p)=>`Long run ${k} km: +${p} % vs. the last 8 weeks (rule of thumb: max. +10 %).`,
  longRunNew:k=>`Longest run in over 8 weeks: ${k} km.`,decOk:(s,v)=>`${s}: only ${v} % decoupling – aerobically solid.`,decHi:(s,v)=>`${s}: ${v} % decoupling – aerobic base can improve (or heat/fatigue).`,
  pr:t=>`New personal best: ${t}`,bricks:n=>`${n}× brick session (bike → run).`,race:n=>`Race: ${n}`,rhrUp:v=>`Resting HR ${v} bpm above your average – watch your recovery.`,
  hrvDn:v=>`HRV ${v} % below your average – consider reducing load.`,sleepLo:v=>`Only ${v} h of sleep on average.`,
 },
 wd:['Mo','Tu','We','Th','Fr','Sa','Su']
};

/* ---------- Helfer ---------- */
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>Array.from(r.querySelectorAll(s));
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ok=x=>x!=null&&isFinite(x);
const nf=(x,d=0)=>ok(x)?Number(x).toLocaleString(LOC,{minimumFractionDigits:d,maximumFractionDigits:d}):'–';
const hm=s=>{if(!ok(s))return'–';const m=Math.round(s/60);return Math.floor(m/60)+':'+String(m%60).padStart(2,'0')};
const ms=s=>{if(!ok(s))return'–';s=Math.round(s);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
const hms=s=>{if(!ok(s))return'–';s=Math.round(s);return s>=3600?Math.floor(s/3600)+':'+String(Math.floor(s%3600/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0'):ms(s)};
const kmf=m=>nf(m/1000,m<100000?1:0);
const dsec=s=>s<60?s+'s':s<3600?(s/60)+'min':(s/3600)+'h';
const sum=(L,f)=>L.reduce((t,a)=>t+(f(a)||0),0);
const wavg=(L,f,w=a=>a.dur)=>{let n=0,d=0;L.forEach(a=>{const v=f(a);if(ok(v)&&v>0){n+=v*w(a);d+=w(a)}});return d?n/d:null};
const maxBy=(L,f)=>L.reduce((b,a)=>!b||f(a)>f(b)?a:b,null);
const SP=['swim','ride','run','strength','other'],TRI=['swim','ride','run'];
const grp=g=>SP.includes(g)?g:'other';
const COL=g=>`var(--${grp(g)})`;
const EMO=g=>M.emoji[g]||'✨';
const ZC=['#5b8cff','#2ee59d','#ffd166','#ff9f45','#ff5d73','#c04bff','#8a2be2'];
const LMH=['#2ee59d','#ffd166','#ff5d73'];
const pd=s=>new Date(s+'T00:00:00Z'),iso=d=>d.toISOString().slice(0,10),addD=(d,n)=>new Date(d.getTime()+n*864e5);
const DAY0=pd(D.days.start),di=s=>Math.round((pd(s)-DAY0)/864e5),NDAYS=D.days.load.length;
const fmtD=(d,o)=>new Intl.DateTimeFormat(LOC,Object.assign({timeZone:'UTC'},o)).format(d);
function isoWeek(d){const t=new Date(d.getTime());const day=(t.getUTCDay()+6)%7;t.setUTCDate(t.getUTCDate()-day+3);const y=t.getUTCFullYear(),f=new Date(Date.UTC(y,0,4));
 return [y,1+Math.round(((t-f)/864e5-3+((f.getUTCDay()+6)%7))/7)]}
const paceOf=a=>a.g==='run'&&a.dist>0?a.dur/(a.dist/1000):a.g==='swim'&&a.dist>0?a.dur/(a.dist/100):null;
const spdTxt=a=>a.g==='run'&&a.dist>200?ms(a.dur/(a.dist/1000))+' /km':a.g==='swim'&&a.dist>50?ms(a.dur/(a.dist/100))+' /100m':a.dist>500&&a.dur?nf(a.dist/a.dur*3.6,1)+' km/h':'–';
const ACTS=D.acts.slice().sort((a,b)=>(a.d+a.t)<(b.d+b.t)?-1:1);
const PCD=M.pcd;

/* ---------- Perioden ---------- */
const ST={tab:0,gran:'w',idx:{w:-1,m:-1},range:{w:26,m:12},sort:{k:'d',dir:-1}};
try{const s=JSON.parse(localStorage.getItem('ta_state')||'{}');if(s.gran)ST.gran=s.gran;if(s.tab!=null)ST.tab=s.tab;if(s.light)document.body.classList.add('light')}catch(e){}
const save=()=>{try{localStorage.setItem('ta_state',JSON.stringify({gran:ST.gran,tab:ST.tab,light:document.body.classList.contains('light')}))}catch(e){}};
const PER={};
function periods(g){if(PER[g])return PER[g];const out=[],f=pd(ACTS.length?ACTS[0].d:M.today),end=pd(M.today);
 let s=g==='w'?addD(f,-((f.getUTCDay()+6)%7)):new Date(Date.UTC(f.getUTCFullYear(),f.getUTCMonth(),1));
 while(s<=end){const e=g==='w'?addD(s,7):new Date(Date.UTC(s.getUTCFullYear(),s.getUTCMonth()+1,1));
  let label,short;
  if(g==='w'){const [y,w]=isoWeek(s),e1=addD(e,-1);label=`${I.kw} ${w} · ${fmtD(s,{day:'numeric',month:'short'})} – ${fmtD(e1,{day:'numeric',month:'short',year:'numeric'})}`;short=`${DE?'KW':'W'}${w}`+(w===1||!out.length?` '${String(y).slice(2)}`:'')}
  else{label=fmtD(s,{month:'long',year:'numeric'});short=fmtD(s,{month:'short'})+(s.getUTCMonth()===0||!out.length?` '${String(s.getUTCFullYear()).slice(2)}`:'')}
  out.push({g,s:iso(s),e:iso(e),label,short,live:M.today>=iso(s)&&M.today<iso(e)});s=e}
 return PER[g]=out}

/* ---------- Aggregation ---------- */
const AGG={};
function agg(p){const key=p.g+p.s;if(AGG[key])return AGG[key];
 const L=ACTS.filter(a=>a.d>=p.s&&a.d<p.e),r={p,L,n:L.length,dur:sum(L,a=>a.dur),dist:sum(L,a=>a.dist),load:sum(L,a=>a.load),kj:sum(L,a=>a.kj),asc:sum(L,a=>a.asc),by:{}};
 SP.forEach(g=>{const S=L.filter(a=>grp(a.g)===g);r.by[g]={n:S.length,dur:sum(S,a=>a.dur),dist:sum(S,a=>a.dist),asc:sum(S,a=>a.asc),load:sum(S,a=>a.load)}});
 const sw=L.filter(a=>a.g==='swim'&&a.dist>50&&a.dur>0);
 const swF=sw.filter(a=>a.dist>=400);
 r.swim={pace:sum(sw,a=>a.dist)?sum(sw,a=>a.dur)/sum(sw,a=>a.dist)*100:null,hr:wavg(sw,a=>a.hr),spm:wavg(sw,a=>a.cad),longest:maxBy(sw,a=>a.dist),
  fastest:swF.length?swF.reduce((b,a)=>paceOf(a)<paceOf(b)?a:b):null};
 const rd=L.filter(a=>a.g==='ride'),rp=rd.filter(a=>a.pw);
 const rdOut=rd.filter(a=>!a.in&&a.dist>1000);
 r.ride={pw:wavg(rp,a=>a.pw),np:wavg(rp,a=>a.np),if:wavg(rp,a=>a.if),ef:wavg(rp,a=>a.np&&a.hr?a.np/a.hr:null),dec:wavg(rd.filter(a=>a.dur>=3600),a=>a.dec!=null?Math.abs(a.dec)+1e-9:null),
  cad:wavg(rd,a=>a.cad),indoor:sum(rd,a=>a.dur)?sum(rd.filter(a=>a.in),a=>a.dur)/sum(rd,a=>a.dur):null,spd:sum(rdOut,a=>a.dur)?sum(rdOut,a=>a.dist)/sum(rdOut,a=>a.dur)*3.6:null,
  pc:PCD.map((_,i)=>Math.max(0,...rd.map(a=>a.pc&&a.pc[i]||0))||null),longest:maxBy(rd,a=>a.dur)};
 const rn=L.filter(a=>a.g==='run'&&a.dist>500&&a.dur>0);
 r.run={pace:sum(rn,a=>a.dist)?sum(rn,a=>a.dur)/sum(rn,a=>a.dist)*1000:null,hr:wavg(rn,a=>a.hr),ef:wavg(rn,a=>a.hr?a.dist/a.dur*60/a.hr:null),
  dec:wavg(rn.filter(a=>a.dur>=2700),a=>a.dec!=null?Math.abs(a.dec)+1e-9:null),spm:wavg(rn,a=>a.cad?a.cad*2:null),rp:wavg(rn,a=>a.pw),longest:maxBy(rn,a=>a.dist),bests:{}};
 rn.forEach(a=>Object.entries(a.b||{}).forEach(([k,t])=>{if(!r.run.bests[k]||t<r.run.bests[k].t)r.run.bests[k]={t,a}}));
 r.tri=[0,0,0];r.hrz={};r.pz=null;
 L.forEach(a=>{if(a.tri)a.tri.forEach((v,i)=>r.tri[i]+=v);if(a.z&&TH[a.g]){const z=r.hrz[a.g]||(r.hrz[a.g]=a.z.map(()=>0));a.z.forEach((v,i)=>z[i]+=v)}
  if(a.pz){r.pz=r.pz||a.pz.map(()=>0);a.pz.forEach((v,i)=>r.pz[i]+=v)}});
 const i0=Math.max(0,di(p.s)),i1=Math.min(NDAYS,di(p.e)),iT=Math.min(i1,di(M.today)+1),C=D.days;
 r.ctlS=i0>0?C.ctl[i0-1]:0;r.ctlE=C.ctl[i1-1];r.atlE=C.atl[i1-1];r.tsbE=r.ctlE-r.atlE;
 const nd=Math.max(1,iT-i0);r.ramp=(C.ctl[iT-1]-r.ctlS)/nd*7;r.ndays=nd;
 const dl=C.load.slice(i0,iT),mean=dl.reduce((t,x)=>t+x,0)/Math.max(1,dl.length),sd=Math.sqrt(dl.reduce((t,x)=>t+(x-mean)**2,0)/Math.max(1,dl.length));
 r.mono=sd>0&&dl.length>=4?mean/sd:null;r.strain=r.mono?r.load*r.mono:null;
 r.active=new Set(L.map(a=>a.d)).size;r.rest=nd-new Set(L.filter(a=>a.d<=M.today).map(a=>a.d)).size;
 const W=Object.entries(D.well).filter(([d])=>d>=p.s&&d<p.e).map(([,v])=>v);
 const wa=i=>{const v=W.map(x=>x[i]).filter(ok);return v.length?v.reduce((t,x)=>t+x,0)/v.length:null};
 r.well={rhr:wa(0),hrv:wa(1),sleep:wa(2),weight:wa(3)};
 r.bricks=L.filter(a=>a.brick&&a.g==='run').length;r.races=L.filter(a=>a.race);
 return AGG[key]=r}
function prevN(p,n){const P=periods(p.g),i=P.findIndex(x=>x.s===p.s);return P.slice(Math.max(0,i-n),i).map(agg)}
const mean=v=>{v=v.filter(ok);return v.length?v.reduce((t,x)=>t+x,0)/v.length:null};

/* ---------- Charts ---------- */
function nice(lo,hi,n=4){if(!ok(lo)||!ok(hi)||(lo===0&&hi===0))return[0,1];if(lo===hi){hi=lo+(Math.abs(lo)||1)*.5;lo=lo-(Math.abs(lo)||1)*.5}
 const sp=(hi-lo)/n,p=Math.pow(10,Math.floor(Math.log10(sp))),f=sp/p,st=(f<1.5?1:f<3?2:f<7?5:10)*p,a=Math.floor(lo/st)*st,b=Math.ceil(hi/st)*st,t=[];
 for(let v=a;v<=b+st*1e-6;v+=st)t.push(+v.toFixed(8));return t}
function chart(o){
 const W=1000,H=o.h||220,lab=o.labels,n=Math.max(1,lab.length),bars=o.bars||[],lines=o.lines||[];
 const LL=lines.filter(l=>l.ax!=='r'),RL=lines.filter(l=>l.ax==='r');
 const pl=50,pr=RL.length?50:12,pt=12,pb=26,iw=W-pl-pr,ih=H-pt-pb,bw=iw/n;
 let lv=bars.length?[0]:[];for(let i=0;i<n;i++)if(bars.length)lv.push(bars.reduce((t,b)=>t+(b.v[i]||0),0));
 LL.forEach(l=>l.v.forEach(x=>ok(x)&&lv.push(x)));if(o.zero&&lv.length)lv.push(0);
 const rv=[];RL.forEach(l=>l.v.forEach(x=>ok(x)&&rv.push(x)));
 const lt=lv.length?nice(Math.min(...lv),Math.max(...lv)):null,rt=rv.length?nice(Math.min(...rv),Math.max(...rv)):null;
 const Y=(t,inv)=>v=>{const f=(v-t[0])/((t[t.length-1]-t[0])||1);return pt+ih*(inv?f:1-f)};
 const yL=lt?Y(lt,o.invL):null,yR=rt?Y(rt,o.invR):null,xc=i=>pl+bw*(i+.5);
 let s=`<svg class="ch" viewBox="0 0 ${W} ${H}">`;
 const gt=lt||rt,gy=lt?yL:yR,gf=lt?(o.fmtL||nf):(o.fmtR||nf);
 if(gt)gt.forEach(v=>{s+=`<line class="gl" x1="${pl}" x2="${W-pr}" y1="${gy(v)}" y2="${gy(v)}"/><text x="${pl-8}" y="${gy(v)+4}" text-anchor="end">${gf(v)}</text>`});
 if(lt&&rt)rt.forEach(v=>{s+=`<text x="${W-pr+8}" y="${yR(v)+4}">${(o.fmtR||nf)(v)}</text>`});
 else if(rt&&!lt){}
 if(o.band&&yL){const [a,b,c]=o.band;s+=`<rect x="${pl}" width="${iw}" y="${Math.min(yL(a),yL(b))}" height="${Math.abs(yL(a)-yL(b))}" fill="${c}"/>`}
 if(bars.length){const w=Math.min(46,bw*.72);for(let i=0;i<n;i++){let acc=0;bars.forEach((b,j)=>{const v=b.v[i]||0;if(v<=0)return;const y0=yL(acc),y1=yL(acc+v);acc+=v;
  s+=`<rect class="br" x="${xc(i)-w/2}" y="${y1}" width="${w}" height="${Math.max(0,y0-y1)}" rx="${Math.min(4,w/4)}" fill="${b.c}" style="animation-delay:${(i/n*.5).toFixed(2)}s"/>`})}}
 lines.forEach(l=>{const y=l.ax==='r'?yR:yL;if(!y)return;let d='',pen=false,len=0,px,py;
  l.v.forEach((v,i)=>{if(!ok(v)){pen=false;return}const X=xc(i),Yv=y(v);if(pen){if(l.step)d+=`H${X.toFixed(1)}`;d+=`L${X.toFixed(1)} ${Yv.toFixed(1)}`;len+=Math.hypot(X-px,Yv-py)}else d+=`M${X.toFixed(1)} ${Yv.toFixed(1)}`;pen=true;px=X;py=Yv});
  if(l.area&&d){const fv=l.v.findIndex(ok),lv2=l.v.length-1-[...l.v].reverse().findIndex(ok);s+=`<path d="${d}L${xc(lv2)} ${pt+ih}L${xc(fv)} ${pt+ih}Z" fill="${l.c}" opacity=".12"/>`}
  s+=`<path class="ln" d="${d}" stroke="${l.c}" style="--len:${Math.ceil(len)+10}" ${l.dash?'stroke-dasharray="5 5"':''}/>`;
  if(n<=60&&!l.noDots)l.v.forEach((v,i)=>{if(ok(v))s+=`<circle cx="${xc(i)}" cy="${y(v)}" r="${n<=14?3.6:2.4}" fill="${l.c}"/>`})});
 const k=Math.max(1,Math.ceil(n/(o.xmax||16)));lab.forEach((t,i)=>{if(i%k===0||i===n-1&&n<=40)s+=`<text x="${xc(i)}" y="${H-7}" text-anchor="middle">${esc(t)}</text>`});
 for(let i=0;i<n;i++){const tip=o.tip?o.tip(i):`<b>${esc(lab[i])}</b>`+bars.concat(lines).map(b=>ok(b.v[i])&&(b.v[i]||lines.includes(b))?`<br><span class="dot" style="background:${b.c}"></span>${esc(b.n)}: ${(b.f||nf)(b.v[i])}`:'').join('');
  s+=`<rect class="hv" x="${pl+bw*i}" y="${pt}" width="${bw}" height="${ih}" data-tip="${esc(tip)}"/>`}
 return s+'</svg>'+(o.legend!==false?legend(bars.concat(lines).filter(b=>!b.hideLeg)):'')}
function legend(items){return `<div class="legend">${items.map(b=>`<span><i style="background:${b.c}${b.dash?';opacity:.6':''}"></i>${esc(b.n)}</span>`).join('')}</div>`}
function pcChart(curves,h=230){
 const W=1000,H=h,pl=50,pr=12,pt=12,pb=26,iw=W-pl-pr,ih=H-pt-pb;
 const idx=PCD.map((_,i)=>i).filter(i=>curves.some(c=>ok(c.v[i])&&c.v[i]>0));if(!idx.length)return `<div class="empty">–</div>`;
 const x0=Math.log(PCD[idx[0]]),x1=Math.log(PCD[idx[idx.length-1]]);const X=s=>pl+iw*((Math.log(s)-x0)/((x1-x0)||1));
 const vals=[];curves.forEach(c=>idx.forEach(i=>ok(c.v[i])&&c.v[i]>0&&vals.push(c.v[i])));const t=nice(0,Math.max(...vals));const Y=v=>pt+ih*(1-v/t[t.length-1]);
 let s=`<svg class="ch" viewBox="0 0 ${W} ${H}">`;t.forEach(v=>{s+=`<line class="gl" x1="${pl}" x2="${W-pr}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${pl-8}" y="${Y(v)+4}" text-anchor="end">${nf(v)}</text>`});
 idx.forEach(i=>{s+=`<text x="${X(PCD[i])}" y="${H-7}" text-anchor="middle">${dsec(PCD[i])}</text>`});
 curves.forEach(c=>{let d='',len=0,px,py;idx.forEach(i=>{const v=c.v[i];if(!ok(v)||!v)return;const x=X(PCD[i]),y=Y(v);d+=(d?'L':'M')+x.toFixed(1)+' '+y.toFixed(1);if(px!=null)len+=Math.hypot(x-px,y-py);px=x;py=y});
  s+=`<path class="ln" d="${d}" stroke="${c.c}" style="--len:${Math.ceil(len)+10}" ${c.dash?'stroke-dasharray="6 5"':''}/>`;
  idx.forEach(i=>{if(ok(c.v[i])&&c.v[i])s+=`<circle cx="${X(PCD[i])}" cy="${Y(c.v[i])}" r="3" fill="${c.c}"/>`})});
 idx.forEach((i,j)=>{const a=j?(X(PCD[idx[j-1]])+X(PCD[i]))/2:pl,b=j<idx.length-1?(X(PCD[i])+X(PCD[idx[j+1]]))/2:W-pr;
  const tip=`<b>${dsec(PCD[i])}</b>`+curves.map(c=>ok(c.v[i])&&c.v[i]?`<br><span class="dot" style="background:${c.c}"></span>${esc(c.n)}: ${nf(c.v[i])} W${M.weight?` · ${nf(c.v[i]/M.weight,2)} W/kg`:''}`:'').join('');
  s+=`<rect class="hv" x="${a}" y="${pt}" width="${b-a}" height="${ih}" data-tip="${esc(tip)}"/>`});
 return s+'</svg>'+legend(curves)}
function zbar(z,names,label,extra){const tot=z.reduce((t,x)=>t+x,0);if(!tot)return'';
 return `<div class="zrow"><div class="zh">${label}<span>${hm(tot)} h${extra||''}</span></div><div class="zb">${z.map((v,i)=>`<i style="width:${v/tot*100}%;background:${ZC[i%ZC.length]}" data-tip="${esc(`<b>${names[i]||'Z'+(i+1)}</b><br>${hm(v)} h · ${nf(v/tot*100)} %`)}"></i>`).join('')}</div>
 <div class="zl">${z.map((v,i)=>v?`<span><i style="background:${ZC[i%ZC.length]}"></i>${esc((names[i]||'Z'+(i+1)).split(' ')[0])} ${nf(v/tot*100)} %</span>`:'').join('')}</div></div>`}

/* ---------- Vergleichs-Bausteine ---------- */
function dlt(v,ref,hib=true,pct=true,dec=0){if(!ok(v)||!ok(ref)||(!ref&&pct))return'';const d=pct?(v-ref)/Math.abs(ref)*100:v-ref;if(Math.abs(d)<(pct?.5:Math.pow(10,-dec)/2))return `<span class="d nu">±0</span>`;
 const good=hib?d>0:d<0;return `<span class="d ${good?'up':'dn'}">${d>0?'▲':'▼'} ${pct?nf(Math.abs(d))+' %':nf(Math.abs(d),dec)}</span>`}
function kpi(l,v,u,c,prev,avg,opt={}){const f=opt.f||(x=>nf(x,opt.dec||0));
 return `<div class="kpi" style="--c:${c||'var(--acc)'}"><div class="l">${l}</div><div class="v num">${f(v)}<small>${u||''}</small></div>
 <div class="cmp">${prev!==undefined?`<span>${dlt(v,prev,opt.hib!==false,!opt.abs,opt.dec||0)||'–'} <small>${I.vsprev}</small></span>`:''}${avg!==undefined&&ok(avg)?`<span>${ST.gran==='w'?I.avg4w:I.avg4m}: ${f(avg)}</span>`:''}</div></div>`}
function row(k,v,dd){return `<div class="k">${k}</div><div class="v num">${v}</div><div class="dd">${dd||''}</div>`}

/* ---------- Coach-Hinweise ---------- */
function insights(r,pr,hist){if(!r.n)return [['info','🛌',DE?'Keine Einheiten – Pause oder Daten fehlen.':'No sessions – a break, or data is missing.']];const o=[],u=ST.gran==='w'?(DE?'Schnitt der letzten 4 Wochen':'average of the last 4 weeks'):(DE?'Schnitt der letzten 3 Monate':'average of the last 3 months'),X=I.i;
 const full=!r.p.live;const avgLoad=mean(hist.map(h=>h.load)),scale=r.p.live?r.ndays/((pd(r.p.e)-pd(r.p.s))/864e5):1;
 if(avgLoad&&r.load&&full){const p=(r.load/avgLoad-1)*100;if(p>30)o.push(['warn','📈',X.loadHi(nf(p),u)]);else if(p<-40)o.push(['info','🛌',X.loadLo(nf(-p),u)]);else o.push(['good','✅',X.loadOk(nf(r.load),nf(avgLoad))])}
 const rr=r.ramp;if(ok(rr)){const v=nf(rr,1);if(rr>8)o.push(['bad','⚠️',X.rampHi(v)]);else if(rr>5)o.push(['warn','🚀',X.rampMid(v)]);else if(rr>=1.5)o.push(['good','📶',X.rampOk(v)]);else if(rr<-3)o.push(['info','📉',X.rampDn(v)])}
 const t=r.tsbE;if(ok(t)){const v=nf(t);if(t<-30)o.push(['bad','🥵',X.tsbBad(v)]);else if(t<-10)o.push(['good','💪',X.tsbProd(v)]);else if(t<=5)o.push(['info','⚖️',X.tsbNeu(v)]);else if(t<=25)o.push(['good','✨',X.tsbFresh(v)]);else o.push(['info','💤',X.tsbDet(v)])}
 const tt=r.tri.reduce((a,b)=>a+b,0);if(tt>1800){const [l,m,h]=r.tri.map(x=>x/tt*100);if(m>25)o.push(['warn','🌫️',X.grey(nf(m))]);else if(h<3&&l>88)o.push(['info','🐢',X.easy(nf(h))]);else if(h>20)o.push(['warn','🔥',X.hard(nf(h))]);else if(l>=70)o.push(['good','🎯',X.pol(nf(l),nf(h))])}
 if(ST.gran==='w'&&ok(r.mono)&&r.mono>2&&r.n>=4)o.push(['warn','🔁',X.mono(nf(r.mono,1))]);
 if(ST.gran==='w'&&full&&r.rest===0&&r.n)o.push(['warn','🛑',X.noRest()]);
 const triAthlete=hist.length&&TRI.every(g=>hist.some(h=>h.by[g].n));if(triAthlete&&full)TRI.forEach(g=>{if(!r.by[g].n)o.push(['info',EMO(g),X.missing(I[g])])});
 const lr=r.run.longest;if(lr&&lr.dist>=8000){const before=ACTS.filter(a=>a.g==='run'&&a.d<r.p.s&&a.d>=iso(addD(pd(r.p.s),-56))),mx=Math.max(0,...before.map(a=>a.dist));
  if(mx&&lr.dist>mx*1.15)o.push(['warn','🏃',X.longRunHi(nf(lr.dist/1000,1),nf((lr.dist/mx-1)*100))]);else if(mx&&lr.dist>mx)o.push(['good','🏃',X.longRunNew(nf(lr.dist/1000,1))])}
 [['ride',5400,'🚴'],['run',3600,'🏃']].forEach(([g,min,e])=>{const L=r.L.filter(a=>a.g===g&&a.dur>=min&&a.dec!=null);if(!L.length)return;const v=mean(L.map(a=>Math.abs(a.dec)));
  if(v<5)o.push(['good',e,X.decOk(I[g],nf(v,1))]);else if(v>10)o.push(['warn',e,X.decHi(I[g],nf(v,1))])});
 prs(r).forEach(t=>o.push(['good','🏆',X.pr(t)]));
 if(r.bricks)o.push(['info','🧱',X.bricks(r.bricks)]);r.races.forEach(a=>o.push(['info','🏁',X.race(esc(a.n))]));
 const hw=hist.map(h=>h.well);const ar=mean(hw.map(w=>w.rhr)),ah=mean(hw.map(w=>w.hrv));
 if(ok(r.well.rhr)&&ar&&r.well.rhr-ar>=4)o.push(['warn','❤️',X.rhrUp(nf(r.well.rhr-ar))]);if(ok(r.well.hrv)&&ah&&r.well.hrv<ah*.9)o.push(['warn','📉',X.hrvDn(nf((1-r.well.hrv/ah)*100))]);
 if(ok(r.well.sleep)&&r.well.sleep<6.5)o.push(['warn','😴',X.sleepLo(nf(r.well.sleep,1))]);
 return o}
function prs(r){const out=[],before=ACTS.filter(a=>a.d<r.p.s);if(before.length<20)return out;
 [5,60,300,1200,3600].forEach(s=>{const i=PCD.indexOf(s),cur=r.ride.pc[i];if(!cur)return;const old=Math.max(0,...before.map(a=>a.pc&&a.pc[i]||0));if(old&&cur>old)out.push(`${dsec(s)} ${nf(cur)} W (+${nf(cur-old)} W)`)});
 Object.entries(r.run.bests).forEach(([k,v])=>{const old=Math.min(...before.filter(a=>a.b&&a.b[k]).map(a=>a.b[k]));if(isFinite(old)&&v.t<old){const lab=(M.rbk.find(x=>x[0]===k)||[k,k])[1];out.push(`${lab} ${hms(v.t)} (−${hms(old-v.t)})`)}});
 return out}

/* ---------- Ansicht: Zeitraum ---------- */
function viewPeriod(){
 const P=periods(ST.gran),p=P[ST.idx[ST.gran]],r=agg(p),hist=prevN(p,ST.gran==='w'?4:3),pr=hist[hist.length-1],A=f=>mean(hist.map(f));
 const prv=f=>pr?f(pr):undefined;
 let h=`<div class="hero"><div><div class="sub">${ST.gran==='w'?I.week:I.month}</div><h2>${esc(p.label)}</h2></div>${p.live?`<span class="badge live">${I.live}</span>`:''}${r.races.length?`<span class="badge">🏁 ${I.race}</span>`:''}</div>`;
 h+=`<div class="kpis sec">`+[
  kpi(I.time,r.dur/3600,'h',null,prv(x=>x.dur/3600),A(x=>x.dur/3600),{dec:1}),
  kpi(I.load,r.load,'',null,prv(x=>x.load),A(x=>x.load)),
  kpi(I.sessions,r.n,'',null,prv(x=>x.n),A(x=>x.n)),
  ...TRI.map(g=>kpi(`${EMO(g)} ${I[g]}`,g==='swim'?r.by[g].dist:r.by[g].dist/1000,g==='swim'?'m':'km',COL(g),prv(x=>g==='swim'?x.by[g].dist:x.by[g].dist/1000),A(x=>g==='swim'?x.by[g].dist:x.by[g].dist/1000),{dec:g==='swim'?0:g==='run'?1:0})),
  kpi(I.ctl,r.ctlE,'','var(--ctl)',prv(x=>x.ctlE),undefined,{dec:1,abs:true}),
  kpi(I.tsb,r.tsbE,'','var(--tsb)',prv(x=>x.tsbE),undefined,{dec:0,abs:true}),
  kpi(I.ramp,r.ramp,I.perwk,'var(--ctl)',undefined,undefined,{dec:1}),
  ST.gran==='w'?kpi(I.mono,r.mono,'',null,prv(x=>x.mono),undefined,{dec:2,hib:false,abs:true}):kpi(I.elev,r.asc,'m',null,prv(x=>x.asc),A(x=>x.asc)),
 ].join('')+`</div>`;
 if(!r.n){h+=`<div class="card sec"><div class="empty">${I.noData}</div></div>`}
 // Sportkarten
 const sc=(g,body)=>`<div class="card sport" style="--c:${COL(g)}"><h3>${EMO(g)} ${I[g]}<span class="sp">${r.by[g].n} ${I.sessions}</span></h3>${r.by[g].n?body:`<div class="empty">–</div>`}</div>`;
 const S=r.swim,B=r.ride,R=r.run,pS=pr&&pr.swim,pB=pr&&pr.ride,pR=pr&&pr.run;
 const swimB=`<div class="big"><b class="num">${nf(r.by.swim.dist)} m</b><span>${hm(r.by.swim.dur)} h</span></div><div class="rows">
  ${row(I.pace,`${ms(S.pace)} /100m`,pS&&dlt(S.pace,pS.pace,false))}${row(I.hr,`${nf(S.hr)} bpm`,pS&&dlt(S.hr,pS.hr,false))}
  ${S.spm?row(I.spm_sw,`${nf(S.spm)} /min`,pS&&dlt(S.spm,pS.spm)):''}
  ${S.longest?row(I.longest,`${nf(S.longest.dist)} m`):''}${S.fastest?row(I.fastest,`${ms(paceOf(S.fastest))} /100m`):''}
  ${TH.swim.tp&&S.pace?row(I.vsCss,`${S.pace>=TH.swim.tp?'+':'−'}${ms(Math.abs(S.pace-TH.swim.tp))}`):''}</div>`;
 const pcs=[5,60,300,1200,3600].map(s=>{const i=PCD.indexOf(s),v=B.pc[i];if(!v)return'';const old=Math.max(0,...ACTS.filter(a=>a.d<p.s).map(a=>a.pc&&a.pc[i]||0));
  return `<div class="${old&&v>old?'pr':''}" data-tip="${esc(`${dsec(s)}: ${nf(v)} W${M.weight?' · '+nf(v/M.weight,2)+' W/kg':''}${old?`<br>${I.allTime}: ${nf(old)} W`:''}`)}"><small>${dsec(s)}</small><b class="num">${nf(v)}</b></div>`}).join('');
 const rideB=`<div class="big"><b class="num">${kmf(r.by.ride.dist)} km</b><span>${hm(r.by.ride.dur)} h · ${nf(r.by.ride.asc)} Hm</span></div><div class="rows">
  ${B.pw?row(I.pw,`${nf(B.pw)} W`,pB&&dlt(B.pw,pB.pw)):''}${B.np?row(I.np,`${nf(B.np)} W${M.weight?` · ${nf(B.np/M.weight,2)} W/kg`:''}`,pB&&dlt(B.np,pB.np)):''}
  ${B.if?row(I.if,nf(B.if,2),pB&&dlt(B.if,pB.if,true,false,2)):''}${B.ef?row(I.ef,nf(B.ef,2),pB&&dlt(B.ef,pB.ef)):''}
  ${B.dec?row(I.dec,`${nf(B.dec,1)} %`,pB&&dlt(B.dec,pB.dec,false,false,1)):''}${B.cad?row(I.cad,`${nf(B.cad)} rpm`):''}
  ${B.spd?row(I.spd,`${nf(B.spd,1)} km/h`,pB&&dlt(B.spd,pB.spd)):''}${ok(B.indoor)?row(I.indoor,`${nf(B.indoor*100)} %`):''}
  ${r.kj?row(I.kj,`${nf(r.kj)} kJ`):''}</div>${pcs?`<div class="pcs">${pcs}</div>`:''}`;
 const rb=M.rbk.filter(([k])=>R.bests[k]).map(([k,l])=>`<div data-tip="${esc(`${l}: ${hms(R.bests[k].t)} · ${ms(R.bests[k].t/(+k/1000))} /km<br>${esc(R.bests[k].a.n)}`)}"><small>${l}</small><b class="num">${hms(R.bests[k].t)}</b></div>`).join('');
 const runB=`<div class="big"><b class="num">${kmf(r.by.run.dist)} km</b><span>${hm(r.by.run.dur)} h · ${nf(r.by.run.asc)} Hm</span></div><div class="rows">
  ${row(I.pace,`${ms(R.pace)} /km`,pR&&dlt(R.pace,pR.pace,false))}${row(I.hr,`${nf(R.hr)} bpm`,pR&&dlt(R.hr,pR.hr,false))}
  ${R.ef?row(I.ef,nf(R.ef,2),pR&&dlt(R.ef,pR.ef)):''}${R.dec?row(I.dec,`${nf(R.dec,1)} %`,pR&&dlt(R.dec,pR.dec,false,false,1)):''}
  ${R.spm?row(I.rspm,`${nf(R.spm)} spm`,pR&&dlt(R.spm,pR.spm)):''}${R.rp?row(I.rpw,`${nf(R.rp)} W`,pR&&dlt(R.rp,pR.rp)):''}
  ${R.longest?row(I.lrun,`${kmf(R.longest.dist)} km`):''}${TH.run.tp&&R.pace?row(I.vsThr,`${R.pace>=TH.run.tp?'+':'−'}${ms(Math.abs(R.pace-TH.run.tp))} /km`):''}</div>${rb?`<div class="pcs">${rb}</div>`:''}`;
 h+=`<div class="grid g3 sec">${sc('swim',swimB)}${sc('ride',rideB)}${sc('run',runB)}</div>`;
 // Tagesverlauf + Hinweise
 const i0=di(p.s),nd=Math.round((pd(p.e)-pd(p.s))/864e5),days=Array.from({length:nd},(_,k)=>iso(addD(pd(p.s),k)));
 const C=D.days,cv=(arr)=>days.map((d,k)=>i0+k<NDAYS&&d<=M.today?arr[i0+k]:null);
 const dl=days.map(d=>fmtD(pd(d),ST.gran==='w'?{weekday:'short',day:'numeric'}:{day:'numeric'}));
 const dayChart=chart({labels:dl,h:250,xmax:ST.gran==='w'?7:16,
  bars:SP.map(g=>({n:I[g],c:`var(--${g})`,v:days.map(d=>sum(r.L.filter(a=>a.d===d&&grp(a.g)===g),a=>a.dur)/3600),f:x=>hm(x*3600)+' h'})),
  lines:[{n:'CTL',c:'var(--ctl)',v:cv(C.ctl),ax:'r',f:x=>nf(x,1)},{n:'ATL',c:'var(--atl)',v:cv(C.atl),ax:'r',f:x=>nf(x,1)},{n:'TSB',c:'var(--tsb)',v:cv(C.tsb),ax:'r',dash:1,f:x=>nf(x)}],
  fmtL:x=>nf(x,1)+'h',fmtR:x=>nf(x),
  tip:i=>{const d=days[i],L=r.L.filter(a=>a.d===d);return `<b>${fmtD(pd(d),{weekday:'long',day:'numeric',month:'long'})}</b>`+(L.length?L.map(a=>`<br>${EMO(a.g)} ${esc(a.n)} · ${hm(a.dur)} · ${nf(a.load)} TSS`).join(''):`<br>${DE?'Ruhetag':'Rest day'}`)+(i0+i<NDAYS&&d<=M.today?`<br><span style="color:var(--mut)">CTL ${nf(C.ctl[i0+i],1)} · ATL ${nf(C.atl[i0+i],1)} · TSB ${nf(C.tsb[i0+i])}</span>`:'')}});
 const ins=insights(r,pr,hist);
 h+=`<div class="grid g32 sec"><div class="card"><h3>📅 ${I.daily}<span class="sp">${I.dailyH}</span></h3>${dayChart}</div>
  <div class="card"><h3>🧠 ${I.insights}</h3>${ins.length?`<ul class="ins">${ins.map(([c,e,t])=>`<li class="${c}"><span>${e}</span><span>${t}</span></li>`).join('')}</ul>`:`<div class="empty">–</div>`}</div></div>`;
 // Intensität + Power
 const tt=r.tri.reduce((a,b)=>a+b,0);
 let intens=tt?`<div class="split">${r.tri.map((v,i)=>v?`<i style="width:${v/tt*100}%;background:${LMH[i]}" data-tip="${esc(`<b>${I.lmh[i]}</b> (${I.lmhD[i]})<br>${hm(v)} h · ${nf(v/tt*100)} %`)}">${v/tt>.08?nf(v/tt*100)+' %':''}</i>`:'').join('')}</div>
  <div class="zl" style="margin-bottom:14px">${r.tri.map((v,i)=>`<span><i style="background:${LMH[i]}"></i>${I.lmh[i]} · ${I.lmhD[i]}</span>`).join('')}</div>`:`<div class="empty">–</div>`;
 intens+=TRI.map(g=>r.hrz[g]?zbar(r.hrz[g],TH[g].hrn,`${EMO(g)} ${I[g]} · ${I.hrz}`,` · LTHR ${TH[g].lthr}`):'').join('');
 const pcPrev=pr?pr.ride.pc:null,c90=PCD.map((_,i)=>Math.max(0,...ACTS.filter(a=>a.d<p.e&&a.d>=iso(addD(pd(p.e),-90))).map(a=>a.pc&&a.pc[i]||0))||null);
 const pwCard=(r.pz?zbar(r.pz,TH.ftp.pzn,`🚴 ${I.pzones}`,` · FTP ${nf(TH.ftp.w)} W`):'')+(B.pc.some(Boolean)?pcChart([{n:I.pcPer,c:'var(--ride)',v:B.pc},pcPrev&&{n:I.pcPrev,c:'var(--mut)',v:pcPrev,dash:1},{n:I.pc90,c:'var(--acc)',v:c90,dash:1}].filter(Boolean),210):`<div class="empty">–</div>`);
 h+=`<div class="grid g2 sec"><div class="card"><h3>🎚️ ${I.intensity}</h3>${intens}</div><div class="card"><h3>⚡ ${I.pcurve}</h3>${pwCard}</div></div>`;
 // Verteilung + Wellness
 const td=TRI.reduce((t,g)=>t+r.by[g].dur,0)+r.by.strength.dur+r.by.other.dur;
 let split=td?`<div class="split">${SP.map(g=>r.by[g].dur?`<i style="width:${r.by[g].dur/td*100}%;background:var(--${g})" data-tip="${esc(`<b>${EMO(g)} ${I[g]}</b><br>${hm(r.by[g].dur)} h · ${nf(r.by[g].dur/td*100)} %<br>${nf(r.by[g].load)} TSS`)}">${r.by[g].dur/td>.1?EMO(g)+' '+nf(r.by[g].dur/td*100)+'%':''}</i>`:'').join('')}</div>`:'';
 split+=`<div class="rows">${SP.filter(g=>r.by[g].n).map(g=>row(`${EMO(g)} ${I[g]}`,`${hm(r.by[g].dur)} h · ${nf(r.by[g].load)} TSS`,pr?dlt(r.by[g].dur,pr.by[g].dur):'')).join('')}</div>`;
 const w=r.well,wh=hist.map(x=>x.well),wA=k=>mean(wh.map(x=>x[k]));
 const well=[[I.rhr,w.rhr,'bpm',0,false,'rhr'],[I.hrv,w.hrv,'ms',0,true,'hrv'],[I.sleep,w.sleep,'h',1,true,'sleep'],[I.weight,w.weight,'kg',1,null,'weight']].filter(x=>ok(x[1]));
 h+=`<div class="grid g2 sec"><div class="card"><h3>🧩 ${I.splitT}</h3>${split||`<div class="empty">–</div>`}</div>${well.length?`<div class="card"><h3>💤 ${I.wellT}</h3><div class="rows">${well.map(([k,v,u,dc,hib,key])=>row(k,`${nf(v,dc)} ${u}`,hib==null?'':dlt(v,wA(key),hib))).join('')}</div></div>`:''}</div>`;
 // Tabelle
 h+=`<div class="card sec"><h3>📋 ${I.sessT}<span class="sp">${r.n}</span></h3><div class="scroll">${table(r.L)}</div></div>`;
 return h}
function table(L){if(!L.length)return `<div class="empty">${I.noData}</div>`;
 const cols=[['d',I.date],['g',''],['n',I.name],['dur',I.dur,1],['dist',I.dist,1],['pace',I.spdpace,1],['asc','Hm',1],['hr','HF',1],['pw','W / NP',1],['if','IF',1],['load','TSS',1],['ef','EF',1],['dec',DE?'Entk.':'Dec.',1],['rpe','RPE',1]];
 const val=(a,k)=>k==='pace'?(a.g==='ride'?-(a.dist/a.dur):paceOf(a)):k==='ef'?(a.g==='ride'&&a.np&&a.hr?a.np/a.hr:a.g==='run'&&a.hr&&a.dist?a.dist/a.dur*60/a.hr:null):k==='d'?a.d+a.t:a[k];
 const S=L.slice().sort((a,b)=>{const x=val(a,ST.sort.k),y=val(b,ST.sort.k);return(x==null)-(y==null)||(x<y?-1:x>y?1:0)*ST.sort.dir});
 return `<table class="tbl"><thead><tr>${cols.map(([k,l,r])=>`<th class="${r?'r':''}" data-sort="${k}">${l}${ST.sort.k===k?(ST.sort.dir>0?' ▲':' ▼'):''}</th>`).join('')}</tr></thead><tbody>`+
 S.map(a=>{const ef=val(a,'ef');const flags=(a.race?' 🏁':'')+(a.brick?' 🧱':'')+(a.in?' 🏠':'');
  return `<tr><td class="num">${fmtD(pd(a.d),{weekday:'short',day:'2-digit',month:'2-digit'})} ${a.t}</td><td>${EMO(a.g)}</td><td class="nm">${a.url?`<a href="${a.url}" target="_blank" rel="noopener">${esc(a.n)}</a>`:esc(a.n)}${flags}</td>
  <td class="r num">${hm(a.dur)}</td><td class="r num">${a.dist?(a.g==='swim'?nf(a.dist)+' m':kmf(a.dist)+' km'):'–'}</td><td class="r num">${spdTxt(a)}</td><td class="r num">${a.asc?nf(a.asc):'–'}</td>
  <td class="r num">${a.hr?nf(a.hr):'–'}</td><td class="r num">${a.pw?nf(a.pw)+(a.np?' / '+nf(a.np):''):'–'}</td><td class="r num">${a.if?nf(a.if,2):'–'}</td><td class="r num">${nf(a.load)}</td>
  <td class="r num">${ok(ef)?nf(ef,2):'–'}</td><td class="r num">${a.dec!=null?nf(a.dec,1)+' %':'–'}</td><td class="r num">${a.rpe||'–'}</td></tr>`}).join('')+'</tbody></table>'}

/* ---------- Ansicht: Trends ---------- */
function viewTrends(){
 const P=periods(ST.gran),n=ST.range[ST.gran],end=ST.idx[ST.gran]+1,PS=(n?P.slice(Math.max(0,end-n),end):P.slice(0,end)),R=PS.map(agg),lab=PS.map(p=>p.short);
 const opts=ST.gran==='w'?[[12,'12 '+(DE?'Wo':'wk')],[26,'26 '+(DE?'Wo':'wk')],[52,'52 '+(DE?'Wo':'wk')],[104,'104 '+(DE?'Wo':'wk')],[0,I.all]]:[[6,'6 '+(DE?'Mon':'mo')],[12,'12 '+(DE?'Mon':'mo')],[24,'24 '+(DE?'Mon':'mo')],[0,I.all]];
 let h=`<div class="hero"><div><div class="sub">${I.range}</div><h2>${esc(PS[0].label.split(' · ').pop().split(' – ')[0])} – ${esc(PS[PS.length-1].label.split(' · ').pop().split(' – ').pop())}</h2></div>
  <div class="chips" style="margin-left:auto">${opts.map(([v,l])=>`<button class="chip ${v===n?'on':''}" data-range="${v}">${l}</button>`).join('')}</div></div>`;
 // Fitness täglich
 const i0=Math.max(0,di(PS[0].s)),i1=Math.min(NDAYS,di(M.today)+1),C=D.days,dd=[];for(let i=i0;i<i1;i++)dd.push(iso(addD(DAY0,i)));
 const fit=chart({labels:dd.map(d=>fmtD(pd(d),{day:'numeric',month:'short'})),h:260,xmax:12,zero:true,
  lines:[{n:I.ctl,c:'var(--ctl)',v:C.ctl.slice(i0,i1),area:1,noDots:1,f:x=>nf(x,1)},{n:I.atl,c:'var(--atl)',v:C.atl.slice(i0,i1),noDots:1,f:x=>nf(x,1)},{n:I.tsb,c:'var(--tsb)',v:C.tsb.slice(i0,i1),noDots:1,dash:1,f:x=>nf(x)}],
  band:[-30,-10,'color-mix(in srgb,var(--good) 7%,transparent)'],
  tip:i=>`<b>${fmtD(pd(dd[i]),{weekday:'short',day:'numeric',month:'long',year:'numeric'})}</b><br>CTL ${nf(C.ctl[i0+i],1)} · ATL ${nf(C.atl[i0+i],1)} · TSB ${nf(C.tsb[i0+i])}<br>Load ${nf(C.load[i0+i])}`});
 h+=`<div class="card sec"><h3>📈 ${I.fitness}<span class="sp">${DE?'grünes Band = produktiver Bereich (TSB −10 bis −30)':'green band = productive zone (TSB −10 to −30)'}</span></h3>${fit}</div>`;
 h+=`<div class="card sec"><h3>📊 ${I.volume}</h3>${chart({labels:lab,h:240,bars:SP.map(g=>({n:I[g],c:`var(--${g})`,v:R.map(r=>r.by[g].dur/3600),f:x=>hm(x*3600)+' h'})),
  lines:[{n:'TSS',c:'var(--fg)',v:R.map(r=>r.load),ax:'r',f:x=>nf(x)}],fmtL:x=>nf(x)+'h'})}</div>`;
 const run=R.map(r=>r.run),ride=R.map(r=>r.ride),swim=R.map(r=>r.swim);
 h+=`<div class="grid g2 sec"><div class="card"><h3>🏃 ${I.runPace}</h3>${chart({labels:lab,invL:true,fmtL:ms,lines:[{n:I.pace+' /km',c:'var(--run)',v:run.map(x=>x.pace),f:x=>ms(x)+' /km'},{n:I.hr,c:'var(--atl)',v:run.map(x=>x.hr),ax:'r',dash:1,f:x=>nf(x)+' bpm'}]})}</div>
  <div class="card"><h3>🏃 ${I.runEff}</h3>${chart({labels:lab,bars:[{n:I.dec+' %',c:'color-mix(in srgb,var(--warn) 55%,transparent)',v:run.map(x=>x.dec),f:x=>nf(x,1)+' %'}],lines:[{n:I.ef,c:'var(--run)',v:run.map(x=>x.ef),ax:'r',f:x=>nf(x,2)}],fmtL:x=>nf(x)+'%',fmtR:x=>nf(x,2)})}</div></div>`;
 const fmax=R.map(r=>Math.max(0,...r.L.filter(a=>a.g==='ride'&&a.ftp).map(a=>a.ftp))||null),efmax=R.map(r=>Math.max(0,...r.L.filter(a=>a.eftp).map(a=>a.eftp))||null);
 const bi=s=>PCD.indexOf(s);
 h+=`<div class="grid g2 sec"><div class="card"><h3>🚴 ${I.bikeFtp}</h3>${chart({labels:lab,lines:[{n:I.ftp,c:'var(--ride)',v:fmax,step:1,f:x=>nf(x)+' W'},...(efmax.some(Boolean)?[{n:I.eftp,c:'var(--tsb)',v:efmax,dash:1,f:x=>nf(x)+' W'}]:[]),
  {n:'20 min',c:'var(--acc)',v:ride.map(x=>x.pc[bi(1200)]),f:x=>nf(x)+' W'},{n:'5 min',c:'#c04bff',v:ride.map(x=>x.pc[bi(300)]),f:x=>nf(x)+' W'},{n:'1 min',c:'var(--warn)',v:ride.map(x=>x.pc[bi(60)]),dash:1,f:x=>nf(x)+' W'}],fmtL:x=>nf(x)})}</div>
  <div class="card"><h3>🚴 ${I.bikeNp}</h3>${chart({labels:lab,lines:[{n:I.np,c:'var(--ride)',v:ride.map(x=>x.np),f:x=>nf(x)+' W'},{n:I.ef,c:'var(--good)',v:ride.map(x=>x.ef),ax:'r',f:x=>nf(x,2)},{n:I.if,c:'var(--acc)',v:ride.map(x=>x.if),ax:'r',dash:1,f:x=>nf(x,2)}],fmtR:x=>nf(x,2)})}</div></div>`;
 h+=`<div class="grid g2 sec"><div class="card"><h3>🏊 ${I.swimT}</h3>${chart({labels:lab,bars:[{n:I.dist+' (m)',c:'var(--swim)',v:R.map(r=>r.by.swim.dist),f:x=>nf(x)+' m'}],lines:[{n:I.pace+' /100m',c:'var(--fg)',v:swim.map(x=>x.pace),ax:'r',f:x=>ms(x)+' /100m'}],invR:true,fmtR:ms,fmtL:x=>nf(x)})}</div>
  <div class="card"><h3>🎚️ ${I.intT}</h3>${chart({labels:lab,bars:[0,1,2].map(i=>({n:I.lmh[i],c:LMH[i],v:R.map(r=>{const t=r.tri.reduce((a,b)=>a+b,0);return t?r.tri[i]/t*100:0}),f:x=>nf(x)+' %'})),fmtL:x=>nf(x)+'%'})}</div></div>`;
 const wl=R.map(r=>r.well);if(wl.some(w=>ok(w.rhr)||ok(w.hrv)||ok(w.sleep)||ok(w.weight))){
  h+=`<div class="grid g2 sec"><div class="card"><h3>❤️ ${I.wellTr}</h3>${chart({labels:lab,lines:[{n:I.rhr,c:'var(--atl)',v:wl.map(w=>w.rhr),f:x=>nf(x)+' bpm'},{n:I.hrv,c:'var(--good)',v:wl.map(w=>w.hrv),ax:'r',f:x=>nf(x)+' ms'}]})}</div>
  <div class="card"><h3>😴 ${I.sleep} & ${I.weight}</h3>${chart({labels:lab,lines:[{n:I.sleep+' (h)',c:'var(--acc)',v:wl.map(w=>w.sleep),f:x=>nf(x,1)+' h'},{n:I.weight+' (kg)',c:'var(--warn)',v:wl.map(w=>w.weight),ax:'r',f:x=>nf(x,1)+' kg'}],fmtL:x=>nf(x,1),fmtR:x=>nf(x,1)})}</div></div>`}
 // Tabelle
 h+=`<div class="card sec"><h3>🗂️ ${I.perT}</h3><div class="scroll"><table class="tbl"><thead><tr><th>${ST.gran==='w'?I.week:I.month}</th><th class="r">${I.time}</th><th class="r">TSS</th><th class="r">CTL</th><th class="r">${EMO('swim')} m</th><th class="r">${EMO('ride')} km</th><th class="r">${EMO('run')} km</th><th class="r">${EMO('run')} ${I.pace}</th><th class="r">${EMO('ride')} NP</th><th class="r">${I.lmh[0]} %</th><th class="r">${DE?'Ruhetage':'Rest'}</th></tr></thead><tbody>`+
  R.slice().reverse().map(r=>{const t=r.tri.reduce((a,b)=>a+b,0);return `<tr data-goto="${r.p.s}"><td><a href="#" data-goto="${r.p.s}">${esc(r.p.label)}</a></td><td class="r num">${hm(r.dur)}</td><td class="r num">${nf(r.load)}</td><td class="r num">${nf(r.ctlE,1)}</td>
  <td class="r num">${r.by.swim.dist?nf(r.by.swim.dist):'–'}</td><td class="r num">${r.by.ride.dist?kmf(r.by.ride.dist):'–'}</td><td class="r num">${r.by.run.dist?kmf(r.by.run.dist):'–'}</td><td class="r num">${ms(r.run.pace)}</td><td class="r num">${nf(r.ride.np)}</td><td class="r num">${t?nf(r.tri[0]/t*100):'–'}</td><td class="r num">${r.rest}</td></tr>`}).join('')+`</tbody></table></div></div>`;
 return h}

/* ---------- Ansicht: Zonen & Bestwerte ---------- */
function viewZones(){
 const src=s=>`<span class="src ${s}">${I.src[s]||s}</span>`,F=TH.ftp;
 let h=`<div class="hero"><div><div class="sub">${I.zonesT}</div><h2>${I.thrT}</h2></div></div><div class="thr sec">`+
  `<div class="card"><h3>⚡ ${I.ftp}</h3><b class="num">${F.w?nf(F.w)+' W':'–'}</b><span class="num">${F.wkg?nf(F.wkg,2)+' W/kg':''}</span>${src(F.src)}${F.b20?`<div class="note">${I.best20} (90 d): ${nf(F.b20*.95)} W</div>`:''}</div>`+
  TRI.map(g=>`<div class="card"><h3>${EMO(g)} LTHR · ${I[g]}</h3><b class="num">${nf(TH[g].lthr)} bpm</b><span class="num">${I.maxhr}: ${nf(TH[g].maxhr)}</span>${src(TH[g].src)}</div>`).join('')+
  `<div class="card"><h3>${EMO('run')} ${I.tpace}</h3><b class="num">${TH.run.tp?ms(TH.run.tp)+' /km':'–'}</b>${src(TH.run.tpsrc)}</div>`+
  `<div class="card"><h3>${EMO('swim')} ${I.css}</h3><b class="num">${TH.swim.tp?ms(TH.swim.tp)+' /100m':'–'}</b>${src(TH.swim.tpsrc)}</div></div>`;
 const zt=(title,rows)=>`<div class="card"><h3>${title}</h3><table class="tbl"><tbody>${rows.map((r,i)=>`<tr><td><span class="dot" style="background:${ZC[i%ZC.length]}"></span>${esc(r[0])}</td><td class="r num">${r[1]}</td></tr>`).join('')}</tbody></table></div>`;
 const hrRows=g=>TH[g].hrz.map((ub,i)=>[TH[g].hrn[i]||'Z'+(i+1),i===0?`< ${ub} bpm`:i===TH[g].hrz.length-1?`> ${TH[g].hrz[i-1]} bpm`:`${TH[g].hrz[i-1]+1}–${ub} bpm`]);
 const pwRows=F.w?F.pz.map((ub,i)=>[F.pzn[i]||'Z'+(i+1),i===0?`< ${nf(F.w*ub/100)} W`:ub>=500||i===F.pz.length-1?`> ${nf(F.w*F.pz[i-1]/100)} W`:`${nf(F.w*F.pz[i-1]/100+1)}–${nf(F.w*ub/100)} W`]):[];
 const tp=TH.run.tp,rp=tp?[[1.29,null],[1.14,1.29],[1.06,1.13],[0.99,1.05],[null,0.99]].map(([a,b],i)=>[`Z${i+1} ${I.zr[i]}`,a&&b?`${ms(tp*a)}–${ms(tp*b)} /km`:a?`> ${ms(tp*a)} /km`:`< ${ms(tp*b)} /km`]):[];
 const css=TH.swim.tp,sp=css?[[15,null],[8,15],[3,8],[-2,3],[null,-2]].map(([a,b],i)=>[`Z${i+1} ${I.sw[i]}`,a!=null&&b!=null?`${ms(css+a)}–${ms(css+b)} /100m`:a!=null?`> ${ms(css+a)} /100m`:`< ${ms(css+b)} /100m`]):[];
 h+=`<div class="grid g3 sec">${TRI.map(g=>zt(`${EMO(g)} ${I.hrzT} · ${I[g]}`,hrRows(g))).join('')}</div>`;
 h+=`<div class="grid g3 sec">${pwRows.length?zt(`⚡ ${I.pwzT}`,pwRows):''}${rp.length?zt(`${EMO('run')} ${I.rpzT}`,rp):''}${sp.length?zt(`${EMO('swim')} ${I.spzT}`,sp):''}</div><p class="note sec">${I.thrNote}</p>`;
 // Bestwerte
 const y1=iso(addD(pd(M.today),-365)),d90=iso(addD(pd(M.today),-90));
 const bestRun=(k,from)=>ACTS.filter(a=>a.b&&a.b[k]&&a.d>=from).reduce((b,a)=>!b||a.b[k]<b.b[k]?a:b,null);
 const rb=M.rbk.map(([k,l])=>{const a=bestRun(k,'0'),b=bestRun(k,y1);if(!a)return'';const lk=x=>x.url?`<a href="${x.url}" target="_blank" rel="noopener">${fmtD(pd(x.d),{day:'numeric',month:'short',year:'2-digit'})}</a>`:x.d;
  return `<tr><td><b>${l}</b></td><td class="r num" data-tip="${esc(ms(a.b[k]/(+k/1000))+' /km')}">${hms(a.b[k])}</td><td class="num">${lk(a)}</td><td class="r num" data-tip="${esc(b?ms(b.b[k]/(+k/1000))+' /km':'')}">${b?hms(b.b[k]):'–'}</td><td class="num">${b?lk(b):''}</td></tr>`}).join('');
 const pcBest=from=>PCD.map((_,i)=>{const a=ACTS.filter(x=>x.pc&&x.pc[i]&&x.d>=from).reduce((b,x)=>!b||x.pc[i]>b.pc[i]?x:b,null);return a?{w:a.pc[i],a}:null});
 const pA=pcBest('0'),pY=pcBest(y1),p9=pcBest(d90);
 const bb=[5,15,60,300,1200,3600].map(s=>{const i=PCD.indexOf(s),a=pA[i],b=pY[i];if(!a)return'';const lk=x=>x.a.url?`<a href="${x.a.url}" target="_blank" rel="noopener">${fmtD(pd(x.a.d),{day:'numeric',month:'short',year:'2-digit'})}</a>`:x.a.d;
  const wk=x=>M.weight?esc(nf(x.w/M.weight,2)+' W/kg'):'';
  return `<tr><td><b>${dsec(s)}</b></td><td class="r num" data-tip="${wk(a)}">${nf(a.w)} W</td><td class="num">${lk(a)}</td><td class="r num" data-tip="${b?wk(b):''}">${b?nf(b.w)+' W':'–'}</td><td class="num">${b?lk(b):''}</td></tr>`}).join('');
 const th2=()=>`<thead><tr><th></th><th class="r">${I.allTime}</th><th></th><th class="r">${I.y1}</th><th></th></tr></thead>`;
 h+=`<div class="hero"><h2>${I.bestT}</h2></div><div class="grid g2 sec"><div class="card"><h3>${EMO('run')} ${I.runB}</h3><div class="scroll">${rb?`<table class="tbl">${th2()}<tbody>${rb}</tbody></table>`:`<div class="empty">–</div>`}</div></div>
  <div class="card"><h3>${EMO('ride')} ${I.bikeB}</h3><div class="scroll">${bb?`<table class="tbl">${th2()}<tbody>${bb}</tbody></table>`:`<div class="empty">–</div>`}</div></div></div>`;
 if(pA.some(Boolean))h+=`<div class="grid g2 sec"><div class="card"><h3>⚡ ${I.pcurve}</h3>${pcChart([{n:I.allTime,c:'var(--mut)',v:pA.map(x=>x&&x.w),dash:1},{n:I.y1,c:'var(--acc)',v:pY.map(x=>x&&x.w)},{n:I.pc90,c:'var(--ride)',v:p9.map(x=>x&&x.w)}],250)}</div>`+ftpHist()+`</div>`;
 return h}
function ftpHist(){const P=periods('m'),R=P.map(p=>ACTS.filter(a=>a.d>=p.s&&a.d<p.e&&a.g==='ride'));
 const f=R.map(L=>Math.max(0,...L.filter(a=>a.ftp).map(a=>a.ftp))||null),e=R.map(L=>Math.max(0,...L.filter(a=>a.eftp).map(a=>a.eftp))||null),i20=PCD.indexOf(1200),b=R.map(L=>{const v=Math.max(0,...L.map(a=>a.pc&&a.pc[i20]||0));return v?v*.95:null});
 return `<div class="card"><h3>📈 ${I.ftpHist}</h3>${chart({labels:P.map(p=>p.short),h:250,lines:[{n:I.ftp,c:'var(--ride)',v:f,step:1,f:x=>nf(x)+' W'},...(e.some(Boolean)?[{n:I.eftp,c:'var(--tsb)',v:e,f:x=>nf(x)+' W'}]:[]),{n:I.best20,c:'var(--acc)',v:b,dash:1,f:x=>nf(x)+' W'}]})}</div>`}

/* ---------- Steuerung ---------- */
function header(){const av=M.avatar?`<img class="av" src="${M.avatar}" alt="">`:`<div class="av">${esc((M.name||'?')[0])}</div>`;
 $('#who').innerHTML=`${av}<div><h1>${esc(M.name)}</h1><small>${I.sub}</small></div>`;
 $('#tabs').innerHTML=I.tabs.map((t,i)=>`<button data-tab="${i}" class="${ST.tab===i?'on':''}">${t}</button>`).join('');
 $('#gran').innerHTML=[['w',I.week],['m',I.month]].map(([g,t])=>`<button data-gran="${g}" class="${ST.gran===g?'on':''}">${t}</button>`).join('');
 const P=periods(ST.gran);if(ST.idx[ST.gran]<0||ST.idx[ST.gran]>=P.length){const last=ACTS.length?ACTS[ACTS.length-1].d:M.today;ST.idx[ST.gran]=Math.max(0,P.findIndex(p=>last>=p.s&&last<p.e));if(ST.idx[ST.gran]<0)ST.idx[ST.gran]=P.length-1}
 $('#per').innerHTML=P.map((p,i)=>`<option value="${i}">${esc(p.label)}</option>`).reverse().join('');$('#per').value=ST.idx[ST.gran];
 $('#prev').disabled=ST.idx[ST.gran]<=0;$('#next').disabled=ST.idx[ST.gran]>=P.length-1;$('#nav').style.display=ST.tab===2?'none':'';$('#gran').style.display=ST.tab===2?'none':''}
function render(){header();$('#view').innerHTML=[viewPeriod,viewTrends,viewZones][ST.tab]();save()}
document.addEventListener('click',e=>{const t=e.target.closest('button,[data-sort],[data-goto]');if(!t)return;
 if(t.dataset.tab!=null){ST.tab=+t.dataset.tab;render();scrollTo({top:0})}
 else if(t.dataset.gran){const cur=periods(ST.gran)[ST.idx[ST.gran]];ST.gran=t.dataset.gran;const P=periods(ST.gran);ST.idx[ST.gran]=Math.max(0,P.findIndex(p=>cur&&cur.s>=p.s&&cur.s<p.e));render()}
 else if(t.id==='prev'){ST.idx[ST.gran]--;render()}else if(t.id==='next'){ST.idx[ST.gran]++;render()}
 else if(t.id==='theme'){document.body.classList.toggle('light');save()}
 else if(t.dataset.range!=null){ST.range[ST.gran]=+t.dataset.range;render()}
 else if(t.dataset.sort){const k=t.dataset.sort;ST.sort=ST.sort.k===k?{k,dir:-ST.sort.dir}:{k,dir:-1};render()}
 else if(t.dataset.goto){e.preventDefault();ST.idx[ST.gran]=periods(ST.gran).findIndex(p=>p.s===t.dataset.goto);ST.tab=0;render();scrollTo({top:0})}});
$('#per').addEventListener('change',e=>{ST.idx[ST.gran]=+e.target.value;render()});
addEventListener('keydown',e=>{if(e.target.tagName==='SELECT')return;const P=periods(ST.gran);if(e.key==='ArrowLeft'&&ST.idx[ST.gran]>0){ST.idx[ST.gran]--;render()}if(e.key==='ArrowRight'&&ST.idx[ST.gran]<P.length-1){ST.idx[ST.gran]++;render()}});
const tip=$('#tip');document.addEventListener('mousemove',e=>{const t=e.target.closest&&e.target.closest('[data-tip]');if(!t){tip.classList.remove('on');return}
 tip.innerHTML=t.dataset.tip;tip.classList.add('on');const r=tip.getBoundingClientRect();let x=e.clientX+14,y=e.clientY+14;if(x+r.width>innerWidth-8)x=e.clientX-r.width-14;if(y+r.height>innerHeight-8)y=e.clientY-r.height-14;tip.style.left=x+'px';tip.style.top=y+'px'},{passive:true});
$('#foot').textContent=`${M.name} · ${ACTS.length} ${DE?'Aktivitäten':'activities'} · ${DE?'erstellt':'generated'} ${M.generated} · CTL/ATL ${DE?'berechnet aus TSS (42/7 Tage)':'computed from TSS (42/7 days)'}`;
render();
})();
</script>
</body>
</html>
"""


def main():
    R.setup_console()
    ap = argparse.ArgumentParser(description="Weekly/monthly triathlon training analysis (HTML) from intervals.icu or FIT files.")
    R.add_common_args(ap)
    ap.add_argument("--lthr-run", dest="lthr_run", type=int, help="Run threshold heart rate (bpm)")
    ap.add_argument("--lthr-bike", dest="lthr_ride", type=int, help="Bike threshold heart rate (bpm)")
    ap.add_argument("--lthr-swim", dest="lthr_swim", type=int, help="Swim threshold heart rate (bpm)")
    ap.add_argument("--run-pace", help="Run threshold pace per km, e.g. 4:30")
    ap.add_argument("--css", help="Swim critical swim speed per 100 m, e.g. 1:45")
    ap.add_argument("--days", type=int, default=TRAINING_DETAIL_DAYS,
                    help="With API key: download detailed files for the last N days (default: %d)" % TRAINING_DETAIL_DAYS)
    ap.add_argument("--out", help="Output file (default: Training_Analysis.html next to the script)")
    args = ap.parse_args()
    args.design = None
    interactive = sys.stdin.isatty() and not args.no_menu
    R.choose_language_and_design(args, interactive, ask_design=False)
    print(L("📈 Trainingsanalyse – Wochen & Monate", "📈 Training analysis – weeks & months"))
    script_dir = os.path.dirname(os.path.abspath(__file__))
    since = (dt.date.today() - dt.timedelta(days=max(1, args.days))).isoformat()
    data = R.load_data(args, interactive, script_dir, pick_years=False, detail_since=since)
    out = write_training(data.acts, args, script_dir, data.sports, R.IV.get("wellness"), data.avatar)
    if not args.no_open:
        R.open_in_browser([out])


if __name__ == "__main__":
    main()
