# GateFinder — Changelog

## Version 2.1.5 (Latest Release)

### 🛣️ Manual Taxiway Route Builder & Lido Map Badge Interaction Fixes
- **Client-Owned Ordered Taxiway List & Proper Toggle Semantics (`GateFinderPanel.js`, `src/backend.py`, `src/gui.py`):**
  - Replaced stateless single-item taxiway toggles with a client-owned ordered pick list sent in full via `/api/set_taxi_via?via=A,B,C` and serialized through an in-flight request queue so fast double-clicks or VR jitter never drop or cancel clicks.
  - Clicking a map taxiway badge now appends to the ordered pick list (supporting intentional revisits like `A, B, A`); clicking the most recently added pick again removes only that last entry; clicking a sidebar pill removes by exact index instead of by name.
  - Disabled automatic detour pruning (`prune_conflicting_taxi_via`) and topological re-sorting (`_topo_key`) for manual user picks so the exact user-chosen sequence is always respected.
- **A* Routing Admissibility, Loop Preservation & Departure Holding Points (`src/taxi_router.py`):**
  - Scaled the A* heuristic cleanly (`0.10 * haversine` when taxiway picks are active, `<= 0.12` edge multiplier) so A* reliably routes through user-picked taxiways that temporarily head away from the runway or stand.
  - Applied a light cost penalty to unnamed apron/taxilane edges so routes stay on named taxiways instead of cutting across unnamed apron shortcuts.
  - Refined `_strip_route_loops` to remove only exact zero-distance duplicates and back-and-forth dead-end spikes while preserving intentional revisits (`A -> B -> A`) and real loops containing picked taxiways.
  - Fixed `_find_atc_departure_holding_node` to ignore mid-field runway crossings and far high-speed exits beyond 60% of runway length from the active departure threshold so departure routes never terminate early mid-field.
- **1:1 Sidebar Pills, Unused Pick Warnings & Protection Against Silent Wipes:**
  - In manual mode (`custom_taxi_mode`), sidebar clearance pills now render directly from the user's ordered `atc_taxi_via` list with index-based removal, and any nonexistent or disconnected pick is kept visible and flagged in amber (`!`) on both the sidebar and Lido map instead of being silently deleted.
  - Preserved `custom_taxi_mode` and `atc_taxi_via` across manual runway changes (recomputing the route to the new runway with existing picks), prevented BeyondATC / SayIntentions (`on_external_atc_taxi_via_detected`) from overwriting manual user picks until **Auto** is clicked, and guarded `set_custom_taxi_via` / `set_active_runway` with `_route_calc_lock`.
- **Improved Map Badge Visibility & Closest-Distance Click Hit-Testing:**
  - Enabled clickable map badges for named `taxilane` edges (e.g., `INN 5`) in addition to standard taxiways, increased badge length limit to 10 characters, reduced badge spacing thresholds with a fallback pass so short connectors always get a clickable badge, and updated canvas hit-testing to choose between overlapping runway threshold circles and taxiway badges by closest pixel distance.

### 🚀 Universal MSFS BGL Parking-First Engine & Automatic Realistic GSX Profile Generator
- **Global MSFS 2020 / MSFS 2024 Multi-Layer BGL & Live `TAXI_PARKING` Complete Stand Coverage (`APRON 5`, `479`, `502`, `503` & All `RAMP_GA*`):**
  - Added multi-layer BGL `TAXI_PARKING` merging (`Official` base -> World Updates / `StreamedPackages` -> `Community` -> `Community2024`, including parking-only and apron-expansion patch BGLs with `0` runways or `< 6` taxi paths) so newly added aprons (e.g., `APRON 5` stands `502`, `503`) and every `RAMP_GA`, `RAMP_GA_SMALL`, `RAMP_GA_MEDIUM`, `RAMP_GA_LARGE`, `RAMP_CARGO`, `DOCK_GA`, and `GATE_*` position are preserved across the Lido map, Desktop & Panel stand pickers, and generated `gatefinder_<ICAO>.ini` / `.py` profiles.
  - Hardened live MSFS 2020/2024 `SimConnect_RequestFacilityData(TAXI_PARKING)` using the latest MSFS 2024 SDK `SimConnect.dll`, explicit 64-bit `ctypes` bindings, `SIMCONNECT_RECV_ID_EXCEPTION` handling with automatic 7-field fallback, `SIMCONNECT_FACILITY_DATA_TYPE` decoding, `simconnect_debug.log` diagnostics, and Main Menu awareness (waiting until active flight instead of blacklisting cloud-streamed MSFS 2024 airports like `EVRA`, with automatic stand-label remapping, map/EFB live `_stand_rev` refresh, and automatic `gatefinder_<ICAO>.ini` upgrade).
  - Fixed Desktop Manual Stand Picker (`_open_manual_stand_picker_modal`) so 100% of backend BGL/GSX stands appear with dual `Stand <MSFS> (Gate <Real>)` formatting and searchable aliases.
- **Universal MSFS BGL Parking-First Resolution Engine Across ALL GSX Profiles:**
  - Treats the active airport's MSFS BGL `TAXI_PARKING` record (`PARKING 218`, `GATE A 12`, `RAMP 4`, etc.) as the immutable primary stand identifier across third-party Flightsim.to GSX `.ini`/`.py` profiles, GateFinder-generated profiles, and default airports.
  - Resolves every GSX `.ini` (`customname`) and `.py` (`CustomizedName`) entry back to its underlying MSFS BGL stand by section name and GPS proximity (`<= 25m`), storing `msfs_stand` and `gsx_alias` separately so top Departure/Arrival pills, the sidebar hero stand card, ATC taxi clearance badges, and Lido map tags/tooltips consistently display `STAND 218 (Gate C25)` (or `STAND 218` when no distinct alias exists).
  - Upgraded generated `gatefinder_<ICAO>.ini` and `.py` files to the `dual_label_v2` schema (`[PARKING 218]` + `customname = Stand 218 (Gate 31)`) with automatic in-place upgrade of any legacy GateFinder profiles upon loading or batch refresh.
