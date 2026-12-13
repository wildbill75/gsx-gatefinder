"""
scanner.py - Moteur de Scan Local MSFS 2024 pour Airframe Profile Studio
========================================================================
Parcourt récursivement les répertoires Community et Official de MSFS 2024,
parse de manière tolérante aux fautes les fichiers `aircraft.cfg` (sections [FLTSIM.x])
ainsi que les fichiers modulaires natifs MSFS 2024 `livery.cfg`, extrait les
métadonnées (immatriculation, compagnie OACI, type OACI, motorisation, SELCAL, MSN)
et filtre automatiquement l'aviation générale (GA), le militaire et le trafic IA.
"""

from __future__ import annotations
import os
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import List, Dict, Optional, Tuple


@dataclass
class ScannedAirframe:
    """Représente un appareil (livrée) détecté localement dans MSFS 2024."""
    registration: str
    airline_icao: str
    airline_name: str
    icao_type: str
    manufacturer: str
    ui_type: str
    ui_variation: str
    title: str
    engine_type: str
    wingtip_device: str
    selcal_code: str
    msn: str
    category: str
    package_name: str
    cfg_path: str
    scanned_at: str

    def to_dict(self) -> dict:
        return asdict(self)


# ============================================================================
# TABLES DE RÉSOLUTION & RÈGLES DE FILTRAGE (AIRLINERS & BUSINESS JETS)
# ============================================================================

# Dossiers de packages ou sous-dossiers à ignorer dès le parcours os.walk (gain de vitesse massif)
EXCLUDED_DIR_PATTERNS = (
    "fsltl-traffic",
    "aig-aitraffic",
    "justflight-aircraft-traffic",
    "apronlife-jetway-helper",
    "gatefinder-ingame-panel",
    "sceneryx-ingame-panel",
    "beyondatc",
    "autofps",
    "aerosoft-vdgs",
    "aerosoft-data",
    "aerosoft-modellib",
    "flybywire-externaltools",
    "bagolu-c172",
)

EXCLUDED_SUBDIRS = {
    "attachments",
    "presets",
    "common",
    "texture",
    "model",
    "sound",
    "panel",
    "effects",
    " checklists",
    "documentation",
    "html_ui",
    "simobjects_landmarks",
}

# Mots-clés identifiant l'Aviation Générale (GA), le Militaire, l'Acrobatie ou les Courses Reno
GA_AND_MILITARY_KEYWORDS = (
    "c152", "c172", "cessna 152", "cessna 172", "skyhawk", "aerobat",
    "da40", "da62", "dv20", "diamond", "katana",
    "sr22", "cirrus", "pipistrel", "virus", "velis",
    "baron", "g58", "bonanza", "g36", "king air",
    "savage", "cub", "shock ultra", "xcub", "nx-cub",
    "pitts", "extra 330", "cap 10",
    "reno", "p-51", "p51d", "l-39", "l39", "t-6", "texan",
    "f-18", "f/a-18", "hornet", "eurofighter", "typhoon", "rafale", "mirage",
    "f-14", "f-15", "f-16", "f-22", "f-35", "a-10", "spitfire", "mustang",
    "junkers", "ju-52", "ju52", "dc-3", "spirit of st", "wright flyer",
    "cabri", "bell 407", "h125", "h135", "h145", "h160", "helicopter", "rotorcraft",
    "glider", "sailplane", "dg-1001", "ls8", "hot air balloon", "airship",
    "jetwayhelper", "jetway_helper",
)

