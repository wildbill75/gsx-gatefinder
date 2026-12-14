"""Drive the real APIHandler with mocked actions. Usage: python -u -B tests/test_server.py
Listens on a throwaway port of 127.0.0.1 only: a running GateFinder on 8420 is not touched."""
import http.client, json, os, socket, socketserver, sys, time
from unittest.mock import MagicMock

repo = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo, "src"))

bound = []
_orig_bind = socketserver.TCPServer.server_bind


def _local_bind(self):
    self.server_address = ("127.0.0.1", 0)
    _orig_bind(self)
    bound.append(self.server_address[1])


socketserver.TCPServer.server_bind = _local_bind

import backend

b = backend.GateFinderBackend.__new__(backend.GateFinderBackend)
for name in ("set_active_runway", "set_custom_taxi_via", "change_arrival_airport", "change_departure_airport",
             "clear_all_gatefinder_gsx_profiles", "check_simbrief_vs_msfs_mismatch", "get_airline_pill_png_bytes",
             "interop_hub", "config"):
    setattr(b, name, MagicMock())
b.get_dynamic_flight_data = MagicMock(return_value={"ok": 1})
b.get_airline_pill_png_bytes.return_value = b"PNG"
b.clear_all_gatefinder_gsx_profiles.return_value = {"ok": True}
b.config.settings = {}
b.start_server()
for _ in range(100):
    if bound:
        break
    time.sleep(0.05)
PORT = bound[0]
LOCAL = f"127.0.0.1:{PORT}"
LAN = f"192.168.1.10:{PORT}"
results = []


def req(path, headers=None, method="GET", host=LOCAL):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    if host is not None:
        c.putheader("Host", host)
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    c.endheaders()
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, dict(r.getheaders()), body


def expect(name, status, path, headers=None, method="GET", host=LOCAL, acao="skip"):
    s, h, body = req(path, headers, method, host)
    ok = s == status and (acao == "skip" or h.get("Access-Control-Allow-Origin") == acao)
    results.append(ok)
    print(f"{'OK   ' if ok else 'ECHEC'} {name:<58} -> {s} ACAO={h.get('Access-Control-Allow-Origin')}")


evil = "http://evil.example"
print("--- clients legitimes")
expect("panel MSFS (Origin coui://)", 200, "/api/current", {"Origin": "coui://html_ui"}, acao="coui://html_ui")
expect("panel MSFS sans Origin", 200, "/api/current", acao="*")
expect("panel MSFS Origin null", 200, "/api/current", {"Origin": "null"}, acao="null")
expect("moteur Coherent quels que soient ses en-tetes", 200, "/api/current",
       {"User-Agent": "Mozilla/5.0 CoherentGT/2.0", "Sec-Fetch-Site": "cross-site"})
expect("EFB Fenix : iframe servie par GateFinder", 200, "/api/current", {"Referer": f"http://{LOCAL}/GateFinderEfbFrame.html"})
expect("tablette, meme origine (Referer)", 200, "/api/current", {"Referer": f"http://{LAN}/"}, host=LAN)
expect("tablette, meme origine (Origin)", 200, "/api/set_runway?phase=arrival&rwy=27L", {"Origin": f"http://{LAN}"}, host=LAN)
expect("navigateur moderne, meme origine", 200, "/api/current", {"Sec-Fetch-Site": "same-origin"})
expect("adresse tapee a la main", 200, "/api/current", {"Sec-Fetch-Site": "none"})
expect("application PC (show_window)", 200, "/api/show_window")
expect("lien vers la page depuis un autre site", 200, "/", {"Sec-Fetch-Site": "cross-site", "Referer": evil + "/"})
expect("script du panel", 200, "/GateFinderPanel.js")
expect("preflight du panel MSFS", 200, "/api/current", {"Origin": "coui://html_ui"}, method="OPTIONS")
for h in (f"localhost:{PORT}", f"{socket.gethostname()}:{PORT}", f"{socket.gethostname()}.local:{PORT}", f"[::1]:{PORT}"):
    expect(f"hote {h.rsplit(':', 1)[0]}", 200, "/api/current", host=h)

print("--- attaques")
b.clear_all_gatefinder_gsx_profiles.reset_mock()
b.interop_hub.reset_mock()
expect("fetch depuis un site web", 403, "/api/clear_all_gsx_profiles", {"Origin": evil}, acao=None)
expect("balise image depuis un site web", 403, "/api/reposition_aircraft?gate=A1", {"Sec-Fetch-Site": "cross-site"}, acao=None)
expect("lien ou redirection (Referer etranger)", 403, "/api/clear_all_gsx_profiles", {"Referer": evil + "/"}, acao=None)
expect("tablette visee depuis un site web", 403, "/api/clear_all_gsx_profiles", {"Referer": evil + "/"}, host=LAN)
expect("iframe bac a sable (Origin null)", 403, "/api/clear_all_gsx_profiles", {"Origin": "null", "Sec-Fetch-Site": "cross-site"})
expect("autre application web du PC", 403, "/api/clear_all_gsx_profiles", {"Sec-Fetch-Site": "same-site"})
expect("DNS rebinding sur l'API", 403, "/api/clear_all_gsx_profiles", host=f"evil.example:{PORT}")
expect("DNS rebinding sur la page", 403, "/", host=f"evil.example:{PORT}")
expect("nom imitant le PC", 403, "/api/current", host=f"{socket.gethostname()}.evil.example:{PORT}")
expect("adresse 0.0.0.0", 403, "/api/current", host=f"0.0.0.0:{PORT}")
expect("preflight depuis un site web", 403, "/api/current", {"Origin": evil}, method="OPTIONS", acao=None)
expect("HEAD sur un fichier local", 501, "/settings.json", method="HEAD")
expect("GET sur un fichier local", 404, "/settings.json")
ran = b.clear_all_gatefinder_gsx_profiles.called or b.interop_hub.reposition_aircraft_to_gate.called
results.append(not ran)
print(f"{'ECHEC' if ran else 'OK   '} aucune action executee par les requetes refusees")

print("--- entrees bornees")
expect("logo normal", 200, "/api/airline_logo?code=AFR&size=40&width=90&radius=7")
a, k = b.get_airline_pill_png_bytes.call_args
ok = a == ("AFR",) and (k["size"], k["width"], k["corner_radius"]) == (40, 90, 7)
results.append(ok); print(f"{'OK   ' if ok else 'ECHEC'} logo : valeurs normales inchangees {a} {k}")
expect("logo abusif", 200, "/api/airline_logo?code=..%2F..%2Fx&width=900000&radius=999999")
a, k = b.get_airline_pill_png_bytes.call_args
ok = a == ("X",) and k["width"] == 256 and k["corner_radius"] == 64
results.append(ok); print(f"{'OK   ' if ok else 'ECHEC'} logo : code nettoye et tailles bornees {a} {k}")

print(f"--- {sum(results)}/{len(results)} OK")
os._exit(0)
