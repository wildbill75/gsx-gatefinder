"""Regression checks for four confirmed bugs. Usage: python -B tests/test_fixes.py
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