# Types OACI cibles (Avions de ligne & Jets d'affaires supportés sur SimBrief)
VALID_AIRLINER_BIZJET_TYPES = {
    "A318", "A319", "A320", "A321", "A19N", "A20N", "A21N",
    "BCS1", "BCS3", "A221", "A223",
    "A306", "A310", "A332", "A333", "A338", "A339", "A343", "A346", "A359", "A35K", "A388",
    "B712", "B722", "B733", "B734", "B735", "B736", "B737", "B738", "B739", "B38M", "B39M",
    "B744", "B748", "B752", "B753", "B762", "B763", "B764", "B772", "B77L", "B77W", "B788", "B789", "B78X",
    "E170", "E175", "E190", "E195", "E290", "E295", "E135", "E145",
    "CRJ2", "CRJ7", "CRJ9", "CRJX", "AT45", "AT46", "AT75", "AT76", "DH8D", "MD82", "MD83", "MD88", "MD11", "CONC",
    "C25C", "C56X", "C680", "C700", "C750", "CL30", "CL35", "CL60", "GL5T", "GL7T", "GLEX", "E55P", "FA7X", "FA8X", "H25B", "LJ45",
}

# Table de correspondance Nom de compagnie / Callsign -> Code OACI 3 lettres
AIRLINE_NAME_TO_ICAO: Dict[str, Tuple[str, str]] = {
    "air france": ("AFR", "Air France"),
    "airfrance": ("AFR", "Air France"),
    "airfrans": ("AFR", "Air France"),
    "afr": ("AFR", "Air France"),
    "corsica": ("CCM", "Air Corsica"),
    "air corsica": ("CCM", "Air Corsica"),
    "ccm": ("CCM", "Air Corsica"),
    "transavia": ("TRA", "Transavia Netherlands"),
    "tra": ("TRA", "Transavia Netherlands"),
    "tvf": ("TVF", "Transavia France"),
    "swiss": ("SWR", "SWISS International Air Lines"),
    "swr": ("SWR", "SWISS International Air Lines"),
    "brussels": ("BEL", "Brussels Airlines"),
    "brussels airlines": ("BEL", "Brussels Airlines"),
    "bee-line": ("BEL", "Brussels Airlines"),
    "bel": ("BEL", "Brussels Airlines"),
    "american": ("AAL", "American Airlines"),
    "american airlines": ("AAL", "American Airlines"),
    "aal": ("AAL", "American Airlines"),
    "emirates": ("UAE", "Emirates"),
    "uae": ("UAE", "Emirates"),
    "sas": ("SAS", "Scandinavian Airlines"),
    "scandinavian": ("SAS", "Scandinavian Airlines"),
    "british airways": ("BAW", "British Airways"),
    "speedbird": ("BAW", "British Airways"),
    "baw": ("BAW", "British Airways"),
    "lufthansa": ("DLH", "Lufthansa"),
    "dlh": ("DLH", "Lufthansa"),
    "klm": ("KLM", "KLM Royal Dutch Airlines"),
    "easyjet": ("EZY", "easyJet"),
    "ezy": ("EZY", "easyJet"),
    "ryanair": ("RYR", "Ryanair"),
    "ryr": ("RYR", "Ryanair"),
    "tui": ("TFL", "TUI fly Netherlands"),
    "tfl": ("TFL", "TUI fly Netherlands"),
    "united": ("UAL", "United Airlines"),
    "ual": ("UAL", "United Airlines"),
}

# Immatriculations implicites pour certains dossiers de livrées MSFS 2024 à code court
FOLDER_REG_OVERRIDES: Dict[str, str] = {
    "A359_AFR_UVG": "F-HUVG",
    "A359_AFR_TYA": "F-HTYA",
    "A359_AFR_TYR": "F-HTYR",
    "A359_SAS": "SE-RSA",
    "A359_EMIRATES_EXA": "A6-EXA",
    "A359_EMIRATES_EXB": "A6-EXB",
    "A359_EMIRATES_EXC": "A6-EXC",
    "A359_EMIRATES_EXD": "A6-EXD",
}


# ============================================================================
# DÉTECTION AUTOMATIQUE DES RÉPERTOIRES MSFS 2024 / 2020
# ============================================================================

