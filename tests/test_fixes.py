"""Regression checks for confirmed bugs and decisions. Usage: python -B tests/test_fixes.py
Works only in temporary folders: no server, no SimConnect, no real GSX or install folder."""
import os, sys, threading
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


# ---------------------------------------------------------------- no self-update
def no_self_update():
    """Updates are downloaded from flightsim.to only: the app must not look for or install one itself."""
    for name in os.listdir(src):
        if name.endswith(".py"):
            text = open(os.path.join(src, name), encoding="utf-8").read()
            for marker in ("releases/latest", "api.github.com", "self_update", "check_for_updates"):
                assert marker not in text, f"{name} contains {marker}"


check("2  aucune mise a jour automatique", no_self_update)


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
