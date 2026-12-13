import json
import math
import os
import re
import shutil
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import zlib
from collections import defaultdict

APP_GENERATOR_VERSION = "2.1.5"
DUAL_LABEL_SCHEMA_VERSION = "dual_label_v2"
BACKUP_FOLDER_NAME = "_GateFinder_Backup"

# Built-in fallback set of Asobo / Microsoft handcrafted & bespoke MSFS 2020/2024 airports
# (Standard, Deluxe, Premium Deluxe, World Updates I-XVIII & City Updates).
# Combined dynamically at runtime with installed/streamed `asobo-airport-*`, `microsoft-airport-*`,
# and `fs-base-airport-*` packages detected in Official / StreamedPackages folders.
ASOBO_HANDCRAFTED_AIRPORTS = frozenset({
    # Major MSFS 2020 / 2024 Standard, Deluxe & Premium Deluxe handcrafted hubs
    "EDDF", "EDDM", "EHAM", "EGLL", "FACT", "HECA", "KATL", "KDEN", "KDFW",
    "KJFK", "KLAX", "KMCO", "KORD", "KSEA", "KSFO", "LEMD", "LFPG", "LIRF",
    "LOWI", "LPMA", "LSZH", "LXGB", "NZQN", "OMDB", "RJTT", "SBGL", "YSSY",
    # World Updates & Bespoke Asobo / Microsoft handcrafted airports (MSFS 2020 & 2024)
    "AGGN", "AT07", "AYGF", "AYLK", "AYTI", "BIAR", "BIIS", "C53",
    "CYBD", "CYCG", "CYDA", "CYDF", "CYFB", "CYTZ", "CZST",
    "EDDP", "EDDS", "EDHL", "EDJA", "EDNY", "EDVK", "EDXH",
    "EEKA", "EFIV", "EFVA", "EG78", "EGCB", "EGFF", "EGGP", "EGHC", "EGLF",
    "EGPB", "EGPR", "EGSS", "EGZM", "EHRD", "EICK", "EIDL", "EKRN",
    "ENLK", "ENRA", "ENSB", "EPBC", "EPKN", "ESNQ", "ESSA", "EVJA", "EYPA",
    "FXME", "HUEN",
    "KASE", "KAVX", "KBID", "KCGX", "KCOF", "KEB", "KFFA", "KFHR", "KGCN",
    "KJAC", "KNFL", "KNKX", "KROW", "KRTS", "KSEZ", "KSWF", "KTEX", "KTVL", "KXMR",
    "LDRI", "LEBB", "LESU", "LFCS", "LFHM", "LFLJ", "LFMN", "LFPB",
    "LHPP", "LICJ", "LILO", "LIPB", "LIRJ", "LJZA", "LKKV", "LOWK", "LOWS",
    "LPFR", "LPPI", "LQPD", "LSZA", "LSZB", "LSZR", "LZTT",
    "MDPP", "MHTG", "MKJS", "MRSN", "MTCA", "MUCL", "MYEH",
    "N15", "NCAI", "NTTB", "NTTM",
    "NZFX", "NZGS", "NZMF", "NZMJ", "NZQE", "NZRO", "NZTL", "NZWR", "NZWS",
    "PAVD", "PHKO", "PTMO", "PTNG", "PTPI", "PTPN",
    "RJCK", "RJER", "RJFR", "RJFU", "RJSD", "RJTH", "RJTI", "RJX7", "RJX8", "ROKR", "RORS",
    "SBFI", "SBFN", "SBRJ", "SBSN", "SCIP", "SCVH", "SEQM", "SMZO", "SOOM", "SPGL", "SYKA",
    "T004", "TFFJ", "TFFS", "TNCM", "TNCS", "TTCP",
    "VHHX", "VNLK", "VQPR", "WAHQ", "WX53",
    "YBHI", "YBRM", "YBTH", "YCBP", "YLHI", "YLRE", "YMBT", "YPBO", "YPTN", "YSHL",
})

# BGL parking name index -> GSX .ini section prefix (exact BGL uppercase) and GSX .py constant name
_BGL_IDX_TO_GSX = {
    0: ("PARKING", "PARKING", ""),
    1: ("PARKING", "PARKING", ""),
    2: ("N PARKING", "N_PARKING", "N"),
    3: ("NE PARKING", "NE_PARKING", "NE"),
    4: ("E PARKING", "E_PARKING", "E"),
    5: ("SE PARKING", "SE_PARKING", "SE"),
    6: ("S PARKING", "S_PARKING", "S"),
    7: ("SW PARKING", "SW_PARKING", "SW"),
    8: ("W PARKING", "W_PARKING", "W"),
    9: ("NW PARKING", "NW_PARKING", "NW"),
    10: ("GATE", "GATE", ""),
    11: ("DOCK", "DOCK", ""),
}
for _ch_i in range(12, 38):
    _let = chr(ord("A") + (_ch_i - 12))
    _BGL_IDX_TO_GSX[_ch_i] = (f"GATE {_let}", f"GATE_{_let}", _let)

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

_DEFAULT_CARGO_OPERATORS = ["FDX", "UPS", "DHL", "BCS", "CLX", "GTI", "GEC", "BOX"]

# Common OSM airline/operator text -> 3-letter ICAO lookup for realistic airline tagging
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


def _normalize_gate_ref_short(ref):
    s = re.sub(r"^(?:GATE|STAND|PARKING|RAMP|DOCK|SPOT|BAY)[\s_\-]+", "", str(ref or "").strip(), flags=re.IGNORECASE)
    s = re.sub(r"\s+", "", s).upper()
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


def get_backup_dir(gsx_dir, icao):
    icao_u = str(icao or "").strip().upper()
    return os.path.join(gsx_dir, BACKUP_FOLDER_NAME, icao_u)


def is_gatefinder_profile_filename(filename, icao=None):
    fn_l = os.path.basename(str(filename or "")).lower()
    m = re.match(r"^gatefinder_([a-z0-9]{3,4})\.(ini|py)$", fn_l)
    if not m:
        return False
    if icao:
        return m.group(1).upper() == str(icao).strip().upper()
    return True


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