def detect_msfs_package_directories() -> List[str]:
    """
    Lit les fichiers UserCfg.opt de MSFS 2024 (Store / Steam) et MSFS 2020
    pour localiser automatiquement les répertoires `Community`, `Community2024`,
    et `Official` (`OneStore` / `Steam`).
    """
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    appdata = os.environ.get("APPDATA", "")

    usercfg_candidates = [
        # MSFS 2024 Microsoft Store
        os.path.join(local_appdata, "Packages", "Microsoft.Limitless_8wekyb3d8bbwe", "LocalCache", "UserCfg.opt"),
        # MSFS 2024 Steam
        os.path.join(appdata, "Microsoft Flight Simulator 2024", "UserCfg.opt"),
        # MSFS 2020 Microsoft Store
        os.path.join(local_appdata, "Packages", "Microsoft.FlightSimulator_8wekyb3d8bbwe", "LocalCache", "UserCfg.opt"),
        # MSFS 2020 Steam
        os.path.join(appdata, "Microsoft Flight Simulator", "UserCfg.opt"),
    ]

    discovered_dirs: List[str] = []

    for cfg_file in usercfg_candidates:
        if not os.path.isfile(cfg_file):
            continue
        try:
            with open(cfg_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.strip().startswith("InstalledPackagesPath"):
                        parts = line.split('"')
                        if len(parts) >= 2:
                            base_pkg = parts[1].strip()
                            for sub in (
                                "Community",
                                "Community2024",
                                os.path.join("Official", "OneStore"),
                                os.path.join("Official2020", "OneStore"),
                                os.path.join("Official2024", "OneStore"),
                                "StreamedPackages",
                            ):
                                full_sub = os.path.join(base_pkg, sub)
                                if os.path.isdir(full_sub) and full_sub not in discovered_dirs:
                                    discovered_dirs.append(full_sub)
        except OSError:
            continue

    # Fallbacks explicites si UserCfg.opt n'a pas encore été généré
    fallback_roots = [
        os.path.join(local_appdata, "Packages", "Microsoft.Limitless_8wekyb3d8bbwe", "LocalCache", "Packages"),
        os.path.join(appdata, "Microsoft Flight Simulator 2024", "Packages"),
    ]
    for root in fallback_roots:
        for sub in ("Community", "Community2024", os.path.join("Official2020", "OneStore"), os.path.join("Official2024", "OneStore")):
            p = os.path.join(root, sub)
            if os.path.isdir(p) and p not in discovered_dirs:
                discovered_dirs.append(p)

    return discovered_dirs


# ============================================================================
# PARSEUR ROBUSTE DE FICHIERS .CFG (UTF-8 / CP1252 / COMMENTAIRES)
# ============================================================================

def read_cfg_text_robust(file_path: str) -> str:
    """
    Lit un fichier aircraft.cfg ou livery.cfg en testant successivement
    les encodages UTF-8-SIG, UTF-8, CP1252 et Latin-1.
    """
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            with open(file_path, "r", encoding=encoding) as f:
                return f.read()
        except (UnicodeDecodeError, OSError):
            continue
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def parse_cfg_sections(file_path: str) -> Dict[str, Dict[str, str]]:
    """
    Parse un fichier .cfg MSFS (tolérant aux commentaires `;` et `//`, aux clés
    dupliquées et aux guillemets non fermés). Retourne un dictionnaire :
    { "SECTION_UPPER": { "key_lower": "clean_value", ... } }
    """
    raw_text = read_cfg_text_robust(file_path)
    sections: Dict[str, Dict[str, str]] = {}
    current_section = "ROOT"
    sections[current_section] = {}

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";") or line.startswith("//"):
            continue

        # Détection d'en-tête de section [FLTSIM.0], [GENERAL], [SELECTION]...
        if line.startswith("[") and "]" in line:
            sec_name = line[1:line.index("]")].strip().upper()
            current_section = sec_name
            if current_section not in sections:
                sections[current_section] = {}
            continue

        if "=" not in line:
            continue

        key, val = line.split("=", 1)
        key = key.strip().lower()
        val = val.strip()

        # Suppression des commentaires inline hors guillemets (// ou ;)
        for comment_token in ("//", ";"):
            if comment_token in val:
                val = val.split(comment_token, 1)[0].strip()

        # Nettoyage des guillemets englobants
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1].strip()
        else:
            val = val.strip('"').strip("'").strip()

        sections[current_section][key] = val

    return sections