- **Airport Naming (`EVRA - Riga Intl`), `AFL` (`Aeroflot`) & 50/50 Split-Screen Polish:**
  - Expanded built-in airport display names (`EVRA - Riga Intl`, Baltic, Eastern European, Nordic, Mediterranean, MENA, US & APAC hubs) and prevented unknown airport fallbacks from duplicating the ICAO code as `EVRA - Evra`.
  - Verified `AFL` maps cleanly to `Aeroflot` (including telephony callsign `AEROFLOT`) while `AFR` remains `Air France`.
  - Lowered minimum window dimensions (`780 x 560` DPI-scaled) with responsive `SimBrief` / `DEP` / `ARR` header compaction so GateFinder snaps cleanly into a 50/50 split-screen on 1080p monitors at 100%, 125%, and 150% DPI scaling.
- **Single-Airport Realistic GSX Profile Generator (`src/gsx_profile_generator.py`):**
  - Generates paired `gatefinder_<ICAO>.ini` and `gatefinder_<ICAO>.py` files directly inside `%APPDATA%\Virtuali\GSX\MSFS\` (or your custom configured GSX Profile Path) with one click from the airport sidebar on Desktop, MSFS In-Game Toolbar/VR Panel, MSFS 2024 EFB, Fenix 3D Cockpit EFB, and Web EFB.
  - Cross-references MSFS BGL parking records (`TAXI_PARKING`, jetway presence, parking radius, coordinates) with OpenStreetMap airport features (`aeroway=gate` refs, terminal polygons, `operator`/`airline` tags) and `airlines_terminals.json` to populate `customname`, `group` (Terminal / Pier / Apron), realistic ICAO `airlinecodes`, safe `maxwingspan` computed from BGL radius and neighbor stand spacing, and `walkin` / `jetway` / `marshaller` flags.
  - Deliberately omits arbitrary ground-vehicle and 3D VDGS coordinates so GSX Pro always uses safe relative default offsets with zero terminal-building collisions.
  - Generates a syntax-validated GSX Python customization script (`gatefinder_<ICAO>.py`) implementing `CustomizedName` and terminal grouping so GSX's in-sim menu displays real gate labels alongside the underlying MSFS stand numbers.
  - Immediately reloads GSX profile metadata in the backend (`extract_icao_from_filename` updated for `gatefinder_<ICAO>.ini/.py`) so GateFinder headers, airlines, stand aliases, and GSX arrival automation reflect the new profile right away.
- **Safe Backup & One-Click Restore for Existing `.ini` and `.py` Profiles:**
  - Automatically scans for existing third-party `.ini` and `.py` files (including `_handler.py`) matching an airport ICAO before generating.
  - Never silently deletes user files: prompts to safely move existing `.ini` and `.py` profiles into `%APPDATA%\Virtuali\GSX\MSFS\_GateFinder_Backup\<ICAO>\` before generating `gatefinder_<ICAO>.ini` + `.py`.
  - Provides a one-click **Restore Original Profile** button whenever a backup exists, deleting `gatefinder_<ICAO>.ini` + `.py` and restoring all backed-up `.ini`/`.py` files cleanly.
- **Batch Generate Default GSX Profiles, Auto-Generate on Load, Handcrafted Exclusion & One-Click Clear All:**
  - Automatically detects and excludes Asobo / Microsoft handcrafted & bespoke airports (`asobo-airport-*`, `microsoft-airport-*`, `fs-base-airport-*`, plus all MSFS 2020/2024 Deluxe, Premium & World Update hubs such as `KDFW`, `KJFK`, `KLAX`, `KATL`, `KDEN`, `KSFO`, `LFPG`, `LFMN`, `EGLL`, `EDDF`, `EDDM`, `EHAM`, `LEMD`, `LIRF`, `LOWI`, `LSZH`, `RJTT`, `YSSY`, `NZQN`) from automatic and batch generation to avoid conflicting with GSX Pro's native jetway replacements, showing `Native GSX / Asobo Airport (Skipped)` in the sidebar with an explicit manual `Force Generate GSX` confirmation override.
  - Automatically generates `gatefinder_<ICAO>.ini` + `.py` in a non-blocking background thread whenever a standard default airport is loaded (via SimBrief, manual ICAO lookup, or SimConnect position) without an existing custom GSX profile or third-party scenery, immediately reloading stand metadata.
  - Added a background **Batch Generate Default GSX Profiles** action with live progress bar and cancellation in Settings (`ATC, GSX PRO & ONLINE TRAFFIC`) that strictly skips both third-party `.ini`/`.py` profiles and handcrafted Asobo/Microsoft airports, alongside a one-click **Clear All GF GSX Profiles** button (Desktop Settings & In-Game Panel / EFB) that removes only `gatefinder_*.ini` and `gatefinder_*.py` files while leaving all third-party profiles and `_GateFinder_Backup` untouched.

---

## Version 2.1.4

### 🚀 New Features, VR Readability & Critical GSX Pro Fixes
- **VR / Standalone In-Game Panel UI Text Scaling (`A-` / `100%` / `A+`):**
  - Added a dedicated persistent UI scaling control (`100%` to `250%` in `25%` steps, plus 1-click reset to `100%`) in the top-right header of the standalone MSFS Toolbar In-Game Panel—designed specifically for VR pilots who need significantly larger typography without affecting the default `100%` layout.
  - Proportionally enlarges header flight pills, Departure/Arrival phase cards, airport & stand titles, left sidebar info pills, ATC taxi clearance route chips, VATSIM/IVAO/Live traffic badges, manual stand picker items, map toolbar buttons, the Airborne Standby banner, and Lido ground chart stand/gate tags (`up to 1.75x`) using Coherent GT-safe CSS/JS pixel scaling with explicit margins (avoiding CSS `zoom` and Flexbox `gap` so pill spacing stays crisp and `<canvas>` pan/zoom hit-testing stays 100% accurate).
  - Automatically widens the left sidebar proportionally (capped to preserve map visibility) and switches compact 2-column info pills to clean stacked rows at `150%+` scale with balanced spacing so zero labels collide or truncate.
  - Persists your preferred scale factor across MSFS flights via MSFS stored data (`GF_PANEL_UI_SCALE`), defaults to `100%` with zero CSS overrides (100% identical to V2.1.3 out of the box), and stays strictly hidden in the MSFS 2024 EFB and Fenix 3D Cockpit EFB.
- **Critical GSX Pro Sync & "Remote Control" Lock Fix (`target_coords` + Guaranteed `L:FSDT_GSX_SET_REMOTECONTROL` Release):**
  - Fixed a regression in `GSXAutomator._run_sequence_locked` where missing `target_coords` plumbing caused a silent background `NameError` immediately after setting `L:FSDT_GSX_SET_REMOTECONTROL = 1.0`, aborting arrival GSX sync and leaving GSX Pro permanently locked in *"GSX is under Remote Control"* mode until Couatl was restarted.
  - Hardened `_run_sequence_locked` with full exception logging, guaranteed `self._running` reset, guaranteed `L:FSDT_GSX_SET_REMOTECONTROL = 0.0` release in `finally`, and an automatic startup safety clear on SimConnect connection.
- **GSX Pro 4.x Active Airport Detection After Graceful Couatl Restart:**
  - Updated `get_couatl_active_airport()` to recognize Couatl 4.x graceful restart markers (`Couatl is restarting gracefully`, `onAppQuit: GSX`, `disconnected from SimConnect`, `CleanupDone`) and read live `FSDT_GSX_Panel/status.html` when newer than `Couatl.err`, eliminating 60-second touchdown sync delays caused by stale departure ICAOs remaining in `Couatl.err`.
- **Payware / GSX Stand Priority Over Default MSFS Ghost Stands (`LIRF 405` vs `422`):**
  - Prevented stale default MSFS `default_airports_db.bin` stand coordinates from overriding or duplicating installed payware/GSX profile stands sitting within `25 m` during live parked-stand detection, GPS proximity resolution, MARS neighbor lookup, and VATSIM reassignment.
- **Fenix 3D Cockpit EFB Live Flight Refresh & Turnaround Sync Fix:**
  - Added `4.5 s` fetch/drag deadlock watchdogs, `AbortController` timeouts, `cache: "no-store"` + `&t=` cache-busters, automatic `manualPhaseOverride` reset on new `ofp_id`/turnarounds, reliable `pointerdown`/`click` handling on the Fenix EFB `SimBrief` button (directly ingesting the returned OFP and forcing refresh), and `GF_FORCE_REFRESH` wake-up signaling when re-opening GateFinder in the Fenix EFB.
  - Added `have_charts=` support on `/api/current` so turnarounds between already-cached airports (e.g., `LEMD -> LIRF` followed by `LIRF -> LEMD`) transfer `~6 KB` instead of re-sending `~1 MB` of duplicate chart geometry.

---

## Version 2.1.3

### 🚀 New Features, UX Enhancements & Bug Fixes
- **MSFS Stand Designator Priority in Headers & Sidebar (`STAND 105A` / `STAND 105A (C25)`):**
  - Prioritizes the actual MSFS World Map parking identifier (`105A`, `PARKING 105A`, etc.) in the top Departure/Arrival stand pills and left sidebar stand card across Desktop, MSFS In-Game Panel, MSFS 2024 EFB, Fenix Cockpit EFB, and Web EFB—appending any distinct GSX/scenery gate alias in parentheses (e.g., `STAND 105A (C25)`) for 1:1 matching with the MSFS parking dropdown.
- **Enhanced Cargo Flight Auto-Detection & Cargo Virtual Airline (VA) Workflow:**
  - Upgraded SimBrief OFP cargo detection to handle `kgs`/`lbs` units cleanly (`pax_count == 0` with `cargo >= 100 kg` or `freight_added > 0`, covering regional/feeder cargo hops as well as supernumerary flights `1–2 pax` with `>= 5,000 kg` freight), added flightplan remarks parsing (`RMK/CARGO`, `RMK/FREIGHT`, `STS/CARGO`), expanded freighter conversion recognition (`SF`, `QT`, `PCF`, `ERF`, `LRF`, `E190F`, `ATR 72-600F`, `BAe 146 QT`) and cargo operators (`ATN`, `BGA`, `SOO`, `KZU`, `EMP`, `WIG`, `VTS`, `TNO`, `CWC`), and fixed SimConnect livery family matching so freighters filed under passenger ICAO codes (`B77L`, `A306`, `MD11`) detect cargo liveries reliably.
  - Added an optional **Cargo VA ICAO Prefixes** field in Settings (e.g., `CGO, VFC, BXC`) and made toggling **`Force Cargo Mode`** or editing Cargo VA prefixes immediately recompute active stands in the background without requiring a manual SimBrief re-import.
  - Hardened cargo stand classification (`is_cargo_ramp_gate`) across BGL, GSX `.ini`, and OSM with cargo/freight/express keyword matching (`FRT`, `FREIGHT`, `FRET`, `DHL`, `FDX`, `UPS`, `POST`, `MAIL`) and pure cargo-operator `airlinecodes` detection, improved non-jetway remote/`RAMP_GA_LARGE` fallback (excluding military & small GA/FBO stands and fixing OSM `C*` jetway collisions), fixed turnaround & Pre-TOD VATSIM reassignment in cargo mode, fixed GSX Pro selection of individual `Cargo <n>` / `Ramp Cargo <n>` stands, and added Cargo Mode protection preventing AI ATC from silently overwriting a cargo stand with a passenger jetway gate.
- **GSX Pro 4.1.2 Arrival Sync & Default-Airport BGL Stand Matching Fix (`LFRB` & Divergent OSM/BGL Numbering):**
  - Resolved an issue at airports without custom GSX profiles (such as Brest `LFRB`) where real-world / OSM stand numbering differs from MSFS default BGL parking numbers (e.g., OSM Stand `15` physically matching MSFS BGL `Parking 21` at `10 m` while BGL `Parking 15` sits `117 m` away): GateFinder now passes `bgl_gate_hint` (`raw_name`) and physical stand GPS coordinates across all arrival and manual GSX sync triggers, prioritizes the matching MSFS BGL parking name and GPS proximity in Couatl Remote API v2 `handlerData.airport.parkings`, and automatically answers any follow-up *Handling Operator* or *FollowMe?* prompt opened by GSX Pro 4.x right after `gate.select`.
- **Aeroflot (`AFL`) ICAO Airline Mapping Fix:**
  - Mapped `AFL` to **Aeroflot** (with brand colors and `SU` IATA code) in `AIRLINE_FULL_NAMES`, `AIRLINE_BRAND_STYLES`, `_load_airlines`, and livery resolution so `AFL` flights no longer fall back to `Air France Virtuelle` while preserving `AFR` -> **Air France**.
- **50/50 Split-Screen Window Minimum & Responsive Header Layout (`780 × 560`):**
  - Lowered the minimum window dimensions to `780 × 560` (DPI-aware) and added responsive top header bar & phase-card compaction so GateFinder snaps cleanly into a 50/50 split-screen on 1080p monitors (`960 px` width) without clipping `Callsign`, `Import SimBrief`, `Settings`, or `DEPARTURE`/`ARRIVAL` pills.

---

## Version 2.1.2

### 🚀 New Features, UX Enhancements & Bug Fixes
- **Native MSFS BGL-First Surface Graph Extractor & Automated Topological Auto-Heal Engine (`geom_v=5`):**
  - Prioritizes native MSFS 2020 & MSFS 2024 `.bgl` airport surface networks (`TAXI_PATH`, `TAXI_POINT`, `TAXI_NAME`, `TAXI_PARKING`, `RUNWAY` across `Community`, `Community2024`, Official packages, and live SimConnect Facility Data) whenever available so GateFinder's routing topology matches your installed scenery 1:1 with guaranteed connected AI/ATC taxiway graphs, while layering OpenStreetMap terminal and apron polygons strictly for visual background rendering when BGL aprons are absent.
  - Added a deterministic `geom_v=5` topological auto-heal pipeline across all cached and newly loaded charts: **Micro-Gap Bridging** (`<= 18 m` disconnected taxiway junction & runway turnoff welding), **Iterative Dead-End Stub Pruning** (`> 35 m` unanchored dangling leaf removal), and **Runway Length & Threshold Verification** against `default_airports_db.bin` (reconstructing any runway truncated by `> 10%`), with automatic in-place cache upgrades whenever `geom_v < 5` or a new `Community` BGL scenery is detected.
  - Upgraded all **128 pre-cached worldwide offline hubs** in `default_airports_db.bin` to `geom_v=5`.

---

## Version 2.1.1

### 🚀 New Features, UX Enhancements & Bug Fixes
- **Direct Manual Departure & Arrival ICAO Input (`DEPARTURE` & `ARRIVAL` Boxes across Desktop & EFBs):**
  - Click directly on either the **Departure ICAO pill** or **Arrival ICAO pill** (as well as empty `DEPARTURE` / `ARRIVAL` phase cards or the active airport title in the sidebar and collapsed map header) across the Desktop app, MSFS In-Game Panel, MSFS 2024 EFB, Fenix A320 Cockpit EFB, and Web EFB to enter any 3 or 4-letter airport ICAO manually—computing active runway, stand assignment, VATSIM/IVAO status, Lido vector chart, and A\* taxi route while preserving the opposite phase's data.
- **Collapsible Left Sidebar ("Full-Width Map Mode" across Desktop, MSFS Panel, EFB & Web):**
  - Added a discreet borderless UI-grey triangular toggle handle (`◀` / `▶`) centered vertically along the splitter between the left sidebar and the Lido vector map across the Desktop app, MSFS In-Game Toolbar Panel, MSFS 2024 Tablet EFB, Fenix A320 Cockpit EFB, and Tablet Web EFB, while removing the redundant vertical splitter grip bar and sidebar scrollbar thumb.
  - Clicking the handle collapses the left sidebar to expand the Lido ground chart full-width while displaying `ICAO - Airport Name` cleanly in the map's top-left header bar (with 1-click Departure / Arrival ICAO switching); clicking again restores your saved sidebar width.
- **Reliable Single-Click Map Toolbar & `Follow + Hdg Up` in Fenix Cockpit EFB & In-Game Panel:**
  - Eliminated 10–25 Hz DOM text/style thrashing inside `updateToolbarButtons()`, elevated map toolbar stacking above GPU-transformed `#LidoCanvas` layers, enlarged Fenix EFB button hit-areas, and added deduplicated `pointerdown` / `mousedown` + `click` handling so `Follow + Hdg Up` and adjacent toolbar controls respond instantaneously on the first tap or click.
