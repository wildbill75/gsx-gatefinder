"""
main.py - Main Entry Point for Airframe Profile Studio (MSFS 2024 / SimBrief 1:1)
=================================================================================
Launches the Windows GUI (CustomTkinter) by default, or runs a command-line fleet
scan and report via `--scan-only`.
"""

from __future__ import annotations
import argparse
import json
import os
import sys

# Safeguard stdout/stderr in Windows GUI executables compiled with console=False
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
elif hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
elif hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from scanner import MSFS2024FleetScanner, detect_msfs_package_directories
from database import AirframeDatabase


def run_cli_scan(export_json_path: str = "") -> int:
    print("=" * 88)
    print(" AIRFRAME PROFILE STUDIO (MSFS 2024 / SimBrief 1:1) - LOCAL FLEET DIAGNOSTIC")
    print("=" * 88)

    dirs = detect_msfs_package_directories()
    print(f"[*] Detected MSFS 2024 Package Directories ({len(dirs)}):")
    for d in dirs:
        print(f"    - {d}")

    scanner = MSFS2024FleetScanner(dirs)
    scanned = scanner.scan_all()

    db = AirframeDatabase()
    stats = db.sync_scanned_fleet(scanned)

    print(
        f"\n[+] Scan Summary: {stats['total_scanned']} airliners detected | "
        f"{stats['matched_curated']} verified 1:1 profiles | "
        f"{stats['newly_registered']} newly added."
    )
    print("-" * 88)
    print(f"{'REG':<9} {'FIN':<6} {'OPR':<5} {'ICAO':<6} {'ENGINE TYPE':<17} {'CABIN (PAX)':<16} {'SELCAL':<8} {'MZFW / PAYLOAD'}")
    print("-" * 88)

    profiles = db.get_all_profiles(installed_only=True)
    for p in profiles:
        cab = f"{p.cabin_layout_code} ({p.max_pax}p)"
        w_str = f"{p.mzfw_kg} kg (Pay: {p.max_payload_kg} kg)"
        print(
            f"{p.registration:<9} {p.fin_number:<6} {p.airline_icao:<5} {p.icao_type:<6} "
            f"{p.engine_type:<17} {cab:<16} {p.selcal_compact:<8} {w_str}"
        )
    print("-" * 88)

    if export_json_path:
        payload = [p.to_simbrief_dict() for p in profiles]
        with open(export_json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        print(f"[+] Exported 1:1 SimBrief JSON to: {export_json_path}")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Airframe Profile Studio — MSFS 2024 & SimBrief 1:1 Saved Airframe Manager"
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Run the MSFS 2024 fleet scan and print the 1:1 SimBrief summary table without opening the GUI.",
    )
    parser.add_argument(
        "--export-json",
        type=str,
        default="",
        help="Path to a JSON file to export all detected 1:1 SimBrief airframe profiles.",
    )
    args = parser.parse_args()

    if args.scan_only:
        return run_cli_scan(export_json_path=args.export_json)

    from ui import AirframeStudioApp

    db = AirframeDatabase()
    app = AirframeStudioApp(db)
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