# ============================================================================
# EXTRACTION & NORMALISATION DES IMMATRICULATIONS, COMPAGNIES & MOTEURS
# ============================================================================

# Regex pour détecter une immatriculation réelle (ex: F-HEPI, PH-YHA, HB-JCO, OO-SNL, A6-EXA, N509AY, SE-RSA, G-TTNA, D-AINA)
REGEX_HYPHEN_REG = re.compile(
    r"\b((?:F|G|D|I|EC|CS|EI|HB|OE|OO|PH|OY|LN|SE|OH|SP|OK|HA|YR|LZ|SX|TC|SU|TF|9H|A6|A7|A9C|HZ|4X|JY|CN|TS|7T|5N|ZS|VH|ZK|JA|HL|B|VT|PK|9V|9M|HS|RP|C|LV|LQ|CC|OB|HK|YV|XA|XB|XC|HI|TG|TI|HP)-[A-Z0-9]{2,5})\b",
    re.IGNORECASE,
)
REGEX_US_REG = re.compile(r"\b(N[1-9][0-9]{1,4}[A-Z]{0,2})\b")
REGEX_COMPACT_FR_REG = re.compile(r"\b(F[GHK][A-Z]{3})\b", re.IGNORECASE)


def normalize_registration(raw_reg: str, fallback_texts: List[str], folder_name: str = "") -> str:
    """
    Normalise une immatriculation (ex: 'FGKXS' -> 'F-GKXS') ou l'extrait
    depuis le titre/nom/dossier de la livrée si `atc_id` est vide ou générique.
    """
    folder_upper = folder_name.strip().upper()
    if folder_upper in FOLDER_REG_OVERRIDES:
        return FOLDER_REG_OVERRIDES[folder_upper]

    candidate = (raw_reg or "").strip().upper().strip("'").strip('"')
    # Ignorer les immatriculations par défaut génériques MSFS
    if candidate in ("", "-", "-.-", "ASXGS", "N12345", "F-XXXX", "G-XXXX", "000", "NONE"):
        candidate = ""

    # Conversion FXXXX -> F-XXXX (ex: FGKXS -> F-GKXS)
    if candidate and REGEX_COMPACT_FR_REG.fullmatch(candidate):
        return f"F-{candidate[1:]}"

    if candidate and (REGEX_HYPHEN_REG.fullmatch(candidate) or REGEX_US_REG.fullmatch(candidate)):
        return candidate

    # Recherche dans les textes de repli (title, name, ui_variation, param.0, folder_name)
    for txt in fallback_texts + [folder_name]:
        if not txt:
            continue
        m_hyp = REGEX_HYPHEN_REG.search(txt)
        if m_hyp:
            return m_hyp.group(1).upper()
        m_fr = REGEX_COMPACT_FR_REG.search(txt)
        if m_fr:
            raw_f = m_fr.group(1).upper()
            return f"F-{raw_f[1:]}"
        m_us = REGEX_US_REG.search(txt.upper())
        if m_us:
            return m_us.group(1).upper()

    return candidate


