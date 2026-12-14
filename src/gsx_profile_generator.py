# -*- coding: utf-8 -*-
"""
GSX Pro airport profiles made by GateFinder.

GateFinder only writes what it actually knows: which airlines use which stand. Parking system,
marshaller, jetways, buses, pushback and operators are left to GSX.

Rules this module keeps:
  - the file is named `<icao>-gatefinder.ini`, the form GSX picks up;
  - a profile is created only when asked, for an airport that has none, in the GSX folder or
    shipped inside its scenery; an existing file is never rewritten;
  - GateFinder never reads these files back as its own list of stands (they are partial).
"""
import json
import math
import os
import re
import shutil
import string
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import zlib

APP_GENERATOR_VERSION = "2.1.5"
BACKUP_FOLDER_NAME = "_GateFinder_Backup"
PROFILE_SUFFIX = "-gatefinder.ini"

# MSFS TAXI_PARKING name index -> section prefix as GSX writes it ("none" shows as "Ramp" in GSX)
_GSX_PARKING_NAMES = {
    0: "none", 1: "parking", 2: "n parking", 3: "ne parking", 4: "e parking", 5: "se parking",
    6: "s parking", 7: "sw parking", 8: "w parking", 9: "nw parking", 10: "gate", 11: "dock",
}
_GSX_PARKING_NAMES.update({12 + i: f"gate {c}" for i, c in enumerate(string.ascii_lowercase)})

_GSX_SECTION_RE = re.compile(r"^\[(?:gate|parking|none|dock|[nsew]{1,2} parking)[ \]]", re.M | re.I)


_NON_AIRPORT_FILES = {
    "configuration.ini",
    "flywithlua.ini",
    "saveinitialassignments.ini",
    "fwl_prefs.ini",
    "en-us.ini",
    "fi-fi.ini",
    "sendtraffic.py",
    "__init__.py",
}


_OSM_OPERATOR_TO_ICAO = {
    "air france": "AFR",
    "klm": "KLM",
    "lufthansa": "DLH",
    "british airways": "BAW",
    "iberia": "IBE",
    "vueling": "VLG",
    "easyjet": "EZY",
    "ryanair": "RYR",
    "wizz air": "WZZ",
    "wizzair": "WZZ",
    "airbaltic": "BTI",
    "air baltic": "BTI",
    "swiss": "SWR",
    "austrian": "AUA",
    "brussels airlines": "BEL",
    "ita airways": "ITY",
    "alitalia": "ITY",
    "tap air portugal": "TAP",
    "sas": "SAS",
    "scandinavian": "SAS",
    "finnair": "FIN",
    "norwegian": "NOZ",
    "lot": "LOT",
    "turkish airlines": "THY",
    "emirates": "UAE",
    "qatar airways": "QTR",
    "etihad": "ETD",
    "delta": "DAL",
    "united": "UAL",
    "american airlines": "AAL",
    "air canada": "ACA",
    "transavia": "TVF",
    "volotea": "VOE",
    "aer lingus": "EIN",
    "eurowings": "EWG",
    "condor": "CFG",
    "fedex": "FDX",
    "ups": "UPS",
    "dhl": "DHL",
    "cargolux": "CLX",
    "aeroflot": "AFL",
    "aegean": "AEE",
    "pegasus": "PGT",
    "smartwings": "TVS",
    "luxair": "LGL",
}