- **Enlarged Airborne / Takeoff ("Wheels Off") Standby Banner in MSFS Panel & Fenix EFB:**
  - Significantly enlarged the typography, padding, and card prominence of the `IN-FLIGHT LOW-POWER STANDBY | WHEELS OFF` overlay, `Resume Lido Chart` button, and airborne lock toast across the MSFS In-Game Panel and Fenix 3D Cockpit EFB for effortless readability at cockpit viewing distance and in VR.
- **Enhanced SayIntentions.AI Taxi Pathfinding & Corridor-Guided A\* Routing:**
  - Upgraded `SayIntentions.AI` `taxi_path` waypoint projection with 20 m dense segment subsampling, connected-graph edge snapping (ignoring disconnected stand bays and mid-route dead-end spurs), and geometric corridor-guided A\* routing (`_build_corridor_fn`) so GateFinder stays inside SayIntentions's exact cleared taxiway corridor without shortcutting onto adjacent parallel taxiways or runways, preserves legitimate `A -> Q -> S2 -> A` detours, and ignores partial sliding-nose `taxi_path` or radio reminder subsets while taxiing.
- **Commercial Airliner vs. GA Stand Classification Fix (`GMME` & Mixed Civil/GA Airports):**
  - Prevented long curved OSM `way["aeroway"="parking_position"]` lead-in taxilanes from falsely inflating narrowbody commercial stands to `80.0 m` Super-Heavy wingspans, protected commercial terminal stands (`>= 29 m` spacing/wingspan, including MSFS `RAMP_GA_LARGE` `radius >= 18 m` tarmac stands) from being marked `GA` by legacy small BGL circles, added spatial apron-polygon & passenger-terminal cluster scoring (`+125` commercial terminal apron bonus vs. `-240` isolated unmarked distant apron penalty), filtered multi-door terminal lounge signs (`"Gate 5 & 6"`), and added official `GMME` Rabat-Salé terminal rules (`Terminal 1` / `Terminal 2`).