def resolve_airline(raw_icao: str, raw_airline: str, raw_parking: str, fallback_text: str) -> Tuple[str, str]:
    """
    Détermine le couple (code_OACI, nom_compagnie) à partir des champs cfg.
    """
    for code in (raw_icao, raw_parking):
        if code:
            first_code = code.split(",")[0].strip().upper()
            if len(first_code) == 3 and first_code.isalpha():
                if first_code.lower() in AIRLINE_NAME_TO_ICAO:
                    return AIRLINE_NAME_TO_ICAO[first_code.lower()]
                return first_code, (raw_airline or first_code)

    for text in (raw_airline, fallback_text):
        if not text:
            continue
        t_low = text.strip().lower()
        if t_low in AIRLINE_NAME_TO_ICAO:
            return AIRLINE_NAME_TO_ICAO[t_low]
        for key, (icao, name) in AIRLINE_NAME_TO_ICAO.items():
            if len(key) >= 4 and key in t_low:
                return icao, name

    # Déduction par préfixe dans le nom de dossier (ex: afr-f-hepi, bel-oo-snl, swr-hb-ioo)
    fb_low = fallback_text.lower()
    for prefix in ("afr", "bel", "swr", "aal", "tra", "ccm", "uae", "sas", "tfl", "klm", "baw", "dlh"):
        if re.search(rf"\b{prefix}\b", fb_low):
            return AIRLINE_NAME_TO_ICAO[prefix]

    return "PVT", (raw_airline.strip() if raw_airline else "Opérateur Privé / Autre")


def resolve_icao_type_and_engine(
    raw_icao_type: str,
    ui_type: str,
    required_tags: str,
    engine_variant: str,
    powerplant: str,
    cfg_path: str,
    title: str,
) -> Tuple[str, str, str, str]:
    """
    Détermine (icao_type, manufacturer, engine_type, wingtip_device) pour SimBrief.
    """
    combined = f"{raw_icao_type} {ui_type} {required_tags} {cfg_path} {title}".upper()
    tags_upper = (required_tags or "").upper()

    # Détection du dispositif de saumon d'aile (SL = Sharklets, WF = Wingtip Fences)
    wingtip = "SL"
    if "WF" in tags_upper.split(",") or "_WF" in combined:
        wingtip = "WF"

    # 1. Famille Airbus A220 (BCS3 / BCS1)
    if any(k in combined for k in ("SYNAPTIC_A220", "EXT_A223", "A220-300", "BCS3", "A223")):
        return "BCS3", "Airbus", "PW1524G-3", "SL"

    # 2. Famille Airbus A350 (A359 / A35K)
    if any(k in combined for k in ("EXT_A35K", "A350-1000", "A35K")):
        return "A35K", "Airbus", "RR Trent XWB-97", "SL"
    if any(k in combined for k in ("EXT_A359", "A350-900", "A359", "INIBUILDS-AIRCRAFT-A350", "\\A350\\")):
        return "A359", "Airbus", "RR Trent XWB-84", "SL"

    # 3. Famille Airbus A321neo / A320neo (A21N / A20N)
    if any(k in combined for k in ("A21N", "A321-25", "A321-27", "A321-NEO", "A321NEO")):
        eng = engine_variant.strip() if engine_variant else "CFM LEAP-1A30"
        if "LEAP1A" in eng.upper():
            eng = "CFM LEAP-1A30"
        elif "PW" in combined:
            eng = "PW1133G-JM"
        return "A21N", "Airbus", eng, "SL"

    if any(k in combined for k in ("A20N", "A320-25", "A320-27", "A320-NEO", "A320NEO")):
        eng = "PW1127G-JM" if "PW" in combined else "CFM LEAP-1A26"
        return "A20N", "Airbus", eng, "SL"

    # 4. Famille Airbus A319 / A320 / A321 CEO (Fenix / FSLabs)
    if "A321" in combined or "FNX_321" in combined:
        eng = "IAE V2533-A5" if ("IAE" in combined or "N509AY" in combined or "N578UW" in combined or "N580UW" in combined) else "CFM56-5B3/P"
        return "A321", "Airbus", eng, wingtip

    if "A319" in combined or "FNX_319" in combined:
        eng = "IAE V2524-A5" if "IAE" in combined else "CFM56-5B5/P"
        return "A319", "Airbus", eng, wingtip

    if "A320" in combined or "FNX_320" in combined or "FNX_32X" in combined:
        eng = "IAE V2527-A5" if "IAE" in combined else "CFM56-5B4/P"
        return "A320", "Airbus", eng, wingtip

    # 5. Boeing 787-10 / 737-800 / 777-300ER
    if any(k in combined for k in ("B78X", "B787-10", "787-10")):
        return "B78X", "Boeing", "GEnx-1B76", "SL"
    if any(k in combined for k in ("B738", "737-800")):
        return "B738", "Boeing", "CFM56-7B26", "SL"
    if any(k in combined for k in ("B77W", "777-300ER")):
        return "B77W", "Boeing", "GE90-115B", "SL"

    # 6. Bombardier CRJ & Cessna Citation Longitude
    if "CRJ-900" in combined or "CRJ9" in combined:
        return "CRJ9", "Bombardier", "CF34-8C5", "SL"
    if "CRJ-700" in combined or "CRJ7" in combined or "AEROSOFT-CRJ" in combined:
        return "CRJ7", "Bombardier", "CF34-8C5B1", "SL"
    if "LONGITUDE" in combined or "C700" in combined:
        return "C700", "Cessna", "HTF7700L", "SL"

    clean_type = raw_icao_type.strip().upper()
    if clean_type in VALID_AIRLINER_BIZJET_TYPES:
        return clean_type, "Airbus/Boeing", (engine_variant or powerplant or "Standard"), wingtip

    return "", "", "", wingtip