def _haversine_m(lat1, lon1, lat2, lon2):
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return 999999.0
    r = 6371000.0
    p1 = math.radians(float(lat1))
    p2 = math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _point_in_polygon(lat, lon, poly):
    if not poly or len(poly) < 3:
        return False
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        yi, xi = poly[i][0], poly[i][1]
        yj, xj = poly[j][0], poly[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _dist_point_to_polygon_m(lat, lon, poly):
    if not poly:
        return 999999.0
    if _point_in_polygon(lat, lon, poly):
        return 0.0
    best = 999999.0
    for pt in poly:
        d = _haversine_m(lat, lon, pt[0], pt[1])
        if d < best:
            best = d
    return best


def _sanitize_ascii_label(text):
    s = str(text or "").strip()
    s = s.replace("\u2014", "-").replace("\u2013", "-").replace("\u2022", "-")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def resolve_gsx_profiles_dir(config=None):
    """Returns the configured GSX MSFS profiles directory, falling back to %APPDATA%\\Virtuali\\GSX\\MSFS."""
    cfg_path = ""
    if config is not None:
        settings = getattr(config, "settings", None)
        if isinstance(settings, dict):
            cfg_path = str(settings.get("gsx_profile_path") or "").strip()
    if cfg_path:
        return os.path.normpath(cfg_path)
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.normpath(os.path.join(appdata, "Virtuali", "GSX", "MSFS"))


def is_gatefinder_profile_filename(filename, icao=None):
    """True for a file GateFinder made: `<icao>-gatefinder.ini`, or the older `gatefinder_<ICAO>.ini/.py`."""
    fn = os.path.basename(str(filename or "")).lower()
    m = re.match(r"^gatefinder_([a-z0-9]{3,4})\.(?:ini|py)$", fn) or re.match(r"^([a-z0-9]{3,4})-gatefinder\.ini$", fn)
    if not m:
        return False
    return not icao or m.group(1).upper() == str(icao).strip().upper()


def gsx_section_name(stand):
    """GSX section for a simulator stand, or "" when the stand's simulator name is unknown."""
    idx, number = stand.get("name_idx"), stand.get("number")
    if idx is None or number is None or int(idx) not in _GSX_PARKING_NAMES:
        return ""
    return f"{_GSX_PARKING_NAMES[int(idx)]} {int(number)}{str(stand.get('suffix') or '').strip().lower()}"


def _add_codes(codes, extra):
    for c in extra or []:
        c = str(c).strip().upper()
        if re.fullmatch(r"[A-Z]{3}", c) and c not in codes:
            codes.append(c)


def render_profile(plan):
    """INI text for `{section name: [airline codes]}`."""
    out = [
        "[general]",
        "creator = GateFinder",
        "notes = Airline codes added by GateFinder. Everything else is left to GSX.",
        "",
    ]
    for section, codes in plan.items():
        out += [f"[{section}]", f"airlinecodes = {','.join(codes)}", "usercustomized = 1", ""]
    return "\n".join(out)


def _filename_matches_icao(filename, icao_u):
    fn_l = os.path.basename(str(filename or "")).lower()
    if not fn_l or fn_l in _NON_AIRPORT_FILES:
        return False
    if not (fn_l.endswith(".ini") or fn_l.endswith(".py")):
        return False
    if fn_l.startswith("swannsim"):
        return False
    icao_l = icao_u.lower()
    # Match gatefinder_<icao>.ini / .py
    if fn_l in (f"gatefinder_{icao_l}.ini", f"gatefinder_{icao_l}.py"):
        return True
    stem = fn_l[:-4] if fn_l.endswith(".ini") else fn_l[:-3]
    # Standard GSX naming: <icao>.ini, <icao>-author.ini, <icao>_author.py, <icao>-author_handler.py
    if stem == icao_l:
        return True
    if stem.startswith(icao_l) and len(stem) > len(icao_l) and not stem[len(icao_l)].isalnum():
        return True
    # Token-separated ICAO (e.g. custom_lfpg_v2.ini)
    tokens = [t for t in re.split(r"[_\-\s\.]+", stem) if t]
    if icao_l in tokens and tokens[0] not in ("configuration", "flywithlua", "fwl"):
        return True
    return False


def find_airport_gsx_files(gsx_dir, icao):
    """
    Scans `gsx_dir` (top-level only) for all `.ini` and `.py` files matching `icao`.
    Returns `(gatefinder_files, custom_files)` as sorted lists of basenames.
    """
    icao_u = str(icao or "").strip().upper()
    gf_files = []
    custom_files = []
    if not icao_u or not gsx_dir or not os.path.isdir(gsx_dir):
        return gf_files, custom_files
    try:
        for fn in sorted(os.listdir(gsx_dir), key=lambda s: s.lower()):
            full_p = os.path.join(gsx_dir, fn)
            if not os.path.isfile(full_p):
                continue
            if not _filename_matches_icao(fn, icao_u):
                continue
            if is_gatefinder_profile_filename(fn, icao_u):
                gf_files.append(fn)
            else:
                custom_files.append(fn)
    except Exception:
        pass
    return gf_files, custom_files


def _infer_terminal_from_rules(icao_u, stand_disp, sec_letter, rules_db):
    """
    Uses `airlines_terminals.json` mapping for `icao_u` to match a stand designator
    (e.g. 'E25', 'A14', '105A') to its real terminal / pier name and airline list.
    """
    apt_rules = rules_db.get(icao_u) if isinstance(rules_db, dict) else None
    if not isinstance(apt_rules, dict):
        return "", []

    mapping = apt_rules.get("mapping") or {}
    rules = apt_rules.get("rules") or {}

    matched_term = ""
    s_u = str(stand_disp or "").strip().upper()
    s_compact = re.sub(r"\s+", "", s_u)
    m_pref = re.match(r"^([A-Z]+)(\d+)", s_compact)
    lead_let = (sec_letter or (m_pref.group(1) if m_pref else "")).upper()
    m_num = re.search(r"(\d+)", s_compact)
    s_num = int(m_num.group(1)) if m_num else None

    for term_name, patterns in mapping.items():
        if not isinstance(patterns, list):
            continue
        for pat in patterns:
            pat_s = str(pat or "").strip()
            pat_u = pat_s.upper()
            if not pat_u:
                continue
            # Match letter prefix rules like "Gate E", "Terminal E", "Pier A", "Stand C"
            m_p = re.match(r"^(?:GATE|STAND|TERMINAL|PIER|CONCOURSE|HALL|APRON|PARKING)\s+([A-Z0-9]+)$", pat_u)
            if m_p:
                tok = m_p.group(1)
                if tok.isalpha() and lead_let and (lead_let == tok or lead_let.startswith(tok)):
                    matched_term = term_name
                    break
                if tok.isdigit() and s_num is not None:
                    # e.g. "Terminal 2" -> 2xx stands if hundreds digit matches
                    if len(tok) == 1 and 100 <= s_num <= 999 and (s_num // 100) == int(tok):
                        matched_term = term_name
                        break
                    if s_compact == tok:
                        matched_term = term_name
                        break
            # "Zone 100s" = stands 100 to 199
            m_zone = re.match(r"^ZONE\s+(\d+)00S$", pat_u)
            if m_zone and s_num is not None and s_num // 100 == int(m_zone.group(1)):
                matched_term = term_name
                break
            # Range pattern like "100-199" or "A1-A30"
            m_rng = re.match(r"^([A-Z]?)(\d+)\s*[-–]\s*([A-Z]?)(\d+)$", pat_u)
            if m_rng and s_num is not None:
                p1, n1, p2, n2 = m_rng.group(1), int(m_rng.group(2)), m_rng.group(3), int(m_rng.group(4))
                if (not p1 or p1 == lead_let) and min(n1, n2) <= s_num <= max(n1, n2):
                    matched_term = term_name
                    break
            # Exact stand/prefix match
            if pat_u == s_compact or (len(pat_u) >= 2 and s_compact.startswith(pat_u) and pat_u[-1].isalpha()):
                matched_term = term_name
                break
        if matched_term:
            break

    airlines_out = []
    if matched_term:
        for al_code, term_list in rules.items():
            if not isinstance(term_list, list):
                continue
            for t in term_list:
                t_s = str(t or "").strip()
                if t_s.lower() == matched_term.lower() or matched_term.lower() in t_s.lower():
                    al_u = str(al_code or "").strip().upper()
                    if 2 <= len(al_u) <= 4 and al_u.isalnum() and al_u not in airlines_out:
                        airlines_out.append(al_u)
                    break
    return matched_term, airlines_out


def _extract_osm_airlines_from_tags(tags):
    out = []
    if not isinstance(tags, dict):
        return out
    for k in ("airline", "airlines", "operator", "brand"):
        raw = str(tags.get(k) or "").strip()
        if not raw:
            continue
        for chunk in re.split(r"[;,/|]+", raw):
            c = chunk.strip()
            if not c:
                continue
            cl = c.lower()
            if cl in _OSM_OPERATOR_TO_ICAO:
                code = _OSM_OPERATOR_TO_ICAO[cl]
                if code not in out:
                    out.append(code)
                continue
            for kw, code in _OSM_OPERATOR_TO_ICAO.items():
                if kw in cl and code not in out:
                    out.append(code)
            if len(c) == 3 and c.isalpha() and c.isupper() and c not in out:
                out.append(c)
    return out


def _split_backup_name(filename):
    """Returns `(original_name, age_key)` for a backup file; a higher key means a more recent copy."""
    m = re.match(r"^(.*)_bak_(\d{9,})(?:_(\d+))?(\.(?:ini|py))$", filename, re.IGNORECASE)
    if not m:
        return filename, (0, 0)
    return m.group(1) + m.group(4), (int(m.group(2)), int(m.group(3) or 0))


def _backed_up_files(gsx_dir, icao):
    """Profiles of `icao` that GateFinder 2.1.4 moved aside, newest copy of each: `[(path, original name)]`."""
    bdir = os.path.join(gsx_dir, BACKUP_FOLDER_NAME, icao)
    newest = {}
    if os.path.isdir(bdir):
        for fn in os.listdir(bdir):
            path = os.path.join(bdir, fn)
            if not os.path.isfile(path) or not fn.lower().endswith((".ini", ".py")):
                continue
            original, age = _split_backup_name(fn)
            if original.lower() not in newest or age > newest[original.lower()][0]:
                newest[original.lower()] = (age, path, original)
    return [(path, original) for _age, path, original in newest.values()]


def restore_backed_up_profiles(gsx_dir):
    """
    Puts the user's own profiles back where they were. A file present in the meantime is kept.
    Copies that are not restored stay in `<backup>/<ICAO>/_older`.
    """
    root = os.path.join(gsx_dir, BACKUP_FOLDER_NAME)
    restored = []
    for icao in (os.listdir(root) if os.path.isdir(root) else []):
        bdir = os.path.join(root, icao)
        if not re.fullmatch(r"[A-Za-z0-9]{3,4}", icao) or not os.path.isdir(bdir):
            continue
        present = {os.path.splitext(f)[0].lower() for f in os.listdir(gsx_dir) if f.lower().endswith((".ini", ".py"))}
        for path, original in _backed_up_files(gsx_dir, icao):
            if os.path.splitext(original)[0].lower() not in present:
                shutil.move(path, os.path.join(gsx_dir, original))
                restored.append(original)
        older = os.path.join(bdir, "_older")
        for fn in os.listdir(bdir):
            path = os.path.join(bdir, fn)
            if os.path.isfile(path) and fn.lower().endswith((".ini", ".py")):
                os.makedirs(older, exist_ok=True)
                stem, ext = os.path.splitext(fn)
                dest, seq = os.path.join(older, fn), 1
                while os.path.exists(dest):
                    dest, seq = os.path.join(older, f"{stem}_{seq}{ext}"), seq + 1
                shutil.move(path, dest)
        if not os.listdir(bdir):
            os.rmdir(bdir)
    if os.path.isdir(root) and not os.listdir(root):
        os.rmdir(root)
    return restored


class GSXProfileGenerator:
    """Offers and writes airline-only GSX profiles for the airports of the current flight."""

    def __init__(self, backend):
        self.backend = backend
        self._lock = threading.Lock()
        self._work_lock = threading.Lock()  # one airport analysed at a time (simulator queries)
        self._raw_ddb_cache = None
        self._rules_db_cache = None
        self._osm_meta_cache = {}
        self._checked = {}      # icao -> (time, can_create, final)
        self._checking = set()
        self._folder = {}       # icao -> (time, has a profile); the flight data is rebuilt several times a second
        self._created = {}      # icao -> time, to remind the user to restart Couatl
        self._later = set()     # airports the user put off until GateFinder restarts

    def get_gsx_dir(self):
        return resolve_gsx_profiles_dir(getattr(self.backend, "config", None))

    def _load_airlines_terminals_rules(self):
        if self._rules_db_cache is not None:
            return self._rules_db_cache
        cr = getattr(self.backend, "cloud_ruleset", None)
        if isinstance(cr, dict) and cr:
            self._rules_db_cache = cr
            return cr
        try:
            p = self.backend._get_resource_file("airlines_terminals.json")
            if p and os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    self._rules_db_cache = json.load(f)
                    return self._rules_db_cache
        except Exception:
            pass
        self._rules_db_cache = {}
        return self._rules_db_cache

    def _load_raw_builtin_ddb(self):
        if self._raw_ddb_cache is not None:
            return self._raw_ddb_cache
        try:
            db_path = self.backend._get_resource_file("default_airports_db.bin")
            if db_path and os.path.isfile(db_path):
                with open(db_path, "rb") as f:
                    raw = zlib.decompress(f.read()).decode("utf-8")
                self._raw_ddb_cache = json.loads(raw)
                return self._raw_ddb_cache
        except Exception:
            pass
        self._raw_ddb_cache = {}
        return self._raw_ddb_cache

    def _collect_bgl_stands(self, icao_u):
        """
        Collects underlying MSFS parking stands for `icao_u` in strict priority order:
          1. Live MSFS 2020/2024 SimConnect `TAXI_PARKING` (active in-memory BGL, e.g. EVRA PARKING 479)
          2. Installed MSFS `.bgl` (`TAXI_PARKING` via TaxiRouter)
          3. `default_airports_db.bin` raw BGL parking records
          4. Cached `taxi_charts_cache.json` / `builtin_data` stands
        Returns `(stands, bgl_source)`.
        """
        stands = []
        seen_keys = set()
        bgl_source = "none"

        # 1. Live MSFS SimConnect TAXI_PARKING (streamed MSFS 2024 default airports, World Hub, Marketplace)
        try:
            sc_mgr = getattr(self.backend, "simconnect_manager", None)
            if sc_mgr and getattr(sc_mgr, "connected", False) and hasattr(self.backend, "_ensure_msfs_live_bgl_stands"):
                self.backend._ensure_msfs_live_bgl_stands(icao_u)
            live_db = (getattr(self.backend, "_msfs_live_bgl_data", None) or {}).get(icao_u)
            if isinstance(live_db, dict):
                for al_l in live_db.values():
                    for bg in al_l:
                        if bg.get("is_fuel_box"):
                            continue
                        lat, lon = bg.get("lat"), bg.get("lon")
                        if lat is None or lon is None:
                            continue
                        name_idx = bg.get("name_idx")
                        number = bg.get("number")
                        suffix = str(bg.get("suffix") or "")
                        ref = str(bg.get("msfs_stand") or bg.get("name") or "").strip()
                        if not ref:
                            continue
                        k = (name_idx, number, suffix, round(float(lat), 5), round(float(lon), 5))
                        if k in seen_keys:
                            continue
                        seen_keys.add(k)
                        rad_f = max(8.0, float(bg.get("radius") or (float(bg.get("wingspan") or 36.0) / 2.0)))
                        stands.append({
                            "name_idx": int(name_idx) if name_idx is not None else None,
                            "number": int(number) if number is not None else None,
                            "suffix": suffix,
                            "ptype": int(bg.get("ptype") or (5 if bg.get("is_cargo") else (6 if bg.get("is_military") else (9 if bg.get("has_jetway") else 3)))),
                            "ref": ref,
                            "name": ref,
                            "lat": float(lat),
                            "lon": float(lon),
                            "heading": float(bg.get("heading") or 0.0) % 360.0,
                            "radius": rad_f,
                            "wingspan": float(bg.get("wingspan") or round(rad_f * 2.0, 1)),
                            "has_jetway": bool(bg.get("has_jetway", False)),
                            "is_cargo": bool(bg.get("is_cargo", False)),
                            "is_ga": bool(bg.get("is_ga", False)),
                            "is_military": bool(bg.get("is_military", False)),
                            "airlines": list(bg.get("airlines") or []),
                        })
                if stands:
                    bgl_source = "live_simconnect"
        except Exception:
            pass

        # 2. Native MSFS multi-layer BGL TAXI_PARKING extractor (Official base -> World Updates -> Community -> Community2024)
        tr = getattr(self.backend, "taxi_router", None)
        if not stands and tr is not None:
            try:
                layered_stands = (
                    tr.collect_all_bgl_parkings_for_icao(icao_u, community_only=False)
                    if hasattr(tr, "collect_all_bgl_parkings_for_icao")
                    else []
                )
                if not layered_stands:
                    bgl_entry = tr._get_best_bgl_entry(icao_u, community_only=False)
                    if bgl_entry and bgl_entry.get("path") and os.path.isfile(bgl_entry["path"]):
                        parsed = tr.parse_msfs_bgl_airport(bgl_entry["path"], icao_u)
                        if parsed and parsed.get("stands"):
                            layered_stands = list(parsed["stands"])
                for st in layered_stands:
                    if st.get("is_vehicle") or st.get("is_fuel_box"):
                        continue
                    ref = str(st.get("msfs_stand") or st.get("ref") or st.get("name") or "").strip()
                    lat, lon = st.get("lat"), st.get("lon")
                    if not ref or lat is None or lon is None:
                        continue
                    k = (st.get("name_idx"), st.get("number"), str(st.get("suffix") or ""), round(float(lat), 5), round(float(lon), 5))
                    if k in seen_keys:
                        continue
                    seen_keys.add(k)
                    rad_f = max(8.0, float(st.get("radius") or (float(st.get("wingspan") or 36.0) / 2.0)))
                    stands.append({
                        "name_idx": st.get("name_idx"),
                        "number": st.get("number"),
                        "suffix": str(st.get("suffix") or ""),
                        "ref": ref,
                        "name": ref,
                        "lat": float(lat),
                        "lon": float(lon),
                        "heading": float(st.get("heading") or 0.0) % 360.0,
                        "radius": rad_f,
                        "wingspan": float(st.get("wingspan") or round(rad_f * 2.0, 1)),
                        "has_jetway": bool(st.get("has_jetway", False)),
                        "is_cargo": bool(st.get("is_cargo", False)),
                        "is_ga": bool(st.get("is_ga", False)),
                        "is_military": bool(st.get("is_military", False)),
                        "airlines": list(st.get("airlines") or []),
                        "ptype": int(st.get("ptype") or (5 if st.get("is_cargo") else (6 if st.get("is_military") else (9 if st.get("has_jetway") else 3)))),
                    })
                if stands:
                    bgl_source = "installed_bgl"
            except Exception:
                pass

        # 3. Raw default_airports_db.bin BGL records (preserves exact name_idx, number, ptype, radius, has_jw!)
        if not stands:
            raw_ddb = self._load_raw_builtin_ddb()
            entries = raw_ddb.get(icao_u)
            if isinstance(entries, list):
                for entry in entries:
                    try:
                        name_idx, number, ptype, radius, lat, lon, has_jw, airlines = entry
                    except Exception:
                        continue
                    if int(ptype) in (12, 13):  # FUEL, VEHICLES
                        continue
                    if lat is None or lon is None:
                        continue
                    _, _, sec_let = ("", "", chr(ord("A") + int(name_idx) - 12) if 12 <= int(name_idx) <= 37 else "")
                    ref = f"{sec_let}{int(number)}" if sec_let else str(int(number))
                    k = (int(name_idx), int(number), round(float(lat), 5), round(float(lon), 5))
                    if k in seen_keys:
                        continue
                    seen_keys.add(k)
                    rad_f = max(8.0, float(radius or 18.0))
                    is_cargo = (int(ptype) == 5)
                    is_mil = int(ptype) in (6, 7)
                    is_ga = int(ptype) in (1, 2) or (int(ptype) == 3 and rad_f < 18.0 and not airlines)
                    stands.append({
                        "name_idx": int(name_idx),
                        "number": int(number),
                        "suffix": "",
                        "ptype": int(ptype),
                        "ref": ref,
                        "name": ref,
                        "lat": float(lat),
                        "lon": float(lon),
                        "heading": 0.0,
                        "radius": rad_f,
                        "wingspan": round(rad_f * 2.0, 1),
                        "has_jetway": bool(has_jw) or int(ptype) in (8, 9, 10, 15),
                        "is_cargo": is_cargo,
                        "is_ga": is_ga,
                        "is_military": is_mil,
                        "airlines": [str(a).strip().upper() for a in (airlines or []) if a and str(a).strip()],
                    })
                if stands:
                    bgl_source = "default_db"

        # 4. Fallback to TaxiRouter cached chart stands (if airport not in default_airports_db.bin)
        if not stands and tr is not None:
            mc = getattr(tr, "memory_cache", {}) or {}
            ch = mc.get(icao_u)
            if isinstance(ch, dict):
                for st in (ch.get("stands") or []):
                    ref = str(st.get("msfs_stand") or st.get("ref") or st.get("name") or "").strip()
                    lat, lon = st.get("lat"), st.get("lon")
                    if not ref or lat is None or lon is None:
                        continue
                    k = (ref.upper(), round(float(lat), 5), round(float(lon), 5))
                    if k in seen_keys:
                        continue
                    seen_keys.add(k)
                    ws = float(st.get("wingspan") or 36.0)
                    stands.append({
                        "ref": ref,
                        "name": ref,
                        "lat": float(lat),
                        "lon": float(lon),
                        "heading": float(st.get("heading") or 0.0) % 360.0,
                        "radius": ws / 2.0,
                        "wingspan": ws,
                        "has_jetway": bool(st.get("has_jetway", False)),
                        "is_cargo": bool(st.get("is_cargo", False)),
                        "is_ga": bool(st.get("is_ga", False)),
                        "is_military": bool(st.get("is_military", False)),
                        "airlines": list(st.get("airlines") or []),
                        "terminal_hint": str(st.get("terminal") or "").strip(),
                    })
                if stands:
                    bgl_source = "chart_cache"

        return stands, bgl_source

    def _collect_osm_features(self, icao_u, stands, allow_network=False):
        """
        Extracts OSM terminal polygons and `aeroway=gate` nodes for `icao_u` from cached
        `taxi_charts_cache.json` and optionally (single-airport mode) a fast Overpass query.
        """
        terminals = []
        osm_gates = []

        # 1. Read cached chart polygons / OSM stands from TaxiRouter memory_cache
        tr = getattr(self.backend, "taxi_router", None)
        if tr is not None:
            mc = getattr(tr, "memory_cache", {}) or {}
            ch = mc.get(icao_u)
            if isinstance(ch, dict):
                for t_obj in (ch.get("terminals") or []):
                    if isinstance(t_obj, dict):
                        pts = t_obj.get("coords") or t_obj.get("points") or []
                        tname = _sanitize_ascii_label(t_obj.get("name") or t_obj.get("ref") or "")
                        if pts and len(pts) >= 3:
                            terminals.append({"name": tname, "poly": pts, "airlines": []})
                    elif isinstance(t_obj, list) and len(t_obj) >= 3:
                        terminals.append({"name": "", "poly": t_obj, "airlines": []})
                for ost in (ch.get("osm_stands") or []):
                    if isinstance(ost, dict) and ost.get("lat") is not None and ost.get("lon") is not None:
                        ref = str(ost.get("ref") or "").strip()
                        if ref:
                            osm_gates.append({
                                "ref": ref,
                                "lat": float(ost["lat"]),
                                "lon": float(ost["lon"]),
                                "terminal": _sanitize_ascii_label(ost.get("terminal") or ""),
                                "airlines": list(ost.get("airlines") or []),
                                "is_gate_node": bool(ost.get("is_gate")),
                            })

        # 2. Optional lightweight Overpass fetch in single-airport mode for rich `aeroway=gate` refs & terminal names
        if allow_network and stands:
            if icao_u in self._osm_meta_cache:
                cached_t, cached_g = self._osm_meta_cache[icao_u]
                if cached_t:
                    terminals = cached_t + terminals
                if cached_g:
                    osm_gates = cached_g + osm_gates
            else:
                lats = [s["lat"] for s in stands]
                lons = [s["lon"] for s in stands]
                pad = 0.015
                bbox = f"{min(lats)-pad:.5f},{min(lons)-pad:.5f},{max(lats)+pad:.5f},{max(lons)+pad:.5f}"
                q = (
                    f"[out:json][timeout:6];("
                    f'node["aeroway"="gate"]({bbox});'
                    f'node["aeroway"="parking_position"]({bbox});'
                    f'way["aeroway"="terminal"]({bbox});'
                    f");out body;>;out skel qt;"
                )
                fetched_t, fetched_g = [], []
                try:
                    req = urllib.request.Request(
                        "https://overpass-api.de/api/interpreter",
                        data=urllib.parse.urlencode({"data": q}).encode("utf-8"),
                        headers={"User-Agent": f"GateFinder/{APP_GENERATOR_VERSION}"},
                    )
                    with urllib.request.urlopen(req, timeout=5.5) as resp:
                        payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    els = payload.get("elements") or []
                    node_coords = {}
                    for el in els:
                        if el.get("type") == "node" and el.get("lat") is not None and el.get("lon") is not None:
                            node_coords[el["id"]] = (float(el["lat"]), float(el["lon"]))
                    for el in els:
                        tags = el.get("tags") or {}
                        aw = tags.get("aeroway", "")
                        if el.get("type") == "node" and aw in ("gate", "parking_position"):
                            ref = _sanitize_ascii_label(tags.get("ref") or tags.get("name") or "")
                            if ref and el.get("lat") is not None and el.get("lon") is not None:
                                fetched_g.append({
                                    "ref": ref,
                                    "lat": float(el["lat"]),
                                    "lon": float(el["lon"]),
                                    "terminal": _sanitize_ascii_label(tags.get("terminal") or ""),
                                    "airlines": _extract_osm_airlines_from_tags(tags),
                                    "is_gate_node": (aw == "gate"),
                                })
                        elif el.get("type") == "way" and aw == "terminal":
                            tname = _sanitize_ascii_label(tags.get("name") or tags.get("ref") or "")
                            poly = [node_coords[nid] for nid in (el.get("nodes") or []) if nid in node_coords]
                            if len(poly) >= 3:
                                fetched_t.append({
                                    "name": tname,
                                    "poly": poly,
                                    "airlines": _extract_osm_airlines_from_tags(tags),
                                })
                    self._osm_meta_cache[icao_u] = (fetched_t, fetched_g)
                    if fetched_t:
                        terminals = fetched_t + terminals
                    if fetched_g:
                        osm_gates = fetched_g + osm_gates
                except Exception:
                    self._osm_meta_cache[icao_u] = ([], [])

        return terminals, osm_gates

    # ------------------------------------------------------------------ what exists already
    def _gsx_folder_has_profile(self, icao):
        """
        A profile GSX would read (someone else's file, or ours under its current name), or one of
        the user's that GateFinder 2.1.4 set aside and that can still be restored.
        """
        gsx_dir = self.get_gsx_dir()
        ours, others = find_airport_gsx_files(gsx_dir, icao)
        return (bool(others) or f"{icao.lower()}{PROFILE_SUFFIX}" in [f.lower() for f in ours]
                or bool(_backed_up_files(gsx_dir, icao)))

    def find_scenery_profile(self, icao):
        """Path of a GSX profile shipped inside the add-on scenery of `icao`, or ""."""
        tr = getattr(self.backend, "taxi_router", None)
        try:
            entry = tr._get_best_bgl_entry(icao, community_only=True) if tr is not None else None
            root = os.path.dirname(entry["path"]) if entry and entry.get("path") else ""
            for _ in range(8):
                if not root or os.path.isfile(os.path.join(root, "manifest.json")):
                    break
                parent = os.path.dirname(root)
                root = "" if parent == root else parent
            if not root or not os.path.isfile(os.path.join(root, "manifest.json")):
                return ""
            for folder, _dirs, files in os.walk(root):
                for fn in files:
                    if not fn.lower().endswith(".ini"):
                        continue
                    path = os.path.join(folder, fn)
                    with open(path, "r", encoding="utf-8", errors="ignore") as f:
                        if _GSX_SECTION_RE.search(f.read(200000)):
                            return path
        except Exception:
            pass
        return ""

    # ------------------------------------------------------------------ airline data
    def _bgl_airlines(self, icao):
        """{(name_idx, number, suffix): (lat, lon, codes)} from installed sceneries and the bundled database."""
        out = {}
        for entry in self._load_raw_builtin_ddb().get(icao) or []:
            try:
                name_idx, number, _ptype, _radius, lat, lon, _jetway, airlines = entry
                if airlines:
                    out[(int(name_idx), int(number), "")] = (lat, lon, list(airlines))
            except Exception:
                continue
        tr = getattr(self.backend, "taxi_router", None)
        try:
            for st in tr.collect_all_bgl_parkings_for_icao(icao, community_only=False) or []:
                if st.get("airlines") and st.get("name_idx") is not None and st.get("number") is not None:
                    key = (int(st["name_idx"]), int(st["number"]), str(st.get("suffix") or "").upper())
                    out[key] = (st.get("lat"), st.get("lon"), list(st["airlines"]))
        except Exception:
            pass
        return out

    def plan_profile(self, icao):
        """
        Returns `(source, {section: [codes]})`. Only stands whose simulator name is known (live
        simulator or installed scenery) and that have at least one known airline are listed.
        """
        stands, source = self._collect_bgl_stands(icao)
        if source not in ("live_simconnect", "installed_bgl"):
            return source, {}
        rules_db = self._load_airlines_terminals_rules()
        terminals, osm_gates = self._collect_osm_features(icao, stands, allow_network=True)
        bgl = self._bgl_airlines(icao)
        plan = {}
        for st in stands:
            section = gsx_section_name(st)
            if not section or section in plan:
                continue
            codes = []
            _add_codes(codes, st.get("airlines"))
            idx, number = int(st["name_idx"]), int(st["number"])
            suffix = str(st.get("suffix") or "").upper()
            known = bgl.get((idx, number, suffix))
            if known and _haversine_m(st["lat"], st["lon"], known[0], known[1]) < 40.0:
                _add_codes(codes, known[2])
            if not (st.get("is_cargo") or st.get("is_ga") or st.get("is_military")):
                letter = chr(ord("A") + idx - 12) if 12 <= idx <= 37 else ""
                _term, rule_codes = _infer_terminal_from_rules(icao, f"{letter}{number}{suffix}", letter, rules_db)
                _add_codes(codes, rule_codes)
                for gate in osm_gates:
                    if gate.get("airlines") and _haversine_m(st["lat"], st["lon"], gate["lat"], gate["lon"]) <= 30.0:
                        _add_codes(codes, gate["airlines"])
                for term in terminals:
                    if term.get("airlines") and _dist_point_to_polygon_m(st["lat"], st["lon"], term["poly"]) <= 100.0:
                        _add_codes(codes, term["airlines"])
            if codes:
                plan[section] = codes
        return source, plan

    # ------------------------------------------------------------------ offer / create / remove
    def _check(self, icao):
        can, final = False, False
        try:
            with self._work_lock:
                if self.find_scenery_profile(icao):
                    final = True
                else:
                    source, plan = self.plan_profile(icao)
                    final = source in ("live_simconnect", "installed_bgl")
                    can = bool(plan)
        except Exception as e:
            print(f"[GSX] could not check {icao}: {e}")
        with self._lock:
            self._checked[icao] = (time.time(), can, final)
            self._checking.discard(icao)

    def offer(self, icaos):
        """
        Cheap, never blocks. `creatable`: airports with no GSX profile for which airline data is known.
        `created`: profiles made in the last 10 minutes. Unknown airports are checked in the background.
        `next`: the one airport to ask about now, in the order given (departure before arrival).
        """
        result = {"creatable": [], "created": [], "next": ""}
        waiting = False  # an earlier airport is still being checked: do not jump ahead of it
        if not os.path.isdir(self.get_gsx_dir()):
            return result
        sim = getattr(self.backend, "simconnect_manager", None)
        connected = bool(sim and getattr(sim, "connected", False))
        now = time.time()
        for icao in dict.fromkeys(str(i or "").strip().upper() for i in icaos):
            if not re.fullmatch(r"[A-Z0-9]{3,4}", icao):
                continue
            seen_folder = self._folder.get(icao)
            if seen_folder is None or now - seen_folder[0] > 5:
                seen_folder = self._folder[icao] = (now, self._gsx_folder_has_profile(icao))
            if seen_folder[1]:
                if now - self._created.get(icao, 0) < 600:
                    result["created"].append(icao)
                continue
            if not connected:
                continue  # stand names must come from the simulator
            with self._lock:
                seen = self._checked.get(icao)
                stale = seen is None or (not seen[2] and now - seen[0] > 30)
                start = stale and icao not in self._checking
                if start:
                    self._checking.add(icao)
            if start:
                threading.Thread(target=self._check, args=(icao,), daemon=True).start()
            if seen is None:
                waiting = True
            elif seen[1]:
                result["creatable"].append(icao)
                if not (waiting or result["next"] or icao in self._later):
                    result["next"] = icao
        return result

    def put_off(self, icao):
        """"Later": stop asking about this airport until GateFinder restarts."""
        self._later.add(str(icao or "").strip().upper())

    def create_profile(self, icao):
        icao = str(icao or "").strip().upper()
        gsx_dir = self.get_gsx_dir()
        if not re.fullmatch(r"[A-Z0-9]{3,4}", icao) or not os.path.isdir(gsx_dir):
            return {"ok": False, "icao": icao, "error": "GSX profile folder not found"}
        with self._work_lock:
            if self._gsx_folder_has_profile(icao) or self.find_scenery_profile(icao):
                return {"ok": False, "icao": icao, "error": f"{icao} already has a GSX profile"}
            source, plan = self.plan_profile(icao)
            if not plan:
                return {"ok": False, "icao": icao, "error": f"No airline data for {icao}"}
            path = os.path.join(gsx_dir, f"{icao.lower()}{PROFILE_SUFFIX}")
            try:
                with open(path, "x", encoding="utf-8", newline="\r\n") as f:  # "x": never overwrite
                    f.write(render_profile(plan))
            except OSError as e:
                return {"ok": False, "icao": icao, "error": str(e)}
        self._created[icao] = time.time()
        self._folder.pop(icao, None)
        return {"ok": True, "icao": icao, "path": path, "stands_count": len(plan)}

    def clear_all_gatefinder_profiles(self):
        """
        Removes GateFinder's own files only. Older `gatefinder_*` files (which GSX ignores) are
        deleted; `<icao>-gatefinder.ini` files are moved aside, since GSX saves the user's edits in them.
        """
        gsx_dir = self.get_gsx_dir()
        removed, errors = 0, []
        keep_dir = os.path.join(gsx_dir, BACKUP_FOLDER_NAME, "Removed")
        names = os.listdir(gsx_dir) if os.path.isdir(gsx_dir) else []
        for fn in names:
            path = os.path.join(gsx_dir, fn)
            if not is_gatefinder_profile_filename(fn) or not os.path.isfile(path):
                continue
            try:
                if fn.lower().endswith(PROFILE_SUFFIX):
                    os.makedirs(keep_dir, exist_ok=True)
                    stem, ext = os.path.splitext(fn)
                    dest = os.path.join(keep_dir, fn)
                    if os.path.exists(dest):
                        dest = os.path.join(keep_dir, f"{stem}_{int(time.time())}{ext}")
                    shutil.move(path, dest)
                else:
                    os.remove(path)
                removed += 1
            except OSError as e:
                errors.append(f"{fn}: {e}")
        restored = []
        try:
            restored = restore_backed_up_profiles(gsx_dir)
        except OSError as e:
            errors.append(str(e))
        with self._lock:
            self._checked.clear()
            self._created.clear()
            self._folder.clear()
        self._later.clear()
        message = f"Removed {removed} GateFinder file(s)" if removed else "No GateFinder profile to remove"
        if restored:
            message += f", restored {len(restored)} original file(s)"
        return {"ok": not errors, "removed_count": removed, "restored_count": len(restored),
                "errors": errors, "message": message}