- **50+ Additional Worldwide Airports Pre-Cached (`geom_v=4`, 128 Total Offline Hubs):**
  - Fetched, sanitized (`geom_v=4`, full runway lengths, dead-end stub pruning, apron/terminal footprints), and A\*-validated 50 additional major worldwide airports across Europe, North & Sub-Saharan Africa, the Middle East, the Americas, and Asia-Pacific (including `GMME`, `GMMN`, `GMMX`, `DAAG`, `DTTA`, `GOBD`, `DNMM`, `HKJK`, `FACT`, `OBBI`, `OOMS`, `OJAI`, `LLBG`, `LEPA`, `LEMG`, `LEAL`, `GCLP`, `GCTS`, `LFLL`, `LFML`, `LFBO`, `LFSB`, `EGLL`, `EGPH`, `EIDW`, `EKCH`, `ENGM`, `EFHK`, `EPWA`, `LKPR`, `LIMC`, `LIRN`, `LIPZ`, `EDDH`, `SBGR`, `SCEL`, `SKBO`, `MMMX`, `CYVR`, `CYUL`, `KBOS`, `KEWR`, `KMIA`, `KSEA`, `KLAS`, `PHNL`, `NZAA`, `YMML`, `RJBB`, `ROAH`).
- **Manual Update Workflow (In-App GitHub Auto-Updater Paused):**
  - Disabled background GitHub release polling and hid the header update pill so updates are managed cleanly via Flightsim.to.

