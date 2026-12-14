"""Regression checks for the five confirmed bugs. Usage: python -B tests/test_fixes.py
Works only in temporary folders: no server, no SimConnect, no real GSX or install folder."""
import ast, ctypes, os, subprocess, sys, tempfile, threading, traceback
from ctypes import wintypes
from unittest.mock import MagicMock

repo = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = os.path.join(repo, "src")
sys.path.insert(0, src)
results = []


def check(name, fn):
    try:
        fn()
        results.append((name, "OK", ""))
    except Exception as e:
        results.append((name, "ECHEC", f"{type(e).__name__}: {str(e)[:150]}"))


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def get(path):
    with open(path) as f:
        return f.read()


def ini_py(d):
    return {n: get(os.path.join(d, n)) for n in sorted(os.listdir(d)) if n.lower().endswith((".ini", ".py"))}


def all_contents(d):
    return sorted(get(os.path.join(r, f)) for r, _, fs in os.walk(d) for f in fs)


# ---------------------------------------------------------------- 1. GSX restore
import gsx_profile_generator as g


def _old_backup(d, icao):
    """Sets profiles aside the way GateFinder 2.1.4 did: a second copy gets a `_bak_<time>` suffix."""
    bdir = os.path.join(d, g.BACKUP_FOLDER_NAME, icao)
    os.makedirs(bdir, exist_ok=True)
    for fn in g.find_airport_gsx_files(d, icao)[1]:
        stem, ext = os.path.splitext(fn)
        dst, stamp, seq = os.path.join(bdir, fn), 1700000000, 0
        while os.path.exists(dst):
            seq += 1
            dst = os.path.join(bdir, f"{stem}_bak_{stamp}_{seq}{ext}")
        os.rename(os.path.join(d, fn), dst)


def _remove_all(d):
    g.resolve_gsx_profiles_dir = lambda config=None: d
    class _B: config = None
    return g.GSXProfileGenerator(_B()).clear_all_gatefinder_profiles()


def restore_latest_without_duplicates():
    with tempfile.TemporaryDirectory() as d:
        for v in ("v1", "v2", "v3"):          # three generate cycles within one second
            put(os.path.join(d, "lfpg-x.ini"), v)
            _old_backup(d, "LFPG")
        _remove_all(d)
        assert ini_py(d) == {"lfpg-x.ini": "v3"}, ini_py(d)
        assert all_contents(d) == ["v1", "v2", "v3"], f"a version was lost: {all_contents(d)}"
        assert not g._backed_up_files(d, "LFPG")


def restore_keeps_newer_user_file():
    with tempfile.TemporaryDirectory() as d:
        put(os.path.join(d, "lfpg-x.ini"), "old-ini")
        put(os.path.join(d, "lfpg-x.py"), "old-py")
        _old_backup(d, "LFPG")
        put(os.path.join(d, "gatefinder_LFPG.ini"), "gf")
        put(os.path.join(d, "lfpg-x.ini"), "new-ini")        # reinstalled by the user, no .py
        res = _remove_all(d)
        assert ini_py(d) == {"lfpg-x.ini": "new-ini"}, ini_py(d)
        assert res["ok"] and res["restored_count"] == 0, res
        assert all_contents(d) == ["new-ini", "old-ini", "old-py"], all_contents(d)


def restore_simple_case():
    with tempfile.TemporaryDirectory() as d:
        put(os.path.join(d, "lfpg-x.ini"), "ini")
        put(os.path.join(d, "lfpg-x.py"), "py")
        _old_backup(d, "LFPG")
        put(os.path.join(d, "gatefinder_LFPG.ini"), "gf")
        _remove_all(d)
        assert ini_py(d) == {"lfpg-x.ini": "ini", "lfpg-x.py": "py"}, ini_py(d)
        assert not os.path.exists(os.path.join(d, g.BACKUP_FOLDER_NAME)), "empty backup folder left"


check("1a restauration: derniere version, sans doublon ni perte", restore_latest_without_duplicates)
check("1b restauration: fichier plus recent conserve", restore_keeps_newer_user_file)
check("1c restauration: cas simple inchange", restore_simple_case)


# ---------------------------------------------------------------- 2 and 3. updater script
def updater_script():
    tree = ast.parse(open(os.path.join(src, "gui.py"), encoding="utf-8").read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "bat_content" for t in n.targets):
            bat = ast.literal_eval(n.value)
            break
    out = []
    for line in bat.split("\r\n"):
        if line.startswith('start ""'):
            line = 'echo yes>"%DST%\\relaunched.txt"'     # do not really start an app
        elif line.startswith("start /b"):
            continue                                       # do not delete the temp folder
        out.append(line.replace("LSS 45", "LSS 2").replace("GEQ 45", "GEQ 2"))
    return "\r\n".join(out)