def is_excluded_ga_or_military(title: str, ui_type: str, ui_typerole: str, cfg_path: str) -> bool:
    """
    Retourne True si l'appareil appartient à l'aviation générale (GA),
    au domaine militaire, aux avions historiques à hélices ou aux utilitaires.
    """
    check_blob = f"{title} {ui_type} {ui_typerole} {cfg_path}".lower()
    for kw in GA_AND_MILITARY_KEYWORDS:
        if kw in check_blob:
            return True
    if any(role in ui_typerole.lower() for role in ("single engine prop", "twin engine prop", "rotorcraft", "glider", "military")):
        return True
    return False


def is_generic_house_livery(title: str, folder_name: str, registration: str) -> bool:
    """
    Filtre les livrées blanches / constructeur génériques sans compagnie ni immatriculation réelle
    (ex: 'FNX_320_Fenix', 'A359_White', 'A359_ini', 'A_BCS3_SYN_HOUSE', 'White').
    """
    f_low = folder_name.lower()
    t_low = title.lower()
    if f_low in ("white", "a359_white", "a35k_white", "a359_ini", "a35k_ini", "a_bcs3_syn_house"):
        return True
    if f_low.startswith("fnx_319_fenix") or f_low.startswith("fnx_320_fenix") or f_low.startswith("fnx_321_fenix"):
        return True
    if any(w in t_low for w in ("house livery", "white livery", "aviators club", "xbox aviators", "orbit airlines", "world travel", "pacifica", "emerald harbor", "kenmore")):
        return True
    if not registration or registration.upper() in ("SN-FSL", "F-WWOW", "F-WWBZ", "F-WWCF"):
        return True
    return False


# ============================================================================
# EXTRACTEUR PRINCIPAL D'UN FICHIER AIRCRAFT.CFG OU LIVERY.CFG
# ============================================================================

