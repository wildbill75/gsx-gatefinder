"""Offer / create / remove on a fake GSX folder, with a stubbed simulator. No network."""
import json, os, shutil, sys, tempfile, time, urllib.request
REPO = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
def _no_net(*a, **k): raise OSError("no network in tests")
urllib.request.urlopen = _no_net
import gsx_profile_generator as G

root = tempfile.mkdtemp(prefix="gsxoffer_")
gsx = os.path.join(root, "MSFS"); os.makedirs(gsx)
G.resolve_gsx_profiles_dir = lambda config=None: gsx
rules = json.load(open(os.path.join(REPO, "airlines_terminals.json"), encoding="utf-8"))
rules.pop("EGSS", None)  # the fake EGSS stands below must only get the codes the simulator gives them

def stand(name_idx, number, airlines=(), lat=51.0, lon=0.0, **kw):
    d = dict(name_idx=name_idx, number=number, suffix="", lat=lat + number * 0.001, lon=lon + name_idx * 0.001,
             radius=20.0, msfs_stand=f"S{name_idx}-{number}", airlines=list(airlines))
    d.update(kw); return d

class Sim: connected = True
class Backend:
    config = None
    simconnect_manager = Sim()
    taxi_router = None
    cloud_ruleset = rules
    def __init__(self):
        self._msfs_live_bgl_data = {
            "EGSS": {"a": [stand(0, 12, ["RYR"]), stand(0, 13), stand(10, 5, ["ezy", "bad1", "EZY"])]},
            "ZZZZ": {"a": [stand(10, 1)]},
            "EGKK": {"a": [stand(10, n) for n in (1, 5, 50, 101)] + [stand(10, 2, is_cargo=True)]},
        }
    def _ensure_msfs_live_bgl_stands(self, icao): pass
    def _get_resource_file(self, n): return ""

ok = True
def check(label, cond, extra=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + label, extra)

def settle(gen, icaos):
    gen.offer(icaos)
    for _ in range(100):
        if not gen._checking: break
        time.sleep(0.05)
    gen._folder.clear()
    return gen.offer(icaos)

def read(name): return open(os.path.join(gsx, name), "rb").read()
def write(name, text="[gate 1]\nx = 1\n"):
    with open(os.path.join(gsx, name), "w") as f: f.write(text)

be = Backend(); gen = G.GSXProfileGenerator(be)
o = settle(gen, ["EGSS", "ZZZZ"])
check("offre pour EGSS, rien pour un aeroport sans donnees", o["creatable"] == ["EGSS"], o)
r = gen.create_profile("EGSS")
check("creation", r.get("ok") and r["stands_count"] == 2, r)
check("seul fichier ecrit: egss-gatefinder.ini", os.listdir(gsx) == ["egss-gatefinder.ini"], os.listdir(gsx))
text = read("egss-gatefinder.ini").decode()
print("    " + text.replace("\r\n", "\n").replace("\n", "\n    "))
check("Ramp -> [none N], codes nettoyes", "[none 12]" in text and "[gate 5]" in text and "airlinecodes = EZY\r" in text and "none 13" not in text)
before = read("egss-gatefinder.ini")
check("jamais d'ecrasement", not gen.create_profile("EGSS")["ok"] and read("egss-gatefinder.ini") == before)
o = gen.offer(["EGSS"])
check("apres creation: rappel de redemarrer, plus d'offre", o == {"creatable": [], "created": ["EGSS"], "next": ""}, o)

