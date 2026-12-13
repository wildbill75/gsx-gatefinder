"""
database.py - SQLite Relational Data Layer & 1:1 SimBrief Airframe Profile Model
================================================================================
Manages the local SQLite database (`airframes_studio.db`), initializes it from
`schema.sql`, synchronizes the scanned MSFS 2024 fleet, and computes all fields
required for the exact 6-card SimBrief "Saved Airframes" layout:
1. Airframe Info
2. Airframe Weights
3. Airframe Equipment
4. Airframe Fuel Planning
5. Airframe Text Entries
6. Airframe Performance
"""

from __future__ import annotations
import os
import sys
import sqlite3
import hashlib
import urllib.parse
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from scanner import ScannedAirframe


def get_app_dir() -> str:
    """Returns the persistent directory alongside the .exe or script."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_path(filename: str) -> str:
    """Returns the path to a bundled resource (PyInstaller _MEIPASS compatible)."""
    local_candidate = os.path.join(get_app_dir(), filename)
    if os.path.exists(local_candidate):
        return local_candidate
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = os.path.join(meipass, filename)
        if os.path.exists(bundled):
            return bundled
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)


# Default SimBrief OFP Layouts per Airline ICAO
AIRLINE_OFP_LAYOUTS: Dict[str, str] = {
    "AFR": "AFR '17",
    "AAL": "AAL",
    "BAW": "BAW",
    "DLH": "DLH",
    "UAE": "UAE",
    "KLM": "KLM",
    "RYR": "RYR",
    "EZY": "EZY",
    "UAL": "UAL",
}

# Performance & Equipment defaults per ICAO Aircraft Type
TYPE_SIMBRIEF_PERF: Dict[str, Dict[str, str]] = {
    "BCS3": {
        "perf_code": "C (Vref 121-140 kts)",
        "wtc": "M (Medium)",
        "etops_thresh": "60 minutes",
        "etops_cert": "Auto",
        "max_div": "400",
        "min_rwy": "6000",
        "climb": "250/290/78",
        "descent": "78/290/250",
        "thrust": "23300",
        "flat_rating": "30°C",
        "addon_name": "SYNAPTIC A220",
    },
    "A319": {
        "perf_code": "C (Vref 121-140 kts)",
        "wtc": "M (Medium)",
        "etops_thresh": "60 minutes",
        "etops_cert": "Auto",
        "max_div": "400",
        "min_rwy": "6500",
        "climb": "250/300/78",
        "descent": "78/300/250",
        "thrust": "23500",
        "flat_rating": "30°C",
        "addon_name": "FENIX A319",
    },
    "A320": {
        "perf_code": "C (Vref 121-140 kts)",
        "wtc": "M (Medium)",
        "etops_thresh": "60 minutes",
        "etops_cert": "Auto",
        "max_div": "400",
        "min_rwy": "7000",
        "climb": "250/300/78",
        "descent": "78/300/250",
        "thrust": "27000",
        "flat_rating": "43°C",
        "addon_name": "FENIX A320",
    },
    "A20N": {
        "perf_code": "C (Vref 121-140 kts)",
        "wtc": "M (Medium)",
        "etops_thresh": "60 minutes",
        "etops_cert": "Auto",
        "max_div": "400",
        "min_rwy": "7000",
        "climb": "250/300/78",
        "descent": "78/300/250",
        "thrust": "27120",
        "flat_rating": "45°C",
        "addon_name": "AIRBUS A320NEO",
    },
    "A321": {
        "perf_code": "D (Vref 141-165 kts)",
        "wtc": "M (Medium)",
        "etops_thresh": "60 minutes",
        "etops_cert": "Auto",
        "max_div": "400",
        "min_rwy": "7500",
        "climb": "250/300/78",
        "descent": "78/300/250",
        "thrust": "33000",
        "flat_rating": "30°C",
        "addon_name": "FENIX A321",
    },
    "A21N": {
        "perf_code": "D (Vref 141-165 kts)",
        "wtc": "M (Medium)",
        "etops_thresh": "60 minutes",
        "etops_cert": "180 minutes",
        "max_div": "420",
        "min_rwy": "7500",
        "climb": "250/300/78",
        "descent": "78/300/250",
        "thrust": "32160",
        "flat_rating": "45°C",
        "addon_name": "FSLABS A321NEO",
    },
    "A359": {
        "perf_code": "C (Vref 121-140 kts)",
        "wtc": "H (Heavy)",
        "etops_thresh": "60 minutes",
        "etops_cert": "180 minutes",
        "max_div": "480",
        "min_rwy": "8500",
        "climb": "250/310/84",
        "descent": "84/310/250",
        "thrust": "84200",
        "flat_rating": "30°C",
        "addon_name": "INIBUILDS A350-900",
    },
    "B78X": {
        "perf_code": "D (Vref 141-165 kts)",
        "wtc": "H (Heavy)",
        "etops_thresh": "60 minutes",
        "etops_cert": "180 minutes",
        "max_div": "480",
        "min_rwy": "8500",
        "climb": "250/310/85",
        "descent": "85/310/250",
        "thrust": "76100",
        "flat_rating": "30°C",
        "addon_name": "BOEING 787-10",
    },
}


@dataclass
class SimBriefAirframeProfile:
    """
    1:1 SimBrief Airframe Profile model containing every field of the 6 SimBrief
    Saved Airframe panels (Info, Weights, Equipment, Fuel Planning, Text, Performance).
    """
    # --- 1. Airframe Info ---
    registration: str
    fin_number: str
    selcal_code: str
    hex_code: str
    msn: str
    airline_icao: str
    airline_iata: str
    airline_name: str
    callsign: str
    icao_type: str
    manufacturer: str
    model_name: str
    category: str
    engine_type: str
    wingtip_device: str
    airframe_name_comment: str

    # --- 2. Airframe Weights & Cabin ---
    config_id: str
    cabin_layout_code: str
    cabin_description: str
    first_seats: int
    business_seats: int
    premium_seats: int
    economy_seats: int
    max_pax: int
    standard_pax_weight_kg: int
    standard_bag_weight_kg: int
    total_pax_bag_weight_kg: int
    oew_kg: int
    mzfw_kg: int
    mtow_kg: int
    mlw_kg: int
    max_fuel_kg: int
    max_cargo_kg: int
    max_payload_kg: int

    # --- 3. Equipment, Fuel Planning & Performance ---
    fuel_factor: str
    contingency_rule: str
    reserve_rule: str
    ceiling_ft: int
    equipment_code: str
    pbn_capability: str

    # --- 4. MSFS 2024 Scan Metadata ---
    is_curated: bool
    is_installed: bool
    msfs_title: str
    msfs_package: str
    msfs_cfg_path: str
    last_scanned_at: str

    # ------------------------------------------------------------------------
    # Computed SimBrief 1:1 Specific Field Helpers
    # ------------------------------------------------------------------------

    @property
    def selcal_compact(self) -> str:
        """Returns 4-letter SELCAL without hyphen as displayed in SimBrief (e.g. 'BJGQ')."""
        s = (self.selcal_code or "").replace("-", "").strip().upper()
        return s if s else "----"

    @property
    def ofp_layout(self) -> str:
        return AIRLINE_OFP_LAYOUTS.get(self.airline_icao, "LIDO")

    @property
    def simbrief_aircraft_name(self) -> str:
        perf = TYPE_SIMBRIEF_PERF.get(self.icao_type, {})
        if "addon_name" in perf:
            return perf["addon_name"]
        return f"{self.manufacturer.upper()} {self.icao_type}"

    @property
    def simbrief_comments_field(self) -> str:
        wt_tag = "WTF" if self.wingtip_device == "WF" else "SL"
        base = f"{self.engine_type} - {wt_tag} - {self.cabin_layout_code}"
        if self.airframe_name_comment and "Détecté" not in self.airframe_name_comment:
            return f"{base} ({self.airframe_name_comment})"
        return base

    @property
    def performance_code(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("perf_code", "C (Vref 121-140 kts)")

    @property
    def weight_category(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("wtc", "M (Medium)")

    @property
    def etops_threshold(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("etops_thresh", "60 minutes")

    @property
    def etops_certification(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("etops_cert", "Auto")

    @property
    def max_div_nm(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("max_div", "400")

    @property
    def min_rwy_ft(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("min_rwy", "7000")

    @property
    def icao_equipment_only(self) -> str:
        if "/" in self.equipment_code:
            return self.equipment_code.split("/", 1)[0]
        return self.equipment_code

    @property
    def transponder_only(self) -> str:
        if "/" in self.equipment_code:
            return self.equipment_code.split("/", 1)[1]
        return "LB1"

    @property
    def climb_profile(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("climb", "250/300/78")

    @property
    def descent_profile(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("descent", "78/300/250")

    @property
    def takeoff_thrust_lbf(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("thrust", "27000")

    @property
    def flat_rating_c(self) -> str:
        return TYPE_SIMBRIEF_PERF.get(self.icao_type, {}).get("flat_rating", "43°C")

    @property
    def dispatcher_remarks(self) -> str:
        return (
            f"OPR/{self.airline_icao} REG/{self.registration} FIN/{self.fin_number} "
            f"SEL/{self.selcal_compact} MSN/{self.msn} CABIN/{self.cabin_layout_code} ({self.max_pax} PAX) "
            f"MAX PAYLOAD/{self.max_payload_kg} KG"
        )

    def to_simbrief_dict(self) -> Dict[str, Any]:
        """Returns a dictionary structured in the exact SimBrief 6-card order."""
        return {
            "Airframe Info": {
                "Base Type": self.icao_type,
                "ICAO Code": self.icao_type,
                "Civil Registration": self.registration,
                "Fin Number": self.fin_number,
                "SELCAL Code": self.selcal_compact,
                "Mode-S Code": self.hex_code,
                "OFP Layout": self.ofp_layout,
                "Flight Rules": "IFR",
                "Type of Flight": "Scheduled",
                "Plan Units": "Kilograms",
                "Max Div (NM)": int(self.max_div_nm),
                "Min Rwy (FT)": int(self.min_rwy_ft),
                "Aircraft Name": self.simbrief_aircraft_name,
                "Engine Type": self.engine_type,
                "Comments": self.simbrief_comments_field,
            },
            "Airframe Weights": {
                "Weight Units": "Kilograms",
                "Max Passengers": self.max_pax,
                "Passenger Weight (KG)": self.standard_pax_weight_kg,
                "Baggage Weight (KG)": self.standard_bag_weight_kg,
                "Empty Weight (KG)": self.oew_kg,
                "Max Zero Fuel Weight (KG)": self.mzfw_kg,
                "Max Takeoff Weight (KG)": self.mtow_kg,
                "Max Landing Weight (KG)": self.mlw_kg,
                "Max Fuel Capacity (KG)": self.max_fuel_kg,
                "Max Cargo Weight (KG)": self.max_cargo_kg,
                "Default Freight Mode": "Default (None)",
                "Calculated Max Payload (KG)": self.max_payload_kg,
            },
            "Airframe Equipment": {
                "Performance Code": self.performance_code,
                "Weight Category": self.weight_category,
                "ETOPS Threshold": self.etops_threshold,
                "ETOPS Certification": self.etops_certification,
                "ICAO Equipment": self.icao_equipment_only,
                "Transponder": self.transponder_only,
                "PBN Capability": self.pbn_capability,
                "Extra FPL Info (Item 18)": "DAT/V RMK/SIMBRIEF",
            },
            "Airframe Fuel Planning": {
                "Contingency Fuel": self.contingency_rule,
                "Reserve Fuel": self.reserve_rule,
                "Taxi Fuel (KG)": "AUTO",
                "Block Fuel (KG)": "AUTO",
                "Arrival Fuel (KG)": "AUTO",
                "MEL Fuel (KG)": 0,
                "ATC Fuel (KG)": 0,
                "WXX Fuel (KG)": 0,
                "EXTRA (KG)": 0,
                "Tankering (KG)": 0,
            },
            "Airframe Text Entries": {
                "Dispatcher Remarks": self.dispatcher_remarks,
            },
            "Airframe Performance": {
                "Fuel Factor": self.fuel_factor,
                "Cruise Level Offset": "P0000",
                "Service Ceiling (Feet)": self.ceiling_ft,
                "Default Cruise Profile": "CI / Auto",
                "Default Climb Profile": self.climb_profile,
                "Default Descent Profile": self.descent_profile,
                "Takeoff Thrust (LBF)": int(self.takeoff_thrust_lbf),
                "T/O Thrust Flat Rating": self.flat_rating_c,
            },
        }

    def build_simbrief_dispatch_url(self) -> str:
        """Builds a direct pre-filled SimBrief Dispatch URL for this airframe."""
        params = {
            "airline": self.airline_icao,
            "type": self.icao_type,
            "reg": self.registration,
            "fin": self.fin_number,
            "selcal": self.selcal_compact,
            "hexcode": self.hex_code,
            "fuelfactor": self.fuel_factor,
            "units": "KGS",
            "oew": str(self.oew_kg),
            "mzfw": str(self.mzfw_kg),
            "mtow": str(self.mtow_kg),
            "mlw": str(self.mlw_kg),
            "maxfuel": str(self.max_fuel_kg),
            "maxpax": str(self.max_pax),
            "paxwgt": str(self.standard_pax_weight_kg),
            "bagwgt": str(self.standard_bag_weight_kg),
        }
        return "https://dispatch.simbrief.com/options/custom?" + urllib.parse.urlencode(params)


def compute_fallback_hex(registration: str) -> str:
    reg = registration.upper().strip()
    prefix_ranges = {
        "F-": 0x390000,
        "PH-": 0x484000,
        "HB-": 0x4B1000,
        "OO-": 0x44C000,
        "D-": 0x3C4000,
        "G-": 0x400000,
        "SE-": 0x4AA000,
        "A6-": 0x896000,
        "N": 0xA00000,
    }
    base = 0x390000
    for pref, addr in prefix_ranges.items():
        if reg.startswith(pref):
            base = addr
            break
    digest = int(hashlib.md5(reg.encode("utf-8")).hexdigest()[:4], 16)
    return f"{(base + (digest & 0x3FFF)):06X}"


def compute_fallback_fin(registration: str) -> str:
    clean = registration.replace("-", "").strip().upper()
    return clean[-3:] if len(clean) >= 3 else clean


class AirframeDatabase:
    """SQLite Manager for Airframe Profile Studio."""

    def __init__(self, db_path: Optional[str] = None, schema_path: Optional[str] = None):
        self.db_path = db_path or os.path.join(get_app_dir(), "airframes_studio.db")
        self.schema_path = schema_path or get_resource_path("schema.sql")
        self.init_database()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_database(self) -> None:
        if not os.path.isfile(self.schema_path):
            raise FileNotFoundError(f"SQL schema file not found: {self.schema_path}")
        with open(self.schema_path, "r", encoding="utf-8") as f:
            sql_script = f.read()
        with self._connect() as conn:
            conn.executescript(sql_script)
            conn.commit()

    def sync_scanned_fleet(self, scanned_list: List[ScannedAirframe]) -> Dict[str, int]:
        stats = {"total_scanned": len(scanned_list), "matched_curated": 0, "newly_registered": 0}

        with self._connect() as conn:
            conn.execute("UPDATE airframes SET is_installed = 0;")

            for item in scanned_list:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO airlines (icao, name, default_fuel_factor, standard_pax_weight_kg, standard_bag_weight_kg)
                    VALUES (?, ?, 'P01', 84, 16);
                    """,
                    (item.airline_icao, item.airline_name),
                )

                conn.execute(
                    """
                    INSERT OR IGNORE INTO aircraft_types (
                        icao_type, manufacturer, model_name, category, default_engines,
                        default_empty_weight_kg, default_mzfw_kg, default_mtow_kg, default_mlw_kg, max_fuel_kg
                    ) VALUES (?, ?, ?, ?, ?, 42500, 62500, 77000, 66000, 19000);
                    """,
                    (
                        item.icao_type,
                        item.manufacturer or "Airbus/Boeing",
                        item.ui_type or item.icao_type,
                        item.category,
                        item.engine_type or "Standard",
                    ),
                )

                row = conn.execute(
                    "SELECT registration, is_curated, selcal_code, msn FROM airframes WHERE registration = ?;",
                    (item.registration,),
                ).fetchone()

                if row is not None:
                    new_selcal = row["selcal_code"] or item.selcal_code
                    new_msn = row["msn"] or item.msn
                    conn.execute(
                        """
                        UPDATE airframes
                        SET is_installed = 1,
                            msfs_title = ?,
                            msfs_package = ?,
                            msfs_cfg_path = ?,
                            last_scanned_at = ?,
                            selcal_code = ?,
                            msn = ?
                        WHERE registration = ?;
                        """,
                        (
                            item.title,
                            item.package_name,
                            item.cfg_path,
                            item.scanned_at,
                            new_selcal,
                            new_msn,
                            item.registration,
                        ),
                    )
                    if row["is_curated"]:
                        stats["matched_curated"] += 1
                else:
                    cfg_row = conn.execute(
                        """
                        SELECT config_id FROM cabin_configs
                        WHERE airline_icao = ? AND icao_type = ?
                        LIMIT 1;
                        """,
                        (item.airline_icao, item.icao_type),
                    ).fetchone()
                    if cfg_row is None:
                        cfg_row = conn.execute(
                            "SELECT config_id FROM cabin_configs WHERE icao_type = ? LIMIT 1;",
                            (item.icao_type,),
                        ).fetchone()

                    config_id = cfg_row["config_id"] if cfg_row else None
                    fin_num = compute_fallback_fin(item.registration)
                    hex_code = compute_fallback_hex(item.registration)

                    conn.execute(
                        """
                        INSERT INTO airframes (
                            registration, airline_icao, icao_type, config_id,
                            fin_number, selcal_code, hex_code, msn,
                            engine_type, wingtip_device, airframe_name_comment,
                            is_curated, is_installed, msfs_title, msfs_package, msfs_cfg_path, last_scanned_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?, ?, ?);
                        """,
                        (
                            item.registration,
                            item.airline_icao,
                            item.icao_type,
                            config_id,
                            fin_num,
                            item.selcal_code,
                            hex_code,
                            item.msn,
                            item.engine_type,
                            item.wingtip_device,
                            "Auto-detected from MSFS 2024",
                            item.title,
                            item.package_name,
                            item.cfg_path,
                            item.scanned_at,
                        ),
                    )
                    stats["newly_registered"] += 1

            conn.commit()
        return stats

    def get_all_profiles(
        self,
        installed_only: bool = False,
        airline_filter: str = "",
        type_filter: str = "",
        search_query: str = "",
    ) -> List[SimBriefAirframeProfile]:
        query = """
        SELECT
            af.registration,
            af.fin_number,
            af.selcal_code,
            af.hex_code,
            af.msn,
            af.airline_icao,
            al.iata              AS airline_iata,
            al.name              AS airline_name,
            al.callsign          AS callsign,
            al.default_fuel_factor,
            al.standard_pax_weight_kg,
            al.standard_bag_weight_kg,
            al.contingency_rule,
            al.reserve_rule,
            af.icao_type,
            at.manufacturer,
            at.model_name,
            at.category,
            COALESCE(NULLIF(af.engine_type, ''), at.default_engines) AS effective_engine,
            af.wingtip_device,
            af.airframe_name_comment,
            COALESCE(af.config_id, '')           AS config_id,
            COALESCE(cc.layout_code, 'STD')      AS cabin_layout_code,
            COALESCE(cc.cabin_description, 'Standard Cabin Layout') AS cabin_description,
            COALESCE(cc.first_seats, 0)          AS first_seats,
            COALESCE(cc.business_seats, 0)       AS business_seats,
            COALESCE(cc.premium_seats, 0)        AS premium_seats,
            COALESCE(cc.economy_seats, 180)      AS economy_seats,
            COALESCE(cc.max_pax, 180)            AS max_pax,
            COALESCE(af.custom_oew_kg, cc.adjusted_oew_kg, at.default_empty_weight_kg) AS effective_oew_kg,
            COALESCE(af.custom_mzfw_kg, at.default_mzfw_kg) AS effective_mzfw_kg,
            COALESCE(af.custom_mtow_kg, at.default_mtow_kg) AS effective_mtow_kg,
            COALESCE(af.custom_mlw_kg, at.default_mlw_kg)   AS effective_mlw_kg,
            at.max_fuel_kg,
            at.max_cargo_kg,
            at.ceiling_ft,
            at.equipment_code,
            at.pbn_capability,
            COALESCE(NULLIF(af.fuel_factor_override, ''), al.default_fuel_factor) AS effective_fuel_factor,
            af.is_curated,
            af.is_installed,
            af.msfs_title,
            af.msfs_package,
            af.msfs_cfg_path,
            COALESCE(af.last_scanned_at, '')     AS last_scanned_at
        FROM airframes af
        JOIN airlines al       ON af.airline_icao = al.icao
        JOIN aircraft_types at ON af.icao_type = at.icao_type
        LEFT JOIN cabin_configs cc ON af.config_id = cc.config_id
        WHERE 1=1
        """
        params: List[Any] = []

        if installed_only:
            query += " AND af.is_installed = 1"
        if airline_filter and airline_filter not in ("ALL", "TOUTES"):
            query += " AND af.airline_icao = ?"
            params.append(airline_filter)
        if type_filter and type_filter not in ("ALL", "TOUS"):
            query += " AND af.icao_type = ?"
            params.append(type_filter)
        if search_query:
            q_like = f"%{search_query.strip()}%"
            query += """ AND (
                af.registration LIKE ? OR
                af.fin_number LIKE ? OR
                af.selcal_code LIKE ? OR
                al.name LIKE ? OR
                af.airline_icao LIKE ? OR
                af.icao_type LIKE ? OR
                af.airframe_name_comment LIKE ?
            )"""
            params.extend([q_like] * 7)

        query += " ORDER BY af.is_installed DESC, af.airline_icao ASC, af.icao_type ASC, af.registration ASC;"

        profiles: List[SimBriefAirframeProfile] = []
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            for r in rows:
                oew = int(r["effective_oew_kg"])
                mzfw = int(r["effective_mzfw_kg"])
                max_payload = max(0, mzfw - oew)
                pax_w = int(r["standard_pax_weight_kg"])
                bag_w = int(r["standard_bag_weight_kg"])
                hex_c = r["hex_code"] or compute_fallback_hex(r["registration"])
                fin_c = r["fin_number"] or compute_fallback_fin(r["registration"])

                profiles.append(
                    SimBriefAirframeProfile(
                        registration=r["registration"],
                        fin_number=fin_c,
                        selcal_code=r["selcal_code"] or "----",
                        hex_code=hex_c,
                        msn=r["msn"] or "-",
                        airline_icao=r["airline_icao"],
                        airline_iata=r["airline_iata"],
                        airline_name=r["airline_name"],
                        callsign=r["callsign"],
                        icao_type=r["icao_type"],
                        manufacturer=r["manufacturer"],
                        model_name=r["model_name"],
                        category=r["category"],
                        engine_type=r["effective_engine"],
                        wingtip_device=r["wingtip_device"],
                        airframe_name_comment=r["airframe_name_comment"],
                        config_id=r["config_id"],
                        cabin_layout_code=r["cabin_layout_code"],
                        cabin_description=r["cabin_description"],
                        first_seats=int(r["first_seats"]),
                        business_seats=int(r["business_seats"]),
                        premium_seats=int(r["premium_seats"]),
                        economy_seats=int(r["economy_seats"]),
                        max_pax=int(r["max_pax"]),
                        standard_pax_weight_kg=pax_w,
                        standard_bag_weight_kg=bag_w,
                        total_pax_bag_weight_kg=pax_w + bag_w,
                        oew_kg=oew,
                        mzfw_kg=mzfw,
                        mtow_kg=int(r["effective_mtow_kg"]),
                        mlw_kg=int(r["effective_mlw_kg"]),
                        max_fuel_kg=int(r["max_fuel_kg"]),
                        max_cargo_kg=int(r["max_cargo_kg"]),
                        max_payload_kg=max_payload,
                        fuel_factor=r["effective_fuel_factor"],
                        contingency_rule=r["contingency_rule"],
                        reserve_rule=r["reserve_rule"],
                        ceiling_ft=int(r["ceiling_ft"]),
                        equipment_code=r["equipment_code"],
                        pbn_capability=r["pbn_capability"],
                        is_curated=bool(r["is_curated"]),
                        is_installed=bool(r["is_installed"]),
                        msfs_title=r["msfs_title"],
                        msfs_package=r["msfs_package"],
                        msfs_cfg_path=r["msfs_cfg_path"],
                        last_scanned_at=r["last_scanned_at"],
                    )
                )
        return profiles

    def update_airframe_profile(
        self,
        original_registration: str,
        new_registration: str,
        fin_number: str,
        selcal_code: str,
        hex_code: str,
        msn: str,
        engine_type: str,
        fuel_factor: str,
        cabin_layout_code: str,
        max_pax: int,
        oew_kg: int,
        mzfw_kg: int,
        mtow_kg: int,
        mlw_kg: int,
        comment: str,
        airline_icao: Optional[str] = None,
        icao_type: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT airline_icao, icao_type, config_id FROM airframes WHERE registration = ?;",
                (original_registration,),
            ).fetchone()

            eff_airline = (airline_icao or (row["airline_icao"] if row else "AFR")).strip().upper()
            eff_type = (icao_type or (row["icao_type"] if row else "A320")).strip().upper()

            conn.execute(
                "INSERT OR IGNORE INTO airlines (icao, name) VALUES (?, ?);",
                (eff_airline, eff_airline),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO aircraft_types (
                    icao_type, manufacturer, model_name, category, default_engines,
                    default_empty_weight_kg, default_mzfw_kg, default_mtow_kg, default_mlw_kg, max_fuel_kg
                ) VALUES (?, 'Airbus/Boeing', ?, 'Airliner', ?, ?, ?, ?, ?, 20000);
                """,
                (eff_type, eff_type, engine_type.strip(), int(oew_kg), int(mzfw_kg), int(mtow_kg), int(mlw_kg)),
            )

            custom_cfg_id = f"{eff_airline}_{eff_type}_{cabin_layout_code.strip().upper()}"
            conn.execute(
                """
                INSERT INTO cabin_configs (config_id, airline_icao, icao_type, layout_code, max_pax, adjusted_oew_kg, cabin_description)
                VALUES (?, ?, ?, ?, ?, ?, 'Custom User Cabin Layout')
                ON CONFLICT(config_id) DO UPDATE SET
                    layout_code = excluded.layout_code,
                    max_pax = excluded.max_pax,
                    adjusted_oew_kg = excluded.adjusted_oew_kg;
                """,
                (custom_cfg_id, eff_airline, eff_type, cabin_layout_code.strip().upper(), int(max_pax), int(oew_kg)),
            )

            if row is not None:
                conn.execute(
                    """
                    UPDATE airframes
                    SET registration = ?,
                        airline_icao = ?,
                        icao_type = ?,
                        config_id = ?,
                        fin_number = ?,
                        selcal_code = ?,
                        hex_code = ?,
                        msn = ?,
                        engine_type = ?,
                        fuel_factor_override = ?,
                        custom_oew_kg = ?,
                        custom_mzfw_kg = ?,
                        custom_mtow_kg = ?,
                        custom_mlw_kg = ?,
                        airframe_name_comment = ?,
                        is_curated = 1
                    WHERE registration = ?;
                    """,
                    (
                        new_registration.strip().upper(),
                        eff_airline,
                        eff_type,
                        custom_cfg_id,
                        fin_number.strip().upper(),
                        selcal_code.strip().upper(),
                        hex_code.strip().upper(),
                        msn.strip(),
                        engine_type.strip(),
                        fuel_factor.strip().upper(),
                        int(oew_kg),
                        int(mzfw_kg),
                        int(mtow_kg),
                        int(mlw_kg),
                        comment.strip(),
                        original_registration,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO airframes (
                        registration, airline_icao, icao_type, config_id,
                        fin_number, selcal_code, hex_code, msn, engine_type,
                        fuel_factor_override, custom_oew_kg, custom_mzfw_kg, custom_mtow_kg, custom_mlw_kg,
                        airframe_name_comment, is_curated, is_installed
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1);
                    """,
                    (
                        new_registration.strip().upper(),
                        eff_airline,
                        eff_type,
                        custom_cfg_id,
                        fin_number.strip().upper(),
                        selcal_code.strip().upper(),
                        hex_code.strip().upper() or compute_fallback_hex(new_registration),
                        msn.strip(),
                        engine_type.strip(),
                        fuel_factor.strip().upper(),
                        int(oew_kg),
                        int(mzfw_kg),
                        int(mtow_kg),
                        int(mlw_kg),
                        comment.strip(),
                    ),
                )
            conn.commit()

    def get_distinct_airlines_and_types(self) -> Dict[str, List[str]]:
        with self._connect() as conn:
            airlines = [
                r[0] for r in conn.execute("SELECT DISTINCT airline_icao FROM airframes ORDER BY airline_icao;").fetchall()
            ]
            types = [
                r[0] for r in conn.execute("SELECT DISTINCT icao_type FROM airframes ORDER BY icao_type;").fetchall()
            ]
        return {"airlines": airlines, "types": types}