def extract_airframes_from_cfg(cfg_path: str, package_name: str) -> List[ScannedAirframe]:
    """
    Extrait un ou plusieurs ScannedAirframe depuis un fichier `aircraft.cfg`
    (format classique [FLTSIM.x]) ou `livery.cfg` (format modulaire MSFS 2024).
    """
    sections = parse_cfg_sections(cfg_path)
    results: List[ScannedAirframe] = []
    now_iso = datetime.now().isoformat(timespec="seconds")
    folder_name = os.path.basename(os.path.dirname(cfg_path))
    file_name = os.path.basename(cfg_path).lower()

    general_sec = sections.get("GENERAL", {})
    selection_sec = sections.get("SELECTION", {})
    dyn_sec = sections.get("PANEL_DYNAMICPARAMETERS", {})

    # Cas 1 : Fichier `aircraft.cfg` classique avec une ou plusieurs sections [FLTSIM.x]
    fltsim_sections = [
        (sec_name, sec_data)
        for sec_name, sec_data in sections.items()
        if sec_name.startswith("FLTSIM")
    ]

    if file_name == "aircraft.cfg" and fltsim_sections:
        raw_icao_type = general_sec.get("icao_type_designator", "") or general_sec.get("atc_model", "")
        for _, fltsim in fltsim_sections:
            # Exclure le trafic IA ou conteneurs non sélectionnables par l'utilisateur
            if fltsim.get("isairtraffic", "0") == "1" or fltsim.get("isuserselectable", "1") == "0":
                continue

            title = fltsim.get("title", "") or general_sec.get("name", "") or folder_name
            ui_manufacturer = fltsim.get("ui_manufacturer", "") or general_sec.get("icao_manufacturer", "")
            ui_type = fltsim.get("ui_type", "")
            ui_variation = fltsim.get("ui_variation", "")
            ui_typerole = fltsim.get("ui_typerole", "")

            if is_excluded_ga_or_military(title, ui_type, ui_typerole, cfg_path):
                continue

            sec_icao_type = fltsim.get("icao_type_designator", "") or fltsim.get("atc_model", "") or raw_icao_type
            icao_type, manufacturer, engine_type, wingtip = resolve_icao_type_and_engine(
                raw_icao_type=sec_icao_type,
                ui_type=ui_type,
                required_tags=selection_sec.get("required_tags", ""),
                engine_variant=fltsim.get("engine_variant", ""),
                powerplant=fltsim.get("ui_powerplant_specifics", ""),
                cfg_path=cfg_path,
                title=title,
            )
            if not icao_type or icao_type not in VALID_AIRLINER_BIZJET_TYPES:
                continue

            reg = normalize_registration(
                raw_reg=fltsim.get("atc_id", ""),
                fallback_texts=[title, ui_variation],
                folder_name=folder_name,
            )
            if is_generic_house_livery(title, folder_name, reg):
                continue

            airline_icao, airline_name = resolve_airline(
                raw_icao=fltsim.get("icao_airline", ""),
                raw_airline=fltsim.get("atc_airline", ""),
                raw_parking=fltsim.get("atc_parking_codes", ""),
                fallback_text=f"{title} {ui_variation} {folder_name}",
            )

            selcal = (fltsim.get("selcal_id", "") or fltsim.get("fnx_selcal_code", "")).strip().upper()
            if selcal in ("-.-", "-", "NONE"):
                selcal = ""

            category = "Business Jet" if icao_type == "C700" else "Airliner"
            results.append(
                ScannedAirframe(
                    registration=reg,
                    airline_icao=airline_icao,
                    airline_name=airline_name,
                    icao_type=icao_type,
                    manufacturer=ui_manufacturer or manufacturer,
                    ui_type=ui_type or icao_type,
                    ui_variation=ui_variation or title,
                    title=title,
                    engine_type=engine_type,
                    wingtip_device=wingtip,
                    selcal_code=selcal,
                    msn=fltsim.get("fnx_msn", ""),
                    category=category,
                    package_name=package_name,
                    cfg_path=cfg_path,
                    scanned_at=now_iso,
                )
            )
        return results

    # Cas 2 : Fichier modulaire MSFS 2024 `livery.cfg` (Fenix BFU, iniBuilds A350, Synaptic A220...)
    if file_name == "livery.cfg":
        fltsim = sections.get("FLTSIM", {})
        name = general_sec.get("name", "") or fltsim.get("title", "") or folder_name
        required_tags = selection_sec.get("required_tags", "")
        dyn_param = dyn_sec.get("param.0", "")

        if is_excluded_ga_or_military(name, required_tags, "", cfg_path):
            return []

        icao_type, manufacturer, engine_type, wingtip = resolve_icao_type_and_engine(
            raw_icao_type="",
            ui_type=name,
            required_tags=required_tags,
            engine_variant="",
            powerplant="",
            cfg_path=cfg_path,
            title=name,
        )
        if not icao_type or icao_type not in VALID_AIRLINER_BIZJET_TYPES:
            return []

        reg = normalize_registration(
            raw_reg=fltsim.get("atc_id", ""),
            fallback_texts=[name, fltsim.get("ui_variation", ""), dyn_param],
            folder_name=folder_name,
        )
        if is_generic_house_livery(name, folder_name, reg):
            return []

        airline_icao, airline_name = resolve_airline(
            raw_icao=fltsim.get("icao_airline", ""),
            raw_airline=fltsim.get("atc_airline", ""),
            raw_parking=fltsim.get("atc_parking_codes", ""),
            fallback_text=f"{name} {dyn_param} {folder_name} {package_name}",
        )

        selcal = fltsim.get("fnx_selcal_code", "").strip().upper()
        if selcal in ("-.-", "-", "NONE"):
            selcal = ""

        category = "Business Jet" if icao_type == "C700" else "Airliner"
        results.append(
            ScannedAirframe(
                registration=reg,
                airline_icao=airline_icao,
                airline_name=airline_name,
                icao_type=icao_type,
                manufacturer=manufacturer,
                ui_type=f"{manufacturer} {icao_type}",
                ui_variation=name,
                title=name,
                engine_type=engine_type,
                wingtip_device=wingtip,
                selcal_code=selcal,
                msn=fltsim.get("fnx_msn", ""),
                category=category,
                package_name=package_name,
                cfg_path=cfg_path,
                scanned_at=now_iso,
            )
        )

    return results