---

## Version 2.1.0

### 🚀 New Features, UX Enhancements & Bug Fixes
- **MSFS In-Game Panel / EFB Left Sidebar Fix on Arrival:**
  - Fixed a JavaScript scope regression (`ReferenceError: data is not defined` inside `renderSidebar` and `updateLiveSidebarElements`) that caused the left sidebar panel (`#LeftSidebar`) to disappear when switching to or approaching on the **`ARRIVAL`** tab in the MSFS In-Game Panel / EFB.
- **Complete Pier Feeder Taxiways & Curved Stand Lead-In Taxilanes (`EHAM`, `ZGGG` & Global Mega-Hubs):**
  - Preserved all pier/apron cul-de-sac feeder taxiways and runway perimeter segments (restoring `A20` for `J-Platform`/`P-Apron`, `A3` & `A4W` for `B-Pier`, `A10`/`A12`/`A13`/`A14`/`A16`/`A17` for `D`/`E`/`F` Piers & Platforms, `S`/`S2`/`S3`/`S4`/`S10` along `RWY 06/24` & `S-Apron`, and `Y`/`B`/`A`/`D`/`V` at Amsterdam Schiphol **`EHAM`**, plus full unpruned taxiway networks at `KSFO`, `KBFI`, `OMDW`, `CYMX`, `LPPR`, and `RPLL`).
  - Extracted and rendered linear & curved `way["aeroway"="parking_position"]` polylines as Lido stand lead-in taxilanes worldwide, connecting every stand tag directly to its feeder taxiway (`0.0 m` topological snap) with accurate nose-in parking headings while preventing transit A\* routes from shortcutting through adjacent stand bays.
- **Hybrid Terminal `aeroway=gate` + Unnamed Tarmac Stand Resolution (`ZGGG` Guangzhou Baiyun & Global Hubs):**
  - Added automatic spatial pairing between terminal `node["aeroway"="gate"]` designators (`A101..`, `B201..`, `B801..`) and unnamed `way["aeroway"="parking_position"]` tarmac lead-ins, expanding Guangzhou Baiyun (**`ZGGG`**) from 14 remote stands to **447 routable stands across Terminals 1, 2, 3 and remote/cargo aprons** across all 5 runways (`02R/20L`, `02L/20R`, `03/21`, `01R/19L`, `01L/19R`).
- **Desktop Sidebar ATC Clearance Pill Wrapping Fix:**
  - Refined row-width wrapping metrics in `_render_clearance_pills` to account for `CTkLabel` horizontal padding so multi-pill taxi clearances (such as `[S7E]`) wrap cleanly onto the next line instead of clipping at the right edge of the sidebar card.

---

## Version 2.0.9

### 🚀 New Features, UX Enhancements & Bug Fixes
- **Seamless Zero-Reset Aircraft Reposition / Warp (Without GSX Pro & Fallback):**
  - Clicking **`Reposition Aircraft`** on the map or **`Warp` / `Reposition`** in the stand selector now teleports and aligns your aircraft instantaneously onto the selected stand via a **2-stage SimConnect Slew/Freeze + Direct Writable SimVars Ground Warp** (`PLANE LATITUDE`, `PLANE LONGITUDE`, custom-scenery `GROUND ALTITUDE` + compressed-strut CG height, true stand heading, `STATIC PITCH`, zero velocity, and automatic AI traffic eviction)—eliminating `DATA_INITPOSITION` flight reloads (`SimStop`/`SimStart`) and preserving complex WASM aircraft systems (Fenix, PMDG, iniBuilds).
  - Replaced all GSX-specific toast notifications, context headers, and EFB/Panel status pills with clean non-GSX labels (`Aircraft Repositioned`, `Gate Active`, `Stand Selection & Aircraft Reposition`) when GSX Pro is not installed.
- **Headless GSX Pro Reposition via Couatl Remote API v2 & Zero Couatl Desktop Windows:**
  - Integrated FSDT's official **Couatl Remote API v2** (`ws://127.0.0.1:8744/`) alongside `L:FSDT_GSX_SET_REMOTECONTROL` so aircraft repositioning and stand preparation (`gate.select` / `menu.search` / `Just warp me there`) execute invisibly in milliseconds without flashing the in-game GSX toolbar menu.
  - Added a strict multi-layer firewall blocking Couatl's external desktop windows (`Reposition from Map` / `Select Parking`, `Customize Airport positions`, `Save Location`), plus instant fallback to the zero-reset Slew/SimVars warp + forced `gate.select` whenever a target stand is OSM-only or wingspan-filtered out by Couatl (e.g., widebody aircraft on narrowbody sub-stands).
  - Added full support for `GATE_A..Z` identifiers, `None` wildcard templates (`CustomizedName("... | Gate G#§")`), and 2-letter MARS stand designators (e.g., `GB 8` ↔ `Gate G8B` / `Gate G8`) in custom `.py` GSX profiles.