def run_updater(d, locked, user_has_cache):
    s, t = os.path.join(d, "payload"), os.path.join(d, "install")
    put(os.path.join(s, "GateFinder.exe"), "new-exe")
    put(os.path.join(s, "data.txt"), "new-data")
    put(os.path.join(s, "taxi_charts_cache.json"), "release-cache-longer")
    put(os.path.join(t, "GateFinder.exe"), "old-exe")
    put(os.path.join(t, "data.txt"), "old")
    if user_has_cache:
        put(os.path.join(t, "taxi_charts_cache.json"), "user-cache")
    bat = os.path.join(d, "apply_update.bat")
    with open(bat, "w", newline="") as f:
        f.write(updater_script())
    handle = None
    if locked:                                             # exclusive handle, like a running exe
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        handle = k32.CreateFileW(os.path.join(t, "GateFinder.exe"), 0xC0000000, 0, None, 3, 0, None)
        assert handle != wintypes.HANDLE(-1).value, "could not lock"
    try:
        subprocess.run(["cmd.exe", "/c", bat, s, t, "GateFinder.exe"], timeout=60,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        if handle:
            k32.CloseHandle(wintypes.HANDLE(handle))
    return t


def update_keeps_user_cache():
    with tempfile.TemporaryDirectory() as d:
        t = run_updater(d, locked=False, user_has_cache=True)
        assert get(os.path.join(t, "taxi_charts_cache.json")) == "user-cache", "user cache overwritten"
        assert get(os.path.join(t, "GateFinder.exe")) == "new-exe"
        assert get(os.path.join(t, "data.txt")) == "new-data"
        assert os.path.exists(os.path.join(t, "relaunched.txt"))


def update_seeds_missing_cache():
    with tempfile.TemporaryDirectory() as d:
        t = run_updater(d, locked=False, user_has_cache=False)
        assert get(os.path.join(t, "taxi_charts_cache.json")) == "release-cache-longer"


def update_aborts_when_exe_locked():
    with tempfile.TemporaryDirectory() as d:
        t = run_updater(d, locked=True, user_has_cache=True)
        assert get(os.path.join(t, "data.txt")) == "old", "other files copied although exe not replaced"
        assert get(os.path.join(t, "GateFinder.exe")) == "old-exe"
        assert os.path.exists(os.path.join(t, "relaunched.txt")), "old app not relaunched"


check("2a mise a jour: cache utilisateur conserve", update_keeps_user_cache)
check("2b mise a jour: cache fourni si absent", update_seeds_missing_cache)
check("3  mise a jour: abandon si exe verrouille", update_aborts_when_exe_locked)


# ---------------------------------------------------------------- 4. sidebar without route
def sidebar_without_route():
    import gui
    me = MagicMock()
    me.active_phase = "departure"
    me.config.settings = {}
    me.backend.get_airport_display_name.return_value = "Paris"
    me.backend.get_airport_city.return_value = "Paris"
    airport = {"icao": "LFPG", "gate": "A12", "selected_runway": "27L"}
    gui.GUIApp._update_sidebar_in_place(me, airport, {})
    text = me._render_clearance_pills.call_args.args[0]
    assert text == "Stand A12 -> RWY 27L", text


check("4  barre laterale sans itineraire", sidebar_without_route)


# ---------------------------------------------------------------- 5. reposition without coords
def reposition_without_coords():
    import interoperability_hub as h

    def run(on_ground):
        hub = h.InteroperabilityHub.__new__(h.InteroperabilityHub)
        hub.lock = threading.RLock()
        hub.active_decision, hub.state, hub.gsx_injection_task = {}, {}, None
        hub.backend = MagicMock()
        hub.backend.resolve_stand_in_airport_db.return_value = ("A12", None, None)
        hub.backend.current_flight_data = {}
        hub.backend.simconnect_manager.connected = True
        hub.backend.simconnect_manager.user_on_ground = on_ground
        hub.backend.simconnect_manager.gsx_lvars = {"couatl_started": 1.0}
        hub.gsx_automator = MagicMock()
        hub.gsx_automator.is_gsx_installed.return_value = True
        for name in ("get_phase_icao", "_sync_gate_to_sayintentions_on_change",
                     "_queue_gsx_injection_on_change", "_emit_gate_toast"):
            setattr(hub, name, MagicMock(return_value="LFPG"))
        dec = hub.reposition_aircraft_to_gate("departure", "A12")
        assert dec is not None and dec.gate_id == "A12"
        return hub.gsx_automator.start_arrival_sync.called

    assert run(on_ground=True) is True, "GSX warp expected on the ground"
    assert run(on_ground=False) is False, "no warp expected in flight"


check("5  repositionnement sans coordonnees", reposition_without_coords)

for name, state, detail in results:
    print(f"{state:<6} {name}  {detail}")
print(f"--- {sum(s == 'OK' for _, s, _ in results)}/{len(results)} OK")