def list_all_custom_profile_icaos(gsx_dir):
    """
    Returns a set of upper-case airport ICAOs that already have at least one non-GateFinder
    `.ini` or `.py` GSX profile in `gsx_dir`. Used by Batch Generation to strictly skip
    existing third-party/user profiles.
    """
    found = set()
    if not gsx_dir or not os.path.isdir(gsx_dir):
        return found
    try:
        for fn in os.listdir(gsx_dir):
            full_p = os.path.join(gsx_dir, fn)
            if not os.path.isfile(full_p):
                continue
            fn_l = fn.lower()
            if fn_l in _NON_AIRPORT_FILES or fn_l.startswith("swannsim"):
                continue
            if not (fn_l.endswith(".ini") or fn_l.endswith(".py")):
                continue
            if is_gatefinder_profile_filename(fn):
                continue
            stem = fn_l[:-4] if fn_l.endswith(".ini") else fn_l[:-3]
            if len(stem) >= 4 and stem[:4].isalnum() and (len(stem) == 4 or not stem[4].isalnum()):
                cand = stem[:4].upper()
                if cand not in ("SCOT", "VBLE", "PROF", "TEST", "2020", "2024", "ASVD"):
                    found.add(cand)
                    continue
            for tok in re.split(r"[_\-\s\.]+", stem.upper()):
                if len(tok) == 4 and tok.isalnum() and tok.isalpha() and tok not in ("SCOT", "VBLE", "PROF", "TEST", "ASVD", "MSFS"):
                    found.add(tok)
                    break
    except Exception:
        pass
    return found


def get_airport_profile_status(gsx_dir, icao, is_handcrafted=False):
    """Returns full detection, active-profile, handcrafted-exclusion, and backup status for `icao`."""
    icao_u = str(icao or "").strip().upper()
    gf_files, custom_files = find_airport_gsx_files(gsx_dir, icao_u)
    bdir = get_backup_dir(gsx_dir, icao_u) if (gsx_dir and icao_u) else ""
    backup_files = []
    if bdir and os.path.isdir(bdir):
        try:
            for fn in sorted(os.listdir(bdir), key=lambda s: s.lower()):
                if os.path.isfile(os.path.join(bdir, fn)) and fn.lower().endswith((".ini", ".py")):
                    backup_files.append(fn)
        except Exception:
            pass

    has_gf = bool(gf_files)
    has_custom = bool(custom_files)
    has_backup = bool(backup_files)
    handcrafted = bool(is_handcrafted)

    if has_gf and has_custom:
        status_code = "both"
        status_label = f"Active: gatefinder_{icao_u}.ini + .py (custom also present)"
    elif has_gf:
        status_code = "gatefinder"
        status_label = f"Active: gatefinder_{icao_u}.ini + .py"
    elif has_custom:
        status_code = "custom"
        status_label = "Custom profile active"
    elif handcrafted:
        status_code = "handcrafted"
        status_label = "Native GSX / Asobo Airport (Skipped)"
    else:
        status_code = "none"
        status_label = "No GSX profile"

    return {
        "icao": icao_u,
        "gsx_dir": gsx_dir,
        "is_handcrafted": handcrafted,
        "has_gatefinder_profile": has_gf,
        "gatefinder_files": gf_files,
        "has_custom_profile": has_custom,
        "custom_files": custom_files,
        "has_backup": has_backup,
        "backup_files": backup_files,
        "backup_dir": bdir,
        "status_code": status_code,
        "status_label": status_label,
    }


def clear_all_gatefinder_profiles(gsx_dir):
    """
    Safely deletes ONLY top-level `gatefinder_*.ini` and `gatefinder_*.py` files inside `gsx_dir`.
    Strictly leaves all third-party GSX profiles and `_GateFinder_Backup` completely untouched.
    """
    removed_files = []
    removed_icaos = set()
    errors = []
    if not gsx_dir or not os.path.isdir(gsx_dir):
        return {
            "ok": True,
            "gsx_dir": gsx_dir,
            "removed_count": 0,
            "removed_airports": 0,
            "removed_files": [],
            "errors": [],
            "message": "No GateFinder GSX profiles found to remove",
        }
    try:
        for fn in sorted(os.listdir(gsx_dir), key=lambda s: s.lower()):
            full_p = os.path.join(gsx_dir, fn)
            if not os.path.isfile(full_p):
                continue
            if not is_gatefinder_profile_filename(fn):
                continue
            try:
                os.remove(full_p)
                removed_files.append(fn)
                m = re.match(r"^gatefinder_([a-z0-9]{3,4})\.(ini|py)$", fn.lower())
                if m:
                    removed_icaos.add(m.group(1).upper())
            except Exception as e:
                errors.append(f"{fn}: {e}")
    except Exception as e:
        errors.append(str(e))

    cnt = len(removed_files)
    msg = (
        f"Removed {cnt} GateFinder GSX file" + ("s" if cnt != 1 else "")
        if cnt > 0
        else "No GateFinder GSX profiles found to remove"
    )
    return {
        "ok": len(errors) == 0,
        "gsx_dir": gsx_dir,
        "removed_count": cnt,
        "removed_airports": len(removed_icaos),
        "removed_files": removed_files,
        "errors": errors,
        "message": msg,
    }


def backup_existing_profiles(gsx_dir, icao):
    """
    Safely moves all existing non-GateFinder `.ini` and `.py` files matching `icao`
    into `<gsx_dir>\\_GateFinder_Backup\\<ICAO>\\`. Never deletes user files.
    """
    icao_u = str(icao or "").strip().upper()
    _, custom_files = find_airport_gsx_files(gsx_dir, icao_u)
    if not custom_files:
        return []
    bdir = get_backup_dir(gsx_dir, icao_u)
    os.makedirs(bdir, exist_ok=True)
    moved = []
    for fn in custom_files:
        src = os.path.join(gsx_dir, fn)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(bdir, fn)
        if os.path.exists(dst):
            # Preserve existing original backup by adding timestamp suffix to secondary backup
            base, ext = os.path.splitext(fn)
            dst = os.path.join(bdir, f"{base}_bak_{int(time.time())}{ext}")
        shutil.move(src, dst)
        moved.append(fn)
    return moved