- **High-DPI & 4K Scaled Display Readability (125% – 300% Windows Scaling):**
  - Scaled all Lido Vector Map canvas typography, stand badges, taxiway pills, terminal/apron labels, runway threshold QFU badges, hover cards, stand context popups, and **Settings / UI tooltips** dynamically with Per-Monitor DPI scaling (while preserving exact `100%` pixel rendering on standard displays).
- **GSX Pro Arrival Sync Verification Across Neighboring Airports (`Couatl.err` Airport Guard):**
  - Fixed an issue on approaches passing directly over a neighboring airbase or airport (such as Almaza `HEAZ` `1.8 NM` short of Cairo `HECA` `RWY 05C`) where opening GSX immediately upon touchdown injected the stand selection while Couatl was still transitioning out of the neighboring airport—leaving marshallers and ground services inactive at the destination gate despite displaying `GSX Sync`.
  - GateFinder now verifies Couatl's active `[GSX] onEnteredAirport <ICAO>` state before firing arrival GSX injection (holding `GSX PRO: ARMED — WAITING FOR <ICAO>...` until Couatl enters the destination airport) and automatically re-syncs GSX if an airport boundary transition occurs shortly after an initial sync.
- **SayIntentions.AI Arrival Gate Lock, Terminal-Prefixed Clearances & Stale `flight.json` Protection:**
  - Added full parsing support for terminal/apron/pier-prefixed ATC taxi instructions (e.g., `"Taxi to Terminal 1 Gate 10 via ..."`).
  - Prioritized the active `taxi_path` geometric stand endpoint (`<= 32 m`) over stale `flight.json` `assigned_gate` entries (`> 80 m` away), eliminated `flight.json` gate ping-pong after radio overrides, and locked out distant stale `flight.json` gate changes once parked at the arrival stand so GSX deboarding is never hijacked.

---

## Version 2.0.8

### 🚀 New Features, UX Enhancements & Bug Fixes
- **Clickable Arrival Airport Switcher & 1-Click SimBrief Alternate Diversion:**
  - Click directly on the **Arrival ICAO pill** (`ARRIVAL` phase card) or the **Arrival Airport title** in the left sidebar (both Desktop and MSFS In-Game Panel / MSFS 2024 EFB / Fenix EFB / Web EFB) to change or divert your destination airport at any time—including VFR or MCDU-only flights without SimBrief (powered by live SimConnect aircraft telemetry).
  - When a SimBrief OFP is active, the modal displays 1-click **`SimBrief Alternate: XXXX`** diversion buttons (plus a 1-click **`Scheduled Arrival: YYYY`** button if ATC cancels your diversion), preserving departure state and suppressing false turnaround OFP prompts.
  - Added a direct **`Set Arrival`** action button on the EFB/Panel startup screen when `Auto-fetch latest SimBrief OFP on startup` is disabled.
- **`Auto-fetch latest SimBrief OFP on startup` Fix:**
  - Fixed all three paths (`GUIApp.__init__` session timestamp check, `show_main_view` Settings return check, and background SimConnect tarmac mismatch peeking) that could still fetch the last active SimBrief OFP when `Auto-fetch latest SimBrief OFP on startup` was turned off.
- **Dead-End Taxiway Stub Pruning & Apron Loop-Free A\* Routing:**
  - Eliminated dangling dead-end OSM taxiway stubs and orphaned grass holding points worldwide (such as at `EGCC` and `EBBR`) via iterative topological leaf pruning while preserving parallel unnamed parking combs, apron exits, and stand connectors across all cached and newly generated charts.
  - Prevented A\* taxi routing from detouring through drive-through stand parking bays as U-turn roundabouts, added topological loop/spur stripping (`_strip_route_loops`), and improved SayIntentions `taxi_path` projection along unnamed apron taxilanes so side-exit fillets (such as `C` at `LDDU`) are never falsely injected into the clearance.
  - Added legacy **`GWI` (`Germanwings` / `4U`)** recognition with automatic sister-airline gate/terminal fallback onto **`EWG` (`Eurowings`)**.
- **Dynamic Viewport-Clamped Runway QFU Pills & Enhanced Airline Badges:**
  - Runway threshold QFU badges now remain visible at all zoom levels, sliding smoothly along each runway centerline toward the screen border when zoomed in (both during pan and after mouse release) with crisp larger typography and refined thin cyan rims, alongside larger high-legibility airline logo badges at gate zoom levels.
- **Automatic "What's New" Changelog Popup on Update:**
  - Automatically displays a clean summary of new features and fixes once after each GateFinder version update (respecting Cockpit/VR popup suppression), with a **`Changelog`** button in Settings to review release notes at any time.

---

## Version 2.0.7

### 🚀 New Features, UX Enhancements & Bug Fixes
- **Enhanced Aircraft Type Normalization & Persistent Default Mismatch Choice (`default_mismatch_action`):**
  - Expanded ICAO airframe normalization to handle Boeing 2-character alphanumeric customer codes (e.g., `737-8AS (RYR)`, `737-7H4`, `747-4R7F`), Airbus engine/subseries codes (`320-214`, `A320-251N`), parenthetical livery suffixes (`BOEING 738 (AUA)`), and manufacturer prefixes without false mismatch prompts.
  - Added a **`Make this default choice for 'Use MSFS Aircraft'`** checkbox directly inside the SimBrief/MSFS mismatch modal (both Desktop and MSFS In-Game Panel / EFB), plus a toggle in **Settings** (`Auto-select 'Use MSFS Aircraft' on SimBrief mismatch`) to automatically apply your spawned MSFS aircraft silently in the background on future flights.
- **SimBrief Auto-Import Arrival Airport Validation Fix (`dep == arr` Bug Fix):**
  - Strictly validated SimBrief XML/JSON route parsing (`origin` vs. `destination`, empty `{}` XML tag sanitization, ICAO FPL `-ADES` recovery, and active/session destination preservation) so auto-loads and blank-destination `Use MSFS Aircraft` resolutions never overwrite the arrival airport with the departure ICAO (`dep == arr`).