# departure first, then arrival
g = G.GSXProfileGenerator(be)
o = settle(g, ["LFAA", "EGKK"])
check("depart sans donnees: on propose l'arrivee", o["next"] == "EGKK", o)
be._msfs_live_bgl_data["LFAA"] = {"a": [stand(10, 1, ["AFR"])]}
g = G.GSXProfileGenerator(be)
o = settle(g, ["LFAA", "EGKK"])
check("les deux manquent: le depart d'abord", o["next"] == "LFAA" and o["creatable"] == ["LFAA", "EGKK"], o)
g.put_off("lfaa")
o = g.offer(["LFAA", "EGKK"])
check("Plus tard sur le depart: l'arrivee suit", o["next"] == "EGKK", o)
g.put_off("EGKK")
check("Plus tard sur les deux: plus de question", g.offer(["LFAA", "EGKK"])["next"] == "")
g = G.GSXProfileGenerator(be)
settle(g, ["EGKK"])
check("depart pas encore verifie: l'arrivee attend", g.offer(["LFBB", "EGKK"])["next"] == "")
del be._msfs_live_bgl_data["LFAA"]

# existing profiles: nothing offered, nothing touched
for name in ("egkk-someauthor.ini", "EGKK.py", "egkk_x.ini"):
    write(name)
    g = G.GSXProfileGenerator(be)
    o = settle(g, ["EGKK"])
    check(f"profil existant {name}: silence", o == {"creatable": [], "created": [], "next": ""} and not g.create_profile("EGKK")["ok"], o)
    os.remove(os.path.join(gsx, name))
write("gatefinder_EGKK.ini")
g = G.GSXProfileGenerator(be)
o = settle(g, ["EGKK"])
check("ancien gatefinder_ ne bloque pas", o["creatable"] == ["EGKK"], o)
src, plan = g.plan_profile("EGKK")
check("EGKK: regles par terminal, cargo exclu", plan and "gate 2" not in plan, {k: v[:4] for k, v in plan.items()})

# profile shipped inside the scenery folder
scen = os.path.join(root, "Community", "author-egkk"); os.makedirs(os.path.join(scen, "scenery", "w"))
open(os.path.join(scen, "manifest.json"), "w").write("{}")
open(os.path.join(scen, "scenery", "w", "egkk.bgl"), "w").write("x")
open(os.path.join(scen, "egkk-author.ini"), "w").write("[gate 1]\nairlinecodes = BAW\n")
class TR:
    memory_cache = {}
    def _get_best_bgl_entry(self, icao, community_only=False):
        return {"path": os.path.join(scen, "scenery", "w", "egkk.bgl")} if icao == "EGKK" else None
    def collect_all_bgl_parkings_for_icao(self, icao, community_only=False): return []
be2 = Backend(); be2.taxi_router = TR(); g = G.GSXProfileGenerator(be2)
o = settle(g, ["EGKK"])
check("profil livre avec la scene: silence", o["creatable"] == [] and not g.create_profile("EGKK")["ok"], o)

# original set aside by 2.1.4
bk = os.path.join(gsx, "_GateFinder_Backup", "LFPO"); os.makedirs(bk)
open(os.path.join(bk, "lfpo-pro.ini"), "w").write("original")
be._msfs_live_bgl_data["LFPO"] = {"a": [stand(10, 1, ["AFR"])]}
g = G.GSXProfileGenerator(be)
o = settle(g, ["LFPO"])
check("original mis de cote par 2.1.4: pas d'offre", o["creatable"] == [], o)

# removal
write("gatefinder_LFBO.ini"); write("gatefinder_LFBO.py"); write("lfbo-pro.ini", "mine")
r = g.clear_all_gatefinder_profiles()
left = sorted(os.listdir(gsx))
check("suppression: anciens effaces, original restaure, tiers intacts", r["ok"] and left == ["_GateFinder_Backup", "lfbo-pro.ini", "lfpo-pro.ini"], (r["message"], left))
check("egss-gatefinder.ini mis de cote, pas efface", read(os.path.join("_GateFinder_Backup", "Removed", "egss-gatefinder.ini")) == before)

off = Backend(); off.simconnect_manager = type("S", (), {"connected": False})()
check("sans simulateur: aucune offre", settle(G.GSXProfileGenerator(off), ["EGSS"]) == {"creatable": [], "created": [], "next": ""})
shutil.rmtree(root, ignore_errors=True)
print("RESULTAT:", "TOUT PASSE" if ok else "ECHEC")