def restore_original_profile(gsx_dir, icao):
    """
    Removes `gatefinder_<ICAO>.ini` and `gatefinder_<ICAO>.py` and restores all backed-up
    original `.ini` and `.py` files from `_GateFinder_Backup\\<ICAO>\\` back into `gsx_dir`.
    """
    icao_u = str(icao or "").strip().upper()
    bdir = get_backup_dir(gsx_dir, icao_u)
    if not icao_u or not os.path.isdir(bdir):
        return {
            "ok": False,
            "icao": icao_u,
            "error": f"No backup found for {icao_u}.",
            "restored_files": [],
            "removed_files": [],
            "status": get_airport_profile_status(gsx_dir, icao_u),
        }

    backup_items = [
        fn for fn in sorted(os.listdir(bdir), key=lambda s: s.lower())
        if os.path.isfile(os.path.join(bdir, fn)) and fn.lower().endswith((".ini", ".py"))
    ]
    if not backup_items:
        return {
            "ok": False,
            "icao": icao_u,
            "error": f"Backup folder for {icao_u} is empty.",
            "restored_files": [],
            "removed_files": [],
            "status": get_airport_profile_status(gsx_dir, icao_u),
        }

    removed = []
    for gf_fn in (f"gatefinder_{icao_u}.ini", f"gatefinder_{icao_u}.py"):
        gf_p = os.path.join(gsx_dir, gf_fn)
        if os.path.isfile(gf_p):
            try:
                os.remove(gf_p)
                removed.append(gf_fn)
            except Exception:
                pass

    restored = []
    for fn in backup_items:
        src = os.path.join(bdir, fn)
        dst = os.path.join(gsx_dir, fn)
        shutil.move(src, dst)
        restored.append(fn)

    # Clean up empty backup subdirectories
    try:
        if os.path.isdir(bdir) and not os.listdir(bdir):
            os.rmdir(bdir)
        parent_bak = os.path.join(gsx_dir, BACKUP_FOLDER_NAME)
        if os.path.isdir(parent_bak) and not os.listdir(parent_bak):
            os.rmdir(parent_bak)
    except Exception:
        pass

    return {
        "ok": True,
        "icao": icao_u,
        "restored_files": restored,
        "removed_files": removed,
        "status": get_airport_profile_status(gsx_dir, icao_u),
    }


def _parse_stand_section_and_py_key(stand):
    """
    Maps a normalized stand record to:
      - `ini_section`: e.g. `'gate a 1'`, `'gate 105a'`, `'parking 405'`
      - `py_group_const`: e.g. `'GATE_A'`, `'GATE'`, `'PARKING'`, `'DOCK'`
      - `py_num_key`: int (e.g. `105`) or quoted str (e.g. `'105A'`)
      - `display_stand`: e.g. `'A1'`, `'105A'`, `'405'`
    """
    name_idx = stand.get("name_idx")
    number = stand.get("number")
    suffix = str(stand.get("suffix") or "").strip().upper()
    raw_ref = str(stand.get("ref") or stand.get("name") or "").strip().upper()

    if name_idx is not None and number is not None:
        sec_pfx, py_const, sec_letter = _BGL_IDX_TO_GSX.get(int(name_idx), ("PARKING", "PARKING", ""))
        num_i = int(number)
        num_tok = f"{num_i}{suffix}" if suffix else str(num_i)
        ini_sec = f"{sec_pfx} {num_tok}".strip()
        py_key = num_i if not suffix else f'"{num_tok}"'
        disp = f"{sec_letter}{num_tok}" if sec_letter else num_tok
        return ini_sec, py_const, py_key, disp

    # Derive from string ref (e.g. "A 12", "C25", "105A", "PARKING 405", "CARGO 3")
    cleaned = re.sub(r"^(?:GATE|STAND|PARKING|RAMP|DOCK|SPOT|BAY)[\s_\-]+", "", raw_ref, flags=re.IGNORECASE).strip()
    m_ln = re.match(r"^([A-Z])\s*(\d+)([A-Z]?)$", cleaned)
    if m_ln:
        let, num_s, suf = m_ln.group(1), m_ln.group(2), m_ln.group(3)
        num_i = int(num_s)
        num_tok = f"{num_i}{suf}" if suf else str(num_i)
        ini_sec = f"GATE {let} {num_tok}"
        py_const = f"GATE_{let}"
        py_key = num_i if not suf else f'"{num_tok}"'
        disp = f"{let}{num_tok}"
        return ini_sec, py_const, py_key, disp

    m_n = re.match(r"^(\d+)([A-Z]?)$", cleaned)
    if m_n:
        num_s, suf = m_n.group(1), m_n.group(2)
        num_i = int(num_s)
        num_tok = f"{num_i}{suf}" if suf else str(num_i)
        is_gate = bool(stand.get("has_jetway")) or stand.get("ptype") in (8, 9, 10, 15)
        sec_pfx = "GATE" if is_gate else "PARKING"
        py_const = "GATE" if is_gate else "PARKING"
        ini_sec = f"{sec_pfx} {num_tok}"
        py_key = num_i if not suf else f'"{num_tok}"'
        return ini_sec, py_const, py_key, num_tok

    safe_tok = re.sub(r"[^A-Z0-9]+", "", cleaned) or "1"
    return f"PARKING {safe_tok}", "PARKING", f'"{safe_tok}"', safe_tok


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


