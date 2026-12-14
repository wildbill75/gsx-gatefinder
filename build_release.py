"""Compile GateFinder and collect the release in GateFinder_V<version>/:
the portable application (GateFinder.exe and its files) and the classic installer,
plus GateFinder_V<version>.zip, the archive to upload to flightsim.to.

    python build_release.py [--seed-zip <previous release zip>]

--seed-zip takes the airline logos and the offline taxi chart cache from an earlier release.
Without it, the application simply downloads them on demand."""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
COMPANION_FILES = [
    "README.md", "USER_MANUAL.md", "CHANGELOG.md", "Enable_MSFS_Network.bat", "Uninstall_GateFinder.bat",
    "airlines_terminals.json", "default_airports_db.bin", "icon.ico",
]


def read_version():
    with open(os.path.join(ROOT, "src", "legal_and_diagnostics.py"), encoding="utf-8") as f:
        return re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', f.read(), re.M).group(1)


def find_iscc():
    bases = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
             os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")]
    for base in bases:
        path = os.path.join(base, "Inno Setup 6", "ISCC.exe")
        if base and os.path.isfile(path):
            return path
    found = shutil.which("iscc")
    if not found:
        sys.exit("Inno Setup 6 introuvable (ISCC.exe).")
    return found


def sync_panel_layout():
    """MSFS checks every panel file against the sizes listed in layout.json (and their total in manifest.json)."""
    panel = os.path.join(ROOT, "MSFS_Package", "gatefinder-ingame-panel")
    layout_path = os.path.join(panel, "layout.json")
    with open(layout_path, "rb") as f:
        raw = f.read().decode("utf-8")
    changed, total = [], 0
    for entry in json.loads(raw)["content"]:
        file_path = os.path.join(panel, entry["path"])
        size = os.path.getsize(file_path)
        total += size
        if size != entry["size"]:
            date = int(os.path.getmtime(file_path) * 10_000_000) + 116444736000000000
            # edit only this entry's numbers so the rest of the file keeps its exact formatting
            block = re.search(r'\{[^{}]*"path"\s*:\s*"%s"[^{}]*\}' % re.escape(entry["path"]), raw)
            new = re.sub(r'("size"\s*:\s*)\d+', r"\g<1>%d" % size, block.group(0))
            new = re.sub(r'("date"\s*:\s*)\d+', r"\g<1>%d" % date, new)
            raw = raw[:block.start()] + new + raw[block.end():]
            changed.append(entry["path"])
    if not changed:
        return
    with open(layout_path, "wb") as f:
        f.write(raw.encode("utf-8"))
    manifest_path = os.path.join(panel, "manifest.json")
    with open(manifest_path, "rb") as f:
        manifest = f.read().decode("utf-8")
    manifest = re.sub(r'("total_package_size"\s*:\s*")\d+', lambda m: m.group(1) + "%020d" % total, manifest)
    with open(manifest_path, "wb") as f:
        f.write(manifest.encode("utf-8"))
    print("layout.json mis a jour:", ", ".join(os.path.basename(c) for c in changed))


def extract_seed(seed_zip, seed_dir):
    """Keeps only the offline data: nothing else from an old release can slip into the new one."""
    shutil.rmtree(seed_dir, ignore_errors=True)
    os.makedirs(seed_dir)
    if not seed_zip:
        return []
    with zipfile.ZipFile(seed_zip) as z:
        names = [n for n in z.namelist()
                 if n == "taxi_charts_cache.json" or (n.startswith("cache/airline_logos/") and not n.endswith("/"))]
        for name in names:
            z.extract(name, seed_dir)
    return names


def make_release_zip(out_dir, version):
    """Zips what gets published. Explicit list: a portable copy run from the release folder leaves
    settings, the last flight, logs and caches there, and none of that may be shared."""
    top = f"GateFinder_V{version}"
    zip_path = os.path.join(ROOT, f"{top}.zip")
    panel = os.path.join(out_dir, "gatefinder-ingame-panel")
    logos = os.path.join(out_dir, "cache", "airline_logos")
    entries = [(os.path.join(out_dir, n), n)
               for n in ["GateFinder.exe", f"GateFinder_Setup_V{version}.exe", *COMPANION_FILES]]
    entries += [(p, "cache/airline_logos/" + os.path.basename(p))
                for p in sorted(glob.glob(os.path.join(logos, "*.png")))]
    # The panel is shipped twice, as in earlier releases: unzipping over an old copy must replace
    # MSFS_Package too, which GateFinder looks at first
    for folder, _, files in sorted(os.walk(panel)):
        for name in sorted(files):
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, panel).replace(os.sep, "/")
            entries += [(path, f"gatefinder-ingame-panel/{rel}"),
                        (path, f"MSFS_Package/gatefinder-ingame-panel/{rel}")]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for path, name in entries:
            z.write(path, f"{top}/{name}")
    return zip_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed-zip")
    args = parser.parse_args()

    version = read_version()
    out_dir = os.path.join(ROOT, f"GateFinder_V{version}")
    build_dir = os.path.join(ROOT, "build")
    dist_dir = os.path.join(ROOT, "dist")

    print(f"== GateFinder V{version}")
    sync_panel_layout()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", dist_dir, "--workpath", build_dir, "GateFinder.spec"], cwd=ROOT, check=True)

    # Existing files are overwritten, never wiped: a portable copy run from here keeps its settings.json
    os.makedirs(out_dir, exist_ok=True)
    shutil.copy2(os.path.join(dist_dir, "GateFinder.exe"), out_dir)
    for name in COMPANION_FILES:
        src = os.path.join(ROOT, name)
        if not os.path.isfile(src):
            src = os.path.join(ROOT, "src", name)
        shutil.copy2(src, out_dir)
    shutil.copytree(os.path.join(ROOT, "MSFS_Package", "gatefinder-ingame-panel"),
                    os.path.join(out_dir, "gatefinder-ingame-panel"), dirs_exist_ok=True)

    seed_dir = os.path.join(build_dir, "seed")
    seeded = extract_seed(args.seed_zip, seed_dir)
    logos = os.path.join(seed_dir, "cache", "airline_logos")
    if os.path.isdir(logos):
        shutil.copytree(logos, os.path.join(out_dir, "cache", "airline_logos"), dirs_exist_ok=True)
    print(f"Donnees hors ligne reprises: {len(seeded)} fichier(s)")

    subprocess.run([find_iscc(), "/Qp", f"/DAppVersion={version}", f"/DSourceDir={out_dir}",
                    f"/DSeedDir={seed_dir}", os.path.join(ROOT, "installer", "GateFinder.iss")], check=True)

    print("== Termine:", out_dir)
    for path in sorted(glob.glob(os.path.join(out_dir, "*.exe"))):
        print(f"   {os.path.basename(path)}  ({os.path.getsize(path) / 1048576:.1f} Mo)")
    zip_path = make_release_zip(out_dir, version)
    print(f"   {os.path.basename(zip_path)}  ({os.path.getsize(zip_path) / 1048576:.1f} Mo)")


if __name__ == "__main__":
    main()