- **Full Cockpit / VR Popup Suppression Coverage (`suppress_popups_in_cockpit`):**
  - Extended `Suppress desktop popups (Cockpit / VR mode)` across all automatic desktop modals (Live Stand Selection, Turnaround Stand Prompt, SimBrief Mismatch, and live-flight reload splash), keeping desktop focus untouched for VR and home-cockpit setups while maintaining full interactive control in the MSFS EFB / In-Game Panel.
- **Enhanced Global OSM + Native MSFS BGL Airport Geometry Fallback:**
  - Upgraded the worldwide surface geometry loader (`taxi_router.py`) to close wide unclosed OSM apron ways, synthesize bounding apron hulls even on sparse airports with zero OSM stands/aprons, and automatically bridge disconnected stand clusters (`> 185 m` from OSM taxiways) via native MSFS BGL networks—eliminating truncated airport charts globally (including `LICC`).

---

## Version 2.0.6

### 🚀 New Features & Reliability Improvements
- **Intelligent Aircraft Type Normalization (SimBrief vs. MSFS Mismatch Fix):**
  - Normalized live MSFS aircraft telemetry against SimBrief ICAO codes—automatically stripping livery suffixes in parentheses (e.g., `(AUA)`), manufacturer prefixes (`BOEING`, `AIRBUS`, `EMBRAER`, `BOMBARDIER`, `CESSNA`), and mapping Neo/MAX/engine aliases (`BOEING 738 (AUA)` ↔ `B738`, `A20N` ↔ `A320`, `B38M` ↔ `B738`) to eliminate false mismatch alerts.
- **Cockpit / VR Desktop Popup Suppression Mode:**
  - Added a persistent **`Suppress desktop popups (Cockpit / VR mode)`** setting (`suppress_popups_in_cockpit`, default `False`).
  - When enabled, automatic blocking modals (**Live Stand Selection** and **SimBrief Mismatch**) never force-open over the desktop or simulator window; instead, a non-intrusive inline action bar is displayed directly on the desktop header while keeping full interactive resolution inside the MSFS In-Game Panel / EFB.
- **Global OSM + Native MSFS BGL Airport Geometry Fallback (Zero Truncated Charts Worldwide):**
  - Eliminated airport-by-airport geometry patches (such as `LICC`) by adding automatic open-ring stitching for OSM apron ways/multipolygons, native MSFS BGL runway/taxiway/parking/apron graph fusion when OSM coverage is incomplete, backtrack runway connectivity validation, and automatic oriented bounding apron synthesis around orphan stands.

---

## Version 2.0.5

### 🚀 Improvements & Performance Overhaul
- **Built-in One-Click Automatic GitHub Updater:**
  - Added an integrated automatic updater directly in the main chart bar that checks GitHub Releases, downloads updates with live progress, updates the MSFS In-Game/EFB package in `Community`, preserves user settings/session files, and restarts `GateFinder.exe` automatically.
- **SimBrief / MSFS Aircraft & Airport Mismatch Modal:**
  - Added a minimalist 3-option mismatch modal on both Desktop and MSFS In-Game Panel / EFB (`Open SimBrief` with automatic new-OFP polling, `Use MSFS Aircraft`, `Keep SimBrief OFP`) whenever your spawned MSFS aircraft or airport differs from your SimBrief OFP.
- **World's 50 Largest Airports Full Geometry Audit & Repair (`geom_v=4`):**
  - Audited, repaired, and pre-cached complete `geom_v=4` Lido vector surface charts for the **50 largest airports worldwide by surface area** (`OEDF`, `OMDW`, `KDEN`, `OEJN`, `WMKK`, `KATL`, `LTFM`, `KDFW`, `OERK`, `KMCO`, `KIAD`, `ZBAD`, `KIAH`, `KMCI`, `ZSPD`, `HECA`, `VTBS`, `LFPG`, `KSLC`, `LEMD`, `OMDB`, `KORD`, `LIRF`, `EHAM`, `CYMX`, `KMEM`, `UUDD`, `OTHH`, `EDDF`, `RJTT`, `ESSA`, `KMSP`, `CYYZ`, `YSSY`, `YBBN`, `VIDP`, `KDTW`, `KSFO`, `ZBAA`, `KCLT`, `KJFK`, `WSSS`, `WMKP`, `LEBL`, `EDDM`, `FAOR`, `RCTP`, `RPLL`, `VHHH`, `LOWW`, `LSZH`, `LFPO`, `RKSI`).
  - Guaranteed 100% full-field runway extents, remote satellite aprons, perimeter taxiways, and terminal footprints—shipped ready-to-fly offline in `taxi_charts_cache.json`.
- **Major Desktop UI & Moving-Map Performance Optimization:**
  - **Localized GDI Route Rendering:** Split active taxi route rendering into a static route tail and a localized dynamic nose segment (`~40×40 px`), eliminating full-canvas Windows GDI repaints during taxiing (`~38×` faster map updates on dense hubs like `EDDF`, `LFPG`, and `KORD`).
  - **Spatial-Grid A\* Router & Wide-Apron Hysteresis:** Added `0.002°` spatial-grid node lookup, pre-indexed taxiway edges, parked/rollout route memoization, background SimBrief graph pre-warming, and `28 m` off-node hysteresis on wide aprons to completely eliminate periodic multi-second moving-map freezes.
  - **Zero-Blocking Airport Resolution & Low-Overhead SimConnect Drain:** Resolved distant runways (e.g., `EHAM` `18R` Polderbaan) locally in `< 0.5 ms` without blocking Overpass HTTP calls, added stationary SimConnect anti-jitter stabilization (`0 %` idle CPU at the gate), and switched SimConnect to non-blocking bounded packet draining.

### 🐛 Bug Fixes (from v2.0.4)
- **Clean MSFS 2020 / 2024 Shutdown (`RECV_QUIT` & Handle Release):** Fixed an issue where MSFS or Gaming Services could remain stuck running on exit by actively handling SimConnect `RECV_QUIT` and immediately closing the native `SimConnect.dll` handle when the simulator exits.
- **Passenger Airliner `WF` Suffix Cargo Fix:** Fixed a false Cargo (`CAR`) classification when spawning passenger airliners with `WF` (Wingtip Fence) model titles such as `FENIXA320 CFM WF`, and added MSFS 2024 `LIVERY NAME` airline extraction.
- **SayIntentions.AI Progressive Taxi Stability:** Prevented SayIntentions breadcrumb prefix trimming from triggering redundant UI re-renders while taxiing.