class GSXProfileGenerator:
    """
    Automatic realistic GSX Pro profile generator (`gatefinder_<ICAO>.ini` + `gatefinder_<ICAO>.py`)
    with safe backup/restore of existing `.ini`/`.py` profiles and background batch generation.
    """

    def __init__(self, backend):
        self.backend = backend
        self._raw_ddb_cache = None
        self._rules_db_cache = None
        self._osm_meta_cache = {}
        self._batch_lock = threading.Lock()
        self._batch_cancel = threading.Event()
        self._auto_gen_lock = threading.Lock()
        self._auto_gen_inflight = set()
        self._auto_gen_done_session = set()
        self._batch_state = {
            "running": False,
            "done": 0,
            "total": 0,
            "generated": 0,
            "skipped_custom": 0,
            "skipped_handcrafted": 0,
            "failed": 0,
            "current_icao": "",
            "message": "",
            "cancelled": False,
            "finished_ts": 0.0,
        }

    def get_gsx_dir(self):
        return resolve_gsx_profiles_dir(getattr(self.backend, "config", None))

    def get_handcrafted_airports(self):
        """
        Returns the union of the curated MSFS 2020/2024 Asobo/Microsoft handcrafted airport set
        and any `asobo-airport-*` / `microsoft-airport-*` / `fs-base-airport-*` bespoke packages
        dynamically detected in Official / StreamedPackages directories.
        """
        hc = set(ASOBO_HANDCRAFTED_AIRPORTS)
        be = self.backend
        if be is not None:
            dyn = getattr(be, "handcrafted_asobo_icaos", None)
            if dyn is None and hasattr(be, "_scan_installed_msfs_packages"):
                try:
                    be._scan_installed_msfs_packages()
                    dyn = getattr(be, "handcrafted_asobo_icaos", None)
                except Exception:
                    dyn = None
            if dyn:
                hc.update(str(x).strip().upper() for x in dyn if x)
        return hc

    def is_handcrafted_airport(self, icao):
        icao_u = str(icao or "").strip().upper()
        if not icao_u:
            return False
        return icao_u in self.get_handcrafted_airports()

    def is_third_party_scenery_airport(self, icao):
        icao_u = str(icao or "").strip().upper()
        if not icao_u or self.backend is None:
            return False
        try:
            inst_pkgs = getattr(self.backend, "installed_packages", None)
            inst_bgls = getattr(self.backend, "installed_bgls", None)
            if inst_pkgs is None or inst_bgls is None:
                if hasattr(self.backend, "_scan_installed_msfs_packages"):
                    inst_pkgs, inst_bgls = self.backend._scan_installed_msfs_packages()
            if not inst_pkgs and not inst_bgls:
                return False
            if hasattr(self.backend, "_has_third_party_scenery_for_airport"):
                apt_nm = (getattr(self.backend, "airport_names", None) or {}).get(icao_u, "")
                return bool(self.backend._has_third_party_scenery_for_airport(icao_u, airport_name=apt_nm))
        except Exception:
            pass
        return False

    def get_status(self, icao):
        icao_u = str(icao or "").strip().upper()
        return get_airport_profile_status(
            self.get_gsx_dir(),
            icao_u,
            is_handcrafted=self.is_handcrafted_airport(icao_u),
        )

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
                    _, _, sec_let = _BGL_IDX_TO_GSX.get(int(name_idx), ("PARKING", "PARKING", ""))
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

    def _compute_safe_wingspan(self, stand, all_stands):
        """
        Computes realistic stand max wingspan from BGL radius and nearest neighbor stand spacing
        (skipping < 16m MARS co-located sub-stands so double stands keep their full span).
        """
        rad_ws = max(14.0, float(stand.get("wingspan") or (float(stand.get("radius") or 18.0) * 2.0)))
        lat, lon = stand["lat"], stand["lon"]
        nearest_d = 9999.0
        for other in all_stands:
            if other is stand:
                continue
            d = _haversine_m(lat, lon, other["lat"], other["lon"])
            if 16.0 <= d < nearest_d:
                nearest_d = d

        if nearest_d < 120.0:
            # Maintain safe 4.5m wingtip clearance against adjacent stands
            spacing_ws = max(15.0, nearest_d - 4.5)
            # Blend carefully: clamp excessive BGL radii while respecting standard ICAO Code C/D/E/F floors
            ws = min(rad_ws, spacing_ws) if rad_ws > spacing_ws + 4.0 else rad_ws
        else:
            ws = rad_ws

        return round(max(14.0, min(82.0, ws)), 1)

    def _build_enriched_stands(self, icao_u, allow_osm_fetch=True):
        stands, bgl_source = self._collect_bgl_stands(icao_u)
        self._last_bgl_source_by_icao = getattr(self, "_last_bgl_source_by_icao", {})
        self._last_bgl_source_by_icao[icao_u] = bgl_source
        if not stands:
            return []

        rules_db = self._load_airlines_terminals_rules()
        terminals, osm_gates = self._collect_osm_features(icao_u, stands, allow_network=allow_osm_fetch)

        # Fallback airport-wide airline pool from airlines_terminals.json rules if a stand has no specific terminal rule
        apt_all_rules_airlines = []
        apt_rule_obj = rules_db.get(icao_u)
        if isinstance(apt_rule_obj, dict) and isinstance(apt_rule_obj.get("rules"), dict):
            for al_c in apt_rule_obj["rules"].keys():
                al_u = str(al_c).strip().upper()
                if 2 <= len(al_u) <= 4 and al_u.isalnum() and al_u not in apt_all_rules_airlines:
                    apt_all_rules_airlines.append(al_u)

        enriched = []
        seen_ini_secs = set()
        unique_stands = []
        for st in stands:
            ini_sec, py_const, py_key, stand_disp = _parse_stand_section_and_py_key(st)
            if ini_sec in seen_ini_secs:
                continue
            seen_ini_secs.add(ini_sec)
            unique_stands.append((st, ini_sec, py_const, py_key, stand_disp))

        # Precompute 1-to-1 nearest OSM gate alias assignment so two stands never receive the same gate ref
        gate_pair_candidates = []
        for s_idx, (st, _, _, _, stand_disp) in enumerate(unique_stands):
            if st.get("is_ga") or st.get("is_cargo") or st.get("is_military"):
                continue
            lat, lon = st["lat"], st["lon"]
            stand_short = _normalize_gate_ref_short(stand_disp)
            for g_idx, og in enumerate(osm_gates):
                is_gate_node = bool(og.get("is_gate_node"))
                max_d = 42.0 if is_gate_node else 24.0
                d_g = _haversine_m(lat, lon, og["lat"], og["lon"])
                if d_g <= max_d:
                    og_short = _normalize_gate_ref_short(og["ref"])
                    if og_short and len(og_short) <= 8 and any(ch.isdigit() for ch in og_short) and og_short != stand_short:
                        # Prefer explicit aeroway=gate nodes over parking_position duplicates
                        rank_d = d_g if is_gate_node else (d_g + 12.0)
                        gate_pair_candidates.append((rank_d, d_g, s_idx, g_idx, og_short, og))
        gate_pair_candidates.sort(key=lambda x: x[0])
        matched_stand_gate = {}
        used_gate_indices = set()
        used_gate_refs = set()
        for _, d_g, s_idx, g_idx, og_short, og in gate_pair_candidates:
            if s_idx in matched_stand_gate or g_idx in used_gate_indices or og_short in used_gate_refs:
                continue
            matched_stand_gate[s_idx] = (og_short, og)
            used_gate_indices.add(g_idx)
            used_gate_refs.add(og_short)

        for s_idx, (st, ini_sec, py_const, py_key, stand_disp) in enumerate(unique_stands):
            sec_let = ""
            m_gl = re.match(r"^GATE_([A-Z])$", py_const)
            if m_gl:
                sec_let = m_gl.group(1)

            lat, lon = st["lat"], st["lon"]
            ws = self._compute_safe_wingspan(st, stands)

            # 1. Nearest OSM terminal polygon
            best_term_name = ""
            best_term_dist = 9999.0
            best_term_airlines = []
            for t_obj in terminals:
                d_t = _dist_point_to_polygon_m(lat, lon, t_obj["poly"])
                if d_t < best_term_dist:
                    best_term_dist = d_t
                    if t_obj.get("name"):
                        best_term_name = t_obj["name"]
                    best_term_airlines = list(t_obj.get("airlines") or [])

            # 2. 1-to-1 matched OSM gate alias (`aeroway=gate`)
            best_gate_alias = ""
            best_gate_term = ""
            best_gate_airlines = []
            stand_short = _normalize_gate_ref_short(stand_disp)
            if s_idx in matched_stand_gate:
                best_gate_alias, og = matched_stand_gate[s_idx]
                best_gate_term = og.get("terminal") or ""
                best_gate_airlines = list(og.get("airlines") or [])

            # 3. Resolve Terminal / Group via airlines_terminals.json -> OSM -> stand prefix/category
            rule_term, rule_airlines = _infer_terminal_from_rules(icao_u, stand_disp, sec_let, rules_db)
            group_name = ""
            if st.get("is_cargo"):
                group_name = "Cargo Apron"
            elif st.get("is_military"):
                group_name = "Military Apron"
            elif st.get("is_ga") and not st.get("has_jetway"):
                group_name = "General Aviation Apron"
            elif rule_term:
                group_name = _sanitize_ascii_label(rule_term)
            elif best_gate_term:
                group_name = best_gate_term
            elif best_term_name and best_term_dist <= 130.0:
                group_name = best_term_name
            elif st.get("terminal_hint"):
                group_name = _sanitize_ascii_label(st["terminal_hint"])
            elif sec_let:
                group_name = f"Pier {sec_let}" if st.get("has_jetway") else f"Apron {sec_let}"
            else:
                group_name = "Main Terminal" if st.get("has_jetway") else "Remote Apron"

            # 4. Airline codes (BGL + OSM + airlines_terminals.json)
            airlines = []
            if st.get("is_cargo"):
                for c in (st.get("airlines") or []) + best_gate_airlines + _DEFAULT_CARGO_OPERATORS:
                    cu = str(c).strip().upper()
                    if 2 <= len(cu) <= 4 and cu.isalnum() and cu not in airlines:
                        airlines.append(cu)
            elif not st.get("is_ga") and not st.get("is_military"):
                for src_list in (st.get("airlines") or [], best_gate_airlines, best_term_airlines, rule_airlines):
                    for c in src_list:
                        cu = str(c).strip().upper()
                        if 2 <= len(cu) <= 4 and cu.isalnum() and cu not in airlines:
                            airlines.append(cu)
                if not airlines and apt_all_rules_airlines:
                    airlines = apt_all_rules_airlines[:12]
            airlines = airlines[:18]

            has_jw = bool(st.get("has_jetway"))
            # Walk-in when non-jetway stand sits right next to a terminal building (<= 75m) and is not cargo
            is_walkin = bool((not has_jw) and (not st.get("is_cargo")) and best_term_dist <= 75.0)
            use_marshaller = not has_jw

            # Dual-label BGL-first customname: always preserve MSFS BGL stand first, append distinct gate alias in parentheses
            if best_gate_alias and best_gate_alias != stand_short:
                ini_customname = f"Stand {stand_disp} (Gate {best_gate_alias})"
                py_label = f"{group_name} | Stand {stand_disp} (Gate {best_gate_alias})"
            else:
                ini_customname = f"Stand {stand_disp}"
                py_label = f"{group_name} | Stand {stand_disp}"

            ptype_out = int(st.get("ptype") or (5 if st.get("is_cargo") else (6 if st.get("is_military") else (9 if has_jw else 3))))

            enriched.append({
                "ini_section": ini_sec,
                "py_const": py_const,
                "py_key": py_key,
                "stand_disp": stand_disp,
                "gate_alias": best_gate_alias,
                "group": group_name,
                "ini_customname": ini_customname,
                "py_label": py_label,
                "airlines": airlines,
                "wingspan": ws,
                "has_jetway": has_jw,
                "walkin": is_walkin,
                "marshaller": use_marshaller,
                "ptype": ptype_out,
                "lat": lat,
                "lon": lon,
                "heading": float(st.get("heading") or 0.0) % 360.0,
            })

        return enriched

    def _render_ini_content(self, icao_u, enriched_stands, bgl_source="default_db"):
        lines = [
            "[general]",
            "creator = GateFinder",
            f'version = "{APP_GENERATOR_VERSION}"',
            f"schema = {DUAL_LABEL_SCHEMA_VERSION}",
            f"bgl_source = {bgl_source}",
            f"icao = {icao_u}",
            "",
        ]
        for st in enriched_stands:
            al_csv = ",".join(st["airlines"])
            half_ws = round(st["wingspan"] / 2.0, 1)
            jw_flag = 1 if st["has_jetway"] else 0
            walk_flag = 1 if st["walkin"] else 0
            marsh_flag = 1 if st["marshaller"] else 0
            no_bus = 1 if (st["has_jetway"] or st["walkin"]) else 0

            lines.append(f"[{st['ini_section']}]")
            lines.append(f"customname = {st['ini_customname']}")
            lines.append(f"name = {st['group']}")
            lines.append(f"group = {st['group']}")
            if al_csv:
                lines.append(f"airlinecodes = {al_csv}")
                lines.append(f"airline = {al_csv}")
            lines.append(f"maxwingspan = {st['wingspan']:.1f}")
            lines.append(f"wingspan = {st['wingspan']:.1f}")
            lines.append(f"radiusleft = {half_ws:.1f}")
            lines.append(f"radiusright = {half_ws:.1f}")
            lines.append(f"hasjetway = {jw_flag}")
            lines.append(f"jetway = {jw_flag}")
            lines.append(f"walkin = {walk_flag}")
            lines.append(f"marshaller = {marsh_flag}")
            lines.append(f"nopassengerbus = {no_bus}")
            lines.append(f"nopassengerbus_deboarding = {no_bus}")
            lines.append("nopassengerstairs = 0")
            if st["marshaller"]:
                lines.append("parkingsystem = Marshaller")
            lines.append(f"type = {st['ptype']}")
            lines.append(f"this_parking_pos = {st['lat']:.6f} {st['lon']:.6f} {st['heading']:.2f}")
            lines.append("usercustomized = 1")
            lines.append("")
        return "\n".join(lines)

    def _render_py_content(self, icao_u, enriched_stands):
        # Assign deterministic priority per unique group
        group_order = []
        for st in enriched_stands:
            if st["group"] not in group_order:
                group_order.append(st["group"])
        group_prio = {g: idx + 1 for idx, g in enumerate(group_order)}

        grouped = defaultdict(list)
        for st in enriched_stands:
            grouped[st["py_const"]].append(st)

        lines = [
            "# -- coding: utf-8 --",
            f"# Automatically generated by GateFinder V{APP_GENERATOR_VERSION} for {icao_u}",
            "# Safe customization script: terminal grouping & gate labels without arbitrary 3D vehicle offsets.",
            "",
            f'version = "{APP_GENERATOR_VERSION}"',
            "msfs_mode = 1",
            f'icao = "{icao_u.lower()}"',
            "",
            "parkings = {",
        ]

        for py_const in sorted(grouped.keys()):
            lines.append(f"    {py_const}: {{")
            for st in grouped[py_const]:
                prio = group_prio.get(st["group"], 1)
                safe_lbl = st["py_label"].replace("\\", "\\\\").replace('"', '\\"')
                lines.append(f'        {st["py_key"]}: (CustomizedName("{safe_lbl}", {prio}), ),')
            lines.append("    },")

        lines.append("}")
        lines.append("")
        py_src = "\n".join(lines)
        # Validate Python syntax strictly before ever writing to disk
        compile(py_src, f"gatefinder_{icao_u}.py", "exec")
        return py_src

    def generate_airport_profile(self, icao, backup_existing=False, allow_osm_fetch=True, reload_backend=True, force_handcrafted=False):
        """
        Generates paired `gatefinder_<ICAO>.ini` and `gatefinder_<ICAO>.py` in GSX MSFS folder.
        - If `icao` is an Asobo / Microsoft handcrafted airport and `force_handcrafted` is False,
          returns `requires_handcrafted_override=True` without modifying files (protecting native GSX jetways).
        - If non-GateFinder `.ini`/`.py` files exist and `backup_existing` is False, returns
          `requires_backup_confirm=True` without modifying user files.
        """
        icao_u = re.sub(r"[^A-Z0-9]", "", str(icao or "").strip().upper())[:4]
        if len(icao_u) < 3:
            return {"ok": False, "icao": icao_u, "error": "Invalid airport ICAO."}

        gsx_dir = self.get_gsx_dir()
        os.makedirs(gsx_dir, exist_ok=True)
        is_hc = self.is_handcrafted_airport(icao_u)
        status_before = get_airport_profile_status(gsx_dir, icao_u, is_handcrafted=is_hc)

        if is_hc and not force_handcrafted:
            return {
                "ok": False,
                "icao": icao_u,
                "is_handcrafted": True,
                "requires_handcrafted_override": True,
                "error": f"{icao_u} is an Asobo / Microsoft handcrafted airport. Generating a GateFinder profile may conflict with native GSX Pro jetways.",
                "status": status_before,
            }

        if status_before["has_custom_profile"] and not backup_existing:
            return {
                "ok": False,
                "icao": icao_u,
                "is_handcrafted": is_hc,
                "requires_backup_confirm": True,
                "custom_files": status_before["custom_files"],
                "error": f"Custom GSX profile already exists for {icao_u}. Backup required before replacing.",
                "status": status_before,
            }

        enriched = self._build_enriched_stands(icao_u, allow_osm_fetch=allow_osm_fetch)
        if not enriched:
            return {
                "ok": False,
                "icao": icao_u,
                "error": f"No BGL/airport parking stands found for {icao_u}.",
                "status": status_before,
            }

        bgl_src = (getattr(self, "_last_bgl_source_by_icao", None) or {}).get(icao_u, "default_db")
        ini_text = self._render_ini_content(icao_u, enriched, bgl_source=bgl_src)
        py_text = self._render_py_content(icao_u, enriched)

        backed_up = []
        if status_before["has_custom_profile"] and backup_existing:
            backed_up = backup_existing_profiles(gsx_dir, icao_u)

        ini_path = os.path.join(gsx_dir, f"gatefinder_{icao_u}.ini")
        py_path = os.path.join(gsx_dir, f"gatefinder_{icao_u}.py")
        with open(ini_path, "w", encoding="utf-8", newline="\n") as f_ini:
            f_ini.write(ini_text)
        with open(py_path, "w", encoding="utf-8", newline="\n") as f_py:
            f_py.write(py_text)

        if reload_backend and hasattr(self.backend, "reload_gsx_profiles"):
            try:
                self.backend.reload_gsx_profiles(icao_u)
            except Exception:
                pass

        return {
            "ok": True,
            "icao": icao_u,
            "ini_path": ini_path,
            "py_path": py_path,
            "stands_count": len(enriched),
            "backed_up_files": backed_up,
            "status": get_airport_profile_status(gsx_dir, icao_u, is_handcrafted=is_hc),
        }

    def is_legacy_gatefinder_ini(self, ini_filepath):
        """
        Returns True if `ini_filepath` is a GateFinder-generated INI lacking `schema = dual_label_v2`,
        OR was built from stale `default_db` while live MSFS SimConnect TAXI_PARKING is now available.
        """
        if not ini_filepath or not os.path.isfile(ini_filepath):
            return False
        fn = os.path.basename(ini_filepath)
        if not is_gatefinder_profile_filename(fn):
            return False
        try:
            with open(ini_filepath, "r", encoding="utf-8", errors="ignore") as f:
                head = f.read(1024).lower()
            if f"schema = {DUAL_LABEL_SCHEMA_VERSION}" not in head:
                return True
            m_gf = re.match(r"^gatefinder_([a-z0-9]{3,4})\.ini$", fn.lower())
            if m_gf:
                icao_u = m_gf.group(1).upper()
                live_db = (getattr(self.backend, "_msfs_live_bgl_data", None) or {}).get(icao_u)
                if live_db and "bgl_source = live_simconnect" not in head:
                    return True
            return False
        except Exception:
            return False

    def upgrade_legacy_gatefinder_profile_if_needed(self, icao, ini_filepath=None):
        """
        Automatically upgrades a previously generated `gatefinder_<ICAO>.ini` + `.py` lacking
        the `dual_label_v2` schema (`Stand <MSFS> (Gate <Alias>)`) in place without touching
        third-party custom profiles.
        """
        icao_u = re.sub(r"[^A-Z0-9]", "", str(icao or "").strip().upper())[:4]
        if len(icao_u) < 3:
            return False
        gsx_dir = self.get_gsx_dir()
        target_ini = ini_filepath or os.path.join(gsx_dir, f"gatefinder_{icao_u}.ini")
        if not self.is_legacy_gatefinder_ini(target_ini):
            return False
        try:
            res = self.generate_airport_profile(
                icao_u,
                backup_existing=False,
                allow_osm_fetch=False,
                reload_backend=False,
            )
            return bool(res.get("ok"))
        except Exception:
            return False

    def restore_airport_profile(self, icao, reload_backend=True):
        icao_u = re.sub(r"[^A-Z0-9]", "", str(icao or "").strip().upper())[:4]
        res = restore_original_profile(self.get_gsx_dir(), icao_u)
        if res.get("ok"):
            with self._auto_gen_lock:
                self._auto_gen_done_session.add(icao_u)
            res["status"] = self.get_status(icao_u)
            if reload_backend and hasattr(self.backend, "reload_gsx_profiles"):
                try:
                    self.backend.reload_gsx_profiles(icao_u)
                except Exception:
                    pass
        return res

    def clear_all_gatefinder_profiles(self, reload_backend=True):
        """
        Safely deletes ONLY `gatefinder_*.ini` and `gatefinder_*.py` in the GSX MSFS directory,
        never touching third-party profiles or `_GateFinder_Backup`. Marks currently loaded
        airports as cleared for this session so they do not immediately auto-regenerate.
        """
        gsx_dir = self.get_gsx_dir()
        res = clear_all_gatefinder_profiles(gsx_dir)
        # Prevent active flight airports from immediately re-auto-generating right after user clears profiles
        with self._auto_gen_lock:
            cfd = getattr(self.backend, "current_flight_data", None)
            if isinstance(cfd, dict):
                for ph_k in ("departure", "arrival"):
                    apt_d = cfd.get(ph_k)
                    if isinstance(apt_d, dict) and apt_d.get("icao"):
                        self._auto_gen_done_session.add(str(apt_d["icao"]).strip().upper())
        if hasattr(self.backend, "_gsx_status_cache"):
            self.backend._gsx_status_cache.clear()
        if reload_backend and hasattr(self.backend, "reload_gsx_profiles"):
            try:
                self.backend.reload_gsx_profiles(None)
            except Exception:
                pass
        if self.backend is not None:
            self.backend._gui_sync_needed = True
        return res

    def maybe_auto_generate_for_airport(self, icao, allow_osm_fetch=False, force_check=False):
        """
        Synchronously checks eligibility and generates `gatefinder_<ICAO>.ini` + `.py` for a
        standard default airport that:
          - is NOT an Asobo / Microsoft handcrafted airport,
          - is NOT backed by third-party payware/Community scenery,
          - has NO existing third-party `.ini`/`.py` GSX profile and NO `_GateFinder_Backup`,
          - does NOT already have an up-to-date `gatefinder_<ICAO>.ini`.
        """
        icao_u = re.sub(r"[^A-Z0-9]", "", str(icao or "").strip().upper())[:4]
        if len(icao_u) < 3:
            return {"ok": False, "skipped": True, "reason": "invalid_icao"}

        gsx_dir = self.get_gsx_dir()
        if not gsx_dir or not (os.path.isdir(gsx_dir) or os.path.isdir(os.path.dirname(gsx_dir))):
            return {"ok": False, "skipped": True, "reason": "gsx_dir_unavailable"}

        with self._auto_gen_lock:
            if not force_check and icao_u in self._auto_gen_done_session:
                return {"ok": False, "skipped": True, "reason": "already_checked"}
            if icao_u in self._auto_gen_inflight:
                return {"ok": False, "skipped": True, "reason": "inflight"}
            self._auto_gen_inflight.add(icao_u)

        try:
            if self.is_handcrafted_airport(icao_u):
                with self._auto_gen_lock:
                    self._auto_gen_done_session.add(icao_u)
                return {"ok": False, "skipped": True, "reason": "handcrafted"}

            if self.is_third_party_scenery_airport(icao_u):
                with self._auto_gen_lock:
                    self._auto_gen_done_session.add(icao_u)
                return {"ok": False, "skipped": True, "reason": "third_party_scenery"}

            status = get_airport_profile_status(gsx_dir, icao_u, is_handcrafted=False)
            if status["has_custom_profile"] or status["has_backup"]:
                with self._auto_gen_lock:
                    self._auto_gen_done_session.add(icao_u)
                return {"ok": False, "skipped": True, "reason": "custom_or_backup_exists"}

            gf_ini = os.path.join(gsx_dir, f"gatefinder_{icao_u}.ini")
            gf_py = os.path.join(gsx_dir, f"gatefinder_{icao_u}.py")
            if status["has_gatefinder_profile"] and os.path.isfile(gf_ini) and os.path.isfile(gf_py) and not self.is_legacy_gatefinder_ini(gf_ini):
                with self._auto_gen_lock:
                    self._auto_gen_done_session.add(icao_u)
                return {"ok": False, "skipped": True, "reason": "already_up_to_date"}

            res = self.generate_airport_profile(
                icao_u,
                backup_existing=False,
                allow_osm_fetch=allow_osm_fetch,
                reload_backend=True,
                force_handcrafted=False,
            )
            with self._auto_gen_lock:
                self._auto_gen_done_session.add(icao_u)
            if res.get("ok") and self.backend is not None:
                if hasattr(self.backend, "_gsx_status_cache"):
                    self.backend._gsx_status_cache.pop(icao_u, None)
                self.backend._gui_sync_needed = True
            return res
        except Exception as e:
            return {"ok": False, "skipped": False, "error": str(e)}
        finally:
            with self._auto_gen_lock:
                self._auto_gen_inflight.discard(icao_u)

    def auto_generate_if_eligible_async(self, icao, allow_osm_fetch=False, force_check=False):
        """Non-blocking background trigger for automatic default-airport GSX profile generation on load."""
        icao_u = re.sub(r"[^A-Z0-9]", "", str(icao or "").strip().upper())[:4]
        if len(icao_u) < 3:
            return False
        gsx_dir = self.get_gsx_dir()
        if not gsx_dir or not (os.path.isdir(gsx_dir) or os.path.isdir(os.path.dirname(gsx_dir))):
            return False
        with self._auto_gen_lock:
            if (not force_check and icao_u in self._auto_gen_done_session) or icao_u in self._auto_gen_inflight:
                return False
        threading.Thread(
            target=self.maybe_auto_generate_for_airport,
            kwargs={"icao": icao_u, "allow_osm_fetch": allow_osm_fetch, "force_check": force_check},
            daemon=True,
        ).start()
        return True

    def collect_default_batch_icaos(self, cached_only=False):
        """
        Collects candidate default airport ICAOs from `taxi_charts_cache.json` (TaxiRouter memory_cache)
        and `default_airports_db.bin`.
        """
        icaos = set()
        tr = getattr(self.backend, "taxi_router", None)
        if tr is not None:
            try:
                tr.ensure_disk_cache_loaded()
                for k in (getattr(tr, "memory_cache", None) or {}).keys():
                    ku = str(k).strip().upper()
                    if 3 <= len(ku) <= 4 and ku.isalnum() and not ku.startswith("_"):
                        icaos.add(ku)
            except Exception:
                pass
        if not cached_only:
            raw_ddb = self._load_raw_builtin_ddb()
            for k, v in raw_ddb.items():
                ku = str(k).strip().upper()
                if 3 <= len(ku) <= 4 and ku.isalnum() and not ku.startswith("_") and isinstance(v, list) and len(v) >= 2:
                    icaos.add(ku)
        # Also include any previously generated legacy `gatefinder_<ICAO>.ini` so batch refresh auto-upgrades them
        gsx_dir = self.get_gsx_dir()
        if gsx_dir and os.path.isdir(gsx_dir):
            try:
                for fn in os.listdir(gsx_dir):
                    m_gf = re.match(r"^gatefinder_([a-z0-9]{3,4})\.ini$", fn.lower())
                    if m_gf and self.is_legacy_gatefinder_ini(os.path.join(gsx_dir, fn)):
                        icaos.add(m_gf.group(1).upper())
            except Exception:
                pass
        return sorted(icaos)

    def get_batch_status(self):
        with self._batch_lock:
            return dict(self._batch_state)

    def cancel_batch_generation(self):
        self._batch_cancel.set()
        return self.get_batch_status()

    def batch_generate_default_airports(self, icaos=None, progress_callback=None, cached_only=False, reload_backend=True):
        """
        Synchronously runs batch generation across default/cached airports, STRICTLY SKIPPING:
          1. Any Asobo / Microsoft handcrafted airport (protecting native GSX Pro jetways),
          2. Any airport that already has a third-party/user `.ini` or `.py` GSX profile.
        """
        gsx_dir = self.get_gsx_dir()
        os.makedirs(gsx_dir, exist_ok=True)
        existing_custom_icaos = list_all_custom_profile_icaos(gsx_dir)
        handcrafted_icaos = self.get_handcrafted_airports()
        target_icaos = sorted({str(x).strip().upper() for x in icaos if x}) if icaos is not None else self.collect_default_batch_icaos(cached_only=cached_only)

        self._batch_cancel.clear()
        with self._batch_lock:
            self._batch_state.update({
                "running": True,
                "done": 0,
                "total": len(target_icaos),
                "generated": 0,
                "skipped_custom": 0,
                "skipped_handcrafted": 0,
                "failed": 0,
                "current_icao": "",
                "message": f"Starting batch generation for {len(target_icaos)} default airports...",
                "cancelled": False,
                "finished_ts": 0.0,
            })

        generated = 0
        skipped_custom = 0
        skipped_handcrafted = 0
        failed = 0
        done = 0

        for icao_u in target_icaos:
            if self._batch_cancel.is_set():
                break
            done += 1
            if icao_u in existing_custom_icaos:
                skipped_custom += 1
            elif icao_u in handcrafted_icaos:
                skipped_handcrafted += 1
            else:
                try:
                    res = self.generate_airport_profile(
                        icao_u,
                        backup_existing=False,
                        allow_osm_fetch=False,
                        reload_backend=False,
                        force_handcrafted=False,
                    )
                    if res.get("ok"):
                        generated += 1
                    elif res.get("requires_handcrafted_override"):
                        skipped_handcrafted += 1
                    elif res.get("requires_backup_confirm"):
                        skipped_custom += 1
                    else:
                        failed += 1
                except Exception:
                    failed += 1

            with self._batch_lock:
                self._batch_state.update({
                    "done": done,
                    "generated": generated,
                    "skipped_custom": skipped_custom,
                    "skipped_handcrafted": skipped_handcrafted,
                    "failed": failed,
                    "current_icao": icao_u,
                    "message": f"{icao_u} ({done}/{len(target_icaos)}) | Generated: {generated} | Skipped custom: {skipped_custom} | Handcrafted: {skipped_handcrafted}",
                })
            if progress_callback and (done == len(target_icaos) or done % 5 == 0 or done <= 10):
                try:
                    progress_callback(self.get_batch_status())
                except Exception:
                    pass

        cancelled = self._batch_cancel.is_set()
        if generated > 0 and reload_backend and hasattr(self.backend, "reload_gsx_profiles"):
            try:
                self.backend.reload_gsx_profiles(None)
            except Exception:
                pass

        final_msg = (
            f"Cancelled ({done}/{len(target_icaos)}) | Generated: {generated} | Skipped custom: {skipped_custom} | Handcrafted: {skipped_handcrafted}"
            if cancelled
            else f"Complete | Generated: {generated} | Skipped custom: {skipped_custom} | Handcrafted: {skipped_handcrafted}"
        )
        with self._batch_lock:
            self._batch_state.update({
                "running": False,
                "done": done,
                "generated": generated,
                "skipped_custom": skipped_custom,
                "skipped_handcrafted": skipped_handcrafted,
                "failed": failed,
                "cancelled": cancelled,
                "message": final_msg,
                "finished_ts": time.time(),
            })
            snap = dict(self._batch_state)

        if progress_callback:
            try:
                progress_callback(snap)
            except Exception:
                pass
        return snap

    def start_batch_generation_async(self, icaos=None, progress_callback=None, cached_only=False, reload_backend=True):
        with self._batch_lock:
            if self._batch_state.get("running"):
                return dict(self._batch_state)
            self._batch_state["running"] = True
            self._batch_state["cancelled"] = False
            self._batch_state["message"] = "Preparing batch generation..."
            snap = dict(self._batch_state)
        t = threading.Thread(
            target=self.batch_generate_default_airports,
            kwargs={
                "icaos": icaos,
                "progress_callback": progress_callback,
                "cached_only": cached_only,
                "reload_backend": reload_backend,
            },
            daemon=True,
        )
        t.start()
        return snap