# ============================================================================
# SCANNEUR RÉCURSIF DE FLOTTE MSFS 2024
# ============================================================================

class MSFS2024FleetScanner:
    """
    Scanne les répertoires MSFS 2024 (`Community`, `Community2024`, `Official`)
    et retourne la flotte d'avions de ligne et jets d'affaires dédoublonnée.
    """

    def __init__(self, target_directories: Optional[List[str]] = None):
        self.target_directories = target_directories or detect_msfs_package_directories()

    def scan_all(self) -> List[ScannedAirframe]:
        dedup_map: Dict[Tuple[str, str], ScannedAirframe] = {}

        for root_dir in self.target_directories:
            if not os.path.isdir(root_dir):
                continue

            for current_root, dirs, files in os.walk(root_dir):
                # Élagage rapide des sous-répertoires non pertinents ou de trafic IA
                dirs[:] = [
                    d for d in dirs
                    if d.lower() not in EXCLUDED_SUBDIRS
                    and not any(pat in d.lower() for pat in EXCLUDED_DIR_PATTERNS)
                ]

                for fname in files:
                    f_low = fname.lower()
                    if f_low not in ("aircraft.cfg", "livery.cfg"):
                        continue

                    full_path = os.path.join(current_root, fname)
                    rel_parts = os.path.relpath(full_path, root_dir).split(os.sep)
                    pkg_name = rel_parts[0] if rel_parts else os.path.basename(root_dir)

                    if any(pat in pkg_name.lower() for pat in EXCLUDED_DIR_PATTERNS):
                        continue

                    extracted = extract_airframes_from_cfg(full_path, pkg_name)
                    for item in extracted:
                        key = (item.registration, item.icao_type)
                        existing = dedup_map.get(key)
                        if existing is None:
                            dedup_map[key] = item
                        else:
                            # Conserver l'entrée la plus riche (SELCAL ou MSN renseigné)
                            if (item.selcal_code and not existing.selcal_code) or (item.msn and not existing.msn):
                                dedup_map[key] = item

        # Tri par Compagnie OACI, puis Type OACI, puis Immatriculation
        return sorted(
            dedup_map.values(),
            key=lambda x: (x.airline_icao, x.icao_type, x.registration),
        )