---

## Version 2.0.4

### 🚀 New Features & Roadmap Additions
- **Native MSFS 2024 Tablet EFB Integration:**
  - GateFinder is now embedded as a dedicated app right inside the **native MSFS 2024 tablet EFB**, featuring a tailored cockpit layout and full real-time synchronization with the desktop and web apps.
- **Fenix A320 Family Cockpit EFB Integration (A319 / A320 / A321):**
  - GateFinder can now be launched directly from the **Fenix tablet home screen** (both Captain and First Officer EFBs), behaving like a native Fenix app (including the tablet Home button and power/boot states).
- **Dedicated EFB & Lifecycle Controls in Settings:**
  - Added one-click Install/Uninstall and Enable/Disable controls for both the MSFS EFB/In-Game Panel and the Fenix EFB, plus a new **"Auto-Quit GateFinder automatically when MSFS closes"** option.
- **Interactive Taxiway Route Editing (VATSIM / IVAO / VR Mode):**
  - Click directly on taxiway labels on the Lido chart (or pills in the sidebar) to build, toggle, or override your taxi clearance on the fly (`Auto` / `Clear` modes). Recalculates the green A* taxi route through your selected taxiways in real time and acts as an instant visual notepad so you never have to scramble to write down ATC taxi instructions (especially in VR!).
- **SayIntentions.AI Full Taxiway Route Sync & BeyondATC Override Sync:**
  - Extended the **SayIntentions.AI** integration to automatically parse full `"taxi via ..."` clearances, pre-assigned departure/arrival stands, active runways, and VFR/CTAF self-announce traffic—matching the seamless **BeyondATC** workflow.
  - **Automatic SayIntentions.AI SAPI Key Detection:** Automatically detects your local SayIntentions SAPI key and displays it in Settings.
  - **BeyondATC Arrival Gate Pre-Assignment & Dropdown Sync:** Displays BeyondATC's pre-assigned arrival gate early and immediately updates GateFinder and GSX Pro if you manually choose a different gate from the BeyondATC dropdown menu.
- **General Aviation (`GA`), Business Aviation (`BIZ`) & Direct Live MSFS Flight Mode (No SimBrief Required):**
  - Dedicated support for GA props, turboprops (`C172`, `TBM9`, `PC12`, `DA62`, `SR22`, etc.), and business jets (`Falcon`, `Global`, `Challenger`, `Gulfstream`, `Citation`, `Phenom`, `PC-24`)—automatically prioritizing GA ramps, FBOs, and non-jetway stands matching your aircraft's exact wingspan instead of commercial airliner gates.
  - Fly directly in MSFS without generating a SimBrief OFP: GateFinder detects live airport/aircraft mismatches via SimConnect (including small VFR airfields via OpenStreetMap fallback) and lets you load your live MSFS flight in one click.
- **Bonus — Automatic Cargo (`CAR`) & Military (`Mil`) Stand Dispatch:**
  - **Automatic Cargo Detection:** Recognizes 60+ dedicated cargo airlines (`FDX`, `UPS`, `CLX`, `DHK`, `GEC`, `BOX`, `GTI`, `CKS`, `SQC`, `AZG`, `TAY`, `ABR`, `BCS`, `CMA`, etc.) and freighter aircraft/liveries (`777F`, `747-8F`, `BCF`, `P2F`, `BDSF`, `SkyCargo`, etc.), assigning Cargo Aprons automatically without needing to enable *Force Cargo Mode*.
  - **Automatic Military (`Mil`) Dispatch:** Recognizes military fighters/trainers (`Rafale`, `Mirage 2000`, `Eurofighter`, `F-16`, `F/A-18`, `F-35`, `PC-21`, `Alpha Jet`, etc.), heavy military transports/tankers (`A400M Atlas`, `C-17`, `C-130J`, `A330 MRTT`, `KC-135`, `KC-46`, `AWACS`), and Air Force callsigns (`COTAM`/`FAF`, `RCH`, `RRR`/`ASCOT`, `GAF`, `BAF`, etc.). Prioritizes **`Mil`** stands with smart fallback at civilian airports.
- **Native SimConnect Reposition (`Warp`) Fallback:**
  - Direct SimConnect aircraft teleportation and heading alignment to the selected stand if GSX Pro is not installed, not running, or unresponsive.
- **MARS Multi-Stand Bay Resolution & Overlap Protection:**
  - Automatically selects the sub-stand variant (`A 4` widebody vs. `A 41` narrowbody) matching your aircraft's wingspan and protects overlapping MARS stands from AI traffic collisions.
- **Configurable Map Follow Refresh Rate (`5 Hz / 10 Hz / 20 Hz`):**
  - Added a new refresh rate selector in Settings (`5 Hz Eco`, `10 Hz Balanced`, `20 Hz Ultra Smooth`) with sub-centimeter GPS precision and viewport frustum culling for ultra-smooth `Follow + Hdg Up` tracking with zero FPS impact.

### 🐛 Bug Fixes (from v2.0.3)
- **4K & Extreme Windows DPI Scaling Fix (200%–250%+):** Added DPI-aware window sizing and a smooth mouse-wheel scrollable Settings panel so that bottom controls (like the In-Game Panel / EFB installers and Uninstall button) never get cut off on heavily scaled 4K displays.
- **`Follow + Hdg Up` Aircraft Centering & Smart Zoom Stability:** Fixed viewport offset drift in `Follow + Hdg Up` mode so the aircraft symbol stays locked at the exact center of the map, and replaced bounding-box zoom with a heading-invariant radial smart zoom to eliminate erratic zoom jumps during 90° turns.
- **Arrival High-Speed Runway Exit Disambiguation:** Fixed an issue during landing roll where passing the first of two closely spaced runway exits (e.g., at EBBR) could leave both exits displayed until vacating the runway.
- **MARS Overlapping Stand AI Traffic Clearing:** Fixed an issue where MSFS AI aircraft parked on an overlapping adjacent sub-stand (`L`/`R` or widebody/narrowbody shared bay) were not cleared alongside the primary stand.
