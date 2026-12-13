if (typeof TemplateElement === "undefined") {
    window.TemplateElement = class extends HTMLElement {
        connectedCallback() {}
        disconnectedCallback() {}
    };
}

class GSXGateFinderPanel extends TemplateElement {
    constructor() {
        super();
        this.activePhase = "departure";
        this.manualPhaseOverride = false;
        this.themeMode = "night"; // "night" or "day"
        this.viewMode = "route";  // "route" (AGC) or "terminal" (APC)
        this.followAircraft = false;
        this.headingUp = false;
        this.followUserZoomMpp = null;
        this.followPanLatOffset = 0.0;
        this.followPanLonOffset = 0.0;
        this.lastLiveStatus = null;
        this.centerLat = 0.0;
        this.centerLon = 0.0;
        this.metersPerPixel = 4.0;
        this.initialFitDone = false;
        this.isDragging = false;
        this.dragOriginX = 0;
        this.dragOriginY = 0;
        this.dragTotalDX = 0;
        this.dragTotalDY = 0;
        this.dragStartLat = 0.0;
        this.dragStartLon = 0.0;
        this.dragCanvasX = 0;
        this.dragCanvasY = 0;
        this.dragSettleTimer = null;
        this.wheelSettleTimer = null;
        this.wheelScale = 1.0;
        this.wheelTX = 0.0;
        this.wheelTY = 0.0;
        this.canvasW = 0;
        this.canvasH = 0;
        this.basePad = 140;
        this.lastBaseKey = "";
        this.rafPending = false;
        this.currentData = null;
        this.rawCharts = {};
        this.fastCharts = {};
        this.chartStandRevs = {};
        this.lastSidebarSig = "";
        this.lastChartSig = "";
        this.initialSizeResetDone = false;
        this.standHitboxes = [];
        this.rwyHitboxes = [];
        this.twyHitboxes = [];
        this.sidebarCollapsed = false;
        this._lastToolbarStateSig = "";
        this.panelUiScaleSteps = [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5];
        this.panelUiScale = 1.0;
        this._userDraggedSidebar = false;
        this._taxiViaInFlight = false;
        this._taxiViaQueue = [];
        this._clientTaxiVia = { departure: null, arrival: null };
        this._clientTaxiViaIcao = { departure: "", arrival: "" };
    }

    getUiScale() {
        if (window.IS_MSFS_EFB_APP) return 1.0;
        let s = Number(this.panelUiScale || 1.0);
        return (isFinite(s) && s >= 1.0 && s <= 2.5) ? s : 1.0;
    }

    scPx(baseVal, scaleOverride) {
        let s = (scaleOverride !== undefined && scaleOverride !== null) ? scaleOverride : this.getUiScale();
        return (Math.round(baseVal * s * 10) / 10) + "px";
    }

    loadSavedPanelUiScale() {
        if (window.IS_MSFS_EFB_APP) return 1.0;
        let raw = null;
        try {
            if (typeof GetStoredData === "function") {
                let v = GetStoredData("GF_PANEL_UI_SCALE");
                if (v !== null && v !== undefined && String(v).trim() !== "") raw = v;
            }
        } catch (e) {}
        if (raw === null) {
            try {
                if (window.localStorage) {
                    let v2 = window.localStorage.getItem("gf_panel_ui_scale");
                    if (v2 !== null && v2 !== undefined && String(v2).trim() !== "") raw = v2;
                }
            } catch (e) {}
        }
        let parsed = parseFloat(raw);
        if (!isFinite(parsed) || parsed < 1.0 || parsed > 2.5) return 1.0;
        let steps = this.panelUiScaleSteps || [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5];
        let best = steps[0];
        let bestD = Math.abs(parsed - best);
        for (let i = 1; i < steps.length; i++) {
            let d = Math.abs(parsed - steps[i]);
            if (d < bestD) { bestD = d; best = steps[i]; }
        }
        return best;
    }

    savePanelUiScale(val) {
        let strVal = String(val);
        try {
            if (typeof SetStoredData === "function") SetStoredData("GF_PANEL_UI_SCALE", strVal);
        } catch (e) {}
        try {
            if (window.localStorage) window.localStorage.setItem("gf_panel_ui_scale", strVal);
        } catch (e) {}
    }

    stepPanelUiScale(delta) {
        if (window.IS_MSFS_EFB_APP) return;
        let steps = this.panelUiScaleSteps || [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5];
        let cur = this.getUiScale();
        let curIdx = 0;
        let bestD = 999;
        for (let i = 0; i < steps.length; i++) {
            let d = Math.abs(steps[i] - cur);
            if (d < bestD) { bestD = d; curIdx = i; }
        }
        let nextIdx = Math.max(0, Math.min(steps.length - 1, curIdx + delta));
        if (nextIdx !== curIdx) {
            this._userDraggedSidebar = false;
            this.applyPanelUiScale(steps[nextIdx], true);
        }
    }

    applyPanelUiScale(scaleVal, persist) {
        if (window.IS_MSFS_EFB_APP) return;
        let s = Number(scaleVal);
        if (!isFinite(s)) s = 1.0;
        s = Math.max(1.0, Math.min(2.5, Math.round(s * 100) / 100));
        this.panelUiScale = s;
        if (persist) {
            this.savePanelUiScale(s);
        }

        let btnDown = this.querySelector("#BtnUiScaleDown");
        let btnUp = this.querySelector("#BtnUiScaleUp");
        let btnPct = this.querySelector("#BtnUiScaleReset");
        if (btnPct) {
            btnPct.textContent = Math.round(s * 100) + "%";
            btnPct.classList.toggle("scaled", s > 1.01);
        }
        if (btnDown) btnDown.classList.toggle("disabled", s <= 1.01);
        if (btnUp) btnUp.classList.toggle("disabled", s >= 2.49);

        // Update Lido vector chart tag scale proportionally for VR legibility
        window.GF_STAND_TAG_SCALE = (s > 1.01) ? Math.min(1.75, 1.0 + (s - 1.0) * 0.55) : 1.0;

        // Inject/update dynamic scale stylesheet ONLY when scaled (> 100%) to guarantee 0 visual diff at 100%
        let stEl = document.getElementById("GFPanelUiScaleStyle");
        if (s <= 1.01) {
            if (stEl) stEl.textContent = "";
        } else {
            if (!stEl) {
                stEl = document.createElement("style");
                stEl.id = "GFPanelUiScaleStyle";
                (document.head || this).appendChild(stEl);
            }
            let px = (v, mult) => (Math.round(v * (mult || s) * 10) / 10) + "px";
            let hdrFontS = Math.min(2.0, s);
            let hdrBoxS = 1.0 + (s - 1.0) * 0.48;
            let padS = 1.0 + (s - 1.0) * 0.45;
            let spS = 1.0 + (s - 1.0) * 0.45;
            let scaleBtnS = Math.min(1.28, s);
            let btnS = Math.min(1.55, s);
            let modalS = Math.min(1.75, s);
            let wrapPhaseCss = s >= 1.45 ? "flex-wrap: wrap !important;" : "";
            let wrapTopBarCss = s >= 1.4 ? "flex-wrap: wrap !important;" : "";
            stEl.textContent = `
                gsx-gatefinder-panel.is-ingame-panel .header-row {
                    min-height: ${px(56, hdrBoxS)} !important;
                    padding: ${px(7, padS)} ${px(12, padS)} !important;
                    margin-bottom: ${px(8, spS)} !important;
                    flex-wrap: wrap !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .flight-pills {
                    flex-wrap: wrap !important;
                    align-items: center !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .airline-wide-logo {
                    width: ${px(92, hdrBoxS)} !important;
                    height: ${px(40, hdrBoxS)} !important;
                    margin-right: ${px(10, spS)} !important;
                    margin-top: ${px(3, spS)} !important;
                    margin-bottom: ${px(3, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .pill-badge {
                    min-height: ${px(40, hdrBoxS)} !important;
                    height: auto !important;
                    padding: ${px(7, padS)} ${px(15, padS)} !important;
                    font-size: ${px(14.5, hdrFontS)} !important;
                    line-height: 1.15 !important;
                    margin-right: ${px(9, spS)} !important;
                    margin-top: ${px(3, spS)} !important;
                    margin-bottom: ${px(3, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .pill-badge:last-child {
                    margin-right: 0 !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .phase-card {
                    min-height: ${px(52, hdrBoxS)} !important;
                    padding: ${px(7, padS)} ${px(12, padS)} !important;
                    ${wrapPhaseCss}
                }
                gsx-gatefinder-panel.is-ingame-panel #TabDep {
                    margin-right: ${px(8, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .phase-title {
                    font-size: ${px(15, hdrFontS)} !important;
                    margin-right: ${px(12, spS)} !important;
                    margin-top: ${px(3, spS)} !important;
                    margin-bottom: ${px(3, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .phase-mini-pill {
                    min-height: ${px(36, hdrBoxS)} !important;
                    height: auto !important;
                    min-width: ${px(58, hdrBoxS)} !important;
                    padding: ${px(6, padS)} ${px(13, padS)} !important;
                    font-size: ${px(14, hdrFontS)} !important;
                    line-height: 1.15 !important;
                    margin-right: ${px(8, spS)} !important;
                    margin-top: ${px(3, spS)} !important;
                    margin-bottom: ${px(3, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .phase-mini-pill:last-child {
                    margin-right: 0 !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .efb-card {
                    padding: ${px(12, padS)} ${px(12, padS)} !important;
                    margin-bottom: ${px(9, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .efb-card:last-child {
                    margin-bottom: 0 !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .panel-scale-controls {
                    margin-left: ${px(10, spS)} !important;
                    margin-top: ${px(3, spS)} !important;
                    margin-bottom: ${px(3, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .panel-scale-btn,
                gsx-gatefinder-panel.is-ingame-panel .panel-scale-pct {
                    min-height: ${px(34, scaleBtnS)} !important;
                    height: ${px(34, scaleBtnS)} !important;
                    font-size: ${px(13, scaleBtnS)} !important;
                    padding: 0 ${px(9, scaleBtnS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .panel-scale-btn {
                    min-width: ${px(34, scaleBtnS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .panel-scale-pct {
                    min-width: ${px(50, scaleBtnS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel #BtnUiScaleReset,
                gsx-gatefinder-panel.is-ingame-panel #BtnUiScaleUp {
                    margin-left: ${px(6, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .chart-top-bar {
                    min-height: ${px(48, btnS)} !important;
                    padding: ${px(6, padS)} ${px(12, padS)} !important;
                    ${wrapTopBarCss}
                }
                gsx-gatefinder-panel.is-ingame-panel .sc-status-pill {
                    height: ${px(34, btnS)} !important;
                    font-size: ${px(12.5, btnS)} !important;
                    padding: 0 ${px(13, padS)} !important;
                    margin-right: ${px(8, spS)} !important;
                    margin-top: ${px(2, spS)} !important;
                    margin-bottom: ${px(2, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .chart-toolbar {
                    flex-wrap: wrap !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .chart-btn {
                    min-width: ${px(42, btnS)} !important;
                    min-height: ${px(34, btnS)} !important;
                    height: ${px(34, btnS)} !important;
                    padding: 0 ${px(12, padS)} !important;
                    font-size: ${px(13, btnS)} !important;
                    margin-left: ${px(7, spS)} !important;
                    margin-top: ${px(2, spS)} !important;
                    margin-bottom: ${px(2, spS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .chart-btn:first-child {
                    margin-left: 0 !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .map-collapsed-apt-title {
                    font-size: ${px(14, btnS)} !important;
                    max-width: 560px !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .chart-footer-hint {
                    font-size: ${px(9, Math.min(1.75, s))} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .status-message-box .status-title {
                    font-size: ${px(22, modalS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .status-message-box .status-text {
                    font-size: ${px(15, modalS)} !important;
                    max-width: ${Math.round(480 * modalS)}px !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .status-message-box .status-hint {
                    font-size: ${px(13, modalS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .atc-modal-card {
                    max-width: ${Math.min(720, Math.round(390 * modalS))}px !important;
                    padding: ${px(14, modalS)} ${px(16, modalS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .atc-modal-header {
                    font-size: ${px(11, modalS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .atc-modal-text {
                    font-size: ${px(12, modalS)} !important;
                }
                gsx-gatefinder-panel.is-ingame-panel .atc-modal-btn {
                    font-size: ${px(11, modalS)} !important;
                    padding: ${px(7, modalS)} ${px(10, modalS)} !important;
                }
            `;
        }

        // Proportionally widen #LeftSidebar so larger VR text breathes without hiding the map
        let leftSb = this.querySelector("#LeftSidebar");
        let workspace = this.querySelector("#WorkspaceArea");
        if (leftSb && !this._userDraggedSidebar) {
            if (s <= 1.01) {
                leftSb.style.removeProperty("width");
                leftSb.style.removeProperty("min-width");
            } else {
                let wsW = (workspace && workspace.getBoundingClientRect().width) || window.innerWidth || 1200;
                let wantW = Math.round(320 * Math.min(2.05, s));
                let maxAllowed = Math.max(300, Math.floor(wsW * 0.62));
                let effW = Math.min(wantW, maxAllowed);
                let effMinW = Math.min(effW, Math.round(268 * Math.min(1.5, s)));
                leftSb.style.setProperty("width", effW + "px", "important");
                leftSb.style.setProperty("min-width", effMinW + "px", "important");
            }
        }

        // Invalidate cached DOM signatures & re-render smoothly
        this.lastSidebarSig = "";
        ["#TabDep", "#TabArr", "#TrafficPillsContainer", "#InFlightStandbyOverlay"].forEach(sel => {
            let el = this.querySelector(sel);
            if (el) el.removeAttribute("data-key");
        });
        let cpWrap = this.querySelector("#ClearancePillsContainer");
        if (cpWrap) cpWrap.removeAttribute("data-sig");

        if (this.currentData) {
            this.renderData(this.currentData, true);
        }
        requestAnimationFrame(() => {
            this.updateCanvasMetrics();
            this.lastBaseKey = "";
            this.drawChart();
        });
    }

    sanitizeText(str) {
        return String(str || "")
            .replace(/\s*[\u2022\u00b7\u25aa\u25cf]\s*/g, " - ")
            .replace(/[\u2794\u2192]/g, "->")
            .trim();
    }

    getApiBase() {
        try {
            if (window.location && (window.location.protocol === "http:" || window.location.protocol === "https:") && window.location.host) {
                return window.location.protocol + "//" + window.location.host;
            }
        } catch (e) {}
        return "http://127.0.0.1:8420";
    }

    getCamaieu(data) {
        let d = data || this.currentData || {};
        if (d.camaieu_palette && d.camaieu_palette.s1) {
            return d.camaieu_palette;
        }
        return {
            s1: "#578DA8",
            s2: "#517B90",
            s3: "#4A6C7D",
            s4: "#435D6B",
            s5: "#4E788E",
            s6: "#3F5663",
            accent: "#66A1BE",
            card_bg: "#1B1E24",
            card_sel_bg: "#25343D",
            card_hover_bg: "#1D2930",
            subcard_bg: "#1B1E24"
        };
    }

    brightenForText(hex, mix = 0.44) {
        let h = String(hex || "#578DA8").replace("#", "").trim();
        if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
        let r = parseInt(h.slice(0, 2), 16);
        let g = parseInt(h.slice(2, 4), 16);
        let b = parseInt(h.slice(4, 6), 16);
        if (isNaN(r) || isNaN(g) || isNaN(b)) return "#7DD3FC";
        r = Math.min(255, Math.round(r + (255 - r) * mix));
        g = Math.min(255, Math.round(g + (255 - g) * mix));
        b = Math.min(255, Math.round(b + (255 - b) * mix));
        return "#" + [r, g, b].map(x => x.toString(16).padStart(2, "0")).join("").toUpperCase();
    }

    injectCoreStyles() {
        if (window.IS_MSFS_EFB_APP) return;
        if (document.getElementById("GFStyleOverrideV203")) return;
        let st = document.createElement("style");
        st.id = "GFStyleOverrideV203";
        st.textContent = `
            gsx-gatefinder-panel {
                display: flex !important;
                flex-direction: column !important;
                width: 100% !important;
                height: 100% !important;
                background-color: rgba(18, 20, 26, 0.98) !important;
                border-radius: 10px !important;
                padding: 4px 8px 8px 8px !important;
                font-family: 'Open Sans', sans-serif !important;
                color: #ffffff !important;
                box-sizing: border-box !important;
                overflow: hidden !important;
            }
            gsx-gatefinder-panel.is-ingame-panel ingame-ui-header .title,
            gsx-gatefinder-panel.is-ingame-panel .ingameUiHeaderTitle {
                display: inline-block !important;
                visibility: visible !important;
                color: #ffffff !important;
                font-weight: bold !important;
            }
            .top-bar {
                display: flex !important;
                flex-direction: column !important;
                margin-bottom: 8px !important;
                flex-shrink: 0 !important;
            }
            .header-row {
                display: flex !important;
                align-items: center !important;
                justify-content: space-between !important;
                background-color: #1B1E24 !important;
                border-radius: 10px !important;
                min-height: 60px !important;
                padding: 10px 14px !important;
                margin-bottom: 8px !important;
            }
            .flight-pills {
                display: flex !important;
                align-items: center !important;
                flex-wrap: wrap !important;
            }
            .airline-wide-logo {
                width: 92px !important;
                height: 40px !important;
                border-radius: 7px !important;
                object-fit: contain !important;
                background-color: #ffffff !important;
                flex-shrink: 0 !important;
                display: block !important;
                margin-right: 10px !important;
            }
            .pill-badge {
                display: inline-flex !important;
                align-items: center !important;
                justify-content: center !important;
                min-height: 44px !important;
                height: 44px !important;
                background-color: #578DA8 !important;
                color: #ffffff !important;
                padding: 0 20px !important;
                border-radius: 8px !important;
                font-weight: bold !important;
                font-size: 14.5px !important;
                line-height: 1 !important;
                white-space: nowrap !important;
                margin-right: 10px !important;
                cursor: default !important;
                box-sizing: border-box !important;
            }
            .phase-tabs-row {
                display: flex !important;
                flex-direction: row !important;
                width: 100% !important;
            }
            .phase-card {
                flex: 1 !important;
                display: flex !important;
                align-items: center !important;
                justify-content: center !important;
                background-color: #1B1E24;
                min-height: 60px !important;
                padding: 12px 18px !important;
                border-radius: 10px !important;
                cursor: pointer !important;
                user-select: none !important;
                white-space: nowrap !important;
                overflow: hidden !important;
                box-sizing: border-box !important;
            }
            #TabDep {
                margin-right: 8px !important;
            }
            .phase-title {
                font-weight: bold !important;
                font-size: 15px !important;
                color: #ffffff !important;
                margin-right: 14px !important;
                letter-spacing: 0.5px !important;
            }
            .phase-mini-pill {
                display: inline-flex !important;
                align-items: center !important;
                justify-content: center !important;
                min-height: 38px !important;
                min-width: 64px !important;
                height: 38px !important;
                padding: 0 18px !important;
                border-radius: 8px !important;
                font-weight: bold !important;
                font-size: 14px !important;
                color: #ffffff !important;
                white-space: nowrap !important;
                margin-right: 8px !important;
                box-sizing: border-box !important;
            }
            .workspace-area {
                display: flex !important;
                flex-direction: row !important;
                flex: 1 1 auto !important;
                min-height: 0 !important;
                min-width: 0 !important;
                overflow: hidden !important;
            }
            .left-sidebar {
                width: 320px;
                min-width: 268px;
                max-width: 65%;
                margin-right: 0 !important;
                display: flex !important;
                flex-direction: column !important;
                min-height: 0 !important;
                flex-shrink: 0 !important;
                box-sizing: border-box !important;
                overflow-y: auto !important;
                scrollbar-width: none !important;
            }
            .left-sidebar::-webkit-scrollbar {
                width: 0px !important;
                height: 0px !important;
                display: none !important;
            }
            .sidebar-splitter {
                position: relative !important;
                width: 14px !important;
                flex-shrink: 0 !important;
                cursor: ew-resize !important;
                display: flex !important;
                align-items: center !important;
                justify-content: center !important;
                user-select: none !important;
                -webkit-user-select: none !important;
                z-index: 35 !important;
            }
            .sidebar-splitter-grip {
                display: none !important;
            }
            .sidebar-toggle-handle {
                position: absolute !important;
                left: 50% !important;
                top: 50% !important;
                transform: translate(-50%, -50%) !important;
                width: 18px !important;
                height: 44px !important;
                display: flex !important;
                align-items: center !important;
                justify-content: center !important;
                cursor: pointer !important;
                z-index: 42 !important;
                pointer-events: auto !important;
                touch-action: manipulation !important;
                user-select: none !important;
                -webkit-user-select: none !important;
                background: transparent !important;
                border: none !important;
            }
            .sidebar-toggle-handle polygon {
                fill: #64748B !important;
            }
            .sidebar-toggle-handle:hover polygon {
                fill: #CBD5E1 !important;
            }
            gsx-gatefinder-panel.sidebar-collapsed .left-sidebar,
            body.sidebar-collapsed gsx-gatefinder-panel .left-sidebar {
                display: none !important;
            }
            gsx-gatefinder-panel.sidebar-collapsed .sidebar-splitter,
            body.sidebar-collapsed gsx-gatefinder-panel .sidebar-splitter {
                display: flex !important;
                width: 16px !important;
                cursor: default !important;
            }
            gsx-gatefinder-panel.sidebar-collapsed .sidebar-splitter-grip,
            body.sidebar-collapsed gsx-gatefinder-panel .sidebar-splitter-grip {
                display: none !important;
            }
            .map-collapsed-apt-title {
                display: none;
                align-items: center !important;
                color: #ffffff !important;
                font-size: 14px !important;
                font-weight: 800 !important;
                margin-left: 10px !important;
                padding: 0 8px !important;
                white-space: nowrap !important;
                overflow: hidden !important;
                text-overflow: ellipsis !important;
                max-width: 380px !important;
            }
            gsx-gatefinder-panel.sidebar-collapsed .map-collapsed-apt-title,
            body.sidebar-collapsed gsx-gatefinder-panel .map-collapsed-apt-title {
                display: inline-flex !important;
            }
            #TrafficPillsContainer {
                scrollbar-width: none !important;
            }
            #TrafficPillsContainer::-webkit-scrollbar {
                width: 0px !important;
                display: none !important;
            }
            .efb-card {
                background-color: #1B1E24 !important;
                border-radius: 10px !important;
                padding: 14px 12px !important;
                margin-bottom: 8px !important;
                box-sizing: border-box !important;
                flex-shrink: 0 !important;
            }
            .efb-card:last-child {
                margin-bottom: 0 !important;
            }
            .efb-card-expand {
                flex: 1 1 auto !important;
                display: flex !important;
                flex-direction: column !important;
                min-height: 0 !important;
            }
            .right-chart-pane {
                flex: 1 1 auto !important;
                display: flex !important;
                flex-direction: column !important;
                background-color: #1B1E24 !important;
                border-radius: 10px !important;
                overflow: hidden !important;
                min-width: 240px !important;
                min-height: 0 !important;
            }
            .chart-top-bar {
                position: relative !important;
                z-index: 65 !important;
                pointer-events: auto !important;
                min-height: 50px !important;
                background-color: #1B1E24 !important;
                display: flex !important;
                align-items: center !important;
                justify-content: space-between !important;
                padding: 7px 12px !important;
                flex-shrink: 0 !important;
            }
            .sc-status-pill {
                display: inline-flex !important;
                align-items: center !important;
                height: 36px !important;
                background-color: #2B303B !important;
                color: #ffffff !important;
                font-size: 12.5px !important;
                font-weight: bold !important;
                padding: 0 14px !important;
                border-radius: 8px !important;
                white-space: nowrap !important;
            }
            .chart-toolbar {
                position: relative !important;
                z-index: 66 !important;
                pointer-events: auto !important;
                display: flex !important;
                align-items: center !important;
            }
            .chart-btn {
                position: relative !important;
                z-index: 67 !important;
                pointer-events: auto !important;
                touch-action: manipulation !important;
                -webkit-user-select: none !important;
                display: inline-flex !important;
                align-items: center !important;
                justify-content: center !important;
                min-width: 44px !important;
                min-height: 38px !important;
                height: 38px !important;
                background-color: #2B303B;
                color: #ffffff !important;
                padding: 0 16px !important;
                border-radius: 8px !important;
                font-size: 13px !important;
                font-weight: bold !important;
                cursor: pointer !important;
                user-select: none !important;
                white-space: nowrap !important;
                margin-left: 6px !important;
            }
            .panel-scale-controls {
                display: inline-flex !important;
                align-items: center !important;
                flex-shrink: 0 !important;
                margin-left: 12px !important;
                user-select: none !important;
                -webkit-user-select: none !important;
            }
            .panel-scale-btn,
            .panel-scale-pct {
                display: inline-flex !important;
                align-items: center !important;
                justify-content: center !important;
                min-height: 34px !important;
                height: 34px !important;
                background-color: #2B303B !important;
                color: #E2E8F0 !important;
                border: 1px solid rgba(255, 255, 255, 0.12) !important;
                border-radius: 7px !important;
                font-size: 13px !important;
                font-weight: 800 !important;
                cursor: pointer !important;
                box-sizing: border-box !important;
                white-space: nowrap !important;
                touch-action: manipulation !important;
            }
            #BtnUiScaleReset,
            #BtnUiScaleUp {
                margin-left: 6px !important;
            }
            .panel-scale-btn {
                min-width: 36px !important;
                padding: 0 10px !important;
            }
            .panel-scale-pct {
                min-width: 52px !important;
                padding: 0 10px !important;
                color: #94A3B8 !important;
            }
            .panel-scale-pct.scaled {
                color: #38BDF8 !important;
                border-color: rgba(56, 189, 248, 0.55) !important;
            }
            .panel-scale-btn.disabled {
                opacity: 0.42 !important;
                cursor: default !important;
            }
            .chart-btn:first-child {
                margin-left: 0 !important;
            }
        `;
        (document.head || this).appendChild(st);
    }

    connectedCallback() {
        super.connectedCallback();
        let self = this;
        this.classList.add("is-ingame-panel");
        this.injectCoreStyles();

        function forceTitle() {
            self.classList.add("is-ingame-panel");
            let verStr = (self.currentData && self.currentData.app_version) ? String(self.currentData.app_version) : "2.1.5";
            let fullTitle = "GATEFINDER V" + verStr.replace(/^V/i, "");
            let ui = document.querySelector("ingame-ui");
            if (ui) {
                if (ui.getAttribute("title") !== fullTitle) {
                    ui.setAttribute("title", fullTitle);
                }
                if (typeof ui.setTitle === "function") {
                    try { ui.setTitle(fullTitle); } catch (e) {}
                }
                ui.setAttribute("resize", "both");
                ui.classList.remove("minimized");
                if (ui.m_MainDisplay) ui.m_MainDisplay.classList.remove("hidden");
            }
            let mainDisp = document.querySelector("#MainDisplay");
            if (mainDisp) mainDisp.classList.remove("hidden");
            if (!window.IS_MSFS_EFB_APP && typeof Coherent !== "undefined" && window.innerHeight > 0 && window.innerHeight < 200) {
                let pid = (ui && ui.panelID) ? ui.panelID : "PANEL_GATEFINDER";
                try {
                    Coherent.trigger("UPDATE_PANEL_HEIGHT", pid, 540);
                } catch (e) {}
            }
            let header = document.querySelector("ingame-ui-header");
            if (header) {
                if (header.getAttribute("title") !== fullTitle) {
                    header.setAttribute("title", fullTitle);
                }
                if (typeof header.setTitle === "function") {
                    try { header.setTitle(fullTitle); } catch (e) {}
                }
                if (header.shadowRoot) {
                    let titleElem = header.shadowRoot.querySelector(".title, .ingameUiHeaderTitle, h1");
                    if (titleElem) {
                        if (titleElem.innerText !== fullTitle) titleElem.innerText = fullTitle;
                        titleElem.style.display = "inline-block";
                        titleElem.style.visibility = "visible";
                    }
                    let srNodes = header.shadowRoot.querySelectorAll("*");
                    for (let i = 0; i < srNodes.length; i++) {
                        let el = srNodes[i];
                        if (el.children.length === 0 && el.textContent) {
                            let t = el.textContent.trim().toUpperCase();
                            if (t.indexOf("GATEFINDER") === 0 || t === "PANEL_GATEFINDER" || t === "GSX GATEFINDER") {
                                if (el.textContent !== fullTitle) el.textContent = fullTitle;
                            }
                        }
                    }
                }
                let directTitle = header.querySelector(".title, .ingameUiHeaderTitle, h1");
                if (directTitle) {
                    if (directTitle.innerText !== fullTitle) directTitle.innerText = fullTitle;
                    directTitle.style.display = "inline-block";
                    directTitle.style.visibility = "visible";
                }
                let allHdrNodes = header.querySelectorAll("*");
                for (let i = 0; i < allHdrNodes.length; i++) {
                    let el = allHdrNodes[i];
                    if (el.children.length === 0 && el.textContent) {
                        let t = el.textContent.trim().toUpperCase();
                        if (t.indexOf("GATEFINDER") === 0 || t === "PANEL_GATEFINDER" || t === "GSX GATEFINDER") {
                            if (el.textContent !== fullTitle) el.textContent = fullTitle;
                        }
                    }
                }
            }
        }
        this._forceTitleFn = forceTitle;

        setTimeout(forceTitle, 300);
        setTimeout(forceTitle, 1200);
        setTimeout(forceTitle, 2800);

        setTimeout(() => {
            self.init();
        }, 350);
    }

    init() {
        this._lastPollTs = 0;
        this._fetchInFlight = false;
        this._fetchStartedAt = 0;
        this._fetchReqSeq = 0;
        this._lastFlightSig = "";
        this._backendDisconnected = false;
        this.injectCoreStyles();
        this.setupInteractions();

        window.addEventListener("blur", () => {
            this.isDragging = false;
        });
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") {
                this.isDragging = false;
                this.fetchCurrentData(true);
            }
        });
        window.addEventListener("message", (ev) => {
            let d = ev && ev.data;
            if (d && typeof d === "object" && d.type === "GF_FORCE_REFRESH") {
                this.isDragging = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                this.lastBaseKey = "";
                this.fetchCurrentData(true);
            }
        });

        this.fetchCurrentData(true);
        setInterval(() => {
            let now = Date.now();
            if (this.isDragging && this._lastDragActivityTs && (now - this._lastDragActivityTs) > 4000) {
                this.isDragging = false;
            }
            if (this._fetchInFlight && this._fetchStartedAt && (now - this._fetchStartedAt) > 4500) {
                this._fetchInFlight = false;
            }
            let uAc = (this.currentData && this.currentData.user_aircraft) || null;
            let isAirborne = Boolean(uAc && uAc.connected && uAc.on_ground === false);
            let hzCfg = (this.currentData && this.currentData.map_follow_refresh_hz) ? parseInt(this.currentData.map_follow_refresh_hz, 10) : 10;
            if (isNaN(hzCfg) || hzCfg < 2) hzCfg = 10;
            if (hzCfg > 25) hzCfg = 25;
            let groundInterval = Math.max(50, Math.round(1000 / hzCfg));
            let minInterval = (isAirborne || this._backendDisconnected) ? 3000 : groundInterval;
            if ((now - (this._lastPollTs || 0)) >= minInterval) {
                this._lastPollTs = now;
                this.fetchCurrentData(false);
            }
        }, 50);
    }

    scheduleDraw() {
        if (this.rafPending) return;
        this.rafPending = true;
        requestAnimationFrame(() => {
            this.rafPending = false;
            this.drawChart();
        });
    }

    updateCanvasMetrics() {
        let wrap = this.querySelector("#ChartWrapper");
        let canvas = this.querySelector("#LidoCanvas");
        if (!canvas || !wrap) return false;
        let w = wrap.clientWidth || 0;
        let h = wrap.clientHeight || 0;
        if (w < 100 || h < 100) return false;
        if (this.canvasW !== w || this.canvasH !== h) {
            this.canvasW = w;
            this.canvasH = h;
            let pad = this.basePad || 140;
            let bw = w + pad * 2;
            let bh = h + pad * 2;
            canvas.width = bw;
            canvas.height = bh;
            canvas.style.width = bw + "px";
            canvas.style.height = bh + "px";
            canvas.style.left = (-pad) + "px";
            canvas.style.top = (-pad) + "px";
            this.lastBaseKey = "";
            return true;
        }
        return false;
    }

    resetCanvasTransform() {
        let canvas = this.querySelector("#LidoCanvas");
        this.wheelScale = 1.0;
        this.wheelTX = 0.0;
        this.wheelTY = 0.0;
        this.dragTotalDX = 0;
        this.dragTotalDY = 0;
        if (canvas) {
            canvas.style.transform = "translate3d(0px, 0px, 0px) scale(1)";
        }
    }

    applyZoomFactor(factor, pivotX, pivotY) {
        let canvas = this.querySelector("#LidoCanvas");
        let wrap = this.querySelector("#ChartWrapper");
        if (!canvas || !wrap) return;

        let oldMpp = this.metersPerPixel;
        let newMpp = Math.max(0.22, Math.min(25.0, oldMpp * factor));
        let effRatio = oldMpp / newMpp;
        if (Math.abs(effRatio - 1.0) < 0.0001) return;
        this.hideStandTooltip();
        this.closeStandContextModal();
        this.metersPerPixel = newMpp;
        if (this.followAircraft) {
            this.followUserZoomMpp = newMpp;
        }
        this.updateToolbarButtons();

        let pad = this.basePad || 140;
        let cx = (pivotX !== undefined ? pivotX : (this.canvasW || 520) * 0.5) + pad;
        let cy = (pivotY !== undefined ? pivotY : (this.canvasH || 400) * 0.5) + pad;

        this.wheelTX = cx - effRatio * (cx - this.wheelTX);
        this.wheelTY = cy - effRatio * (cy - this.wheelTY);
        this.wheelScale = this.wheelScale * effRatio;
        canvas.style.transform = "translate3d(" + this.wheelTX.toFixed(1) + "px, " + this.wheelTY.toFixed(1) + "px, 0px) scale(" + this.wheelScale.toFixed(4) + ")";

        if (this.wheelSettleTimer) clearTimeout(this.wheelSettleTimer);
        this.wheelSettleTimer = setTimeout(() => {
            this.wheelSettleTimer = null;
            this.resetCanvasTransform();
            this.lastBaseKey = "";
            this.drawChart();
        }, 200);
    }

    isAirborneNow() {
        if (!this.currentData) return false;
        return Boolean(this.currentData.is_airborne);
    }

    showAirborneDepartureLockedToast() {
        let efb = this.querySelector("#EFBContainer") || this;
        let toast = this.querySelector("#AirborneLockedToast");
        let isFenix = Boolean(window.IS_FENIX_EFB_APP);
        if (!toast) {
            toast = document.createElement("div");
            toast.id = "AirborneLockedToast";
            efb.appendChild(toast);
        }
        toast.style.cssText =
            "position:absolute;top:" + (isFenix ? "74px" : "56px") + ";left:50%;transform:translateX(-50%);" +
            "background:#2B303B;color:#fbbf24;" +
            "font-size:" + (isFenix ? "22px" : "14.5px") + ";font-weight:800;" +
            "padding:" + (isFenix ? "14px 28px" : "10px 22px") + ";border-radius:" + (isFenix ? "10px" : "8px") + ";" +
            "z-index:120;pointer-events:none;white-space:nowrap;box-shadow:0 6px 18px rgba(0,0,0,0.60);";
        toast.innerText = "IN FLIGHT  |  Departure chart locked while airborne (Arrival diagram active).";
        toast.style.display = "block";
        if (this._airborneToastTimer) clearTimeout(this._airborneToastTimer);
        this._airborneToastTimer = setTimeout(() => {
            if (toast) toast.style.display = "none";
        }, 3500);
    }

    showGateGsxToast(toastInfo) {
        if (!toastInfo || !toastInfo.id) return;
        let wrap = this.querySelector("#ChartWrapper") || this.querySelector("#EFBContainer") || this;
        let toast = this.querySelector("#GateGsxMapToast");
        if (!toast) {
            toast = document.createElement("div");
            toast.id = "GateGsxMapToast";
            toast.addEventListener("click", (e) => {
                e.stopPropagation();
                toast.style.display = "none";
            });
            wrap.appendChild(toast);
        }
        let lineTxt = this.sanitizeText(String(toastInfo.text || toastInfo.message || toastInfo.title || "Gate Active"));

        toast.style.cssText =
            "position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);" +
            "background:#1B1E24;color:#FFFFFF;border:none;border-radius:8px;" +
            "padding:7px 18px;font-size:13px;font-weight:700;white-space:nowrap;" +
            "z-index:260;cursor:pointer;text-align:center;" +
            "box-shadow:0 6px 18px rgba(0,0,0,0.55);box-sizing:border-box;display:block;";

        toast.textContent = lineTxt;

        if (this._gateGsxToastTimer) clearTimeout(this._gateGsxToastTimer);
        this._gateGsxToastTimer = setTimeout(() => {
            if (toast) toast.style.display = "none";
        }, 2500);
    }

    applySmartFollowCamera(snap) {
        let uAc = (this.currentData && this.currentData.user_aircraft) ? this.currentData.user_aircraft : null;
        let apt = (this.currentData && this.currentData[this.activePhase]) ? this.currentData[this.activePhase] : null;
        let panLat = this.followPanLatOffset || 0.0;
        let panLon = this.followPanLonOffset || 0.0;
        let userZoom = this.followUserZoomMpp || null;

        if (!uAc || uAc.lat == null || uAc.lon == null) {
            if (apt && apt.lat != null && apt.lon != null) {
                this.centerLat = parseFloat(apt.lat) + panLat;
                this.centerLon = parseFloat(apt.lon) + panLon;
                this.metersPerPixel = userZoom != null ? userZoom : 0.85;
            }
            return;
        }
        let acLat = parseFloat(uAc.lat);
        let acLon = parseFloat(uAc.lon);

        if (uAc.heading != null && !isNaN(parseFloat(uAc.heading))) {
            let rawHdg = ((parseFloat(uAc.heading) % 360.0) + 360.0) % 360.0;
            if (snap || this._followVisHdg == null || isNaN(this._followVisHdg)) {
                this._followVisHdg = rawHdg;
            } else {
                let diff = ((rawHdg - this._followVisHdg + 540.0) % 360.0) - 180.0;
                if (Math.abs(diff) > 45.0) {
                    this._followVisHdg = rawHdg;
                } else {
                    this._followVisHdg = ((this._followVisHdg + 0.48 * diff) % 360.0 + 360.0) % 360.0;
                }
            }
        }

        // Strictly anchor camera & Heading-Up rotation pivot on the live aircraft
        this.centerLat = acLat + panLat;
        this.centerLon = acLon + panLon;

        if (userZoom != null) {
            this.metersPerPixel = userZoom;
            return;
        }

        let tgtLat = (apt && apt.lat != null) ? parseFloat(apt.lat) : null;
        let tgtLon = (apt && apt.lon != null) ? parseFloat(apt.lon) : null;

        if (apt) {
            let tr = apt.taxi_route || {};
            let rPts = tr.route_points || [];
            let rollPts = tr.rollout_points || [];
            let liveSt = tr.live_status || "";
            if (this.activePhase === "departure") {
                if (rPts.length >= 2) {
                    tgtLat = parseFloat(rPts[rPts.length - 1][0]);
                    tgtLon = parseFloat(rPts[rPts.length - 1][1]);
                } else if (apt.chart_data && apt.chart_data.runways) {
                    let selRwy = String(apt.selected_runway || "").trim().toUpperCase();
                    if (selRwy) {
                        let rwys = apt.chart_data.runways || [];
                        for (let i = 0; i < rwys.length; i++) {
                            let endsMap = rwys[i].ends || {};
                            if (endsMap[selRwy] && endsMap[selRwy].lat != null && endsMap[selRwy].lon != null) {
                                tgtLat = parseFloat(endsMap[selRwy].lat);
                                tgtLon = parseFloat(endsMap[selRwy].lon);
                                break;
                            }
                        }
                    }
                }
            } else {
                if (liveSt === "LANDING_ROLL" && rollPts.length >= 2) {
                    tgtLat = parseFloat(rollPts[rollPts.length - 1][0]);
                    tgtLon = parseFloat(rollPts[rollPts.length - 1][1]);
                } else if (rPts.length >= 2) {
                    tgtLat = parseFloat(rPts[rPts.length - 1][0]);
                    tgtLon = parseFloat(rPts[rPts.length - 1][1]);
                }
            }
        }

        if (tgtLat == null || tgtLon == null || isNaN(tgtLat) || isNaN(tgtLon)) {
            this.metersPerPixel = 0.85;
            return;
        }

        let cosLat = Math.max(0.15, Math.cos(acLat * 0.017453292519943295));
        let dxM = (tgtLon - acLon) * 111320.0 * cosLat;
        let dyM = -(tgtLat - acLat) * 111320.0;
        let distM = Math.hypot(dxM, dyM);

        if (distM > 12000.0) {
            this.metersPerPixel = 0.85;
            return;
        }

        let w = Math.max(this.canvasW || 520, 420);
        let h = Math.max(this.canvasH || 400, 320);
        let effDistM = (distM <= 500.0) ? distM : (500.0 + (distM - 500.0) * 0.35);
        let radiusPx = Math.max(140.0, Math.min(w, h) * 0.40);
        let targetMpp = Math.max(0.50, Math.min(2.65, effDistM / radiusPx));

        if (snap || !this.metersPerPixel || this.metersPerPixel <= 0) {
            this.metersPerPixel = targetMpp;
        } else {
            this.metersPerPixel = (0.76 * this.metersPerPixel) + (0.24 * targetMpp);
        }
    }

    requestRunwayChange(chosenRwy) {
        if (!this.currentData) return;
        let aptData = this.currentData[this.activePhase] || {};
        let curRwy = String(aptData.selected_runway || "").toUpperCase();
        let chosenClean = String(chosenRwy || "").replace(/^RWY\s*/i, "").trim().toUpperCase();
        if (!chosenClean || chosenClean === curRwy) return;

        let atcRwy = aptData.atc_runway ? String(aptData.atc_runway).toUpperCase() : "";
        let atcSrc = aptData.atc_runway_source || aptData.runway_source || "AI ATC";

        let applySelection = () => {
            fetch(this.getApiBase() + "/api/set_runway?phase=" + encodeURIComponent(this.activePhase) + "&rwy=" + encodeURIComponent(chosenClean))
                .then(r => r.json())
                .then(d => {
                    ["departure", "arrival"].forEach(ph => {
                        if (d[ph] && d[ph].icao && !d[ph].chart_data && this.rawCharts[d[ph].icao]) {
                            d[ph].chart_data = this.rawCharts[d[ph].icao];
                        }
                    });
                    this.currentData = d;
                    if (d.departure) this.syncClientTaxiViaFromApt("departure", d.departure);
                    if (d.arrival) this.syncClientTaxiViaFromApt("arrival", d.arrival);
                    this.initialFitDone = false;
                    this.lastSidebarSig = "";
                    this.lastChartSig = "";
                    this.renderData(d, true);
                })
                .catch(() => {});
        };

        if (atcRwy && chosenClean !== atcRwy) {
            this.showAtcRunwayModal(atcSrc, aptData.icao || "", atcRwy, chosenClean, applySelection);
        } else {
            applySelection();
        }
    }

    syncClientTaxiViaFromApt(phase, aptData) {
        if (!phase || !aptData) return;
        let icaoU = String(aptData.icao || "").trim().toUpperCase();
        this._clientTaxiViaIcao[phase] = icaoU;
        if (aptData.custom_taxi_mode && Array.isArray(aptData.atc_taxi_via)) {
            this._clientTaxiVia[phase] = aptData.atc_taxi_via
                .map(x => String(x || "").trim().toUpperCase())
                .filter(Boolean);
        } else {
            this._clientTaxiVia[phase] = null;
        }
    }

    requestTaxiViaChange(params) {
        if (!this.currentData || !params) return;
        let phase = this.activePhase;
        let aptData = this.currentData[phase];
        if (!aptData) return;

        let curIcao = String(aptData.icao || "").trim().toUpperCase();
        if (this._clientTaxiViaIcao[phase] !== curIcao) {
            this.syncClientTaxiViaFromApt(phase, aptData);
        }

        let qs = "phase=" + encodeURIComponent(phase);
        if (params.action === "auto") {
            this._clientTaxiVia[phase] = null;
            aptData.custom_taxi_mode = false;
            aptData.atc_taxi_via = null;
            qs += "&action=auto";
        } else if (params.action === "clear") {
            this._clientTaxiVia[phase] = [];
            aptData.custom_taxi_mode = true;
            aptData.atc_taxi_via = [];
            qs += "&action=clear";
        } else if (params.toggle) {
            let twyU = String(params.toggle).trim().toUpperCase();
            let twyNorm = twyU.replace(/[\s_\-]+/g, "");
            if (!Array.isArray(this._clientTaxiVia[phase])) {
                this._clientTaxiVia[phase] = [twyU];
            } else {
                let nextList = this._clientTaxiVia[phase].slice();
                let lastNorm = nextList.length > 0
                    ? String(nextList[nextList.length - 1]).replace(/[\s_\-]+/g, "").toUpperCase()
                    : "";
                if (lastNorm && lastNorm === twyNorm) {
                    nextList.pop();
                } else {
                    nextList.push(twyU);
                }
                this._clientTaxiVia[phase] = nextList;
            }
            aptData.custom_taxi_mode = true;
            aptData.atc_taxi_via = this._clientTaxiVia[phase].slice();
            qs += "&via=" + encodeURIComponent(this._clientTaxiVia[phase].join(","));
        } else if (typeof params.removeIdx === "number" && isFinite(params.removeIdx)) {
            let baseList = Array.isArray(this._clientTaxiVia[phase])
                ? this._clientTaxiVia[phase].slice()
                : (((aptData.taxi_route && Array.isArray(aptData.taxi_route.taxiway_sequence))
                    ? aptData.taxi_route.taxiway_sequence
                    : (Array.isArray(aptData.atc_taxi_via) ? aptData.atc_taxi_via : []))
                    .map(x => String(x || "").trim().toUpperCase())
                    .filter(Boolean));
            let rmIdx = Math.floor(params.removeIdx);
            if (rmIdx >= 0 && rmIdx < baseList.length) {
                baseList.splice(rmIdx, 1);
            }
            this._clientTaxiVia[phase] = baseList;
            aptData.custom_taxi_mode = true;
            aptData.atc_taxi_via = baseList.slice();
            qs += "&via=" + encodeURIComponent(baseList.join(","));
        } else if (params.remove) {
            let remNorm = String(params.remove).trim().toUpperCase().replace(/[\s_\-]+/g, "");
            let baseList = Array.isArray(this._clientTaxiVia[phase])
                ? this._clientTaxiVia[phase].slice()
                : (((aptData.taxi_route && Array.isArray(aptData.taxi_route.taxiway_sequence))
                    ? aptData.taxi_route.taxiway_sequence
                    : (Array.isArray(aptData.atc_taxi_via) ? aptData.atc_taxi_via : []))
                    .map(x => String(x || "").trim().toUpperCase())
                    .filter(Boolean));
            for (let i = baseList.length - 1; i >= 0; i--) {
                if (String(baseList[i]).replace(/[\s_\-]+/g, "").toUpperCase() === remNorm) {
                    baseList.splice(i, 1);
                    break;
                }
            }
            this._clientTaxiVia[phase] = baseList;
            aptData.custom_taxi_mode = true;
            aptData.atc_taxi_via = baseList.slice();
            qs += "&via=" + encodeURIComponent(baseList.join(","));
        } else {
            return;
        }

        // Immediate optimistic feedback so rapid clicks / VR jitter never feel dropped
        try {
            this.updateLiveSidebarElements(aptData, this.currentData);
            this.scheduleDraw();
        } catch (e) {}

        this._taxiViaQueue.push({ phase: phase, qs: qs });
        this._drainTaxiViaQueue();
    }

    _drainTaxiViaQueue() {
        if (this._taxiViaInFlight || !this._taxiViaQueue || this._taxiViaQueue.length === 0) return;
        let job = this._taxiViaQueue.shift();
        this._taxiViaInFlight = true;

        fetch(this.getApiBase() + "/api/set_taxi_via?" + job.qs)
            .then(r => r.json())
            .then(d => {
                ["departure", "arrival"].forEach(ph => {
                    if (d[ph] && d[ph].icao && !d[ph].chart_data && this.rawCharts[d[ph].icao]) {
                        d[ph].chart_data = this.rawCharts[d[ph].icao];
                    }
                });
                // Only apply response to UI once all queued rapid clicks have settled
                if (this._taxiViaQueue.length === 0) {
                    this.currentData = d;
                    if (d.departure) this.syncClientTaxiViaFromApt("departure", d.departure);
                    if (d.arrival) this.syncClientTaxiViaFromApt("arrival", d.arrival);
                    this.lastSidebarSig = "";
                    this.lastChartSig = "";
                    this.renderData(d, false);
                    this.scheduleDraw();
                }
            })
            .catch(() => {})
            .finally(() => {
                this._taxiViaInFlight = false;
                if (this._taxiViaQueue.length > 0) {
                    this._drainTaxiViaQueue();
                }
            });
    }

    requestStandChange(chosenGate) {
        if (!this.currentData) return;
        let gClean = String(chosenGate || "").trim();
        if (!gClean) return;

        fetch(this.getApiBase() + "/api/set_gate?phase=" + encodeURIComponent(this.activePhase) + "&gate=" + encodeURIComponent(gClean))
            .then(r => r.json())
            .then(d => {
                ["departure", "arrival"].forEach(ph => {
                    if (d[ph] && d[ph].icao && !d[ph].chart_data && this.rawCharts[d[ph].icao]) {
                        d[ph].chart_data = this.rawCharts[d[ph].icao];
                    }
                });
                this.currentData = d;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                this.renderData(d, true);
            })
            .catch(() => {});
    }

    requestRepositionAircraft(chosenGate) {
        if (!this.currentData) return;
        let gClean = String(chosenGate || "").trim();
        if (!gClean) return;

        fetch(this.getApiBase() + "/api/reposition_aircraft?phase=" + encodeURIComponent(this.activePhase) + "&gate=" + encodeURIComponent(gClean))
            .then(r => r.json())
            .then(d => {
                ["departure", "arrival"].forEach(ph => {
                    if (d[ph] && d[ph].icao && !d[ph].chart_data && this.rawCharts[d[ph].icao]) {
                        d[ph].chart_data = this.rawCharts[d[ph].icao];
                    }
                });
                this.currentData = d;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                this.renderData(d, true);
            })
            .catch(() => {});
    }

    closeStandContextModal() {
        let modal = this.querySelector("#StandContextModal");
        if (modal) {
            modal.style.display = "none";
        }
    }

    openStandContextModal(sh) {
        let wrap = this.querySelector("#ChartWrapper");
        if (!wrap || !sh) return;
        this.hideStandTooltip();

        let modal = this.querySelector("#StandContextModal");
        if (!modal) {
            modal = document.createElement("div");
            modal.id = "StandContextModal";
            modal.addEventListener("mousedown", (e) => { e.stopPropagation(); });
            modal.addEventListener("mouseup", (e) => { e.stopPropagation(); });
            modal.addEventListener("click", (e) => { e.stopPropagation(); });
            modal.addEventListener("contextmenu", (e) => { e.preventDefault(); e.stopPropagation(); return false; });
            wrap.appendChild(modal);
        }

        let borderCol = sh.isAssigned ? "#0284C7" : "#38BDF8";
        modal.style.cssText =
            "position:absolute;z-index:220;background-color:#111827;" +
            "border:1.5px solid " + borderCol + ";border-radius:10px;" +
            "padding:11px 13px;min-width:230px;box-shadow:0 8px 24px rgba(0,0,0,0.85);" +
            "box-sizing:border-box;display:block;";

        let dispLbl = sh.displayLabel || sh.ref;
        let titleTxt = "STAND " + dispLbl;
        if (sh.terminal) {
            titleTxt += "  |  " + this.sanitizeText(String(sh.terminal).toUpperCase());
        }

        let planeSvg = '<svg width="14" height="14" viewBox="0 0 24 24" style="margin-right:7px;flex-shrink:0;" fill="#FFFFFF"><path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"/></svg>';
        let gsxInst = !(this.currentData && this.currentData.gsx && this.currentData.gsx.installed === false);
        let subHdrTxt = gsxInst ? "GSX Pro Reposition & Stand Sync" : "Stand Selection & Aircraft Reposition";

        modal.innerHTML =
            '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:3px;">' +
                '<span style="font-size:13.5px;font-weight:700;color:#F8FAFC;">' + titleTxt + '</span>' +
                '<span id="BtnCloseStandCtx" style="font-size:13px;font-weight:700;color:#94A3B8;cursor:pointer;padding:2px 6px;border-radius:5px;">X</span>' +
            '</div>' +
            '<div style="font-size:11.5px;font-weight:700;color:#38BDF8;margin-bottom:10px;">' + subHdrTxt + '</div>' +
            '<div id="BtnWarpStandCtx" style="display:flex;align-items:center;justify-content:center;height:36px;background-color:#0284C7;color:#FFFFFF;font-size:13px;font-weight:700;border-radius:7px;cursor:pointer;padding:0 14px;margin-bottom:' + (sh.isAssigned ? '2px' : '7px') + ';">' + planeSvg + '<span>Reposition Aircraft to ' + dispLbl + '</span></div>' +
            (!sh.isAssigned
                ? '<div id="BtnSelectStandCtx" style="display:flex;align-items:center;justify-content:center;height:32px;background-color:#1E293B;color:#E2E8F0;font-size:12.5px;font-weight:700;border-radius:7px;cursor:pointer;padding:0 14px;">Select Stand ' + dispLbl + ' Only</div>'
                : '');

        let btnClose = modal.querySelector("#BtnCloseStandCtx");
        if (btnClose) {
            btnClose.addEventListener("click", (e) => {
                e.stopPropagation();
                this.closeStandContextModal();
            });
        }

        let btnWarp = modal.querySelector("#BtnWarpStandCtx");
        if (btnWarp) {
            btnWarp.addEventListener("click", (e) => {
                e.stopPropagation();
                this.closeStandContextModal();
                this.requestRepositionAircraft(sh.ref);
            });
        }

        let btnSel = modal.querySelector("#BtnSelectStandCtx");
        if (btnSel) {
            btnSel.addEventListener("click", (e) => {
                e.stopPropagation();
                this.closeStandContextModal();
                this.requestStandChange(sh.ref);
            });
        }

        let mw = modal.offsetWidth || 236;
        let mh = modal.offsetHeight || (sh.isAssigned ? 98 : 134);
        let wrapW = wrap.clientWidth || 520;
        let wrapH = wrap.clientHeight || 400;
        let cx = (sh.x0 + sh.x1) * 0.5;
        let left = Math.max(10, Math.min(wrapW - mw - 10, cx - mw * 0.5));
        let top = sh.y0 - mh - 10;
        if (top < 12) {
            top = sh.y1 + 10;
        }
        top = Math.max(10, Math.min(wrapH - mh - 10, top));
        modal.style.left = Math.round(left) + "px";
        modal.style.top = Math.round(top) + "px";
    }

    pickStandHitboxAt(mx, my, pad) {
        if (!this.standHitboxes || this.standHitboxes.length === 0) return null;
        let bestSh = null;
        let bestD2 = Infinity;
        for (let i = this.standHitboxes.length - 1; i >= 0; i--) {
            let sh = this.standHitboxes[i];
            if (mx >= sh.x0 - pad && mx <= sh.x1 + pad && my >= sh.y0 - pad && my <= sh.y1 + pad) {
                let cx = 0.5 * (sh.x0 + sh.x1);
                let cy = 0.5 * (sh.y0 + sh.y1);
                let d2 = (mx - cx) * (mx - cx) + (my - cy) * (my - cy);
                if (d2 < bestD2) {
                    bestD2 = d2;
                    bestSh = sh;
                }
            }
        }
        return bestSh;
    }

    handleCanvasRightClick(clientX, clientY) {
        let wrap = this.querySelector("#ChartWrapper");
        if (!wrap) return;
        let rect = wrap.getBoundingClientRect();
        let mx = clientX - rect.left;
        let my = clientY - rect.top;

        let sh = this.pickStandHitboxAt(mx, my, 5);
        if (sh) {
            this.openStandContextModal(sh);
            return;
        }
        this.closeStandContextModal();
    }

    handleCanvasClick(clientX, clientY) {
        let wrap = this.querySelector("#ChartWrapper");
        if (!wrap) return;
        let rect = wrap.getBoundingClientRect();
        let mx = clientX - rect.left;
        let my = clientY - rect.top;

        // 1. Hit-test both Runway Threshold Circles and Taxiway Badges by closest pixel distance
        let bestRwy = null;
        let bestRwyDist = Infinity;
        if (this.rwyHitboxes && this.rwyHitboxes.length > 0) {
            for (let i = this.rwyHitboxes.length - 1; i >= 0; i--) {
                let rh = this.rwyHitboxes[i];
                if (mx >= rh.x0 - 4 && mx <= rh.x1 + 4 && my >= rh.y0 - 4 && my <= rh.y1 + 4) {
                    let cx = (rh.x0 + rh.x1) * 0.5;
                    let cy = (rh.y0 + rh.y1) * 0.5;
                    let d = Math.hypot(mx - cx, my - cy);
                    if (d < bestRwyDist) {
                        bestRwyDist = d;
                        bestRwy = rh;
                    }
                }
            }
        }

        let bestTwy = null;
        let bestTwyDist = Infinity;
        if (this.twyHitboxes && this.twyHitboxes.length > 0) {
            for (let i = this.twyHitboxes.length - 1; i >= 0; i--) {
                let th = this.twyHitboxes[i];
                if (mx >= th.x0 - 4 && mx <= th.x1 + 4 && my >= th.y0 - 4 && my <= th.y1 + 4) {
                    let cx = (th.x0 + th.x1) * 0.5;
                    let cy = (th.y0 + th.y1) * 0.5;
                    let d = Math.hypot(mx - cx, my - cy);
                    if (d < bestTwyDist) {
                        bestTwyDist = d;
                        bestTwy = th;
                    }
                }
            }
        }

        if (bestTwy && (!bestRwy || bestTwyDist <= bestRwyDist || bestRwy.isActive)) {
            this.closeStandContextModal();
            this.requestTaxiViaChange({ toggle: bestTwy.ref });
            return;
        }
        if (bestRwy) {
            this.closeStandContextModal();
            if (!bestRwy.isActive) {
                this.requestRunwayChange(bestRwy.endId);
            }
            return;
        }

        // 2. Check Stand Tag Hitboxes
        let sh = this.pickStandHitboxAt(mx, my, 5);
        if (sh) {
            this.openStandContextModal(sh);
            return;
        }
        this.closeStandContextModal();
    }

    syncSidebarToggleVisuals() {
        let collapsed = Boolean(this.sidebarCollapsed);
        this.classList.toggle("sidebar-collapsed", collapsed);
        if (document.body) {
            document.body.classList.toggle("sidebar-collapsed", collapsed);
        }
        let ws = this.querySelector("#WorkspaceArea");
        if (ws) {
            ws.classList.toggle("sidebar-collapsed", collapsed);
        }
        let poly = this.querySelector("#SplitterTogglePoly");
        if (poly) {
            poly.setAttribute("points", collapsed ? "3,2 11,8 3,14" : "11,2 3,8 11,14");
        }
        let btnHandle = this.querySelector("#BtnSplitterToggle");
        if (btnHandle) {
            btnHandle.title = collapsed ? "Show left info panel" : "Hide left panel (Full-Width Map)";
        }
        let mapAptTitleEl = this.querySelector("#MapCollapsedAptTitle");
        if (mapAptTitleEl) {
            mapAptTitleEl.classList.toggle("hidden", !collapsed);
        }
        let hdrToggle = document.getElementById("BtnToggleSidebar");
        if (hdrToggle) {
            hdrToggle.classList.toggle("active", collapsed);
            let wantHdr = collapsed ? "Show Info" : "Full Map";
            if (hdrToggle.textContent !== wantHdr) hdrToggle.textContent = wantHdr;
        }
        let splitter = this.querySelector("#SidebarSplitter");
        if (splitter) {
            splitter.title = collapsed ? "Click arrow to show left panel" : "Drag to resize left panel";
        }
    }

    toggleSidebarCollapsed(forceVal) {
        this.sidebarCollapsed = (typeof forceVal === "boolean") ? forceVal : !this.sidebarCollapsed;
        this.syncSidebarToggleVisuals();
        this.updateCanvasMetrics();
        this.lastBaseKey = "";
        this.drawChart();
        requestAnimationFrame(() => {
            this.updateCanvasMetrics();
            this.lastBaseKey = "";
            this.drawChart();
        });
    }

    bindReliableBtn(el, handler) {
        if (!el || el._gfReliableBound) return;
        el._gfReliableBound = true;
        let lastPointerDownTs = 0;
        let pressHandled = false;
        el.addEventListener("pointerdown", (e) => {
            if (e.button === undefined || e.button === 0 || e.pointerType === "touch") {
                lastPointerDownTs = Date.now();
                pressHandled = true;
                if (e) { e.preventDefault(); e.stopPropagation(); }
                handler(e);
            }
        });
        el.addEventListener("mousedown", (e) => {
            if (e.button === 0) {
                if (Date.now() - lastPointerDownTs < 120) {
                    if (e) { e.preventDefault(); e.stopPropagation(); }
                    return;
                }
                pressHandled = true;
                if (e) { e.preventDefault(); e.stopPropagation(); }
                handler(e);
            }
        });
        el.addEventListener("click", (e) => {
            if (e) { e.preventDefault(); e.stopPropagation(); }
            if (pressHandled) {
                pressHandled = false;
                return;
            }
            handler(e);
        });
    }

    setupInteractions() {
        let workspace = this.querySelector("#WorkspaceArea");
        let leftSb = this.querySelector("#LeftSidebar");
        let rightPane = this.querySelector("#RightChartPane");
        if (document.body && document.body.classList.contains("sidebar-collapsed")) {
            this.sidebarCollapsed = true;
        }
        if (workspace && leftSb && rightPane && !this.querySelector("#SidebarSplitter")) {
            let splitter = document.createElement("div");
            splitter.id = "SidebarSplitter";
            splitter.className = "sidebar-splitter";
            splitter.title = "Drag to resize left panel";

            let btnToggle = document.createElement("div");
            btnToggle.id = "BtnSplitterToggle";
            btnToggle.className = "sidebar-toggle-handle";
            btnToggle.title = "Hide left panel (Full-Width Map)";
            let isFenixSvg = Boolean(window.IS_FENIX_EFB_APP);
            let svgW = isFenixSvg ? 18 : 13;
            let svgH = isFenixSvg ? 20 : 15;
            btnToggle.innerHTML =
                '<svg width="' + svgW + '" height="' + svgH + '" viewBox="0 0 14 16" xmlns="http://www.w3.org/2000/svg">' +
                '<polygon id="SplitterTogglePoly" points="11,2 3,8 11,14" />' +
                '</svg>';
            splitter.appendChild(btnToggle);
            workspace.insertBefore(splitter, rightPane);

            this.bindReliableBtn(btnToggle, () => {
                this.toggleSidebarCollapsed();
            });
            this.syncSidebarToggleVisuals();

            let isResizingSb = false;
            let startX = 0;
            let startW = 220;
            let onStart = (clientX, e) => {
                if (this.sidebarCollapsed) return;
                if (e && e.target && e.target.closest && e.target.closest("#BtnSplitterToggle")) return;
                if (e) { e.preventDefault(); e.stopPropagation(); }
                isResizingSb = true;
                startX = clientX;
                startW = leftSb.getBoundingClientRect().width || 220;
                splitter.classList.add("dragging");
            };
            let onMove = (clientX) => {
                if (!isResizingSb) return;
                this._userDraggedSidebar = true;
                let wsW = workspace.getBoundingClientRect().width || 900;
                let minW = window.IS_MSFS_EFB_APP ? 140 : 268;
                let maxW = Math.max(minW + 80, Math.floor(wsW * 0.68));
                let newW = Math.max(minW, Math.min(maxW, Math.round(startW + (clientX - startX))));
                leftSb.style.setProperty("width", newW + "px", "important");
                leftSb.style.setProperty("min-width", minW + "px", "important");
                this.updateCanvasMetrics();
                this.lastBaseKey = "";
                this.scheduleDraw();
            };
            let onEnd = () => {
                if (!isResizingSb) return;
                isResizingSb = false;
                splitter.classList.remove("dragging");
                this.updateCanvasMetrics();
                this.lastBaseKey = "";
                this.drawChart();
            };
            splitter.addEventListener("mousedown", (e) => { if (e.button === 0) onStart(e.clientX, e); });
            window.addEventListener("mousemove", (e) => { if (isResizingSb) onMove(e.clientX); });
            window.addEventListener("mouseup", () => { if (isResizingSb) onEnd(); });
            splitter.addEventListener("pointerdown", (e) => { if (e.button === 0 || e.pointerType === "touch") onStart(e.clientX, e); });
            window.addEventListener("pointermove", (e) => { if (isResizingSb) onMove(e.clientX); });
            window.addEventListener("pointerup", () => { if (isResizingSb) onEnd(); });
            splitter.addEventListener("touchstart", (e) => {
                if (e.touches && e.touches.length === 1) onStart(e.touches[0].clientX, e);
            }, { passive: false });
            window.addEventListener("touchmove", (e) => {
                if (isResizingSb && e.touches && e.touches.length === 1) onMove(e.touches[0].clientX);
            }, { passive: false });
            window.addEventListener("touchend", () => { if (isResizingSb) onEnd(); });
        }

        if (leftSb && !leftSb._scrollBound) {
            leftSb._scrollBound = true;
            leftSb.addEventListener("wheel", (e) => {
                e.stopPropagation();
                let dy = e.deltaY || 0;
                if (dy !== 0) {
                    leftSb.scrollTop += (Math.abs(dy) < 15 ? dy * 28 : dy);
                }
            }, { passive: true });

            let sbDragActive = false;
            let sbStartY = 0;
            let sbStartScroll = 0;
            leftSb.addEventListener("mousedown", (e) => {
                if (e.button !== 0) return;
                if (e.target && e.target.closest && e.target.closest(".rwy-dropdown-wrap, .clickable")) return;
                sbDragActive = true;
                sbStartY = e.clientY;
                sbStartScroll = leftSb.scrollTop;
            });
            window.addEventListener("mousemove", (e) => {
                if (!sbDragActive) return;
                let dy = sbStartY - e.clientY;
                if (Math.abs(dy) > 3) {
                    leftSb.scrollTop = sbStartScroll + dy;
                }
            });
            window.addEventListener("mouseup", () => {
                sbDragActive = false;
            });
        }

        let tabDep = this.querySelector("#TabDep");
        let tabArr = this.querySelector("#TabArr");
        if (tabDep) {
            tabDep.addEventListener("click", (e) => {
                if (this.isAirborneNow()) {
                    this.showAirborneDepartureLockedToast();
                    return;
                }
                if (e && e.target && e.target.closest && e.target.closest('[data-action="change-departure"]')) {
                    this.openChangeAirportModal("departure");
                    return;
                }
                if (!this.currentData || !this.currentData.departure || !this.currentData.departure.icao) {
                    this.openChangeAirportModal("departure");
                    return;
                }
                this.activePhase = "departure";
                this.manualPhaseOverride = true;
                this.initialFitDone = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                if (this.currentData) this.renderData(this.currentData, true);
            });
        }
        if (tabArr) {
            tabArr.addEventListener("click", (e) => {
                if (e && e.target && e.target.closest && e.target.closest('[data-action="change-arrival"]')) {
                    this.openChangeAirportModal("arrival");
                    return;
                }
                if (!this.currentData || !this.currentData.arrival || !this.currentData.arrival.icao) {
                    this.openChangeAirportModal("arrival");
                    return;
                }
                this.activePhase = "arrival";
                this.manualPhaseOverride = true;
                this.initialFitDone = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                if (this.currentData) this.renderData(this.currentData, true);
            });
        }

        let btnZoomIn = this.querySelector("#BtnZoomIn");
        let btnZoomOut = this.querySelector("#BtnZoomOut");
        let btnAPC = this.querySelector("#BtnAPC");
        let btnAGC = this.querySelector("#BtnAGC");
        let btnFollow = this.querySelector("#BtnFollow");
        let btnOrient = this.querySelector("#BtnOrient");
        let btnTheme = this.querySelector("#BtnTheme");

        if (btnOrient && btnOrient.parentNode) {
            btnOrient.parentNode.removeChild(btnOrient);
        }
        if (btnAPC && btnAPC.textContent !== "Gate") btnAPC.textContent = "Gate";
        if (btnAGC && btnAGC.textContent !== "Route") btnAGC.textContent = "Route";
        if (btnFollow && btnFollow.textContent !== "Follow + Hdg Up") {
            btnFollow.textContent = "Follow + Hdg Up";
        }

        if (btnZoomIn) this.bindReliableBtn(btnZoomIn, () => { this.applyZoomFactor(0.75); });
        if (btnZoomOut) this.bindReliableBtn(btnZoomOut, () => { this.applyZoomFactor(1.33); });
        if (btnAPC) this.bindReliableBtn(btnAPC, () => { this.fitTerminalView(); });
        if (btnAGC) this.bindReliableBtn(btnAGC, () => { this.fitRouteView(); });
        if (btnFollow) {
            this.bindReliableBtn(btnFollow, () => {
                if (this.isAirborneNow()) return;
                let panLat = this.followPanLatOffset || 0.0;
                let panLon = this.followPanLonOffset || 0.0;
                if (this.followAircraft && (this.followUserZoomMpp != null || Math.abs(panLat) > 1e-7 || Math.abs(panLon) > 1e-7)) {
                    this.followUserZoomMpp = null;
                    this.followPanLatOffset = 0.0;
                    this.followPanLonOffset = 0.0;
                    this.applySmartFollowCamera(true);
                    this.resetCanvasTransform();
                    this.updateToolbarButtons();
                    this.scheduleDraw();
                    return;
                }
                this.followAircraft = !this.followAircraft;
                this.headingUp = Boolean(this.followAircraft);
                this.followUserZoomMpp = null;
                this.followPanLatOffset = 0.0;
                this.followPanLonOffset = 0.0;
                if (this.followAircraft) {
                    this.applySmartFollowCamera(true);
                    this.resetCanvasTransform();
                    this.updateToolbarButtons();
                    this.scheduleDraw();
                } else {
                    this.fitRouteView();
                }
            });
        }
        if (btnTheme) {
            this.bindReliableBtn(btnTheme, () => {
                this.themeMode = (this.themeMode === "night") ? "day" : "night";
                this.updateToolbarButtons();
                this.scheduleDraw();
            });
        }

        let scaleWrap = this.querySelector("#PanelUiScaleControls");
        if (window.IS_MSFS_EFB_APP) {
            if (scaleWrap) scaleWrap.classList.add("hidden");
        } else {
            let btnScaleDown = this.querySelector("#BtnUiScaleDown");
            let btnScaleUp = this.querySelector("#BtnUiScaleUp");
            let btnScaleReset = this.querySelector("#BtnUiScaleReset");
            if (btnScaleDown) this.bindReliableBtn(btnScaleDown, () => { this.stepPanelUiScale(-1); });
            if (btnScaleUp) this.bindReliableBtn(btnScaleUp, () => { this.stepPanelUiScale(1); });
            if (btnScaleReset) this.bindReliableBtn(btnScaleReset, () => {
                this._userDraggedSidebar = false;
                this.applyPanelUiScale(1.0, true);
            });
            this.applyPanelUiScale(this.loadSavedPanelUiScale(), false);
        }

        let canvas = this.querySelector("#LidoCanvas");
        let wrap = this.querySelector("#ChartWrapper");
        let handBadge = this.querySelector("#DragHandBadge");
        if (canvas) {
            canvas.addEventListener("dragstart", (e) => { e.preventDefault(); e.stopPropagation(); return false; });
            canvas.addEventListener("selectstart", (e) => { e.preventDefault(); e.stopPropagation(); return false; });
            canvas.addEventListener("contextmenu", (e) => {
                e.preventDefault();
                e.stopPropagation();
                let now = Date.now();
                if (!this._lastRightClickTs || (now - this._lastRightClickTs) > 180) {
                    this._lastRightClickTs = now;
                    this.handleCanvasRightClick(e.clientX, e.clientY);
                }
                return false;
            });

            let startMapDrag = (clientX, clientY, e) => {
                if (e) {
                    e.preventDefault();
                    e.stopPropagation();
                }
                this.hideStandTooltip();
                if (this.wheelSettleTimer) {
                    clearTimeout(this.wheelSettleTimer);
                    this.wheelSettleTimer = null;
                    this.resetCanvasTransform();
                }
                this.isDragging = true;
                this._lastDragActivityTs = Date.now();
                this.dragOriginX = clientX;
                this.dragOriginY = clientY;
                this.dragTotalDX = 0;
                this.dragTotalDY = 0;
                this.dragStartLat = this.centerLat;
                this.dragStartLon = this.centerLon;
                let rect = (wrap || canvas).getBoundingClientRect();
                this.dragRectLeft = rect.left;
                this.dragRectTop = rect.top;
                this.dragCanvasX = clientX - rect.left;
                this.dragCanvasY = clientY - rect.top;
                canvas.classList.add("dragging");
                canvas.style.cursor = "pointer";
                document.body.style.cursor = "pointer";
                if (handBadge) {
                    handBadge.classList.remove("hidden");
                    handBadge.style.transform = "translate3d(" + this.dragCanvasX + "px, " + this.dragCanvasY + "px, 0px)";
                }
                this.updateToolbarButtons();
            };

            let moveMapDrag = (clientX, clientY, e) => {
                if (!this.isDragging) return;
                if (e && e.buttons !== undefined && e.buttons === 0) {
                    endMapDrag(clientX, clientY);
                    return;
                }
                if (e) {
                    e.preventDefault();
                    e.stopPropagation();
                }
                this._lastDragActivityTs = Date.now();
                this.dragTotalDX = clientX - this.dragOriginX;
                this.dragTotalDY = clientY - this.dragOriginY;
                if (Math.abs(this.dragTotalDX) > 4 || Math.abs(this.dragTotalDY) > 4) {
                    this.closeStandContextModal();
                }
                this.dragCanvasX = clientX - (this.dragRectLeft || 0);
                this.dragCanvasY = clientY - (this.dragRectTop || 0);

                canvas.style.transform = "translate3d(" + this.dragTotalDX + "px, " + this.dragTotalDY + "px, 0px) scale(1)";
                if (handBadge) {
                    handBadge.style.transform = "translate3d(" + this.dragCanvasX + "px, " + this.dragCanvasY + "px, 0px)";
                }
            };

            let endMapDrag = (clientX, clientY) => {
                if (!this.isDragging) return;
                let dx = this.dragTotalDX;
                let dy = this.dragTotalDY;
                let cosLat = Math.max(0.15, Math.cos(this.dragStartLat * 0.017453292519943295));
                let effDx = dx;
                let effDy = dy;
                let uAc = (this.currentData && this.currentData.user_aircraft) ? this.currentData.user_aircraft : null;
                if (this.headingUp && uAc && uAc.connected && uAc.heading != null) {
                    let ang = (parseFloat(uAc.heading) * Math.PI) / 180.0;
                    effDx = dx * Math.cos(ang) - dy * Math.sin(ang);
                    effDy = dx * Math.sin(ang) + dy * Math.cos(ang);
                }
                let dLat = (effDy * this.metersPerPixel) / 111320.0;
                let dLon = -(effDx * this.metersPerPixel) / (111320.0 * cosLat);
                this.centerLat = this.dragStartLat + dLat;
                this.centerLon = this.dragStartLon + dLon;
                if (this.followAircraft && (Math.abs(dx) > 3 || Math.abs(dy) > 3)) {
                    this.followPanLatOffset = (this.followPanLatOffset || 0.0) + dLat;
                    this.followPanLonOffset = (this.followPanLonOffset || 0.0) + dLon;
                }
                this.isDragging = false;
                if (handBadge) {
                    handBadge.classList.add("hidden");
                }
                canvas.classList.remove("dragging");
                canvas.style.cursor = "default";
                document.body.style.cursor = "default";
                this.resetCanvasTransform();
                if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
                    this.lastBaseKey = "";
                    this.drawChart();
                } else {
                    this.handleCanvasClick(
                        clientX !== undefined ? clientX : this.dragOriginX,
                        clientY !== undefined ? clientY : this.dragOriginY
                    );
                }
            };

            canvas.addEventListener("mousedown", (e) => {
                if (e.button === 2) {
                    e.preventDefault();
                    e.stopPropagation();
                    let now = Date.now();
                    if (!this._lastRightClickTs || (now - this._lastRightClickTs) > 180) {
                        this._lastRightClickTs = now;
                        this.handleCanvasRightClick(e.clientX, e.clientY);
                    }
                    return;
                }
                if (e.button !== 0) return;
                startMapDrag(e.clientX, e.clientY, e);
            });
            window.addEventListener("mousemove", (e) => {
                if (this.isDragging) {
                    moveMapDrag(e.clientX, e.clientY, e);
                }
            });
            canvas.addEventListener("mousemove", (e) => {
                if (!this.isDragging) {
                    this.handleCanvasHover(e.clientX, e.clientY);
                }
            });
            window.addEventListener("mouseup", (e) => {
                endMapDrag(e.clientX, e.clientY);
            });
            canvas.addEventListener("mouseleave", (e) => {
                this.hideStandTooltip();
                if (this.isDragging && e.buttons === 0) {
                    endMapDrag(e.clientX, e.clientY);
                }
            });
            canvas.addEventListener("wheel", (e) => {
                e.preventDefault();
                e.stopPropagation();
                let factor = (e.deltaY < 0) ? 0.80 : 1.25;
                this.applyZoomFactor(factor);
            });
            let pinchDist0 = 0;
            canvas.addEventListener("touchstart", (e) => {
                if (e.touches && e.touches.length === 1) {
                    pinchDist0 = 0;
                    startMapDrag(e.touches[0].clientX, e.touches[0].clientY, e);
                } else if (e.touches && e.touches.length === 2) {
                    e.preventDefault();
                    this.isDragging = false;
                    let dx = e.touches[0].clientX - e.touches[1].clientX;
                    let dy = e.touches[0].clientY - e.touches[1].clientY;
                    pinchDist0 = Math.hypot(dx, dy);
                }
            }, { passive: false });
            canvas.addEventListener("touchmove", (e) => {
                if (e.touches && e.touches.length === 1 && this.isDragging) {
                    moveMapDrag(e.touches[0].clientX, e.touches[0].clientY, e);
                } else if (e.touches && e.touches.length === 2 && pinchDist0 > 10) {
                    e.preventDefault();
                    let dx = e.touches[0].clientX - e.touches[1].clientX;
                    let dy = e.touches[0].clientY - e.touches[1].clientY;
                    let dist = Math.hypot(dx, dy);
                    if (dist > 10 && Math.abs(dist - pinchDist0) > 8) {
                        this.applyZoomFactor(pinchDist0 / dist);
                        pinchDist0 = dist;
                    }
                }
            }, { passive: false });
            canvas.addEventListener("touchend", (e) => {
                pinchDist0 = 0;
                if (this.isDragging) {
                    let t = (e.changedTouches && e.changedTouches[0]) ? e.changedTouches[0] : { clientX: this.dragOriginX, clientY: this.dragOriginY };
                    endMapDrag(t.clientX, t.clientY);
                }
            });
            window.addEventListener("resize", () => {
                if (this.updateCanvasMetrics()) {
                    if (!this.initialFitDone && this.currentData) {
                        this.fitRouteView();
                        this.initialFitDone = true;
                    } else {
                        this.scheduleDraw();
                    }
                }
            });
            if (wrap && typeof ResizeObserver !== "undefined") {
                this._resizeObs = new ResizeObserver(() => {
                    if (this.updateCanvasMetrics()) {
                        if (!this.initialFitDone && this.currentData) {
                            this.fitRouteView();
                            this.initialFitDone = true;
                        } else {
                            this.scheduleDraw();
                        }
                    }
                });
                this._resizeObs.observe(wrap);
            }
            let ui = document.querySelector("ingame-ui");
            if (ui && ui.addEventListener) {
                ui.addEventListener("onResizeElement", () => {
                    if (this.updateCanvasMetrics()) {
                        this.scheduleDraw();
                    }
                });
            }
        }
    }

    compileFastChart(chart) {
        if (!chart) return null;
        let refLat = chart.center_lat || 0.0;
        let refLon = chart.center_lon || 0.0;
        let cosLat = Math.max(0.15, Math.cos(refLat * 0.017453292519943295));
        let mPerDegLon = 111320.0 * cosLat;
        let mPerDegLat = 111320.0;

        let toM = (lat, lon) => [(lon - refLon) * mPerDegLon, (lat - refLat) * mPerDegLat];
        let simplifyM = (mPts, minStepSq, isClosed) => {
            if (mPts.length <= 3) return mPts;
            let out = [mPts[0]];
            let last = mPts[0];
            let limit = mPts.length - 1;
            for (let i = 1; i < limit; i++) {
                let pt = mPts[i];
                let dx = pt[0] - last[0];
                let dy = pt[1] - last[1];
                if (dx * dx + dy * dy >= minStepSq) {
                    out.push(pt);
                    last = pt;
                }
            }
            out.push(mPts[limit]);
            if (isClosed && out.length < 3) return mPts;
            return out;
        };
        let withBBox = (mPts, extra) => {
            let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
            let sumX = 0.0, sumY = 0.0;
            for (let i = 0; i < mPts.length; i++) {
                let x = mPts[i][0], y = mPts[i][1];
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
                sumX += x;
                sumY += y;
            }
            let n = Math.max(1, mPts.length);
            let res = { pts: mPts, minX: minX, maxX: maxX, minY: minY, maxY: maxY, cxM: sumX / n, cyM: sumY / n };
            if (extra) {
                Object.keys(extra).forEach(k => { res[k] = extra[k]; });
            }
            return res;
        };

        let aprons = [];
        (chart.aprons || []).forEach(ap => {
            let pts = ap.points || [];
            if (pts.length >= 3) {
                let mPts = simplifyM(pts.map(p => toM(p[0], p[1])), 16.0, true);
                aprons.push(withBBox(mPts, { name: String(ap.name || "").trim() }));
            }
        });

        let mainTaxiways = [];
        let taxilanes = [];
        let twyLabels = [];
        let labelMap = {};
        let badgeCandsMain = [];
        let badgeCandsLane = [];

        (chart.taxiways || []).forEach(twy => {
            let pts = twy.points || [];
            if (pts.length < 2) return;
            let mPts = simplifyM(pts.map(p => toM(p[0], p[1])), 12.25, false);
            let boxed = withBBox(mPts);
            let isLane = (twy.type === "taxilane");
            if (isLane) {
                taxilanes.push(boxed);
            } else {
                mainTaxiways.push(boxed);
            }
            let ref = (twy.ref || "").trim();
            if (ref && ref.length <= 10) {
                let candIndices = mPts.length >= 8
                    ? [Math.floor(mPts.length / 4), Math.floor(mPts.length / 2), Math.floor((3 * mPts.length) / 4)]
                    : [Math.floor(mPts.length / 2)];
                let bucket = isLane ? badgeCandsLane : badgeCandsMain;
                bucket.push({ ref: ref, mPts: mPts, candIndices: candIndices, isLane: isLane });
            }
        });

        let tryPlaceBadges = (candsList, sameDistM, anyDistM, onlyIfMissing) => {
            for (let k = 0; k < candsList.length; k++) {
                let item = candsList[k];
                let ref = item.ref;
                let refKey = ref.toUpperCase();
                if (onlyIfMissing && labelMap[refKey] && labelMap[refKey].length > 0) continue;
                for (let ci = 0; ci < item.candIndices.length; ci++) {
                    let mid = item.mPts[item.candIndices[ci]];
                    let prevList = labelMap[refKey] || [];
                    if (onlyIfMissing && prevList.length > 0) break;
                    let tooCloseSame = false;
                    for (let i = 0; i < prevList.length; i++) {
                        if (Math.hypot(mid[0] - prevList[i][0], mid[1] - prevList[i][1]) < sameDistM) {
                            tooCloseSame = true;
                            break;
                        }
                    }
                    if (!tooCloseSame) {
                        let tooCloseAny = false;
                        for (let i = 0; i < twyLabels.length; i++) {
                            if (Math.hypot(mid[0] - twyLabels[i].xM, mid[1] - twyLabels[i].yM) < anyDistM) {
                                tooCloseAny = true;
                                break;
                            }
                        }
                        if (!tooCloseAny) {
                            if (!labelMap[refKey]) labelMap[refKey] = [];
                            labelMap[refKey].push(mid);
                            twyLabels.push({ ref: ref, xM: mid[0], yM: mid[1], halfW: Math.max(9, ref.length * 4 + 4), isLane: item.isLane });
                        }
                    }
                }
            }
        };

        // Pass 1: Standard taxiways, then named taxilanes (reduced spacing so connectors get badges)
        tryPlaceBadges(badgeCandsMain, 115.0, 22.0, false);
        tryPlaceBadges(badgeCandsLane, 115.0, 22.0, false);
        // Pass 2: Guarantee short connectors / unique named taxiways & taxilanes get at least one clickable badge
        tryPlaceBadges(badgeCandsMain, 55.0, 8.0, true);
        tryPlaceBadges(badgeCandsLane, 55.0, 8.0, true);
        tryPlaceBadges(badgeCandsMain, 0.0, 0.0, true);
        tryPlaceBadges(badgeCandsLane, 0.0, 0.0, true);

        let terminals = [];
        (chart.terminals || []).forEach(term => {
            let pts = term.points || [];
            if (pts.length >= 3) {
                let mPts = simplifyM(pts.map(p => toM(p[0], p[1])), 6.25, true);
                terminals.push(withBBox(mPts, { name: String(term.name || "").trim() }));
            }
        });

        let runways = [];
        (chart.runways || []).forEach(rwy => {
            let pts = rwy.points || [];
            if (pts.length < 2) return;
            let mPts = pts.map(p => toM(p[0], p[1]));
            let endsM = {};
            Object.keys(rwy.ends || {}).forEach(k => {
                let e = rwy.ends[k];
                let [ex, ey] = toM(e.lat, e.lon);
                endsM[k] = {
                    xM: ex,
                    yM: ey,
                    lat: e.lat,
                    lon: e.lon,
                    heading: (e.heading != null && !isNaN(parseFloat(e.heading))) ? parseFloat(e.heading) : 0.0
                };
            });
            runways.push({ mPts: mPts, rawPts: pts, ends: endsM });
        });

        let holdingPoints = [];
        if (Array.isArray(chart.holding_points) && chart.holding_points.length > 0 && mainTaxiways.length > 0) {
            let hpSegs = [];
            let hpGrid = {};
            for (let ti = 0; ti < mainTaxiways.length; ti++) {
                let tPts = mainTaxiways[ti].pts;
                for (let k = 0; k < tPts.length - 1; k++) {
                    let ax = tPts[k][0], ay = tPts[k][1];
                    let bx = tPts[k + 1][0], by = tPts[k + 1][1];
                    let sdx = bx - ax, sdy = by - ay;
                    let slen2 = sdx * sdx + sdy * sdy;
                    if (slen2 < 0.04) continue;
                    let sIdx = hpSegs.length;
                    hpSegs.push([ax, ay, sdx, sdy, slen2]);
                    let gx0 = Math.floor((Math.min(ax, bx) - 20.0) / 80.0);
                    let gx1 = Math.floor((Math.max(ax, bx) + 20.0) / 80.0);
                    let gy0 = Math.floor((Math.min(ay, by) - 20.0) / 80.0);
                    let gy1 = Math.floor((Math.max(ay, by) + 20.0) / 80.0);
                    for (let gx = gx0; gx <= gx1; gx++) {
                        for (let gy = gy0; gy <= gy1; gy++) {
                            let gk = gx + "," + gy;
                            if (!hpGrid[gk]) hpGrid[gk] = [];
                            hpGrid[gk].push(sIdx);
                        }
                    }
                }
            }
            chart.holding_points.forEach(hp => {
                if (hp.lat == null || hp.lon == null) return;
                let [hxM, hyM] = toM(hp.lat, hp.lon);
                let cands = hpGrid[Math.floor(hxM / 80.0) + "," + Math.floor(hyM / 80.0)] || [];
                let bestD2 = 225.0; // 15m^2 strict proximity to taxiway centerline
                let bestTx = 0.0, bestTy = 1.0, matched = false;
                for (let ci = 0; ci < cands.length; ci++) {
                    let s = hpSegs[cands[ci]];
                    let tP = Math.max(0.0, Math.min(1.0, ((hxM - s[0]) * s[2] + (hyM - s[1]) * s[3]) / s[4]));
                    let d2 = Math.pow(hxM - (s[0] + tP * s[2]), 2) + Math.pow(hyM - (s[1] + tP * s[3]), 2);
                    if (d2 < bestD2) {
                        bestD2 = d2;
                        let slen = Math.sqrt(s[4]);
                        bestTx = s[2] / slen;
                        bestTy = s[3] / slen;
                        matched = true;
                    }
                }
                if (matched) {
                    holdingPoints.push({ xM: hxM, yM: hyM, distM: Math.sqrt(bestD2), tx: bestTx, ty: bestTy });
                }
            });
        }

        let standsAll = [];
        (chart.stands || []).forEach(st => {
            let sRef = String(st.ref || "").trim();
            if (!sRef || st.lat == null || st.lon == null) return;
            let [sxM, syM] = toM(st.lat, st.lon);
            let sClean = sRef.replace(/\s+/g, "").toUpperCase();
            let msfsS = String(st.msfs_stand || "").trim().toUpperCase();
            let aliasS = String(st.gsx_alias || st.gate_alias || "").trim();
            let baseDisp = msfsS || sRef.replace(/^(?:STAND|GATE|PARKING|RAMP|DOCK)\s*/i, "").replace(/\s+/g, "").toUpperCase() || sRef;
            let sDisp = baseDisp;
            if (aliasS) {
                let shortAl = aliasS.replace(/^GATE\s+/i, "").trim();
                if (shortAl && shortAl.toUpperCase() !== baseDisp.toUpperCase()) {
                    sDisp = baseDisp + " (" + shortAl + ")";
                }
            }
            let displayLabel = String(st.display_label || (aliasS ? (baseDisp + " (" + aliasS + ")") : baseDisp));
            standsAll.push({
                ref: sRef,
                clean: sClean,
                disp: sDisp,
                displayLabel: displayLabel,
                xM: sxM,
                yM: syM,
                heading: (st.heading != null && !isNaN(parseFloat(st.heading))) ? parseFloat(st.heading) : 0.0,
                airlines: Array.isArray(st.airlines) ? st.airlines.slice(0, 3) : [],
                terminal: String(st.terminal || "")
            });
        });

        return {
            refLat: refLat,
            refLon: refLon,
            mPerDegLon: mPerDegLon,
            mPerDegLat: mPerDegLat,
            aprons: aprons,
            mainTaxiways: mainTaxiways,
            taxilanes: taxilanes,
            twyLabels: twyLabels,
            terminals: terminals,
            runways: runways,
            holdingPoints: holdingPoints,
            standsAll: standsAll,
            airlineStyles: chart.airline_styles || {}
        };
    }

    getAirlineLogoImg(code) {
        if (!code) return null;
        let c = String(code).trim().toUpperCase();
        if (!c || c === "ANY" || c === "NONE") return null;
        if (!this.airlineLogos) this.airlineLogos = {};
        if (this.airlineLogos[c]) return this.airlineLogos[c];
        let img = new Image();
        img.crossOrigin = "anonymous";
        img.onload = () => {
            this.scheduleDraw();
        };
        img.src = this.getApiBase() + "/api/airline_logo?code=" + encodeURIComponent(c) + "&size=36&v=5";
        this.airlineLogos[c] = img;
        return img;
    }

    hideStandTooltip() {
        let tip = this.querySelector("#StandHoverTooltip");
        if (tip) tip.style.display = "none";
        this._hoveredStandKey = "";
    }

    handleCanvasHover(clientX, clientY) {
        let wrap = this.querySelector("#ChartWrapper");
        let canvas = this.querySelector("#LidoCanvas");
        if (!wrap) return;
        let rect = wrap.getBoundingClientRect();
        let mx = clientX - rect.left;
        let my = clientY - rect.top;

        if (this.rwyHitboxes && this.rwyHitboxes.length > 0) {
            for (let i = this.rwyHitboxes.length - 1; i >= 0; i--) {
                let rh = this.rwyHitboxes[i];
                if (mx >= rh.x0 - 3 && mx <= rh.x1 + 3 && my >= rh.y0 - 3 && my <= rh.y1 + 3) {
                    if (canvas) canvas.style.cursor = "pointer";
                    this.hideStandTooltip();
                    return;
                }
            }
        }

        if (this.twyHitboxes && this.twyHitboxes.length > 0) {
            for (let i = this.twyHitboxes.length - 1; i >= 0; i--) {
                let th = this.twyHitboxes[i];
                if (mx >= th.x0 - 3 && mx <= th.x1 + 3 && my >= th.y0 - 3 && my <= th.y1 + 3) {
                    if (canvas) canvas.style.cursor = "pointer";
                    this.hideStandTooltip();
                    return;
                }
            }
        }

        if (!this.standHitboxes || this.standHitboxes.length === 0) {
            if (canvas) canvas.style.cursor = "default";
            this.hideStandTooltip();
            return;
        }
        let hit = null;
        for (let i = this.standHitboxes.length - 1; i >= 0; i--) {
            let hb = this.standHitboxes[i];
            if (mx >= (hb.x0 - 3) && mx <= (hb.x1 + 3) && my >= (hb.y0 - 3) && my <= (hb.y1 + 3)) {
                hit = hb;
                break;
            }
        }
        if (!hit) {
            if (canvas) canvas.style.cursor = "default";
            this.hideStandTooltip();
            return;
        }
        if (canvas) canvas.style.cursor = "pointer";
        let tip = this.querySelector("#StandHoverTooltip");
        if (!tip) {
            tip = document.createElement("div");
            tip.id = "StandHoverTooltip";
            tip.style.cssText =
                "position:absolute;z-index:75;pointer-events:none;background:#1B1E24;" +
                "border:1.5px solid #22D3EE;border-radius:8px;padding:6px 12px;" +
                "box-shadow:0 4px 14px rgba(0,0,0,0.65);text-align:center;white-space:nowrap;display:none;";
            wrap.appendChild(tip);
        }
        let key = (hit.displayLabel || hit.ref) + "|" + (hit.airlines || []).join(",") + "|" + hit.terminal + "|" + (hit.isAssigned ? "1" : "0");
        if (this._hoveredStandKey !== key) {
            this._hoveredStandKey = key;
            let hdrParts = ["STAND " + (hit.displayLabel || hit.ref)];
            if (hit.isAssigned) hdrParts.push("ASSIGNED GATE");
            if (hit.terminal) hdrParts.push(String(hit.terminal).toUpperCase());
            if (!hit.isAssigned) {
                hdrParts.push("CLICK: SELECT  |  RIGHT-CLICK: REPOSITION");
            } else {
                hdrParts.push("CLICK / RIGHT-CLICK: REPOSITION");
            }
            let hdrTxt = hdrParts.join("  |  ");
            let styles = hit.stylesMap || {};
            let alParts = [];
            (hit.airlines || []).forEach(c => {
                let st = styles[c] || {};
                let fullN = st.name || c;
                if (fullN && fullN.toUpperCase() !== c.toUpperCase()) {
                    alParts.push(fullN + " (" + c + ")");
                } else {
                    alParts.push(c);
                }
            });
            let alTxt = alParts.length > 0 ? alParts.join("   |   ") : "General Commercial Stand";
            let hdrCol = hit.isAssigned ? "#FDBA74" : "#22D3EE";
            tip.style.borderColor = hit.isAssigned ? "#F0743E" : "#22D3EE";
            tip.innerHTML =
                '<div style="font-family:monospace;font-size:10px;font-weight:700;color:' + hdrCol + ';margin-bottom:2px;">' + hdrTxt + '</div>' +
                '<div style="font-size:12px;font-weight:700;color:#ffffff;">' + alTxt + '</div>';
        }
        tip.style.display = "block";
        let tw = tip.offsetWidth || 210;
        let th = tip.offsetHeight || 46;
        let wrapW = wrap.clientWidth || 520;
        let cx = (hit.x0 + hit.x1) * 0.5;
        let left = Math.max(8, Math.min(wrapW - tw - 8, cx - tw * 0.5));
        let top = hit.y0 - th - 8;
        if (top < 42) top = hit.y1 + 8;
        tip.style.left = Math.round(left) + "px";
        tip.style.top = Math.round(top) + "px";
    }

    drawAirlineRectTile(ctx, code, x0, y0, w, h, stylesMap) {
        let c = String(code || "").trim().toUpperCase();
        if (!c) return;
        let img = this.getAirlineLogoImg(c);
        if (img && img.complete && img.naturalWidth > 0) {
            ctx.drawImage(img, x0, y0, w, h);
            return;
        }
        let st = (stylesMap && stylesMap[c]) ? stylesMap[c] : { bg: "#FFFFFF", fg: "#0F172A", bd: "#CBD5E1", iata: "" };
        ctx.fillStyle = "#FFFFFF";
        ctx.fillRect(x0, y0, w, h);
        let lbl = (st.iata && h <= 18) ? st.iata : c.slice(0, 3);
        ctx.save();
        ctx.font = "bold " + (lbl.length <= 2 ? "9px" : "7px") + " sans-serif";
        ctx.fillStyle = st.bg || "#0F172A";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(lbl, x0 + w * 0.5, y0 + h * 0.5);
        ctx.restore();
    }

    updateToolbarButtons() {
        let btnZoomIn = this.querySelector("#BtnZoomIn");
        let btnZoomOut = this.querySelector("#BtnZoomOut");
        let btnAPC = this.querySelector("#BtnAPC");
        let btnAGC = this.querySelector("#BtnAGC");
        let btnFollow = this.querySelector("#BtnFollow");
        let btnOrient = this.querySelector("#BtnOrient");
        let btnTheme = this.querySelector("#BtnTheme");

        if (btnOrient && btnOrient.parentNode) {
            btnOrient.parentNode.removeChild(btnOrient);
        }

        let cam = this.getCamaieu();
        let airborne = this.isAirborneNow();
        if (airborne || !this.followAircraft) {
            this.headingUp = false;
        } else {
            this.headingUp = true;
        }
        if (airborne) {
            this.followAircraft = false;
        }

        let tbSig = [
            airborne ? 1 : 0,
            this.followAircraft ? 1 : 0,
            this.viewMode || "route",
            this.themeMode || "night",
            cam.s2 || "",
            cam.s3 || ""
        ].join("|");
        if (this._lastToolbarStateSig === tbSig) {
            return;
        }
        this._lastToolbarStateSig = tbSig;

        let applyBg = (el, bgCol, fgCol, opVal, curVal) => {
            if (!el) return;
            el.style.backgroundColor = bgCol;
            el.style.color = fgCol || "#ffffff";
            el.style.opacity = opVal || "1";
            el.style.cursor = curVal || "pointer";
        };

        applyBg(btnZoomIn, "#2B303B");
        applyBg(btnZoomOut, "#2B303B");
        applyBg(btnAPC, (!this.followAircraft && this.viewMode === "terminal") ? cam.s2 : "#2B303B");
        applyBg(btnAGC, (!this.followAircraft && this.viewMode === "route") ? cam.s2 : "#2B303B");

        if (btnFollow) {
            if (btnFollow.textContent !== "Follow + Hdg Up") {
                btnFollow.textContent = "Follow + Hdg Up";
            }
            if (airborne) {
                applyBg(btnFollow, "#2B303B", "#64748B", "0.5", "not-allowed");
            } else {
                applyBg(btnFollow, this.followAircraft ? cam.s2 : "#2B303B", "#ffffff", "1", "pointer");
            }
        }
        if (btnTheme) {
            let wantThemeTxt = (this.themeMode === "day") ? "Map Night" : "Map Day";
            if (btnTheme.textContent !== wantThemeTxt) {
                btnTheme.textContent = wantThemeTxt;
            }
            applyBg(btnTheme, (this.themeMode === "day") ? cam.s3 : "#2B303B");
        }
    }

    ingestFlightData(data, forceRender) {
        if (!data || typeof data !== "object") return false;
        let statusBox = this.querySelector("#StatusMessage");
        let efbContainer = this.querySelector("#EFBContainer");
        if (Object.keys(data).length > 0 && (data.departure || data.arrival)) {
            let wasHidden = efbContainer && efbContainer.classList.contains("hidden");
            if (statusBox) statusBox.classList.add("hidden");
            if (efbContainer) efbContainer.classList.remove("hidden");

            ["departure", "arrival"].forEach(ph => {
                let apt = data[ph];
                if (apt && apt.icao) {
                    if (apt.chart_data) {
                        let newRev = Number(apt.chart_data._stand_rev || 0);
                        let prevRev = Number((this.chartStandRevs && this.chartStandRevs[apt.icao]) || 0);
                        this.rawCharts[apt.icao] = apt.chart_data;
                        this.fastCharts[apt.icao] = this.compileFastChart(apt.chart_data);
                        if (!this.chartStandRevs) this.chartStandRevs = {};
                        this.chartStandRevs[apt.icao] = newRev;
                        if (newRev !== prevRev) {
                            this.lastBaseKey = "";
                            this.lastChartSig = "";
                        }
                    } else if (this.rawCharts[apt.icao]) {
                        apt.chart_data = this.rawCharts[apt.icao];
                    }
                }
            });

            let hasPendingVia = Boolean(this._taxiViaInFlight || (this._taxiViaQueue && this._taxiViaQueue.length > 0));
            if (hasPendingVia) {
                ["departure", "arrival"].forEach(ph => {
                    let aptIn = data[ph];
                    if (aptIn && this._clientTaxiViaIcao[ph] === String(aptIn.icao || "").trim().toUpperCase()) {
                        let cList = this._clientTaxiVia[ph];
                        if (Array.isArray(cList)) {
                            aptIn.custom_taxi_mode = true;
                            aptIn.atc_taxi_via = cList.slice();
                        } else if (cList === null && this.currentData && this.currentData[ph] && !this.currentData[ph].custom_taxi_mode) {
                            aptIn.custom_taxi_mode = false;
                            aptIn.atc_taxi_via = null;
                        }
                    }
                });
            } else {
                if (data.departure) this.syncClientTaxiViaFromApt("departure", data.departure);
                if (data.arrival) this.syncClientTaxiViaFromApt("arrival", data.arrival);
            }

            this.currentData = data;
            if (wasHidden || forceRender) {
                this.initialFitDone = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                this.lastBaseKey = "";
                requestAnimationFrame(() => {
                    try {
                        this.updateCanvasMetrics();
                        this.renderData(data, true);
                    } catch (e) {}
                });
            } else {
                try {
                    this.renderData(data, false);
                } catch (e) {}
            }
            return true;
        }
        return false;
    }

    fetchCurrentData(forceNow) {
        let now = Date.now();
        if (forceNow) {
            this.isDragging = false;
            this._fetchInFlight = false;
        } else {
            if (this.isDragging && this._lastDragActivityTs && (now - this._lastDragActivityTs) > 4000) {
                this.isDragging = false;
            }
            if (this._fetchInFlight && this._fetchStartedAt && (now - this._fetchStartedAt) > 4500) {
                this._fetchInFlight = false;
            }
            if (this.isDragging || this._fetchInFlight) return;
        }
        this._fetchInFlight = true;
        this._fetchStartedAt = now;
        this._fetchReqSeq = (this._fetchReqSeq || 0) + 1;
        let mySeq = this._fetchReqSeq;

        let haveDep = "";
        let haveArr = "";
        if (this.currentData) {
            let dIcao = (this.currentData.departure && this.currentData.departure.icao) || "";
            let aIcao = (this.currentData.arrival && this.currentData.arrival.icao) || "";
            if (dIcao && this.fastCharts[dIcao]) haveDep = dIcao;
            if (aIcao && this.fastCharts[aIcao]) haveArr = aIcao;
        }
        let cachedCharts = Object.keys(this.fastCharts || {}).filter(k => k && this.fastCharts[k]).map(k => {
            let rv = Number((this.chartStandRevs && this.chartStandRevs[k]) || 0);
            return k + ":" + rv;
        });
        let url = this.getApiBase()
            + "/api/current?have_dep=" + encodeURIComponent(haveDep)
            + "&have_arr=" + encodeURIComponent(haveArr)
            + (cachedCharts.length ? ("&have_charts=" + encodeURIComponent(cachedCharts.join(","))) : "")
            + "&t=" + now;

        let fetchOpts = { cache: "no-store" };
        let abortTimer = null;
        let ctrl = null;
        try {
            if (typeof AbortController !== "undefined") {
                ctrl = new AbortController();
                fetchOpts.signal = ctrl.signal;
                abortTimer = setTimeout(() => {
                    try { ctrl.abort(); } catch (e) {}
                }, 4200);
            }
        } catch (e) {}

        fetch(url, fetchOpts)
            .then(response => {
                if (!response || !response.ok) {
                    throw new Error("HTTP " + (response ? response.status : "ERR"));
                }
                return response.json();
            })
            .then(data => {
                if (abortTimer) clearTimeout(abortTimer);
                if (mySeq === this._fetchReqSeq) {
                    this._fetchInFlight = false;
                }
                this._backendDisconnected = false;
                if (this.isDragging && !forceNow) return;
                let statusBox = this.querySelector("#StatusMessage");
                let efbContainer = this.querySelector("#EFBContainer");

                if (data && Object.keys(data).length > 0 && (data.departure || data.arrival)) {
                    this.ingestFlightData(data, Boolean(forceNow));
                } else {
                    if (efbContainer) efbContainer.classList.add("hidden");
                    if (statusBox) {
                        statusBox.classList.remove("hidden");
                        let title = this.querySelector("#StatusTitle");
                        let text = this.querySelector("#StatusText");
                        if (title) {
                            title.innerText = "Awaiting Flight Data";
                            title.style.color = "#0284c7";
                        }
                        if (text) text.innerHTML = "Import a flight from SimBrief or set a departure / arrival airport directly.";
                        let btnSetArr = statusBox.querySelector("#BtnStatusSetArrival");
                        if (!btnSetArr) {
                            let existingImport = statusBox.querySelector("#BtnStatusImport");
                            let btnCss = "display:inline-block;color:#ffffff;font-weight:700;font-size:13px;padding:9px 20px;border-radius:8px;cursor:pointer;user-select:none;";
                            let btnSetDep = document.createElement("span");
                            btnSetDep.id = "BtnStatusSetDeparture";
                            btnSetDep.style.cssText = btnCss + "background:#2B303B;margin-left:8px;";
                            btnSetDep.innerText = "Set Departure";
                            btnSetDep.addEventListener("click", (e) => {
                                e.stopPropagation();
                                this.openChangeAirportModal("departure");
                            });
                            btnSetArr = document.createElement("span");
                            btnSetArr.id = "BtnStatusSetArrival";
                            btnSetArr.style.cssText = btnCss + "background:#2B303B;margin-left:8px;";
                            btnSetArr.innerText = "Set Arrival";
                            btnSetArr.addEventListener("click", (e) => {
                                e.stopPropagation();
                                this.openChangeAirportModal("arrival");
                            });
                            if (existingImport && existingImport.parentNode) {
                                existingImport.parentNode.id = "StatusActionRow";
                                existingImport.parentNode.appendChild(btnSetDep);
                                existingImport.parentNode.appendChild(btnSetArr);
                            } else {
                                let actRow = document.createElement("div");
                                actRow.id = "StatusActionRow";
                                actRow.style.cssText = "margin-top:14px;";
                                let btnImp = document.createElement("span");
                                btnImp.id = "BtnStatusImport";
                                btnImp.style.cssText = btnCss + "background:#0A86C2;";
                                btnImp.innerText = "Import SimBrief";
                                btnImp.addEventListener("click", (e) => {
                                    e.stopPropagation();
                                    if (btnImp.getAttribute("data-busy") === "1") return;
                                    btnImp.setAttribute("data-busy", "1");
                                    btnImp.innerText = "...";
                                    fetch(this.getApiBase() + "/api/simbrief")
                                        .then(r => r.json())
                                        .then(() => {
                                            btnImp.removeAttribute("data-busy");
                                            btnImp.innerText = "Import SimBrief";
                                            this.fetchCurrentData();
                                        })
                                        .catch(() => {
                                            btnImp.removeAttribute("data-busy");
                                            btnImp.innerText = "Import SimBrief";
                                        });
                                });
                                actRow.appendChild(btnImp);
                                actRow.appendChild(btnSetDep);
                                actRow.appendChild(btnSetArr);
                                statusBox.appendChild(actRow);
                            }
                        }
                        let actRowEl = statusBox.querySelector("#StatusActionRow");
                        if (actRowEl) actRowEl.style.display = "block";
                    }
                    this.syncSimbriefMismatchModal(
                        data ? data.pending_simbrief_mismatch : null,
                        Boolean(data && data.is_airborne),
                        (data && data.user_aircraft) || {},
                        Boolean(data && data.suppress_popups_in_cockpit)
                    );
                }
            })
            .catch(err => {
                if (abortTimer) clearTimeout(abortTimer);
                if (mySeq === this._fetchReqSeq) {
                    this._fetchInFlight = false;
                }
                this._backendDisconnected = true;
                if (this.isDragging && !forceNow) return;
                if (this.currentData && (this.currentData.departure || this.currentData.arrival)) {
                    return;
                }
                let efbContainer = this.querySelector("#EFBContainer");
                if (efbContainer) efbContainer.classList.add("hidden");
                let statusBox = this.querySelector("#StatusMessage");
                if (statusBox) {
                    statusBox.classList.remove("hidden");
                    let title = this.querySelector("#StatusTitle");
                    let text = this.querySelector("#StatusText");
                    if (title) {
                        title.innerText = "GateFinder is not running";
                        title.style.color = "#ef4444";
                    }
                    if (text) text.innerHTML = "Please launch the <strong>GateFinder</strong> desktop application first to fetch airport and gate details.";
                    let actRowEl = statusBox.querySelector("#StatusActionRow");
                    if (actRowEl) actRowEl.style.display = "none";
                }
            });
    }

    renderData(data, forceChartRedraw) {
        this.injectCoreStyles();
        if (this._forceTitleFn) this._forceTitleFn();
        let uAc = data.user_aircraft || {};
        let isAirborne = Boolean(data.is_airborne);
        let justTouchedDown = Boolean(this._wasAirborne && !isAirborne && uAc.connected && uAc.on_ground === true);
        this._wasAirborne = isAirborne;
        let cam = this.getCamaieu(data);

        // Detect new flight / turnaround (OFP ID, route, or callsign changed) and cleanly reset phase/cache locks
        let curFlightSig = String(data.ofp_id || "") + "|" + String((data.departure && data.departure.icao) || "") + "|" + String((data.arrival && data.arrival.icao) || "") + "|" + String(data.callsign || "");
        if (curFlightSig && this._lastFlightSig && curFlightSig !== this._lastFlightSig) {
            this.manualPhaseOverride = false;
            this.initialFitDone = false;
            this.lastSidebarSig = "";
            this.lastChartSig = "";
            this.lastBaseKey = "";
            if (!isAirborne && data.recommended_phase) {
                this.activePhase = data.recommended_phase;
            }
        }
        if (curFlightSig) {
            this._lastFlightSig = curFlightSig;
        }

        if (isAirborne) {
            this.manualPhaseOverride = false;
            if (this.activePhase !== "arrival" && data.arrival && data.arrival.icao) {
                this.activePhase = "arrival";
                this.initialFitDone = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
            }
            if (this.followAircraft || this.headingUp) {
                this.followAircraft = false;
                this.headingUp = false;
            }
        } else if (data.recommended_phase && !this.manualPhaseOverride) {
            if (data.recommended_phase !== this.activePhase) {
                this.activePhase = data.recommended_phase;
                this.initialFitDone = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
            }
        }
        this.updateToolbarButtons();

        if (data.interop_hub && data.interop_hub.last_gate_toast) {
            let gt = data.interop_hub.last_gate_toast;
            if (gt.id && gt.id !== this._lastShownGateToastId) {
                this._lastShownGateToastId = gt.id;
                let nowSec = Date.now() / 1000.0;
                if (!gt.timestamp || Math.abs(nowSec - parseFloat(gt.timestamp)) <= 12.0) {
                    this.showGateGsxToast(gt);
                }
            }
        }

        // 1. Top Header Strip (Wide Logo Outside Pill + Airline / Callsign / Reg / Aircraft Pills)
        let isEfbMode = Boolean(window.IS_MSFS_EFB_APP);
        let isFenixMode = Boolean(window.IS_FENIX_EFB_APP);
        let uiS = isEfbMode ? 1.0 : this.getUiScale();
        let scPx = (v) => (Math.round(v * uiS * 10) / 10) + "px";
        let rawAl = this.sanitizeText(data.airline || "AIRLINE");
        let alCodeHdr = rawAl.indexOf("-") !== -1 ? rawAl.split("-")[0].trim().toUpperCase() : rawAl.slice(0, 3).trim().toUpperCase();
        let logoWide = this.querySelector("#al_logo_wide");
        if (logoWide) {
            logoWide.style.cssText = isFenixMode
                ? "width:100px;height:44px;border-radius:7px;object-fit:contain;background-color:#ffffff;flex-shrink:0;display:block;margin-right:16px;"
                : (isEfbMode
                    ? "width:68px;height:30px;border-radius:6px;object-fit:contain;background-color:#ffffff;flex-shrink:0;display:block;margin-right:12px;"
                    : ("width:" + scPx(92) + ";height:" + scPx(40) + ";border-radius:7px;object-fit:contain;background-color:#ffffff;flex-shrink:0;display:block;margin-right:" + scPx(10) + ";"));
            if (alCodeHdr && alCodeHdr !== "AIR") {
                let wantSrc = this.getApiBase() + "/api/airline_logo?code=" + encodeURIComponent(alCodeHdr) + "&size=40&width=90&radius=7&v=6";
                if (logoWide.getAttribute("data-code") !== alCodeHdr) {
                    logoWide.setAttribute("data-code", alCodeHdr);
                    logoWide.src = wantSrc;
                }
                logoWide.classList.remove("hidden");
            } else {
                logoWide.classList.add("hidden");
            }
        }

        let hdrFontPx = isFenixMode ? "25px" : "17.5px";
        let hdrGapPx = isFenixMode ? "18px" : "14px";
        let hdrPillCss = isEfbMode
            ? ("display:inline-flex;align-items:center;padding:0;background:transparent !important;font-weight:800;font-size:" + hdrFontPx + ";white-space:nowrap;margin-right:" + hdrGapPx + ";cursor:default;")
            : ("display:inline-flex;align-items:center;justify-content:center;min-height:" + scPx(44) + ";height:" + scPx(44) + ";padding:0 " + scPx(20) + ";border-radius:8px;font-weight:700;font-size:" + scPx(14.5) + ";color:#ffffff;white-space:nowrap;margin-right:" + scPx(10) + ";cursor:default;box-sizing:border-box;");
        let hdrSepCss = isEfbMode
            ? ("border-left:" + (isFenixMode ? "2px" : "1.5px") + " solid rgba(148,163,184,0.40);padding-left:" + hdrGapPx + ";")
            : "";

        let alVal = this.querySelector("#al_val");
        if (alVal) {
            alVal.innerText = rawAl;
            alVal.style.cssText = hdrPillCss + (isEfbMode ? ("color:" + this.brightenForText(cam.s1, 0.46) + ";") : ("background-color:" + cam.s1 + ";"));
        }

        let csVal = this.querySelector("#cs_val");
        if (csVal) {
            let csStr = this.sanitizeText(data.callsign || "");
            if (csStr) {
                csVal.innerText = csStr;
                csVal.style.cssText = hdrPillCss + hdrSepCss + (isEfbMode ? ("color:" + this.brightenForText(cam.s2, 0.46) + ";") : ("background-color:" + cam.s2 + ";"));
                csVal.classList.remove("hidden");
            } else {
                csVal.classList.add("hidden");
            }
        }

        let regVal = this.querySelector("#reg_val");
        if (regVal) {
            let regStr = this.sanitizeText(data.registration || "");
            if (regStr) {
                regVal.innerText = regStr;
                regVal.style.cssText = hdrPillCss + hdrSepCss + (isEfbMode ? ("color:" + this.brightenForText(cam.s3, 0.46) + ";") : ("background-color:" + cam.s3 + ";"));
                regVal.classList.remove("hidden");
            } else {
                regVal.classList.add("hidden");
            }
        }

        let acVal = this.querySelector("#ac_val");
        if (acVal) {
            acVal.innerText = this.sanitizeText(data.aircraft_version || data.aircraft || "AIRCRAFT");
            acVal.style.cssText = hdrPillCss + hdrSepCss + (isEfbMode ? ("color:" + this.brightenForText(cam.s4, 0.48) + ";margin-right:0;") : ("background-color:" + cam.s4 + ";margin-right:0;"));
        }

        // 2. Phase Selector Cards (DEPARTURE vs ARRIVAL with 3 Camaïeu Pills each)
        let dep = data.departure || {};
        let arr = data.arrival || {};
        if (!dep.icao && arr.icao && this.activePhase === "departure") {
            this.activePhase = "arrival";
            this.initialFitDone = false;
            this.lastSidebarSig = "";
            this.lastChartSig = "";
        }
        let tabDep = this.querySelector("#TabDep");
        let tabArr = this.querySelector("#TabArr");

        let depIcao = String(dep.icao || "----").toUpperCase();
        let depDisp = dep.gate_display || dep.gate;
        let depStand = depDisp ? ("STAND " + depDisp) : "NO STAND";
        let depRwy = dep.selected_runway ? ("RWY " + dep.selected_runway) : "RWY --";

        let arrIcao = String(arr.icao || "----").toUpperCase();
        let arrDisp = arr.gate_display || arr.gate;
        let arrStand = arrDisp ? ("STAND " + arrDisp) : "NO STAND";
        let arrRwy = arr.selected_runway ? ("RWY " + arr.selected_runway) : "RWY --";

        let miniPillFontPx = isFenixMode ? "24px" : "17px";
        let phaseTitleFontPx = isFenixMode ? "22px" : "15.5px";
        let phaseTitleMrPx = isFenixMode ? "14px" : "10px";
        let phaseSepMargin = isFenixMode ? "0 12px" : "0 9px";
        let miniPillStyle = isEfbMode
            ? ("display:inline-flex;align-items:center;background:transparent !important;padding:0;font-weight:800;font-size:" + miniPillFontPx + ";white-space:nowrap;margin:0;")
            : ("display:inline-flex;align-items:center;justify-content:center;min-height:" + scPx(38) + ";min-width:" + scPx(64) + ";height:" + scPx(38) + ";padding:0 " + scPx(18) + ";border-radius:8px;font-weight:700;font-size:" + scPx(14) + ";color:#ffffff;white-space:nowrap;margin-right:" + scPx(8) + ";");
        let phaseTitleStyle = isEfbMode
            ? ("font-weight:800;font-size:" + phaseTitleFontPx + ";color:#CBD5E1;margin-right:" + phaseTitleMrPx + ";letter-spacing:0.6px;")
            : ("font-weight:700;font-size:" + scPx(15) + ";color:#ffffff;margin-right:" + scPx(14) + ";letter-spacing:0.5px;");
        let phaseSepHtml = '<span class="phase-sep" style="color:#64748B;font-weight:700;font-size:' + phaseTitleFontPx + ';margin:' + phaseSepMargin + ';user-select:none;">|</span>';

        if (tabDep) {
            let isDepAct = (this.activePhase === "departure");
            tabDep.style.backgroundColor = isEfbMode ? (isDepAct ? "#222B3A" : "#151A23") : (isDepAct ? (cam.card_sel_bg || "#25343D") : "#1B1E24");
            if (isEfbMode) {
                tabDep.style.flex = "0 1 auto";
                tabDep.style.width = "auto";
                tabDep.style.minHeight = isFenixMode ? "56px" : "40px";
                tabDep.style.height = isFenixMode ? "56px" : "40px";
                tabDep.style.padding = isFenixMode ? "0 28px" : "0 20px";
                tabDep.style.borderRadius = isFenixMode ? "10px" : "8px";
                tabDep.style.border = "none";
                tabDep.style.borderBottom = "none";
                tabDep.style.boxShadow = "none";
                tabDep.style.justifyContent = "center";
            }
            tabDep.style.opacity = isAirborne ? "0.45" : (isEfbMode && !isDepAct ? "0.62" : "1.0");
            tabDep.style.marginRight = isEfbMode ? "0px" : "8px";
            let depKey = depIcao + "|" + depStand + "|" + depRwy + "|" + cam.s1 + "|" + cam.s2 + "|" + cam.s3 + "|" + isEfbMode + "|" + isFenixMode + "|" + isAirborne + "|" + uiS + "|v6";
            if (tabDep.getAttribute("data-key") !== depKey) {
                tabDep.setAttribute("data-key", depKey);
                let depCur = isAirborne ? "default" : "pointer";
                let depTipAttr = isAirborne ? "" : ' title="Click to enter or change departure airport ICAO"';
                if (isEfbMode) {
                    tabDep.innerHTML =
                        '<span class="efb-phase-title" style="' + phaseTitleStyle + '">DEPARTURE</span>' +
                        '<span class="efb-phase-val" data-action="change-departure"' + depTipAttr + ' style="' + miniPillStyle + 'cursor:' + depCur + ';color:' + this.brightenForText(cam.s1, 0.48) + ';">' + depIcao + '</span>' +
                        phaseSepHtml +
                        '<span class="efb-phase-val" style="' + miniPillStyle + 'color:' + this.brightenForText(cam.s2, 0.46) + ';">' + depStand + '</span>' +
                        phaseSepHtml +
                        '<span class="efb-phase-val" style="' + miniPillStyle + 'color:' + this.brightenForText(cam.s3, 0.46) + ';">' + depRwy + '</span>';
                } else {
                    tabDep.innerHTML =
                        '<span class="phase-title" style="' + phaseTitleStyle + '">DEPARTURE</span>' +
                        '<span class="phase-mini-pill" data-action="change-departure"' + depTipAttr + ' style="' + miniPillStyle + 'cursor:' + depCur + ';background:' + cam.s1 + ';">' + depIcao + '</span>' +
                        '<span class="phase-mini-pill" style="' + miniPillStyle + 'background:' + cam.s2 + ';">' + depStand + '</span>' +
                        '<span class="phase-mini-pill" style="' + miniPillStyle + 'margin-right:0;background:' + cam.s3 + ';">' + depRwy + '</span>';
                }
            }
        }

        if (tabArr) {
            let isArrAct = (this.activePhase === "arrival");
            tabArr.style.backgroundColor = isEfbMode ? (isArrAct ? "#222B3A" : "#151A23") : (isArrAct ? (cam.card_sel_bg || "#25343D") : "#1B1E24");
            let s5 = cam.s5 || cam.s2;
            let s6 = cam.s6 || cam.s3;
            if (isEfbMode) {
                tabArr.style.flex = "0 1 auto";
                tabArr.style.width = "auto";
                tabArr.style.minHeight = isFenixMode ? "56px" : "40px";
                tabArr.style.height = isFenixMode ? "56px" : "40px";
                tabArr.style.padding = isFenixMode ? "0 28px" : "0 20px";
                tabArr.style.borderRadius = isFenixMode ? "10px" : "8px";
                tabArr.style.border = "none";
                tabArr.style.borderBottom = "none";
                tabArr.style.boxShadow = "none";
                tabArr.style.justifyContent = "center";
                tabArr.style.opacity = isArrAct ? "1.0" : "0.62";
            }
            let arrKey = arrIcao + "|" + arrStand + "|" + arrRwy + "|" + cam.s4 + "|" + s5 + "|" + s6 + "|" + isEfbMode + "|" + isFenixMode + "|" + uiS + "|v6";
            if (tabArr.getAttribute("data-key") !== arrKey) {
                tabArr.setAttribute("data-key", arrKey);
                if (isEfbMode) {
                    tabArr.innerHTML =
                        '<span class="efb-phase-title" style="' + phaseTitleStyle + '">ARRIVAL</span>' +
                        '<span class="efb-phase-val" data-action="change-arrival" title="Click to change arrival airport or divert to alternate" style="' + miniPillStyle + 'cursor:pointer;color:' + this.brightenForText(cam.s4, 0.48) + ';">' + arrIcao + '</span>' +
                        phaseSepHtml +
                        '<span class="efb-phase-val" style="' + miniPillStyle + 'color:' + this.brightenForText(s5, 0.46) + ';">' + arrStand + '</span>' +
                        phaseSepHtml +
                        '<span class="efb-phase-val" style="' + miniPillStyle + 'color:' + this.brightenForText(s6, 0.46) + ';">' + arrRwy + '</span>';
                } else {
                    tabArr.innerHTML =
                        '<span class="phase-title" style="' + phaseTitleStyle + '">ARRIVAL</span>' +
                        '<span class="phase-mini-pill" data-action="change-arrival" title="Click to change arrival airport or divert to alternate" style="' + miniPillStyle + 'cursor:pointer;background:' + cam.s4 + ';">' + arrIcao + '</span>' +
                        '<span class="phase-mini-pill" style="' + miniPillStyle + 'background:' + s5 + ';">' + arrStand + '</span>' +
                        '<span class="phase-mini-pill" style="' + miniPillStyle + 'margin-right:0;background:' + s6 + ';">' + arrRwy + '</span>';
                }
            }
        }

        let aptData = (this.activePhase === "departure") ? dep : arr;
        let tr = aptData.taxi_route || {};

        // 3. SimConnect Status Pill in Map Top Bar (left side, grey background, white text)
        let scVal = this.querySelector("#sc_val");
        if (scVal) {
            let scTxt = "SimConnect Standby";
            if (aptData.ai_cleared) {
                scTxt = "AI Aircraft Cleared from Stand";
            } else if (aptData.ai_active) {
                scTxt = "Gate Secured (Auto-Clear Active)";
            } else if (aptData.simconnect_connected || uAc.connected) {
                scTxt = "SimConnect Connected (Stand Monitored)";
            }
            if (scVal.innerText !== scTxt) {
                scVal.innerText = scTxt;
            }
            let scBarS = Math.min(1.65, uiS);
            let scBarPx = (v) => (Math.round(v * scBarS * 10) / 10) + "px";
            scVal.style.cssText = isEfbMode
                ? "display:inline-flex;align-items:center;padding:0 6px;background:transparent !important;color:#CBD5E1;font-size:12.5px;font-weight:800;white-space:nowrap;flex-shrink:0;"
                : ("display:inline-flex;align-items:center;height:" + scBarPx(34) + ";padding:0 " + scBarPx(14) + ";border-radius:8px;background-color:#2B303B;color:#FFFFFF;font-size:" + scBarPx(12.5) + ";font-weight:700;white-space:nowrap;flex-shrink:0;");
        }

        // 3b. Collapsed Airport Title in Map Top Bar (shown automatically when left sidebar is collapsed)
        let topLeftWrap = this.querySelector(".chart-top-left") || (scVal ? scVal.parentNode : null);
        if (topLeftWrap) {
            let mapAptTitleEl = this.querySelector("#MapCollapsedAptTitle");
            if (!mapAptTitleEl) {
                mapAptTitleEl = document.createElement("span");
                mapAptTitleEl.id = "MapCollapsedAptTitle";
                mapAptTitleEl.className = "map-collapsed-apt-title" + (this.sidebarCollapsed ? "" : " hidden");
                this.bindReliableBtn(mapAptTitleEl, () => {
                    if (this.activePhase === "departure") {
                        if (this.isAirborneNow()) {
                            this.showAirborneDepartureLockedToast();
                            return;
                        }
                        this.openChangeAirportModal("departure");
                    } else {
                        this.openChangeAirportModal("arrival");
                    }
                });
                topLeftWrap.appendChild(mapAptTitleEl);
            } else {
                mapAptTitleEl.classList.toggle("hidden", !this.sidebarCollapsed);
            }
            let cIcao = String(aptData.icao || "").trim().toUpperCase();
            let cName = this.sanitizeText(String(aptData.name || ""));
            if (cName && cName.trim().toUpperCase() === cIcao) cName = "";
            let cFullTitle = cName ? (cIcao + " - " + cName) : cIcao;
            if (mapAptTitleEl.textContent !== cFullTitle) {
                mapAptTitleEl.textContent = cFullTitle;
            }
            let canEditTitle = (this.activePhase === "arrival") || !isAirborne;
            mapAptTitleEl.style.cursor = canEditTitle ? "pointer" : "default";
            mapAptTitleEl.title = !canEditTitle
                ? cFullTitle
                : (this.activePhase === "arrival"
                    ? "Click to enter or change arrival airport or divert to alternate"
                    : "Click to enter or change departure airport ICAO");
        }

        let gsxProfSt = aptData.gsx_profile_status || {};
        let sig = JSON.stringify([
            this.activePhase, aptData.icao, aptData.name, aptData.gate, aptData.gate_display, aptData.msfs_stand, aptData.gsx_alias, aptData.gate_source, aptData.atc_runway_source,
            aptData.selected_runway, aptData.atc_runway, aptData.bypassed_summary,
            gsxProfSt.status_code || "", Boolean(gsxProfSt.has_backup), Boolean(gsxProfSt.has_gatefinder_profile), Boolean(gsxProfSt.is_handcrafted),
            this._gsxProfileBusyIcao || "",
            cam.s1, cam.s2, cam.s3, cam.s4, uiS
        ]);

        if (sig !== this.lastSidebarSig) {
            this.renderSidebar(aptData, data);
            this.lastSidebarSig = sig;
        } else {
            this.updateLiveSidebarElements(aptData, data);
        }

        this.syncLiveStandModal(data.pending_live_stand_prompt, isAirborne, uAc);
        this.syncSimbriefMismatchModal(data.pending_simbrief_mismatch, isAirborne, uAc, Boolean(data.suppress_popups_in_cockpit));

        let rawHib = Boolean(data.map_hibernated);
        if (!rawHib) {
            this.inflightPreviewOverride = false;
        }
        let effHib = rawHib && !this.inflightPreviewOverride;
        let chartWrap = this.querySelector("#ChartWrapper");
        let lidoCanvas = this.querySelector("#LidoCanvas");
        let toolbar = this.querySelector(".chart-toolbar");
        let chartTopBar = this.querySelector(".chart-top-bar");
        let resumeBtn = this.querySelector("#BtnResumeStandby");
        if (rawHib && this.inflightPreviewOverride && chartTopBar) {
            if (!resumeBtn) {
                resumeBtn = document.createElement("span");
                resumeBtn.id = "BtnResumeStandby";
                resumeBtn.innerText = "Resume In-Flight Standby";
                this.bindReliableBtn(resumeBtn, () => {
                    this.inflightPreviewOverride = false;
                    this.lastChartSig = "";
                    if (this.currentData) this.renderData(this.currentData, true);
                });
                chartTopBar.appendChild(resumeBtn);
            }
            resumeBtn.style.cssText =
                "background:" + cam.s1 + ";color:#ffffff;font-size:" + (isFenixMode ? "18.5px" : "12.5px") +
                ";font-weight:800;padding:" + (isFenixMode ? "9px 18px" : "6px 14px") +
                ";border-radius:" + (isFenixMode ? "8px" : "6px") + ";cursor:pointer;margin-left:10px;display:inline-block;user-select:none;";
        } else if (resumeBtn) {
            resumeBtn.style.display = "none";
        }

        let standbyOverlay = this.querySelector("#InFlightStandbyOverlay");
        if (effHib) {
            if (lidoCanvas) lidoCanvas.style.display = "none";
            if (toolbar) toolbar.style.display = "none";
            if (!standbyOverlay && chartWrap) {
                standbyOverlay = document.createElement("div");
                standbyOverlay.id = "InFlightStandbyOverlay";
                chartWrap.appendChild(standbyOverlay);
            }
            if (standbyOverlay) {
                standbyOverlay.style.cssText = "position:absolute;top:0;left:0;right:0;bottom:0;width:100%;height:100%;box-sizing:border-box;display:flex;align-items:center;justify-content:center;background:#1B1E24;z-index:45;padding:24px;";
                let arrIcaoS = (arr && arr.icao) || "DEST";
                let arrGateS = (arr && (arr.gate_display || arr.gate)) || "N/A";
                let arrRwyS = (arr && arr.selected_runway) || "AUTO";
                let ovS = isFenixMode ? 1.0 : Math.min(1.6, uiS);
                let ovPx = (v) => (Math.round(v * ovS * 10) / 10) + "px";
                let ovKey = arrIcaoS + ":" + arrGateS + ":" + arrRwyS + ":" + cam.s1 + ":" + (isFenixMode ? "fnx" : ("std_" + ovS));
                if (standbyOverlay.getAttribute("data-key") !== ovKey) {
                    standbyOverlay.setAttribute("data-key", ovKey);
                    let cardMaxW = isFenixMode ? "820px" : ovPx(560);
                    let cardPad = isFenixMode ? "46px 54px" : (ovPx(30) + " " + ovPx(36));
                    let cardRad = isFenixMode ? "16px" : "12px";
                    let hdrFs = isFenixMode ? "22px" : ovPx(14.5);
                    let titleFs = isFenixMode ? "34px" : ovPx(22);
                    let subFs = isFenixMode ? "23px" : ovPx(15.5);
                    let btnFs = isFenixMode ? "22px" : ovPx(15);
                    let btnPad = isFenixMode ? "15px 34px" : (ovPx(10) + " " + ovPx(24));
                    let btnRad = isFenixMode ? "10px" : "8px";
                    let mbSm = isFenixMode ? "18px" : ovPx(12);
                    let mbLg = isFenixMode ? "30px" : ovPx(22);
                    standbyOverlay.innerHTML =
                        '<div style="background:#2B303B;border-radius:' + cardRad + ';padding:' + cardPad + ';max-width:' + cardMaxW + ';width:100%;text-align:center;box-sizing:border-box;">' +
                        '<div style="color:' + (cam.accent || "#38bdf8") + ';font-size:' + hdrFs + ';font-weight:800;letter-spacing:0.9px;margin-bottom:' + mbSm + ';">IN-FLIGHT LOW-POWER STANDBY  |  WHEELS OFF</div>' +
                        '<div style="color:#ffffff;font-size:' + titleFs + ';font-weight:800;line-height:1.25;margin-bottom:' + mbSm + ';">Lido Ground Chart Paused During Flight</div>' +
                        '<div style="color:#cbd5e1;font-size:' + subFs + ';line-height:1.55;margin-bottom:' + mbLg + ';">Chart rendering is automatically suspended while airborne.<br/>Auto-resumes at Touchdown (Wheels-On) at <strong>' + arrIcaoS + '</strong> (Stand ' + arrGateS + ' | RWY ' + arrRwyS + ').</div>' +
                        '<div id="BtnPreviewInflight" style="display:inline-block;background:' + cam.s1 + ';color:#ffffff;font-size:' + btnFs + ';font-weight:800;padding:' + btnPad + ';border-radius:' + btnRad + ';cursor:pointer;user-select:none;touch-action:manipulation;">Preview Chart Now</div>' +
                        '</div>';
                    let btnPrev = standbyOverlay.querySelector("#BtnPreviewInflight");
                    if (btnPrev) {
                        this.bindReliableBtn(btnPrev, () => {
                            this.inflightPreviewOverride = true;
                            this.activePhase = "arrival";
                            this.followAircraft = false;
                            this.headingUp = false;
                            this.lastChartSig = "";
                            if (this.currentData) this.renderData(this.currentData, true);
                        });
                    }
                }
            }
            return;
        } else {
            if (standbyOverlay) standbyOverlay.style.display = "none";
            if (lidoCanvas) lidoCanvas.style.display = "block";
            if (toolbar) toolbar.style.display = "flex";
        }

        let routeFitKey = this.activePhase + ":" + (aptData.icao || "") + ":" + (aptData.gate || "") + ":" + (aptData.selected_runway || "");
        if (this.lastFittedRouteKey !== routeFitKey) {
            this.lastFittedRouteKey = routeFitKey;
            this.initialFitDone = false;
        }

        if (!this.initialFitDone) {
            let engageTouchdownFollow = Boolean(
                !isAirborne &&
                this.activePhase === "arrival" &&
                (justTouchedDown || tr.live_status === "LANDING_ROLL" || tr.live_status === "TAXI_IN") &&
                uAc && uAc.lat != null && uAc.lon != null
            );
            let applyInitialView = () => {
                if (engageTouchdownFollow) {
                    this.followAircraft = true;
                    this.headingUp = true;
                    this.applySmartFollowCamera(true);
                    this.updateToolbarButtons();
                    this.scheduleDraw();
                } else {
                    this.fitRouteView();
                }
                this.initialFitDone = true;
            };
            this.updateCanvasMetrics();
            if (this.canvasW >= 100 && this.canvasH >= 100) {
                applyInitialView();
            } else {
                requestAnimationFrame(() => {
                    this.updateCanvasMetrics();
                    applyInitialView();
                });
            }
            return;
        }

        let acLatGrid = (uAc && uAc.lat != null) ? Math.round(uAc.lat * 10000000) : null;
        let acLonGrid = (uAc && uAc.lon != null) ? Math.round(uAc.lon * 10000000) : null;
        let acHdgGrid = (uAc && uAc.heading != null) ? Math.round(uAc.heading * 100.0) : null;
        let chartSig = JSON.stringify([
            this.activePhase, aptData.icao, aptData.gate, aptData.selected_runway,
            tr.clearance_text, aptData.custom_taxi_mode, aptData.atc_taxi_via,
            tr.unused_via_indices || [],
            uAc.connected, acLatGrid, acLonGrid, acHdgGrid, cam.s1
        ]);

        let prevSt = this.lastLiveStatus;
        this.lastLiveStatus = tr.live_status;

        if (
            !isAirborne &&
            this.activePhase === "arrival" &&
            (
                justTouchedDown ||
                ((tr.live_status === "LANDING_ROLL" || tr.live_status === "TAXI_IN") &&
                 prevSt !== "LANDING_ROLL" && prevSt !== "TAXI_IN")
            ) &&
            uAc && uAc.lat != null && uAc.lon != null
        ) {
            this.followAircraft = true;
            this.headingUp = true;
            this.applySmartFollowCamera(true);
            this.updateToolbarButtons();
            forceChartRedraw = true;
        }

        if (this.followAircraft && this.activePhase === "departure" && tr.live_status === "ON_RUNWAY") {
            this.followAircraft = false;
            this.updateToolbarButtons();
            this.fitRouteView();
            return;
        }

        if (forceChartRedraw || chartSig !== this.lastChartSig) {
            this.lastChartSig = chartSig;
            if (this.followAircraft && !isAirborne && uAc && uAc.lat != null) {
                this.applySmartFollowCamera(false);
            }
            if (!this.isDragging && !this.wheelSettleTimer) {
                this.scheduleDraw();
            }
        }
    }

    buildClearancePillsModel(clearanceStr, selRwy, detExit) {
        let rawParts = String(clearanceStr || "").split(/\s*(?:->|\u2794)\s*/).map(s => s.trim()).filter(Boolean);
        let tokens = [];
        for (let i = 0; i < rawParts.length; i++) {
            let p = rawParts[i];
            let pNorm = p.toUpperCase().replace(/^(?:STAND|GATE|PARKING|RAMP|DOCK)\s*/, "").replace(/\s+/g, "");
            if (tokens.length > 0) {
                let prevNorm = tokens[tokens.length - 1].toUpperCase().replace(/^(?:STAND|GATE|PARKING|RAMP|DOCK)\s*/, "").replace(/\s+/g, "");
                if (pNorm && pNorm === prevNorm) {
                    if (p.length > tokens[tokens.length - 1].length) {
                        tokens[tokens.length - 1] = p;
                    }
                    continue;
                }
            }
            tokens.push(p);
        }
        if (tokens.length === 0) {
            tokens = [String(clearanceStr || "ROUTE READY").trim()];
        }

        let selRwyClean = String(selRwy || "").replace(/^RWY\s*/i, "").trim().toUpperCase();
        let detExitClean = String(detExit || "").trim();
        let isArr = (this.activePhase === "arrival");
        let items = [];
        let hasRwyDropdown = false;
        let hasExitPill = false;

        for (let i = 0; i < tokens.length; i++) {
            let tok = tokens[i];

            // 1. Arrival combined "RWY 02 (Exit W5)" -> split into ("RWY 02") + ("EXIT : W5")
            let mRwyExit = tok.match(/^RWY\s+([0-9]{1,2}[LRC]?)\s*\(\s*Exit\s+([^)]+)\s*\)$/i);
            if (mRwyExit) {
                let rId = mRwyExit[1].toUpperCase();
                let exId = mRwyExit[2].trim();
                items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                hasRwyDropdown = true;
                if (exId) {
                    items.push({ kind: "EXIT_PILL", text: "EXIT : " + exId });
                    hasExitPill = true;
                }
                continue;
            }

            // 2. Arrival live states: "Next Exit W5", "Exit W5", "Vacated RWY 02"
            let mLiveExit = tok.match(/^(?:Next\s+)?Exit\s+(.+)$/i);
            if (mLiveExit && isArr) {
                let exId = mLiveExit[1].trim();
                let rId = selRwyClean || "--";
                if (!hasRwyDropdown) {
                    items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                    hasRwyDropdown = true;
                }
                if (exId && !hasExitPill) {
                    items.push({ kind: "EXIT_PILL", text: "EXIT : " + exId });
                    hasExitPill = true;
                }
                continue;
            }

            let mVacRwy = tok.match(/^Vacated\s+RWY\s+([0-9]{1,2}[LRC]?)$/i);
            if (mVacRwy) {
                let rId = mVacRwy[1].toUpperCase();
                items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                hasRwyDropdown = true;
                if (detExitClean && !hasExitPill && isArr) {
                    items.push({ kind: "EXIT_PILL", text: "EXIT : " + detExitClean });
                    hasExitPill = true;
                }
                continue;
            }

            // 3. Departure "Hold D (RWY 20)" or "Hold Short RWY 20"
            let mHoldNamed = tok.match(/^Hold\s+(.+?)\s*\(\s*RWY\s+([0-9]{1,2}[LRC]?)\s*\)$/i);
            if (mHoldNamed) {
                let hName = mHoldNamed[1].trim();
                let rId = mHoldNamed[2].toUpperCase();
                if (hName && hName.toUpperCase() !== "SHORT") {
                    if (items.length === 0 || items[items.length - 1].text.toUpperCase() !== hName.toUpperCase()) {
                        items.push({ kind: "NORMAL", text: hName });
                    }
                }
                items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                hasRwyDropdown = true;
                continue;
            }

            let mHoldShort = tok.match(/^Hold\s+Short\s+RWY\s+([0-9]{1,2}[LRC]?)$/i);
            if (mHoldShort) {
                let rId = mHoldShort[1].toUpperCase();
                items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                hasRwyDropdown = true;
                continue;
            }

            // 4. Departure "RWY 20 Entered"
            let mRwyEnt = tok.match(/^RWY\s+([0-9]{1,2}[LRC]?)\s+Entered$/i);
            if (mRwyEnt) {
                let rId = mRwyEnt[1].toUpperCase();
                items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                hasRwyDropdown = true;
                items.push({ kind: "NORMAL", text: "Entered" });
                continue;
            }

            // 5. Plain "RWY 20"
            let mPlainRwy = tok.match(/^RWY\s+([0-9]{1,2}[LRC]?|--)$/i);
            if (mPlainRwy) {
                let rId = mPlainRwy[1].toUpperCase();
                if (rId === "--" && selRwyClean) rId = selRwyClean;
                items.push({ kind: "RWY_DROPDOWN", text: "RWY " + rId });
                hasRwyDropdown = true;
                if (isArr && detExitClean && !hasExitPill) {
                    items.push({ kind: "EXIT_PILL", text: "EXIT : " + detExitClean });
                    hasExitPill = true;
                }
                continue;
            }

            items.push({ kind: "NORMAL", text: tok });
        }

        if (!hasRwyDropdown && selRwyClean) {
            let rwyItem = { kind: "RWY_DROPDOWN", text: "RWY " + selRwyClean };
            if (isArr) {
                let ins = [rwyItem];
                if (detExitClean && !hasExitPill) {
                    ins.push({ kind: "EXIT_PILL", text: "EXIT : " + detExitClean });
                }
                items = ins.concat(items);
            } else {
                items.push(rwyItem);
            }
        }
        return items;
    }

    populateClearancePillsContainer(container, aptData, cam) {
        if (!container || !aptData) return;
        let tr = aptData.taxi_route || {};
        let gateVal = aptData.gate_display || aptData.gate || "N/A";
        let selRwy = aptData.selected_runway || "RWY";
        let detExit = tr.detected_exit || "";
        let selRwyClean = String(selRwy).replace(/^RWY\s*/i, "").trim().toUpperCase();
        let isCustomMode = Boolean(aptData.custom_taxi_mode);
        let unusedViaIndices = Array.isArray(tr.unused_via_indices) ? tr.unused_via_indices : [];
        let unusedIdxMap = {};
        unusedViaIndices.forEach(idxVal => { unusedIdxMap[Number(idxVal)] = true; });

        let items = [];
        if (isCustomMode) {
            // In custom_taxi_mode, populate editable pills directly from user's ordered atc_taxi_via list
            let isArr = (this.activePhase === "arrival");
            let userVia = Array.isArray(aptData.atc_taxi_via) ? aptData.atc_taxi_via : [];
            let standItem = { kind: "STAND_PILL", text: "Stand " + gateVal };
            let rwyItem = { kind: "RWY_DROPDOWN", text: "RWY " + (selRwyClean || "--") };
            let viaItems = [];
            if (userVia.length > 0) {
                for (let vi = 0; vi < userVia.length; vi++) {
                    let vTok = String(userVia[vi] || "").trim().toUpperCase();
                    if (!vTok) continue;
                    viaItems.push({
                        kind: "CUSTOM_VIA",
                        text: vTok,
                        viaIdx: vi,
                        isUnused: Boolean(unusedIdxMap[vi])
                    });
                }
            } else {
                viaItems.push({ kind: "HINT", text: "Click Taxiways" });
            }
            if (isArr) {
                items = [rwyItem].concat(viaItems, [standItem]);
            } else {
                items = [standItem].concat(viaItems, [rwyItem]);
            }
        } else {
            let clearanceStr = (tr.clearance_text || ("Stand " + gateVal + " -> RWY " + selRwy)).replace(/\u2794/g, "->");
            items = this.buildClearancePillsModel(clearanceStr, selRwy, detExit);
        }

        let availRwys = (aptData.available_runways || []).slice();
        if (selRwyClean && availRwys.indexOf(selRwyClean) === -1) {
            availRwys.unshift(selRwyClean);
        }

        let isEfbMode = Boolean(window.IS_MSFS_EFB_APP);
        let uiS = isEfbMode ? 1.0 : this.getUiScale();
        let padS = 1.0 + (uiS - 1.0) * 0.45;
        let spS = 1.0 + (uiS - 1.0) * 0.45;
        let scPx = (v) => (Math.round(v * uiS * 10) / 10) + "px";
        let padPx = (v) => (Math.round(v * padS * 10) / 10) + "px";
        let spPx = (v) => (Math.round(v * spS * 10) / 10) + "px";
        let pool = [cam.s1, cam.s2, cam.s3, cam.s4, cam.s5 || cam.s2, cam.s6 || cam.s3];
        let sig = JSON.stringify({ items: items, avail: availRwys, pool: pool, atc: aptData.atc_runway, custom: isCustomMode, via: aptData.atc_taxi_via, unused: unusedViaIndices, efb: isEfbMode, uiS: uiS, v: 6 });
        if (container.getAttribute("data-sig") === sig) return;
        container.setAttribute("data-sig", sig);
        container.innerHTML = "";

        let atcRwy = aptData.atc_runway ? String(aptData.atc_runway).toUpperCase() : "";
        let atcSrc = aptData.atc_runway_source || aptData.runway_source || "AI ATC";
        let shortAtcSrc = (atcSrc.indexOf("Beyond") !== -1) ? "BATC" : ((atcSrc.indexOf("Say") !== -1) ? "SI" : "ATC");

        let pillBaseCss = isEfbMode
            ? "display:inline-flex;align-items:center;min-height:0 !important;height:auto !important;background:transparent !important;font-size:13px;font-weight:800;padding:2px 0;margin-right:0;margin-bottom:5px;white-space:nowrap;"
            : (uiS <= 1.01
                ? "display:inline-flex;align-items:center;justify-content:center;min-width:54px;min-height:40px;height:40px;color:#ffffff;font-size:14px;font-weight:700;padding:9px 18px;border-radius:8px;margin-right:8px;margin-bottom:8px;white-space:nowrap;box-sizing:border-box;"
                : ("display:inline-flex;align-items:center;justify-content:center;min-width:" + padPx(52) + ";min-height:" + padPx(38) + ";height:auto;line-height:1.15;color:#ffffff;font-size:" + scPx(14) + ";font-weight:700;padding:" + padPx(7) + " " + padPx(14) + ";border-radius:8px;margin-right:" + spPx(8) + ";margin-bottom:" + spPx(8) + ";white-space:nowrap;box-sizing:border-box;"));

        items.forEach((item, idx) => {
            let bg = pool[idx % pool.length];
            let txtCol = this.brightenForText(bg, 0.48);
            if (isEfbMode && idx > 0) {
                let sep = document.createElement("span");
                sep.className = "clearance-sep";
                sep.style.cssText = "color:#64748B;font-size:13px;font-weight:700;margin:0 7px 5px 7px;user-select:none;";
                sep.innerText = "|";
                container.appendChild(sep);
            }
            if (item.kind === "RWY_DROPDOWN" && availRwys.length > 0) {
                let ddWrap = document.createElement("div");
                ddWrap.className = "rwy-dropdown-wrap";
                ddWrap.style.cssText = isEfbMode
                    ? "position:relative;display:inline-flex;align-items:center;flex-shrink:0;margin-right:0;margin-bottom:5px;z-index:500;"
                    : ("position:relative;display:inline-block;flex-shrink:0;margin-right:" + spPx(8) + ";margin-bottom:" + spPx(8) + ";");

                let ddBtn = document.createElement("div");
                ddBtn.className = "clearance-pill rwy-dropdown-pill";
                ddBtn.style.cssText = isEfbMode
                    ? ("display:inline-flex;align-items:center;justify-content:center;min-width:0 !important;min-height:22px !important;height:22px !important;line-height:1 !important;padding:0 8px !important;border-radius:5px;cursor:pointer;background:rgba(255,255,255,0.06) !important;border:1.5px solid " + txtCol + ";color:" + txtCol + ";font-size:12.5px;font-weight:800;white-space:nowrap;box-sizing:border-box;")
                    : (pillBaseCss + "margin-right:0;margin-bottom:0;cursor:pointer;background-color:" + bg + ";");
                let chevW = isEfbMode ? 9 : Math.round(9 * padS);
                let chevH = isEfbMode ? 6 : Math.round(6 * padS);
                let chevMl = isEfbMode ? "5px" : spPx(6);
                ddBtn.innerHTML =
                    '<span>' + item.text + '</span>' +
                    '<svg width="' + chevW + '" height="' + chevH + '" viewBox="0 0 10 6" style="flex-shrink:0;margin-left:' + chevMl + ';">' +
                    '<path d="M1 1 L5 5 L9 1" stroke="' + (isEfbMode ? txtCol : "#ffffff") + '" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>' +
                    '</svg>';

                let ddMenu = document.createElement("div");
                ddMenu.className = "rwy-dropdown-menu hidden";
                ddMenu.style.cssText = isEfbMode
                    ? "position:absolute;top:calc(100% + 5px);left:50%;transform:translateX(-50%);min-width:142px;max-height:210px;overflow-y:auto;background-color:#0F172A;border:1.5px solid #38BDF8;border-radius:8px;box-shadow:0 12px 28px rgba(0,0,0,0.95);z-index:99999;padding:4px;"
                    : ("position:absolute;top:calc(100% + 4px);left:0;min-width:" + Math.round(118 * padS) + "px;background-color:#1B1E24;border:1px solid #4B5563;border-radius:7px;box-shadow:0 8px 20px rgba(0,0,0,0.85);z-index:300;overflow:hidden;padding:" + padPx(3) + ";");

                availRwys.forEach(r => {
                    let rClean = String(r).replace(/^RWY\s*/i, "").trim().toUpperCase();
                    let isSelR = (rClean === selRwyClean);
                    let row = document.createElement("div");
                    row.className = "rwy-dropdown-item";
                    row.style.cssText = isEfbMode
                        ? ("padding:7px 10px;font-size:13px;font-weight:800;color:" + (isSelR ? "#38BDF8" : "#F8FAFC") + ";cursor:pointer;display:flex;justify-content:space-between;align-items:center;border-radius:5px;margin-bottom:2px;background-color:" + (isSelR ? "rgba(56,189,248,0.18)" : "rgba(30,41,59,0.85)") + ";")
                        : ("padding:" + padPx(6) + " " + padPx(10) + ";font-size:" + scPx(11.5) + ";font-weight:700;color:#ffffff;cursor:pointer;display:flex;justify-content:space-between;align-items:center;border-radius:5px;margin-bottom:" + spPx(3) + ";background-color:" + (isSelR ? cam.s1 : "#2B303B") + ";");

                    let lbl = document.createElement("span");
                    lbl.innerText = "RWY " + rClean;
                    row.appendChild(lbl);

                    if (atcRwy && rClean === atcRwy) {
                        let tag = document.createElement("span");
                        tag.className = "rwy-atc-tag";
                        tag.style.cssText = "font-size:9px;background-color:#065f46;color:#34d399;padding:1px 4px;border-radius:3px;margin-left:6px;";
                        tag.innerText = shortAtcSrc;
                        row.appendChild(tag);
                    }

                    row.addEventListener("click", (e) => {
                        e.stopPropagation();
                        ddMenu.classList.add("hidden");
                        this.requestRunwayChange(rClean);
                    });
                    ddMenu.appendChild(row);
                });

                ddMenu.addEventListener("wheel", (e) => {
                    e.stopPropagation();
                    let dy = e.deltaY || 0;
                    if (dy !== 0) {
                        ddMenu.scrollTop += (Math.abs(dy) < 15 ? dy * 24 : dy);
                    }
                }, { passive: true });

                ddBtn.addEventListener("click", (e) => {
                    e.stopPropagation();
                    let wasHidden = ddMenu.classList.contains("hidden");
                    let allMenus = this.querySelectorAll(".rwy-dropdown-menu");
                    allMenus.forEach(m => m.classList.add("hidden"));
                    if (wasHidden) ddMenu.classList.remove("hidden");
                });

                ddWrap.appendChild(ddBtn);
                ddWrap.appendChild(ddMenu);
                container.appendChild(ddWrap);
            } else {
                let p = document.createElement("span");
                p.className = "clearance-pill";
                if (item.kind === "CUSTOM_VIA") {
                    if (item.isUnused) {
                        p.style.cssText = isEfbMode
                            ? (pillBaseCss + "color:#FBBF24;text-decoration:underline dotted #FBBF24;")
                            : (pillBaseCss + "background-color:#B45309;color:#FEF3C7;");
                        p.innerText = item.text + " !";
                        p.title = "Taxiway " + item.text + " not found or unreachable on route - Click to remove";
                    } else {
                        p.style.cssText = isEfbMode
                            ? (pillBaseCss + "color:" + txtCol + ";")
                            : (pillBaseCss + "background-color:" + bg + ";");
                        p.innerText = item.text;
                        p.title = "Click to remove " + item.text + " (step #" + (item.viaIdx + 1) + ")";
                    }
                    p.style.cursor = "pointer";
                    p.addEventListener("click", (e) => {
                        e.stopPropagation();
                        this.requestTaxiViaChange({ removeIdx: item.viaIdx });
                    });
                } else {
                    p.style.cssText = isEfbMode
                        ? (pillBaseCss + "color:" + txtCol + ";")
                        : (pillBaseCss + "background-color:" + bg + ";");
                    p.innerText = item.text;
                    let pTxtU = String(item.text || "").trim().toUpperCase();
                    let isTwyPill = (
                        item.kind === "NORMAL" &&
                        pTxtU.indexOf("STAND ") !== 0 &&
                        pTxtU.indexOf("RWY ") !== 0 &&
                        pTxtU.indexOf("HOLD SHORT") !== 0 &&
                        pTxtU.indexOf("CLICK TAXIWAYS") === -1 &&
                        pTxtU !== "DIRECT" &&
                        pTxtU !== "APRON" &&
                        pTxtU !== "ENTERED"
                    );
                    if (isTwyPill) {
                        p.style.cursor = "pointer";
                        p.title = "Click to remove " + item.text + " from route";
                        p.addEventListener("click", (e) => {
                            e.stopPropagation();
                            this.requestTaxiViaChange({ remove: item.text });
                        });
                    }
                }
                container.appendChild(p);
            }
        });

        if (!this._globalDropdownClickBound) {
            this._globalDropdownClickBound = true;
            document.addEventListener("click", () => {
                let openMenus = this.querySelectorAll(".rwy-dropdown-menu");
                openMenus.forEach(m => m.classList.add("hidden"));
            });
        }
    }

    renderSidebar(aptData, flightData) {
        let sidebar = this.querySelector("#LeftSidebar");
        if (!sidebar) return;
        sidebar.innerHTML = "";
        if (!aptData) return;

        let cam = this.getCamaieu(flightData);
        let isDep = (this.activePhase === "departure");
        let isEfbMode = Boolean(window.IS_MSFS_EFB_APP);
        let uiS = isEfbMode ? 1.0 : this.getUiScale();
        let padS = 1.0 + (uiS - 1.0) * 0.45;
        let spS = 1.0 + (uiS - 1.0) * 0.45;
        let scPx = (v) => (Math.round(v * uiS * 10) / 10) + "px";
        let padPx = (v) => (Math.round(v * padS * 10) / 10) + "px";
        let spPx = (v) => (Math.round(v * spS * 10) / 10) + "px";
        let stackInfoRows = (!isEfbMode && uiS >= 1.5);

        // ============================================================
        // CARD 1: Airport & Assigned Stand Hero Card
        // ============================================================
        let gateCard = document.createElement("div");
        gateCard.className = "efb-card";
        gateCard.style.cssText = isEfbMode
            ? "background-color:transparent;border-bottom:1px solid rgba(255,255,255,0.08);border-radius:0;padding:18px 8px 22px 8px;margin-bottom:10px;box-sizing:border-box;flex-shrink:0;overflow:visible;text-align:center;"
            : ("background-color:#1B1E24;border-radius:10px;padding:" + padPx(14) + " " + padPx(12) + ";margin-bottom:" + spPx(9) + ";box-sizing:border-box;flex-shrink:0;");

        let aptTitle = document.createElement("div");
        aptTitle.className = "apt-hero-title";
        aptTitle.style.cssText = isEfbMode
            ? "font-size:15.5px;font-weight:800;color:#F8FAFC;text-align:center;margin-bottom:6px;line-height:1.25;"
            : ("font-size:" + scPx(17) + ";font-weight:700;color:#ffffff;text-align:center;margin-bottom:" + spPx(5) + ";line-height:1.22;");
        let aptIcaoS = String(aptData.icao || "").trim().toUpperCase();
        let aptNameS = String(aptData.name || "").trim();
        if (aptNameS && aptNameS.toUpperCase() === aptIcaoS) aptNameS = "";
        aptTitle.innerText = aptIcaoS + (aptNameS ? " - " + aptNameS : "");
        let canEditHero = !isDep || !this.isAirborneNow();
        aptTitle.style.cursor = canEditHero ? "pointer" : "default";
        if (canEditHero) {
            aptTitle.title = isDep
                ? "Click to enter or change departure airport ICAO"
                : "Click to enter or change arrival airport or divert to alternate";
            aptTitle.addEventListener("click", (e) => {
                e.stopPropagation();
                if (isDep && this.isAirborneNow()) {
                    this.showAirborneDepartureLockedToast();
                    return;
                }
                this.openChangeAirportModal(isDep ? "departure" : "arrival");
            });
        }
        gateCard.appendChild(aptTitle);

        let cityStr = String(aptData.city || aptData.terminal || "").trim();
        if (cityStr) {
            let citySub = document.createElement("div");
            citySub.className = "apt-hero-city";
            citySub.style.cssText = isEfbMode
                ? "font-size:12.5px;font-weight:600;color:#94A3B8;text-align:center;margin-bottom:14px;line-height:1.2;"
                : ("font-size:" + scPx(14) + ";font-weight:700;color:#cbd5e1;text-align:center;margin-bottom:" + spPx(12) + ";line-height:1.2;");
            citySub.innerText = cityStr;
            gateCard.appendChild(citySub);
        }

        if (aptData.error && !aptData.osm) {
            let errDiv = document.createElement("div");
            errDiv.style.cssText = "color:#EF4444;font-size:" + scPx(11) + ";font-weight:700;text-align:center;margin-bottom:" + spPx(6) + ";";
            errDiv.innerText = aptData.error;
            gateCard.appendChild(errDiv);
        }

        let msfsStVal = String(aptData.msfs_stand || "").trim();
        let gsxAliasVal = String(aptData.gsx_alias || aptData.gate_alias || "").trim();
        let rawGateDisp = String(aptData.gate_display || aptData.gate || "N/A").trim();
        let heroGateTxt = (msfsStVal && rawGateDisp !== "N/A")
            ? ("STAND " + msfsStVal)
            : (rawGateDisp !== "N/A" ? (rawGateDisp.toUpperCase().indexOf("STAND ") === 0 ? rawGateDisp : ("STAND " + rawGateDisp)) : "N/A");
        let isLongGate = heroGateTxt.length > 11;

        let gateWrap = document.createElement("div");
        gateWrap.className = "gate-hero-pill-wrap";
        gateWrap.style.cssText = isEfbMode
            ? ("display:flex;flex-direction:column;justify-content:center;align-items:center;margin-top:6px;margin-bottom:" + (gsxAliasVal ? "14px;" : "18px;"))
            : ("display:flex;flex-direction:column;justify-content:center;align-items:center;margin-top:2px;margin-bottom:" + spPx(gsxAliasVal ? 10 : 14) + ";");
        let gBadge = document.createElement("div");
        gBadge.className = "gate-hero-pill";
        gBadge.style.cssText = isEfbMode
            ? ("display:inline-block;background:transparent !important;color:" + this.brightenForText(cam.s1, 0.50) + ";font-size:" + (isLongGate ? "26px" : "34px") + ";font-weight:900;padding:0;text-align:center;line-height:1.05;letter-spacing:0.6px;")
            : ("display:inline-block;color:#ffffff;font-size:" + scPx(isLongGate ? 20 : 25) + ";font-weight:700;padding:" + padPx(8) + " " + padPx(20) + ";border-radius:9px;text-align:center;min-width:" + padPx(112) + ";line-height:1.15;box-sizing:border-box;background-color:" + cam.s1 + ";");
        gBadge.innerText = heroGateTxt;
        gateWrap.appendChild(gBadge);
        if (gsxAliasVal && rawGateDisp !== "N/A") {
            let aliasBadge = document.createElement("div");
            aliasBadge.className = "gate-hero-alias";
            aliasBadge.style.cssText = isEfbMode
                ? "display:inline-block;margin-top:5px;color:#CBD5E1;font-size:13px;font-weight:700;text-align:center;"
                : ("display:inline-block;margin-top:" + spPx(6) + ";background-color:#2B303B;color:#E2E8F0;font-size:" + scPx(11.5) + ";font-weight:700;padding:" + padPx(3) + " " + padPx(10) + ";border-radius:6px;text-align:center;");
            aliasBadge.innerText = gsxAliasVal;
            gateWrap.appendChild(aliasBadge);
        }
        gateCard.appendChild(gateWrap);

        // Stand Attributes (explicit margins — Coherent GT ignores flexbox gap)
        let infoGapPx = spPx(7);
        let cellCss = isEfbMode
            ? "background:transparent !important;min-height:0 !important;height:auto !important;font-size:13px;font-weight:700;padding:4px 0;text-align:center;justify-content:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"
            : ("flex:1;color:#ffffff;font-size:" + scPx(12) + ";font-weight:700;line-height:1.25;padding:" + padPx(8) + " " + padPx(10) + ";border-radius:8px;text-align:center;white-space:" + (stackInfoRows ? "normal" : "nowrap") + ";overflow:hidden;text-overflow:ellipsis;box-sizing:border-box;" + (stackInfoRows ? "width:100%;" : ""));

        let row1 = document.createElement("div");
        row1.className = "info-pills-row";
        row1.style.cssText = isEfbMode
            ? "display:flex;flex-direction:column;align-items:center;width:100%;gap:8px;margin-bottom:8px;"
            : (stackInfoRows
                ? ("display:flex;flex-direction:column;width:100%;margin-bottom:" + infoGapPx + ";")
                : ("display:flex;flex-direction:row;width:100%;margin-bottom:" + infoGapPx + ";"));

        let fdObj = flightData || this.currentData || {};
        let termStr = String(aptData.terminal || "MAIN APRON").toUpperCase();
        let hasJetway = (aptData.has_jetway !== undefined && aptData.has_jetway !== null)
            ? Boolean(aptData.has_jetway)
            : (aptData.type === "GATE" || aptData.type === "DOCK");
        let isMil = Boolean(aptData.is_military) || termStr.indexOf("MILITARY") !== -1 || Boolean(fdObj.is_military_flight);
        let isCargo = termStr.indexOf("CARGO") !== -1 || Boolean(aptData.is_cargo) || Boolean(fdObj.is_cargo_flight);
        let isGa = Boolean(aptData.is_ga) || termStr.indexOf("GENERAL AVIATION") !== -1 || termStr.indexOf("BUSINESS AVIATION") !== -1 || Boolean(fdObj.is_ga_flight);
        let boardingTxt;
        if (isMil) {
            boardingTxt = aptData.is_mil_stand_tagged ? "Military Stand (Mil)" : "Military Ramp";
        } else if (isCargo) {
            boardingTxt = hasJetway ? "Cargo Jetway / Ramp" : "Cargo / Freighter Ramp";
        } else if (isGa && !hasJetway) {
            boardingTxt = "GA / FBO Ramp";
        } else {
            boardingTxt = hasJetway ? "Jetway boarding" : "Walk / Bus boarding";
        }

        let pBoarding = document.createElement("div");
        pBoarding.className = "info-grid-pill left-col";
        pBoarding.style.cssText = cellCss + (isEfbMode
            ? ("margin-right:0;color:" + this.brightenForText(cam.s2, 0.46) + ";")
            : (stackInfoRows
                ? ("margin-right:0;margin-bottom:" + infoGapPx + ";background-color:" + cam.s2 + ";")
                : ("margin-right:" + infoGapPx + ";margin-bottom:0;background-color:" + cam.s2 + ";")));
        pBoarding.innerText = boardingTxt;
        row1.appendChild(pBoarding);

        let pWingspan = document.createElement("div");
        pWingspan.className = "info-grid-pill";
        pWingspan.style.cssText = cellCss + (isEfbMode ? ("color:" + this.brightenForText(cam.s3, 0.46) + ";") : ("margin-bottom:0;background-color:" + cam.s3 + ";"));
        if (aptData.max_wingspan && aptData.max_wingspan < 900) {
            pWingspan.innerText = "Max Wingspan: " + Number(aptData.max_wingspan).toFixed(1) + "m";
        } else {
            pWingspan.innerText = "Wingspan: Unlimited";
        }
        row1.appendChild(pWingspan);
        gateCard.appendChild(row1);

        let row2 = document.createElement("div");
        row2.className = "info-pills-row";
        row2.style.cssText = isEfbMode
            ? "display:flex;flex-direction:column;align-items:center;width:100%;gap:8px;"
            : (stackInfoRows
                ? "display:flex;flex-direction:column;width:100%;"
                : "display:flex;flex-direction:row;width:100%;");

        let rawSrc = String(aptData.gate_source || "GateFinder").toUpperCase();
        let rawRwySrc = String(aptData.atc_runway_source || aptData.runway_source || "").toUpperCase();
        let cleanSrc = "GateFinder";
        if (rawSrc.indexOf("BEYOND") !== -1 || rawRwySrc.indexOf("BEYOND") !== -1) cleanSrc = "BeyondATC";
        else if (rawSrc.indexOf("SAYINTENTIONS") !== -1 || rawRwySrc.indexOf("SAYINTENTIONS") !== -1) cleanSrc = "SayIntentions.AI";
        else if (rawSrc.indexOf("MANUAL") !== -1) cleanSrc = "Manual Selection";
        else if (rawSrc.indexOf("REASSIGNED") !== -1) cleanSrc = "VATSIM / IVAO";
        else if (rawSrc.indexOf("GSX") !== -1) cleanSrc = "GSX Pro";

        let gsxSt = aptData.gsx_status || {};
        let gsxVis = !isDep && (gsxSt.visible !== false) && !(fdObj.gsx && fdObj.gsx.installed === false);

        let pSource = document.createElement("div");
        pSource.className = "info-grid-pill left-col";
        pSource.style.cssText = cellCss + (isEfbMode
            ? ("margin-right:0;color:" + this.brightenForText(cam.s4, 0.48) + ";")
            : (stackInfoRows
                ? ("margin-right:0;margin-bottom:" + (gsxVis ? infoGapPx : "0") + ";background-color:" + cam.s4 + ";")
                : ("margin-right:" + infoGapPx + ";margin-bottom:0;background-color:" + cam.s4 + ";")));
        pSource.innerText = cleanSrc;
        row2.appendChild(pSource);

        if (gsxVis) {
            let rawGsx = String(gsxSt.label || "").toUpperCase();
            let shortGsx = "GSX Pro: Armed";
            if (rawGsx.indexOf("SELECTING") !== -1) {
                shortGsx = "GSX Pro: Selecting...";
            } else if (rawGsx.indexOf("TIMEOUT") !== -1 || rawGsx.indexOf("CLICK TO RETRY") !== -1) {
                shortGsx = "GSX Pro: Retry Sync";
            } else if (rawGsx.indexOf("INJECTED") !== -1 || rawGsx.indexOf("SYNCED") !== -1 || rawGsx.indexOf("ACTIVE") !== -1) {
                shortGsx = "GSX Pro: Synced";
            }
            let pGsx = document.createElement("div");
            pGsx.id = "LiveGsxPill";
            pGsx.className = "info-grid-pill clickable";
            pGsx.style.cssText = cellCss + (isEfbMode
                ? ("cursor:pointer;text-decoration:underline;color:" + this.brightenForText(cam.s5 || cam.s2, 0.48) + ";")
                : ("margin-bottom:0;cursor:pointer;background-color:" + (cam.s5 || cam.s2) + ";"));
            pGsx.innerText = shortGsx;
            pGsx.addEventListener("click", (e) => {
                e.stopPropagation();
                fetch(this.getApiBase() + "/api/trigger_gsx?phase=arrival")
                    .then(r => r.json())
                    .then(d => {
                        ["departure", "arrival"].forEach(ph => {
                            if (d[ph] && d[ph].icao && !d[ph].chart_data && this.rawCharts[d[ph].icao]) {
                                d[ph].chart_data = this.rawCharts[d[ph].icao];
                            }
                        });
                        this.currentData = d;
                        this.renderData(d, false);
                    });
            });
            row2.appendChild(pGsx);
        } else if (!isEfbMode && !stackInfoRows) {
            let spacer = document.createElement("div");
            spacer.style.cssText = "flex:1;height:1px;";
            row2.appendChild(spacer);
        }

        gateCard.appendChild(row2);

        // Flat GSX Profile Generator strip inside Card 1 (explicit margins, no flex gap in Coherent GT)
        let aptIcaoClean = String(aptData.icao || "").trim().toUpperCase();
        if (aptIcaoClean) {
            let profSt = aptData.gsx_profile_status || {};
            let profCode = String(profSt.status_code || "none");
            let profLabel = String(profSt.status_label || "No GSX profile");
            let hasProfBackup = Boolean(profSt.has_backup);
            let hasGfProf = Boolean(profSt.has_gatefinder_profile);
            let isHandcrafted = Boolean(profSt.is_handcrafted);
            let isProfBusy = Boolean(this._gsxProfileBusyIcao && (this._gsxProfileBusyIcao === aptIcaoClean || this._gsxProfileBusyIcao === "ALL"));
            let profTextColor = (profCode === "gatefinder" || profCode === "both")
                ? "#4ADE80"
                : ((profCode === "custom" || profCode === "handcrafted") ? "#CBD5E1" : "#94A3B8");

            let profBox = document.createElement("div");
            profBox.className = "gsx-prof-strip";
            profBox.style.cssText = isEfbMode
                ? "margin-top:12px;padding:8px 6px 2px 6px;border-top:1px solid rgba(255,255,255,0.08);text-align:center;"
                : ("margin-top:" + spPx(8) + ";padding:" + padPx(7) + " " + padPx(8) + ";background-color:#15181E;border-radius:8px;box-sizing:border-box;width:100%;");

            let profLbl = document.createElement("div");
            profLbl.style.cssText = isEfbMode
                ? ("font-size:11px;font-weight:700;color:" + profTextColor + ";margin-bottom:7px;line-height:1.25;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;")
                : ("font-size:" + scPx(10.5) + ";font-weight:700;color:" + profTextColor + ";margin-bottom:" + spPx(6) + ";line-height:1.25;text-align:left;white-space:" + (stackInfoRows ? "normal" : "nowrap") + ";overflow:hidden;text-overflow:ellipsis;");
            profLbl.innerText = profLabel;
            profBox.appendChild(profLbl);

            let profBtnRow = document.createElement("div");
            profBtnRow.style.cssText = isEfbMode
                ? "display:flex;flex-direction:row;justify-content:center;align-items:center;flex-wrap:wrap;"
                : (stackInfoRows
                    ? "display:flex;flex-direction:column;width:100%;"
                    : "display:flex;flex-direction:row;width:100%;");

            let btnGen = document.createElement("div");
            btnGen.className = "gsx-prof-btn";
            let genBg = isProfBusy ? "#2B303B" : ((hasGfProf || profCode === "custom" || profCode === "handcrafted") ? "#2B303B" : "#0A86C2");
            btnGen.style.cssText = isEfbMode
                ? ("display:inline-block;background-color:" + genBg + ";color:#FFFFFF;font-size:11px;font-weight:700;padding:5px 10px;border-radius:6px;cursor:" + (isProfBusy ? "default" : "pointer") + ";user-select:none;margin-right:" + (hasProfBackup && !isProfBusy ? "6px" : "0") + ";margin-bottom:4px;")
                : ("flex:1;background-color:" + genBg + ";color:#FFFFFF;font-size:" + scPx(10.5) + ";font-weight:700;line-height:1.2;padding:" + padPx(6) + " " + padPx(8) + ";border-radius:6px;text-align:center;cursor:" + (isProfBusy ? "default" : "pointer") + ";user-select:none;white-space:" + (stackInfoRows ? "normal" : "nowrap") + ";overflow:hidden;text-overflow:ellipsis;box-sizing:border-box;" + (stackInfoRows ? ("width:100%;margin-bottom:" + (hasProfBackup && !isProfBusy ? spPx(5) : "0") + ";") : ("margin-right:" + (hasProfBackup && !isProfBusy ? spPx(6) : "0") + ";")));
            btnGen.innerText = isProfBusy
                ? "Working..."
                : (hasGfProf ? "Regenerate GSX" : (profCode === "handcrafted" ? "Force Generate GSX" : "Generate GSX Profile"));
            if (!isProfBusy) {
                btnGen.addEventListener("click", (e) => {
                    e.stopPropagation();
                    if (isHandcrafted) {
                        this.showGsxActionConfirmModal(
                            "ASOBO / MICROSOFT HANDCRAFTED AIRPORT (" + aptIcaoClean + ")",
                            "<strong>" + aptIcaoClean + "</strong> is a handcrafted Asobo / Microsoft airport.<br/><br/>" +
                            "Generating a GateFinder GSX profile can conflict with native GSX Pro jetway replacements. Force-generate anyway?",
                            "Force Generate",
                            "#0A86C2",
                            () => {
                                this.triggerGenerateGsxProfile(aptIcaoClean, false, true);
                            }
                        );
                    } else {
                        this.triggerGenerateGsxProfile(aptIcaoClean, false, false);
                    }
                });
            }
            profBtnRow.appendChild(btnGen);

            if (hasProfBackup && !isProfBusy) {
                let btnRestore = document.createElement("div");
                btnRestore.className = "gsx-prof-btn";
                btnRestore.style.cssText = isEfbMode
                    ? "display:inline-block;background-color:#374151;color:#FFFFFF;font-size:11px;font-weight:700;padding:5px 10px;border-radius:6px;cursor:pointer;user-select:none;margin-bottom:4px;"
                    : ("flex:1;background-color:#374151;color:#FFFFFF;font-size:" + scPx(10.5) + ";font-weight:700;line-height:1.2;padding:" + padPx(6) + " " + padPx(8) + ";border-radius:6px;text-align:center;cursor:pointer;user-select:none;white-space:" + (stackInfoRows ? "normal" : "nowrap") + ";overflow:hidden;text-overflow:ellipsis;box-sizing:border-box;" + (stackInfoRows ? "width:100%;" : ""));
                btnRestore.innerText = "Restore Original Profile";
                btnRestore.addEventListener("click", (e) => {
                    e.stopPropagation();
                    this.triggerRestoreGsxProfile(aptIcaoClean);
                });
                profBtnRow.appendChild(btnRestore);
            }

            profBox.appendChild(profBtnRow);

            // Secondary compact flat button: Clear All GateFinder GSX Profiles (leaves 3rd-party & backup untouched)
            if (!isProfBusy) {
                let btnClearAll = document.createElement("div");
                btnClearAll.className = "gsx-prof-btn";
                btnClearAll.style.cssText = isEfbMode
                    ? "display:inline-block;background-color:#2B303B;color:#CBD5E1;font-size:10.5px;font-weight:700;padding:4px 10px;border-radius:6px;cursor:pointer;user-select:none;margin-top:4px;"
                    : ("width:100%;background-color:#2B303B;color:#CBD5E1;font-size:" + scPx(10) + ";font-weight:700;line-height:1.2;padding:" + padPx(5) + " " + padPx(8) + ";border-radius:6px;text-align:center;cursor:pointer;user-select:none;margin-top:" + spPx(5) + ";box-sizing:border-box;white-space:" + (stackInfoRows ? "normal" : "nowrap") + ";overflow:hidden;text-overflow:ellipsis;");
                btnClearAll.innerText = "Clear All GF GSX Profiles";
                btnClearAll.addEventListener("click", (e) => {
                    e.stopPropagation();
                    this.showGsxActionConfirmModal(
                        "CLEAR ALL GATEFINDER GSX PROFILES",
                        "Delete all <strong>gatefinder_*.ini</strong> and <strong>gatefinder_*.py</strong> files from your GSX MSFS folder?<br/><br/>" +
                        "All third-party GSX profiles and <strong>_GateFinder_Backup</strong> stay untouched.",
                        "Clear All",
                        "#374151",
                        () => {
                            this.triggerClearAllGsxProfiles();
                        }
                    );
                });
                profBox.appendChild(btnClearAll);
            }

            gateCard.appendChild(profBox);
        }

        sidebar.appendChild(gateCard);

        // ============================================================
        // CARD 2: ATC Taxi Clearance & Live Status Card
        // ============================================================
        let routeCard = document.createElement("div");
        routeCard.className = "efb-card";
        routeCard.style.cssText = isEfbMode
            ? "background-color:transparent;border-bottom:1px solid rgba(255,255,255,0.08);border-radius:0;padding:18px 8px 22px 8px;margin-bottom:10px;box-sizing:border-box;flex:0 0 auto;display:flex;flex-direction:column;align-items:center;text-align:center;overflow:visible;"
            : ("background-color:#1B1E24;border-radius:10px;padding:" + padPx(14) + " " + padPx(12) + ";margin-bottom:" + spPx(9) + ";box-sizing:border-box;flex:0 0 auto;display:flex;flex-direction:column;overflow:visible;");

        let stBanner = document.createElement("div");
        stBanner.id = "LiveStatusBanner";
        stBanner.className = "live-status-pill";
        stBanner.style.cssText = isEfbMode
            ? "background:transparent !important;min-height:0 !important;color:#38BDF8;font-size:10.5px;font-weight:800;padding:0;text-align:center;justify-content:center;width:100%;margin-bottom:14px;white-space:nowrap;"
            : ("background-color:#2B303B;color:#ffffff;font-size:" + scPx(11.5) + ";font-weight:700;line-height:1.25;padding:" + padPx(8) + " " + padPx(12) + ";border-radius:8px;text-align:center;margin-bottom:" + spPx(12) + ";white-space:" + (uiS >= 1.4 ? "normal" : "nowrap") + ";overflow:hidden;text-overflow:ellipsis;");
        routeCard.appendChild(stBanner);

        let clearHdrRow = document.createElement("div");
        clearHdrRow.style.cssText = isEfbMode
            ? "display:flex;flex-direction:row;align-items:center;justify-content:center;gap:6px;width:100%;margin-bottom:12px;flex-wrap:wrap;"
            : ("display:flex;flex-direction:row;align-items:center;justify-content:space-between;width:100%;margin-bottom:" + spPx(10) + ";flex-wrap:wrap;");

        let clearHdr = document.createElement("div");
        clearHdr.className = "section-header-white";
        clearHdr.style.cssText = isEfbMode
            ? "font-size:11.5px;font-weight:800;color:#94A3B8;letter-spacing:0.6px;white-space:nowrap;"
            : ("font-size:" + scPx(12.5) + ";font-weight:700;color:#ffffff;letter-spacing:0.35px;white-space:nowrap;margin-right:" + spPx(8) + ";margin-bottom:" + (uiS >= 1.5 ? spPx(4) : "0") + ";");
        clearHdr.innerText = "ATC TAXI CLEARANCE";
        clearHdrRow.appendChild(clearHdr);

        let twyBtnGroup = document.createElement("div");
        twyBtnGroup.style.cssText = "display:inline-flex;align-items:center;margin-bottom:" + (uiS >= 1.5 ? spPx(4) : "0") + ";";

        let btnClearTwy = document.createElement("span");
        btnClearTwy.id = "BtnClearTaxiVia";
        btnClearTwy.innerText = "Clear";
        btnClearTwy.title = "Clear taxi route to click taxiways on chart";
        btnClearTwy.addEventListener("click", (e) => {
            e.stopPropagation();
            this.requestTaxiViaChange({ action: "clear" });
        });

        let btnAutoTwy = document.createElement("span");
        btnAutoTwy.id = "BtnAutoTaxiVia";
        btnAutoTwy.innerText = "Auto";
        btnAutoTwy.title = "Restore automatic taxi route";
        btnAutoTwy.addEventListener("click", (e) => {
            e.stopPropagation();
            this.requestTaxiViaChange({ action: "auto" });
        });

        twyBtnGroup.appendChild(btnClearTwy);
        twyBtnGroup.appendChild(btnAutoTwy);
        clearHdrRow.appendChild(twyBtnGroup);
        routeCard.appendChild(clearHdrRow);

        let pillsWrap = document.createElement("div");
        pillsWrap.id = "ClearancePillsContainer";
        pillsWrap.className = "pills-flow-wrap";
        pillsWrap.style.cssText = isEfbMode
            ? "display:flex;flex-direction:row;flex-wrap:wrap;justify-content:center;align-items:center;width:100%;overflow:visible;gap:6px 2px;"
            : "display:flex;flex-direction:row;flex-wrap:wrap;align-items:center;overflow:visible;";
        routeCard.appendChild(pillsWrap);

        sidebar.appendChild(routeCard);

        // ============================================================
        // CARD 3: Traffic & Stand Status Card
        // ============================================================
        let secCard = document.createElement("div");
        secCard.className = "efb-card efb-card-expand";
        secCard.style.cssText = isEfbMode
            ? "background-color:transparent;border-radius:0;padding:18px 8px 22px 8px;margin-bottom:0;box-sizing:border-box;flex:0 0 auto;display:flex;flex-direction:column;align-items:center;text-align:center;overflow:visible;"
            : ("background-color:#1B1E24;border-radius:10px;padding:" + padPx(14) + " " + padPx(12) + ";margin-bottom:0;box-sizing:border-box;flex:1 1 auto;display:flex;flex-direction:column;min-height:" + padPx(110) + ";overflow:hidden;");

        let secTitle = document.createElement("div");
        secTitle.className = "section-header-white";
        secTitle.style.cssText = isEfbMode
            ? "font-size:11.5px;font-weight:800;color:#94A3B8;text-align:center;width:100%;margin-bottom:12px;letter-spacing:0.6px;white-space:nowrap;flex-shrink:0;"
            : ("font-size:" + scPx(12.5) + ";font-weight:700;color:#ffffff;margin-bottom:" + spPx(9) + ";letter-spacing:0.35px;white-space:nowrap;flex-shrink:0;");
        secTitle.innerText = "TRAFFIC & STAND STATUS";
        secCard.appendChild(secTitle);

        let trafficWrap = document.createElement("div");
        trafficWrap.id = "TrafficPillsContainer";
        trafficWrap.className = "pills-flow-wrap";
        trafficWrap.style.cssText = isEfbMode
            ? "display:flex;flex-wrap:wrap;justify-content:center;text-align:center;width:100%;gap:8px;align-content:start;"
            : ("display:grid;grid-template-columns:repeat(auto-fill,minmax(" + Math.round(90 * Math.min(1.85, uiS)) + "px,1fr));grid-gap:" + spPx(6) + ";gap:" + spPx(6) + ";overflow-y:auto;flex:1 1 auto;min-height:0;align-content:start;padding-right:4px;");
        secCard.appendChild(trafficWrap);

        sidebar.appendChild(secCard);

        this.updateLiveSidebarElements(aptData, flightData);
    }

    updateLiveSidebarElements(aptData, flightData) {
        if (!aptData) return;
        let cam = this.getCamaieu(flightData || this.currentData);
        let tr = aptData.taxi_route || {};
        let isDep = (this.activePhase === "departure");
        let isEfbMode = Boolean(window.IS_MSFS_EFB_APP);
        let liveStatus = tr.live_status || "PLANNED";
        let detExit = tr.detected_exit;

        let statusMap = {
            "PARKED": "PARKED AT GATE  -  READY FOR TAXI",
            "TAXI_OUT": "LIVE TAXIING TO RUNWAY",
            "ON_RUNWAY": "ON RUNWAY  -  MONITORING STOPPED",
            "LANDING_ROLL": "LANDING ROLL  -  EXIT: " + (detExit || "AUTO"),
            "TAXI_IN": "VACATED VIA " + (detExit || "TWY") + "  -  TAXI TO STAND",
            "ARRIVED_AT_GATE": "ARRIVED AT STAND  -  BLOCKS ON",
            "PLANNED": isDep ? "OPTIMAL TAXI ROUTE READY" : ""
        };
        let stText = (liveStatus in statusMap) ? statusMap[liveStatus] : (isDep ? "OPTIMAL TAXI ROUTE READY" : "");
        let stBanner = this.querySelector("#LiveStatusBanner");
        if (stBanner) {
            if (stText) {
                stBanner.innerText = stText;
                stBanner.style.display = "block";
            } else {
                stBanner.style.display = "none";
            }
        }

        let isCustomTwy = Boolean(aptData.custom_taxi_mode);
        let isClearedEmpty = isCustomTwy && (!aptData.atc_taxi_via || aptData.atc_taxi_via.length === 0);
        let uiS = isEfbMode ? 1.0 : this.getUiScale();
        let padS = 1.0 + (uiS - 1.0) * 0.45;
        let spS = 1.0 + (uiS - 1.0) * 0.45;
        let scPx = (v) => (Math.round(v * uiS * 10) / 10) + "px";
        let padPx = (v) => (Math.round(v * padS * 10) / 10) + "px";
        let spPx = (v) => (Math.round(v * spS * 10) / 10) + "px";
        let btnClearTwy = this.querySelector("#BtnClearTaxiVia");
        let btnAutoTwy = this.querySelector("#BtnAutoTaxiVia");
        if (btnClearTwy) {
            btnClearTwy.style.cssText = "display:inline-flex;align-items:center;justify-content:center;height:" + padPx(20) + ";padding:0 " + padPx(8) + ";margin-right:" + spPx(6) + ";border-radius:4px;font-size:" + scPx(9.5) + ";font-weight:800;cursor:pointer;user-select:none;" +
                (isClearedEmpty
                    ? "background:#065F46;color:#A7F3D0;border:1px solid #10B981;"
                    : "background:#2B303B;color:#CBD5E1;border:1px solid rgba(255,255,255,0.12);");
        }
        if (btnAutoTwy) {
            btnAutoTwy.style.cssText = "display:inline-flex;align-items:center;justify-content:center;height:" + padPx(20) + ";padding:0 " + padPx(8) + ";border-radius:4px;font-size:" + scPx(9.5) + ";font-weight:800;cursor:pointer;user-select:none;" +
                (!isCustomTwy
                    ? ("background:" + cam.s1 + ";color:#FFFFFF;border:1px solid rgba(255,255,255,0.18);")
                    : "background:#2B303B;color:#CBD5E1;border:1px solid rgba(255,255,255,0.12);");
        }

        let pillsWrap = this.querySelector("#ClearancePillsContainer");
        if (pillsWrap) {
            this.populateClearancePillsContainer(pillsWrap, aptData, cam);
        }

        let trafficWrap = this.querySelector("#TrafficPillsContainer");
        if (trafficWrap) {
            let tStr = String(aptData.bypassed_summary || "VATSIM / IVAO: Stand clear of online traffic").trim();
            let tKey = tStr + "|" + cam.s1 + "|" + cam.s2 + "|" + isEfbMode + "|" + uiS + "|v4";
            if (trafficWrap.getAttribute("data-key") !== tKey) {
                trafficWrap.setAttribute("data-key", tKey);
                trafficWrap.innerHTML = "";
                let tokens = [];
                let isOccupiedList = false;
                if (tStr.toUpperCase().indexOf("OCCUPIED") === 0 && tStr.indexOf(":") !== -1) {
                    isOccupiedList = true;
                    let parts = tStr.split(":");
                    let tail = parts.slice(1).join(":");
                    tail.split(",").forEach(part => {
                        let c = part.trim();
                        if (c) tokens.push(c);
                    });
                    if (tokens.length === 0) {
                        tokens = [tStr];
                        isOccupiedList = false;
                    }
                } else {
                    tokens = [tStr];
                }
                let pool = [cam.s1, cam.s2, cam.s3, cam.s4];
                if (!isOccupiedList && tokens.length === 1) {
                    trafficWrap.style.display = "flex";
                    trafficWrap.style.flexWrap = "wrap";
                    trafficWrap.style.justifyContent = "center";
                    let sp = document.createElement("span");
                    sp.className = "traffic-pill";
                    sp.style.cssText = isEfbMode
                        ? ("display:inline-flex;align-items:center;justify-content:center;min-height:0 !important;background:transparent !important;color:" + this.brightenForText(pool[0], 0.46) + ";font-size:12.5px;font-weight:700;padding:2px 0;text-align:center;white-space:normal;line-height:1.35;")
                        : ("display:inline-flex;align-items:center;justify-content:center;color:#ffffff;font-size:" + scPx(12) + ";font-weight:700;padding:" + padPx(6) + " " + padPx(12) + ";border-radius:8px;white-space:" + (uiS > 1.05 ? "normal" : "nowrap") + ";text-align:center;line-height:1.3;box-sizing:border-box;background-color:" + pool[0] + ";");
                    sp.innerText = tokens[0];
                    trafficWrap.appendChild(sp);
                } else {
                    if (isEfbMode) {
                        trafficWrap.style.display = "flex";
                        trafficWrap.style.flexWrap = "wrap";
                        trafficWrap.style.justifyContent = "center";
                        trafficWrap.style.gap = "8px";
                    } else {
                        trafficWrap.style.display = "grid";
                        trafficWrap.style.gridTemplateColumns = "repeat(auto-fill, minmax(" + Math.round(90 * Math.min(1.85, uiS)) + "px, 1fr))";
                        trafficWrap.style.gridGap = spPx(6);
                        trafficWrap.style.gap = spPx(6);
                    }
                    tokens.forEach((tok, idx) => {
                        let sp = document.createElement("span");
                        sp.className = "traffic-pill";
                        sp.style.cssText = isEfbMode
                            ? ("display:inline-flex;align-items:center;justify-content:center;min-height:0 !important;background:transparent !important;color:" + this.brightenForText(pool[idx % pool.length], 0.46) + ";font-size:12.5px;font-weight:700;padding:2px 0;text-align:center;")
                            : ("display:inline-flex;align-items:center;justify-content:center;color:#ffffff;font-size:" + scPx(11) + ";font-weight:700;padding:" + padPx(6) + " " + padPx(8) + ";border-radius:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;box-sizing:border-box;width:100%;background-color:" + pool[idx % pool.length] + ";");
                        sp.innerText = tok;
                        trafficWrap.appendChild(sp);
                    });
                }
            }
        }

        if (!isDep) {
            let pGsx = this.querySelector("#LiveGsxPill");
            if (pGsx && aptData.gsx_status) {
                let fdLive = flightData || this.currentData || {};
                let gsxShow = (aptData.gsx_status.visible !== false) && !(fdLive.gsx && fdLive.gsx.installed === false);
                pGsx.style.display = gsxShow ? "" : "none";
                if (gsxShow) {
                    let rawGsx = String(aptData.gsx_status.label || "").toUpperCase();
                    let shortGsx = "GSX Pro: Armed";
                    if (rawGsx.indexOf("SELECTING") !== -1) {
                        shortGsx = "GSX Pro: Selecting...";
                    } else if (rawGsx.indexOf("TIMEOUT") !== -1 || rawGsx.indexOf("CLICK TO RETRY") !== -1) {
                        shortGsx = "GSX Pro: Retry Sync";
                    } else if (rawGsx.indexOf("INJECTED") !== -1 || rawGsx.indexOf("SYNCED") !== -1 || rawGsx.indexOf("ACTIVE") !== -1) {
                        shortGsx = "GSX Pro: Synced";
                    }
                    if (pGsx.innerText !== shortGsx) pGsx.innerText = shortGsx;
                }
            }
        }
    }

    showGsxProfileToast(msg, isError) {
        let efb = this.querySelector("#EFBContainer") || this;
        let toast = this.querySelector("#GsxProfileToast");
        let isFenix = Boolean(window.IS_FENIX_EFB_APP);
        if (!toast) {
            toast = document.createElement("div");
            toast.id = "GsxProfileToast";
            efb.appendChild(toast);
        }
        toast.style.cssText =
            "position:absolute;top:" + (isFenix ? "74px" : "56px") + ";left:50%;transform:translateX(-50%);" +
            "background-color:#2B303B;color:" + (isError ? "#F87171" : "#4ADE80") + ";" +
            "font-size:" + (isFenix ? "18px" : "13px") + ";font-weight:700;" +
            "padding:" + (isFenix ? "12px 22px" : "9px 18px") + ";border-radius:8px;" +
            "z-index:130;pointer-events:none;white-space:nowrap;box-shadow:0 6px 18px rgba(0,0,0,0.65);";
        toast.innerText = msg;
        toast.style.display = "block";
        if (this._gsxProfToastTimer) clearTimeout(this._gsxProfToastTimer);
        this._gsxProfToastTimer = setTimeout(() => {
            if (toast) toast.style.display = "none";
        }, 4200);
    }

    showGsxActionConfirmModal(headerTxt, bodyHtml, confirmLabel, confirmBg, onConfirm) {
        let efb = this.querySelector("#EFBContainer") || this;
        let modal = this.querySelector("#GsxBackupConfirmModal");
        if (!modal) {
            modal = document.createElement("div");
            modal.id = "GsxBackupConfirmModal";
            modal.className = "atc-modal-overlay hidden";
            modal.innerHTML =
                '<div class="atc-modal-card">' +
                '<div id="GsxBakModalHeader" class="atc-modal-header"></div>' +
                '<div id="GsxBakModalText" class="atc-modal-text"></div>' +
                '<div class="atc-modal-actions">' +
                '<div id="BtnGsxBakCancel" class="atc-modal-btn" style="background-color:#2B303B;margin-right:8px;">Cancel</div>' +
                '<div id="BtnGsxBakProceed" class="atc-modal-btn" style="background-color:#0A86C2;">Confirm</div>' +
                '</div></div>';
            efb.appendChild(modal);
        }
        let hdr = modal.querySelector("#GsxBakModalHeader");
        let txt = modal.querySelector("#GsxBakModalText");
        let btnCancel = modal.querySelector("#BtnGsxBakCancel");
        let btnProceed = modal.querySelector("#BtnGsxBakProceed");
        if (hdr) hdr.innerText = headerTxt;
        if (txt) txt.innerHTML = bodyHtml;
        if (btnProceed) {
            btnProceed.innerText = confirmLabel || "Confirm";
            btnProceed.style.backgroundColor = confirmBg || "#0A86C2";
        }
        if (btnCancel) {
            btnCancel.onclick = (e) => {
                e.stopPropagation();
                modal.classList.add("hidden");
            };
        }
        if (btnProceed) {
            btnProceed.onclick = (e) => {
                e.stopPropagation();
                modal.classList.add("hidden");
                if (onConfirm) onConfirm();
            };
        }
        modal.classList.remove("hidden");
    }

    showGsxBackupConfirmModal(icao, customFiles, onConfirm) {
        let filesArr = Array.isArray(customFiles) ? customFiles : [];
        let filesPrev = filesArr.slice(0, 4).join(", ");
        if (filesArr.length > 4) filesPrev += " (+" + (filesArr.length - 4) + " more)";
        this.showGsxActionConfirmModal(
            "EXISTING GSX PROFILE DETECTED (" + icao + ")",
            "Existing profile files found: <strong>" + filesPrev + "</strong>.<br/><br/>" +
            "Move them safely into <strong>_GateFinder_Backup\\" + icao + "\\</strong> and generate " +
            "<strong>gatefinder_" + icao + ".ini + .py</strong>? You can restore them in one click.",
            "Backup & Generate",
            "#0A86C2",
            onConfirm
        );
    }

    triggerGenerateGsxProfile(icao, backupExisting, forceHandcrafted) {
        if (!icao || this._gsxProfileBusyIcao) return;
        this._gsxProfileBusyIcao = icao;
        this.lastSidebarSig = "";
        if (this.currentData) this.renderData(this.currentData, false);
        let url = this.getApiBase()
            + "/api/generate_gsx_profile?icao=" + encodeURIComponent(icao)
            + "&backup_existing=" + (backupExisting ? "1" : "0")
            + "&force_handcrafted=" + (forceHandcrafted ? "1" : "0");
        fetch(url, { cache: "no-store" })
            .then(r => r.json())
            .then(res => {
                this._gsxProfileBusyIcao = "";
                if (res && res.requires_handcrafted_override) {
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxActionConfirmModal(
                        "ASOBO / MICROSOFT HANDCRAFTED AIRPORT (" + icao + ")",
                        "<strong>" + icao + "</strong> is a handcrafted Asobo / Microsoft airport.<br/><br/>" +
                        "Generating a GateFinder GSX profile can conflict with native GSX Pro jetway replacements. Force-generate anyway?",
                        "Force Generate",
                        "#0A86C2",
                        () => {
                            this.triggerGenerateGsxProfile(icao, backupExisting, true);
                        }
                    );
                    return;
                }
                if (res && res.requires_backup_confirm) {
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxBackupConfirmModal(icao, res.custom_files || [], () => {
                        this.triggerGenerateGsxProfile(icao, true, Boolean(forceHandcrafted));
                    });
                    return;
                }
                if (res && res.ok) {
                    let fd = res.flight_data;
                    if (fd) {
                        ["departure", "arrival"].forEach(ph => {
                            if (fd[ph] && fd[ph].icao && !fd[ph].chart_data && this.rawCharts[fd[ph].icao]) {
                                fd[ph].chart_data = this.rawCharts[fd[ph].icao];
                            }
                        });
                        this.currentData = fd;
                    }
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    let cnt = Number(res.stands_count || 0);
                    this.showGsxProfileToast("Generated gatefinder_" + icao + ".ini + .py (" + cnt + " stands)", false);
                } else {
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxProfileToast((res && res.error) ? res.error : "GSX profile generation failed.", true);
                }
            })
            .catch(() => {
                this._gsxProfileBusyIcao = "";
                this.lastSidebarSig = "";
                if (this.currentData) this.renderData(this.currentData, false);
                this.showGsxProfileToast("Connection error generating GSX profile.", true);
            });
    }

    triggerClearAllGsxProfiles() {
        if (this._gsxProfileBusyIcao) return;
        this._gsxProfileBusyIcao = "ALL";
        this.lastSidebarSig = "";
        if (this.currentData) this.renderData(this.currentData, false);
        let url = this.getApiBase() + "/api/clear_all_gsx_profiles";
        fetch(url, { cache: "no-store" })
            .then(r => r.json())
            .then(res => {
                this._gsxProfileBusyIcao = "";
                if (res && res.ok) {
                    let fd = res.flight_data;
                    if (fd) {
                        ["departure", "arrival"].forEach(ph => {
                            if (fd[ph] && fd[ph].icao && !fd[ph].chart_data && this.rawCharts[fd[ph].icao]) {
                                fd[ph].chart_data = this.rawCharts[fd[ph].icao];
                            }
                        });
                        this.currentData = fd;
                    }
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxProfileToast(String(res.message || "Cleared GateFinder GSX profiles"), false);
                } else {
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxProfileToast((res && res.error) ? res.error : "Clear GateFinder GSX profiles failed.", true);
                }
            })
            .catch(() => {
                this._gsxProfileBusyIcao = "";
                this.lastSidebarSig = "";
                if (this.currentData) this.renderData(this.currentData, false);
                this.showGsxProfileToast("Connection error clearing GSX profiles.", true);
            });
    }

    triggerRestoreGsxProfile(icao) {
        if (!icao || this._gsxProfileBusyIcao) return;
        this._gsxProfileBusyIcao = icao;
        this.lastSidebarSig = "";
        if (this.currentData) this.renderData(this.currentData, false);
        let url = this.getApiBase() + "/api/restore_gsx_profile?icao=" + encodeURIComponent(icao);
        fetch(url, { cache: "no-store" })
            .then(r => r.json())
            .then(res => {
                this._gsxProfileBusyIcao = "";
                if (res && res.ok) {
                    let fd = res.flight_data;
                    if (fd) {
                        ["departure", "arrival"].forEach(ph => {
                            if (fd[ph] && fd[ph].icao && !fd[ph].chart_data && this.rawCharts[fd[ph].icao]) {
                                fd[ph].chart_data = this.rawCharts[fd[ph].icao];
                            }
                        });
                        this.currentData = fd;
                    }
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxProfileToast("Restored original GSX profile for " + icao, false);
                } else {
                    this.lastSidebarSig = "";
                    if (this.currentData) this.renderData(this.currentData, false);
                    this.showGsxProfileToast((res && res.error) ? res.error : "GSX restore failed.", true);
                }
            })
            .catch(() => {
                this._gsxProfileBusyIcao = "";
                this.lastSidebarSig = "";
                if (this.currentData) this.renderData(this.currentData, false);
                this.showGsxProfileToast("Connection error restoring GSX profile.", true);
            });
    }

    showAtcRunwayModal(atcSrc, icao, atcRwy, chosenRwy, onConfirm) {
        let modal = this.querySelector("#AtcRunwayModal");
        let hdr = this.querySelector("#AtcModalHeader");
        let txt = this.querySelector("#AtcModalText");
        let btnKeep = this.querySelector("#BtnAtcModalKeep");
        let btnOver = this.querySelector("#BtnAtcModalOverride");

        if (!modal || !hdr || !txt || !btnKeep || !btnOver) {
            if (onConfirm) onConfirm();
            return;
        }

        let cam = this.getCamaieu();
        let srcName = atcSrc || "AI ATC";
        hdr.innerText = srcName.toUpperCase() + "  |  " + icao;
        hdr.style.color = cam.accent || "#38bdf8";
        txt.innerHTML = "ATC active runway is <strong>RWY " + atcRwy + "</strong>. Switch to <strong>RWY " + chosenRwy + "</strong>?";

        btnKeep.innerText = "Keep RWY " + atcRwy;
        btnKeep.style.backgroundColor = cam.s1;
        btnOver.innerText = "Use RWY " + chosenRwy;
        btnOver.style.backgroundColor = cam.s3;

        btnKeep.onclick = (e) => {
            e.stopPropagation();
            modal.classList.add("hidden");
        };
        btnOver.onclick = (e) => {
            e.stopPropagation();
            modal.classList.add("hidden");
            if (onConfirm) onConfirm();
        };

        modal.classList.remove("hidden");
    }

    syncLiveStandModal(promptInfo, isAirborne, uAc) {
        let modal = this.querySelector("#LiveStandModal");
        let hdr = this.querySelector("#LiveStandModalHeader");
        let txt = this.querySelector("#LiveStandModalText");
        let btnKeep = this.querySelector("#BtnLiveStandKeep");
        let btnStay = this.querySelector("#BtnLiveStandStay");
        if (!modal || !hdr || !txt || !btnKeep || !btnStay) return;

        let gs = (uAc && uAc.gs != null) ? parseFloat(uAc.gs) : 0.0;
        if (!promptInfo || isAirborne || gs >= 4.0) {
            modal.classList.add("hidden");
            return;
        }

        let cam = this.getCamaieu();
        let icao = promptInfo.icao || "";
        let liveStand = promptInfo.live_stand || "";
        let curGate = promptInfo.current_gate || "";
        let pKey = icao + ":" + liveStand + ":" + curGate;
        let lsCard = modal.querySelector(".atc-modal-card");
        if (lsCard) {
            lsCard.style.border = "0";
            lsCard.style.backgroundColor = "#111827";
        }
        if (modal.getAttribute("data-prompt-key") !== pKey) {
            modal.setAttribute("data-prompt-key", pKey);
            hdr.innerText = "MSFS LIVE STAND  |  " + icao;
            hdr.style.color = cam.accent || "#38bdf8";
            txt.innerHTML =
                "Parked at <strong>Stand " + liveStand + "</strong> in MSFS (GateFinder is set to <strong>Stand " + curGate + "</strong>).<br/><br/>" +
                "Switch to <strong>Stand " + liveStand + "</strong>?";
            btnKeep.innerText = "Use Stand " + liveStand;
            btnKeep.style.backgroundColor = cam.s1;
            btnStay.innerText = "Keep Stand " + curGate;
            btnStay.style.backgroundColor = cam.s3;

            let sendResolution = (keepVal) => {
                modal.classList.add("hidden");
                fetch(
                    this.getApiBase() + "/api/resolve_live_stand?action=" + (keepVal ? "keep_live" : "keep_assigned")
                )
                    .then(r => r.json())
                    .then(d => {
                        ["departure", "arrival"].forEach(ph => {
                            if (d[ph] && d[ph].icao && !d[ph].chart_data && this.rawCharts[d[ph].icao]) {
                                d[ph].chart_data = this.rawCharts[d[ph].icao];
                            }
                        });
                        this.currentData = d;
                        this.initialFitDone = false;
                        this.lastSidebarSig = "";
                        this.lastChartSig = "";
                        this.renderData(d, true);
                    })
                    .catch(() => {});
            };

            btnKeep.onclick = (e) => {
                e.stopPropagation();
                sendResolution(true);
            };
            btnStay.onclick = (e) => {
                e.stopPropagation();
                sendResolution(false);
            };
        }
        modal.classList.remove("hidden");
    }

    syncSimbriefMismatchModal(mmInfo, isAirborne, uAc, suppressCockpitPopups) {
        let mainDisp = this.querySelector("#MainDisplay") || this;
        let modal = this.querySelector("#SimbriefMismatchModal");
        let gs = (uAc && uAc.gs != null) ? parseFloat(uAc.gs) : 0.0;

        if (!mmInfo || isAirborne || gs > 10.0) {
            if (this._sbMismatchWatchTimer) {
                clearInterval(this._sbMismatchWatchTimer);
                this._sbMismatchWatchTimer = null;
            }
            if (modal) modal.classList.add("hidden");
            return;
        }

        if (!modal) {
            if (mainDisp && mainDisp.style) {
                mainDisp.style.position = "relative";
            }
            modal = document.createElement("div");
            modal.id = "SimbriefMismatchModal";
            modal.className = "atc-modal-overlay hidden";
            modal.style.zIndex = "560";
            modal.innerHTML =
                '<div class="atc-modal-card" style="background-color:#111827;border:0;max-width:468px;padding:16px 18px;border-radius:10px;">' +
                    '<div id="SbMismatchHeader" class="atc-modal-header" style="font-size:11.5px;margin-bottom:8px;">SIMBRIEF / MSFS MISMATCH</div>' +
                    '<div id="SbMismatchSummary" style="font-size:12.5px;font-weight:700;color:#FFFFFF;line-height:1.5;margin-bottom:4px;white-space:pre-line;"></div>' +
                    '<div id="SbMismatchSub" style="font-size:11.5px;color:#94A3B8;line-height:1.4;margin-bottom:10px;"></div>' +
                    '<div style="display:flex;align-items:center;margin-bottom:10px;">' +
                        '<span style="font-size:11.5px;font-weight:700;color:#94A3B8;margin-right:10px;white-space:nowrap;">Arrival ICAO (optional):</span>' +
                        '<input id="SbMismatchDestInput" type="text" maxlength="4" style="flex:1;height:28px;background-color:#1E293B;border:0;border-radius:6px;padding:0 10px;color:#FFFFFF;font-family:Consolas,monospace;font-size:12px;font-weight:700;outline:none;text-transform:uppercase;" />' +
                    '</div>' +
                    '<div id="SbMismatchMakeDefaultRow" style="display:flex;align-items:center;margin-bottom:12px;cursor:pointer;user-select:none;">' +
                        '<div id="SbMismatchMakeDefaultBox" style="width:15px;height:15px;border-radius:4px;border:1px solid #475569;background-color:#1E293B;display:flex;align-items:center;justify-content:center;margin-right:8px;font-size:11px;font-weight:800;color:#FFFFFF;line-height:1;"></div>' +
                        '<span style="font-size:11.5px;color:#CBD5E1;">Make this default choice for \'Use MSFS Aircraft\'</span>' +
                    '</div>' +
                    '<div class="atc-modal-actions" style="gap:6px;">' +
                        '<div id="BtnMismatchSimbrief" class="atc-modal-btn" style="background-color:#0A86C2;margin-right:6px;">Open SimBrief</div>' +
                        '<div id="BtnMismatchUseMsfs" class="atc-modal-btn" style="background-color:#4E788E;margin-right:6px;">Use MSFS Aircraft</div>' +
                        '<div id="BtnMismatchKeepSb" class="atc-modal-btn" style="background-color:#2B303B;">Keep SimBrief OFP</div>' +
                    '</div>' +
                '</div>';
            modal.addEventListener("mousedown", (e) => { e.stopPropagation(); });
            modal.addEventListener("click", (e) => { e.stopPropagation(); });
            mainDisp.appendChild(modal);
        }

        let mKey = String(mmInfo.mismatch_key || "") + "|" + (suppressCockpitPopups ? "1" : "0");
        if (modal.getAttribute("data-mm-key") !== mKey) {
            modal.setAttribute("data-mm-key", mKey);
            if (this._sbMismatchWatchTimer) {
                clearInterval(this._sbMismatchWatchTimer);
                this._sbMismatchWatchTimer = null;
            }

            let cam = this.getCamaieu();
            let liveIcao = String(mmInfo.live_icao || "").toUpperCase();
            let liveStand = String(mmInfo.live_stand || "").trim();
            let mReason = String(mmInfo.mismatch_reason || "airport");
            let origOfpId = String(mmInfo.ofp_id || "");
            let sbOrig = String(mmInfo.simbrief_origin || "").toUpperCase();
            let sbDest = String(mmInfo.simbrief_dest || "").toUpperCase();
            let sbAc = this.sanitizeText(mmInfo.simbrief_aircraft || mmInfo.simbrief_aircraft_icao || "");
            let acProf = mmInfo.live_aircraft || {};
            let acLbl = this.sanitizeText(acProf.name || acProf.icao || "MSFS Aircraft");
            let acAl = String(acProf.airline || "").toUpperCase();
            let acDisp = (acAl && acAl !== "GA" && acAl !== "BIZ" && acAl !== "PAX") ? (acLbl + " (" + acAl + ")") : acLbl;

            let hdrEl = modal.querySelector("#SbMismatchHeader");
            let sumEl = modal.querySelector("#SbMismatchSummary");
            let subEl = modal.querySelector("#SbMismatchSub");
            let destIn = modal.querySelector("#SbMismatchDestInput");
            let defRow = modal.querySelector("#SbMismatchMakeDefaultRow");
            let defBox = modal.querySelector("#SbMismatchMakeDefaultBox");
            let btnSb = modal.querySelector("#BtnMismatchSimbrief");
            let btnMsfs = modal.querySelector("#BtnMismatchUseMsfs");
            let btnKeep = modal.querySelector("#BtnMismatchKeepSb");

            let makeDefChecked = String((this.currentData && this.currentData.default_mismatch_action) || "ask").toLowerCase() === "use_msfs";
            let renderDefBox = () => {
                if (!defBox) return;
                defBox.style.backgroundColor = makeDefChecked ? "#0A86C2" : "#1E293B";
                defBox.style.borderColor = makeDefChecked ? "#0A86C2" : "#475569";
                defBox.innerText = makeDefChecked ? "✓" : "";
            };
            renderDefBox();
            if (defRow) {
                defRow.onclick = (e) => {
                    e.stopPropagation();
                    makeDefChecked = !makeDefChecked;
                    renderDefBox();
                };
            }

            if (hdrEl) {
                hdrEl.innerText = sbOrig ? "SIMBRIEF / MSFS MISMATCH" : "MSFS LIVE FLIGHT";
                hdrEl.style.color = cam.accent || "#38BDF8";
            }
            let standNote = liveStand ? (" (Stand " + liveStand + ")") : "";
            if (sumEl) {
                if (sbOrig) {
                    let sbRoute = sbDest ? (sbOrig + " -> " + sbDest) : sbOrig;
                    sumEl.innerText =
                        "MSFS :  " + liveIcao + standNote + "  |  " + acDisp + "\n" +
                        "SimBrief :  " + sbRoute + "  |  " + (sbAc || "Unknown");
                } else {
                    sumEl.innerText = "MSFS :  " + liveIcao + standNote + "  |  " + acDisp;
                }
            }
            if (subEl) {
                if (!sbOrig) {
                    subEl.innerText = "No matching SimBrief OFP found.";
                } else if (mReason === "both") {
                    subEl.innerText = "Aircraft and departure airport do not match your SimBrief OFP.";
                } else if (mReason === "aircraft") {
                    subEl.innerText = "Spawned aircraft does not match your SimBrief OFP.";
                } else {
                    subEl.innerText = "Departure airport does not match your SimBrief OFP.";
                }
            }
            if (destIn) {
                destIn.value = "";
                destIn.placeholder = (sbOrig === liveIcao && sbDest && sbDest !== liveIcao)
                    ? ("e.g. " + sbDest + " (blank = " + sbDest + ")")
                    : "e.g. LFPG (optional)";
            }
            let isInSimPanel = (typeof window.Include !== "undefined" || typeof Coherent !== "undefined");
            let avoidDesktopBrowser = Boolean(suppressCockpitPopups && isInSimPanel);
            if (btnSb) {
                btnSb.innerText = avoidDesktopBrowser ? "Import SimBrief" : "Open SimBrief";
                btnSb.style.backgroundColor = "#0A86C2";
            }
            if (btnMsfs) {
                btnMsfs.innerText = "Use MSFS Aircraft";
                btnMsfs.style.backgroundColor = cam.s2 || "#4E788E";
            }
            if (btnKeep) {
                btnKeep.innerText = sbOrig ? "Keep SimBrief OFP" : "Dismiss";
                btnKeep.style.backgroundColor = "#2B303B";
            }

            let sbOpened = false;
            let applyFlightResponse = (d) => {
                if (this._sbMismatchWatchTimer) {
                    clearInterval(this._sbMismatchWatchTimer);
                    this._sbMismatchWatchTimer = null;
                }
                modal.classList.add("hidden");
                if (d && (d.departure || d.arrival)) {
                    let statusBox = this.querySelector("#StatusMessage");
                    let efbContainer = this.querySelector("#EFBContainer");
                    if (statusBox) statusBox.classList.add("hidden");
                    if (efbContainer) efbContainer.classList.remove("hidden");
                    ["departure", "arrival"].forEach(ph => {
                        let apt = d[ph];
                        if (apt && apt.icao) {
                            if (apt.chart_data) {
                                this.rawCharts[apt.icao] = apt.chart_data;
                                this.fastCharts[apt.icao] = this.compileFastChart(apt.chart_data);
                                if (!this.chartStandRevs) this.chartStandRevs = {};
                                this.chartStandRevs[apt.icao] = Number(apt.chart_data._stand_rev || 0);
                            } else if (this.rawCharts[apt.icao]) {
                                apt.chart_data = this.rawCharts[apt.icao];
                            }
                        }
                    });
                    this.currentData = d;
                    if (d.departure) this.syncClientTaxiViaFromApt("departure", d.departure);
                    if (d.arrival) this.syncClientTaxiViaFromApt("arrival", d.arrival);
                    this.initialFitDone = false;
                    this.lastSidebarSig = "";
                    this.lastChartSig = "";
                    requestAnimationFrame(() => {
                        this.updateCanvasMetrics();
                        this.renderData(d, true);
                    });
                }
            };

            let triggerResolve = (act) => {
                let destVal = destIn ? String(destIn.value || "").replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 4) : "";
                if (subEl) subEl.innerText = "Loading flight data...";
                let qs = "action=" + encodeURIComponent(act) +
                    "&live_icao=" + encodeURIComponent(liveIcao) +
                    "&dest=" + encodeURIComponent(destVal) +
                    "&make_default=" + ((act === "use_msfs" && makeDefChecked) ? "1" : "0") +
                    "&key=" + encodeURIComponent(String(mmInfo.mismatch_key || ""));
                fetch(this.getApiBase() + "/api/resolve_mismatch?" + qs)
                    .then(r => r.json())
                    .then(d => applyFlightResponse(d))
                    .catch(() => { modal.classList.add("hidden"); });
            };

            if (btnSb) {
                btnSb.onclick = (e) => {
                    e.stopPropagation();
                    if (avoidDesktopBrowser) {
                        triggerResolve("import_simbrief");
                        return;
                    }
                    if (!sbOpened) {
                        sbOpened = true;
                        btnSb.innerText = "Import New OFP";
                        if (subEl) subEl.innerText = "SimBrief opened in browser. Generate OFP or click Import New OFP.";
                        fetch(this.getApiBase() + "/api/open_simbrief_dispatch").catch(() => {});
                        if (this._sbMismatchWatchTimer) clearInterval(this._sbMismatchWatchTimer);
                        this._sbMismatchWatchTimer = setInterval(() => {
                            fetch(this.getApiBase() + "/api/peek_simbrief")
                                .then(r => r.json())
                                .then(pk => {
                                    if (pk && pk.ofp_id && String(pk.ofp_id) !== origOfpId) {
                                        clearInterval(this._sbMismatchWatchTimer);
                                        this._sbMismatchWatchTimer = null;
                                        triggerResolve("import_simbrief");
                                    }
                                })
                                .catch(() => {});
                        }, 3500);
                    } else {
                        triggerResolve("import_simbrief");
                    }
                };
            }
            if (btnMsfs) {
                btnMsfs.onclick = (e) => {
                    e.stopPropagation();
                    triggerResolve("use_msfs");
                };
            }
            if (btnKeep) {
                btnKeep.onclick = (e) => {
                    e.stopPropagation();
                    triggerResolve("keep_simbrief");
                };
            }
            if (destIn) {
                destIn.onkeydown = (e) => {
                    e.stopPropagation();
                    if (e.key === "Enter") {
                        triggerResolve("use_msfs");
                    }
                };
            }
        }
        modal.classList.remove("hidden");
    }

    openChangeDepartureModal() {
        this.openChangeAirportModal("departure");
    }

    openChangeArrivalModal() {
        this.openChangeAirportModal("arrival");
    }

    openChangeAirportModal(phase) {
        let targetPhase = (String(phase || "").toLowerCase() === "departure") ? "departure" : "arrival";
        let isDep = (targetPhase === "departure");
        if (isDep && this.isAirborneNow()) {
            this.showAirborneDepartureLockedToast();
            return;
        }
        let mainDisp = this.querySelector("#MainDisplay") || this;
        let modal = this.querySelector("#ChangeArrivalModal");
        if (!modal) {
            modal = document.createElement("div");
            modal.id = "ChangeArrivalModal";
            modal.className = "atc-modal-overlay hidden";
            modal.style.zIndex = "570";
            modal.innerHTML =
                '<div class="atc-modal-card" style="background-color:#111827;border:0;max-width:440px;padding:16px 18px;border-radius:10px;">' +
                    '<div id="ChangeArrHeader" class="atc-modal-header" style="font-size:11.5px;margin-bottom:8px;">CHANGE ARRIVAL AIRPORT</div>' +
                    '<div id="ChangeArrSub" style="font-size:11.5px;color:#94A3B8;line-height:1.45;margin-bottom:10px;"></div>' +
                    '<div style="display:flex;align-items:center;margin-bottom:10px;">' +
                        '<span id="ChangeArrIcaoLabel" style="font-size:11.5px;font-weight:700;color:#CBD5E1;margin-right:10px;white-space:nowrap;">Arrival ICAO:</span>' +
                        '<input id="ChangeArrIcaoInput" type="text" maxlength="4" placeholder="e.g. LFPO" style="flex:1;height:30px;background-color:#1E293B;border:0;border-radius:6px;padding:0 10px;color:#FFFFFF;font-family:Consolas,monospace;font-size:13px;font-weight:700;outline:none;text-transform:uppercase;" />' +
                    '</div>' +
                    '<div id="ChangeArrQuickRow" style="display:flex;flex-wrap:wrap;margin-bottom:8px;"></div>' +
                    '<div id="ChangeArrStatus" style="font-size:11.5px;color:#F87171;min-height:16px;margin-bottom:8px;"></div>' +
                    '<div class="atc-modal-actions" style="gap:6px;">' +
                        '<div id="BtnChangeArrApply" class="atc-modal-btn" style="background-color:#0A86C2;margin-right:6px;">Set Arrival</div>' +
                        '<div id="BtnChangeArrCancel" class="atc-modal-btn" style="background-color:#2B303B;">Cancel</div>' +
                    '</div>' +
                '</div>';
            modal.addEventListener("mousedown", (e) => { e.stopPropagation(); });
            modal.addEventListener("click", (e) => {
                if (e.target === modal) {
                    modal.classList.add("hidden");
                }
                e.stopPropagation();
            });
            mainDisp.appendChild(modal);
        }

        let cam = this.getCamaieu(this.currentData);
        let fd = this.currentData || {};
        let curArr = String((fd.arrival && fd.arrival.icao) || "").toUpperCase();
        let curDep = String((fd.departure && fd.departure.icao) || "").toUpperCase();
        let curTargetIcao = isDep ? curDep : curArr;
        let rawAlts = Array.isArray(fd.simbrief_alternates) ? fd.simbrief_alternates.slice() : [];
        if (rawAlts.length === 0 && fd.simbrief_alternate) {
            rawAlts.push(String(fd.simbrief_alternate).toUpperCase());
        }
        let sbSchedArr = String(fd.simbrief_scheduled_arrival || "").toUpperCase();
        let sbSchedDep = String(fd.simbrief_scheduled_departure || "").toUpperCase();
        let applyLabel = isDep ? "Set Departure" : "Set Arrival";

        let hdrEl = modal.querySelector("#ChangeArrHeader");
        let subEl = modal.querySelector("#ChangeArrSub");
        let lblEl = modal.querySelector("#ChangeArrIcaoLabel");
        let inpEl = modal.querySelector("#ChangeArrIcaoInput");
        let quickEl = modal.querySelector("#ChangeArrQuickRow");
        let statEl = modal.querySelector("#ChangeArrStatus");
        let btnApply = modal.querySelector("#BtnChangeArrApply");
        let btnCancel = modal.querySelector("#BtnChangeArrCancel");

        if (hdrEl) {
            hdrEl.innerText = isDep ? "CHANGE DEPARTURE AIRPORT" : "CHANGE ARRIVAL AIRPORT";
            hdrEl.style.color = cam.accent || "#38BDF8";
        }
        if (lblEl) {
            lblEl.innerText = isDep ? "Departure ICAO:" : "Arrival ICAO:";
        }
        if (subEl) {
            if (isDep) {
                subEl.innerText = curDep
                    ? ("Current departure: " + curDep + ". Enter a new 3 or 4-letter departure ICAO below.")
                    : "Enter a 3 or 4-letter departure ICAO to compute stand assignment, active runway, and taxi chart.";
            } else {
                subEl.innerText = curArr
                    ? ("Current arrival: " + curArr + ". Enter a new 4-letter ICAO or select an alternate below.")
                    : "Enter a 4-letter destination ICAO to compute arrival stand, active runway, and taxi chart.";
            }
        }
        if (statEl) {
            statEl.style.color = "#F87171";
            statEl.innerText = "";
        }
        if (inpEl) {
            inpEl.value = "";
            inpEl.placeholder = isDep ? "e.g. LFPG" : "e.g. LFPO";
            inpEl.disabled = false;
        }
        if (btnApply) {
            btnApply.innerText = applyLabel;
            btnApply.style.opacity = "1";
        }

        let submitIcao = (rawVal) => {
            let clean = String(rawVal || "").replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 4);
            if (clean.length < 3) {
                if (statEl) {
                    statEl.style.color = "#F87171";
                    statEl.innerText = "Please enter a valid airport ICAO code.";
                }
                return;
            }
            if (clean === curTargetIcao && curTargetIcao) {
                modal.classList.add("hidden");
                this.activePhase = targetPhase;
                this.manualPhaseOverride = true;
                this.initialFitDone = false;
                this.lastSidebarSig = "";
                this.lastChartSig = "";
                if (this.currentData) this.renderData(this.currentData, true);
                return;
            }
            if (inpEl) inpEl.disabled = true;
            if (btnApply) {
                btnApply.innerText = "Loading...";
                btnApply.style.opacity = "0.7";
            }
            if (statEl) {
                statEl.style.color = "#38BDF8";
                statEl.innerText = "Computing " + targetPhase + " data for " + clean + "...";
            }
            let apiEndpoint = isDep ? "/api/set_departure" : "/api/set_arrival";
            fetch(this.getApiBase() + apiEndpoint + "?icao=" + encodeURIComponent(clean))
                .then(r => r.json().then(body => ({ ok: r.ok, body: body })))
                .then(res => {
                    if (!res.ok || (res.body && res.body.error)) {
                        if (inpEl) inpEl.disabled = false;
                        if (btnApply) {
                            btnApply.innerText = applyLabel;
                            btnApply.style.opacity = "1";
                        }
                        if (statEl) {
                            statEl.style.color = "#F87171";
                            statEl.innerText = (res.body && res.body.error) ? String(res.body.error) : ("Airport " + clean + " not found.");
                        }
                        return;
                    }
                    modal.classList.add("hidden");
                    let d = res.body;
                    if (d && (d.departure || d.arrival)) {
                        let statusBox = this.querySelector("#StatusMessage");
                        let efbContainer = this.querySelector("#EFBContainer");
                        if (statusBox) statusBox.classList.add("hidden");
                        if (efbContainer) efbContainer.classList.remove("hidden");
                        ["departure", "arrival"].forEach(ph => {
                            let apt = d[ph];
                            if (apt && apt.icao) {
                                if (apt.chart_data) {
                                    this.rawCharts[apt.icao] = apt.chart_data;
                                    this.fastCharts[apt.icao] = this.compileFastChart(apt.chart_data);
                                    if (!this.chartStandRevs) this.chartStandRevs = {};
                                    this.chartStandRevs[apt.icao] = Number(apt.chart_data._stand_rev || 0);
                                } else if (this.rawCharts[apt.icao]) {
                                    apt.chart_data = this.rawCharts[apt.icao];
                                }
                            }
                        });
                        this.currentData = d;
                        this.activePhase = targetPhase;
                        this.manualPhaseOverride = true;
                        this.initialFitDone = false;
                        this.lastSidebarSig = "";
                        this.lastChartSig = "";
                        requestAnimationFrame(() => {
                            this.updateCanvasMetrics();
                            this.renderData(d, true);
                        });
                    }
                })
                .catch(() => {
                    if (inpEl) inpEl.disabled = false;
                    if (btnApply) {
                        btnApply.innerText = applyLabel;
                        btnApply.style.opacity = "1";
                    }
                    if (statEl) {
                        statEl.style.color = "#F87171";
                        statEl.innerText = "Connection error while updating " + targetPhase + " airport.";
                    }
                });
        };

        if (quickEl) {
            quickEl.innerHTML = "";
            let quickItems = [];
            let seenCodes = {};
            if (isDep) {
                if (sbSchedDep && sbSchedDep.length >= 3 && sbSchedDep !== curDep && !seenCodes[sbSchedDep]) {
                    seenCodes[sbSchedDep] = true;
                    quickItems.push({ code: sbSchedDep, label: "Scheduled Departure: " + sbSchedDep, bg: "#334155" });
                }
            } else {
                rawAlts.forEach((altEntry, idx) => {
                    let c = "";
                    let nm = "";
                    if (altEntry && typeof altEntry === "object") {
                        c = String(altEntry.icao || "").toUpperCase().trim();
                        nm = String(altEntry.name || "").trim();
                    } else {
                        c = String(altEntry || "").toUpperCase().trim();
                    }
                    if (c && c.length >= 3 && c !== curArr && !seenCodes[c]) {
                        seenCodes[c] = true;
                        let baseLbl = (rawAlts.length === 1) ? ("SimBrief Alternate: " + c) : ("Alternate " + (idx + 1) + ": " + c);
                        let fullLbl = (nm && nm.toUpperCase() !== c) ? (baseLbl + " (" + nm + ")") : baseLbl;
                        if (fullLbl.length > 42) fullLbl = baseLbl;
                        quickItems.push({ code: c, label: fullLbl, bg: cam.s2 || "#4E788E" });
                    }
                });
                if (sbSchedArr && sbSchedArr.length >= 3 && sbSchedArr !== curArr && !seenCodes[sbSchedArr]) {
                    quickItems.push({ code: sbSchedArr, label: "Scheduled Arrival: " + sbSchedArr, bg: "#334155" });
                }
            }
            quickItems.forEach((item) => {
                let qb = document.createElement("div");
                qb.style.cssText = "display:inline-flex;align-items:center;justify-content:center;height:28px;padding:0 12px;border-radius:6px;font-size:11.5px;font-weight:700;color:#FFFFFF;cursor:pointer;margin-right:6px;margin-bottom:6px;background-color:" + item.bg + ";";
                qb.innerText = item.label;
                qb.onclick = (e) => {
                    e.stopPropagation();
                    submitIcao(item.code);
                };
                quickEl.appendChild(qb);
            });
            quickEl.style.display = (quickItems.length > 0) ? "flex" : "none";
        }

        if (btnApply) {
            btnApply.onclick = (e) => {
                e.stopPropagation();
                submitIcao(inpEl ? inpEl.value : "");
            };
        }
        if (btnCancel) {
            btnCancel.onclick = (e) => {
                e.stopPropagation();
                modal.classList.add("hidden");
            };
        }
        if (inpEl) {
            inpEl.onkeydown = (e) => {
                e.stopPropagation();
                if (e.key === "Enter") {
                    submitIcao(inpEl.value);
                } else if (e.key === "Escape") {
                    modal.classList.add("hidden");
                }
            };
        }

        modal.classList.remove("hidden");
        setTimeout(() => {
            if (inpEl && typeof inpEl.focus === "function") {
                try { inpEl.focus(); } catch (e) {}
            }
        }, 40);
    }

    fitTerminalView() {
        this.viewMode = "terminal";
        this.followAircraft = false;
        this.headingUp = false;
        this.followUserZoomMpp = null;
        this.followPanLatOffset = 0.0;
        this.followPanLonOffset = 0.0;
        this.updateToolbarButtons();
        let apt = this.currentData ? this.currentData[this.activePhase] : null;
        if (apt && apt.lat != null && apt.lon != null) {
            this.centerLat = parseFloat(apt.lat);
            this.centerLon = parseFloat(apt.lon);
            this.metersPerPixel = 1.2 / (window.GF_STAND_TAG_SCALE || 1.0);
        }
        this.resetCanvasTransform();
        this.lastBaseKey = "";
        this.scheduleDraw();
    }

    fitRouteView() {
        this.viewMode = "route";
        this.followAircraft = false;
        this.headingUp = false;
        this.followUserZoomMpp = null;
        this.followPanLatOffset = 0.0;
        this.followPanLonOffset = 0.0;
        this.updateToolbarButtons();
        let apt = this.currentData ? this.currentData[this.activePhase] : null;
        if (!apt) return;

        let pts = [];
        if (apt.chart_data) {
            (apt.chart_data.runways || []).forEach(rwy => {
                (rwy.points || []).forEach(p => pts.push([parseFloat(p[0]), parseFloat(p[1])]));
            });
            (apt.chart_data.terminals || []).forEach(term => {
                (term.points || []).forEach(p => pts.push([parseFloat(p[0]), parseFloat(p[1])]));
            });
        }
        if (apt.lat != null && apt.lon != null) pts.push([parseFloat(apt.lat), parseFloat(apt.lon)]);
        let tr = apt.taxi_route || {};
        (tr.route_points || []).forEach(p => pts.push([parseFloat(p[0]), parseFloat(p[1])]));
        (tr.rollout_points || []).forEach(p => pts.push([parseFloat(p[0]), parseFloat(p[1])]));

        this.updateCanvasMetrics();
        let w = Math.max(380, (this.canvasW || 560) - 56);
        let h = Math.max(280, (this.canvasH || 420) - 56);

        if (pts.length >= 2) {
            let minLat = Math.min(...pts.map(p => p[0]));
            let maxLat = Math.max(...pts.map(p => p[0]));
            let minLon = Math.min(...pts.map(p => p[1]));
            let maxLon = Math.max(...pts.map(p => p[1]));
            this.centerLat = (minLat + maxLat) / 2.0;
            this.centerLon = (minLon + maxLon) / 2.0;
            let cosLat = Math.max(0.2, Math.cos(this.centerLat * 0.017453292519943295));
            let spanY = Math.max(450.0, (maxLat - minLat) * 111320.0 * 1.26);
            let spanX = Math.max(450.0, (maxLon - minLon) * 111320.0 * cosLat * 1.26);
            this.metersPerPixel = Math.max(spanX / w, spanY / h, 0.9);
        } else if (pts.length === 1) {
            this.centerLat = pts[0][0];
            this.centerLon = pts[0][1];
            this.metersPerPixel = 1.8;
        } else if (apt.chart_data) {
            this.centerLat = apt.chart_data.center_lat || 0;
            this.centerLon = apt.chart_data.center_lon || 0;
            this.metersPerPixel = 3.8;
        }
        this.resetCanvasTransform();
        this.lastBaseKey = "";
        this.scheduleDraw();
    }

    drawLidoStandTag(ctx, sx, sy, sDisp, visHdg, fillCol, borderCol, fgCol, scMult, borderW, logoCodes, stylesMap, twyCenterCol) {
        let sRad = (visHdg - 90.0) * Math.PI / 180.0;
        let cosR = Math.cos(sRad), sinR = Math.sin(sRad);
        let perpX = -sinR, perpY = cosR;

        let tagUiScale = window.GF_STAND_TAG_SCALE || 1.0;
        let sc = Math.max(0.70 * tagUiScale, Math.min(1.38 * tagUiScale, (1.05 / Math.pow(Math.max(0.24, this.metersPerPixel), 0.28)) * scMult * tagUiScale));
        let fontSz = Math.round(((sc / tagUiScale >= 1.02) ? 9 : ((sc / tagUiScale >= 0.82) ? 8 : 7)) * tagUiScale);
        let halfW = Math.max(6.8 * tagUiScale, Math.min(12.0 * tagUiScale, 8.4 * sc));
        let textLen = Math.max(17.0 * tagUiScale, sDisp.length * (fontSz * 0.72) + 7.5 * tagUiScale);
        let bodyBack = textLen * 0.52;
        let bodyFront = textLen * 0.48;
        let noseLen = Math.max(7.0 * tagUiScale, Math.min(13.5 * tagUiScale, 9.2 * sc));
        let tailLine = bodyBack + Math.max(5.0, Math.min(16.0, 8.0 / Math.max(0.35, this.metersPerPixel)));

        let pt = (along, across) => [
            sx + along * cosR + across * perpX,
            sy + along * sinR + across * perpY
        ];

        // 1. Yellow/Amber stand lead-in line from taxilane into rear of stand tag
        let [t0x, t0y] = pt(-tailLine, 0.0);
        let [t1x, t1y] = pt(-bodyBack, 0.0);
        ctx.beginPath();
        ctx.moveTo(t0x, t0y);
        ctx.lineTo(t1x, t1y);
        ctx.strokeStyle = twyCenterCol;
        ctx.lineWidth = 1.4;
        ctx.stroke();

        // 2. Rectangular body of the Lido AMM stand tag
        let bRL = pt(-bodyBack, -halfW);
        let bFL = pt(bodyFront, -halfW);
        let bFR = pt(bodyFront, +halfW);
        let bRR = pt(-bodyBack, +halfW);
        ctx.beginPath();
        ctx.moveTo(bRL[0], bRL[1]);
        ctx.lineTo(bFL[0], bFL[1]);
        ctx.lineTo(bFR[0], bFR[1]);
        ctx.lineTo(bRR[0], bRR[1]);
        ctx.closePath();
        ctx.fillStyle = fillCol;
        ctx.fill();
        ctx.strokeStyle = borderCol;
        ctx.lineWidth = borderW;
        ctx.stroke();

        // 3. Triangular directional nose cone sharing the front edge of the tag body
        let nTip = pt(bodyFront + noseLen, 0.0);
        ctx.beginPath();
        ctx.moveTo(bFL[0], bFL[1]);
        ctx.lineTo(nTip[0], nTip[1]);
        ctx.lineTo(bFR[0], bFR[1]);
        ctx.closePath();
        ctx.fillStyle = fillCol;
        ctx.fill();
        ctx.strokeStyle = borderCol;
        ctx.lineWidth = borderW;
        ctx.stroke();

        // 4. Rotated stand designator text (always right-side-up)
        let txtRad = Math.atan2(sinR, cosR);
        if (txtRad > Math.PI * 0.5) txtRad -= Math.PI;
        else if (txtRad < -Math.PI * 0.5) txtRad += Math.PI;

        ctx.save();
        ctx.translate(sx, sy);
        ctx.rotate(txtRad);
        ctx.font = "bold " + fontSz + "px sans-serif";
        ctx.fillStyle = fgCol;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(sDisp, 0, 0);
        ctx.restore();

        let allX = [bRL[0], bFL[0], bFR[0], bRR[0], nTip[0]];
        let allY = [bRL[1], bFL[1], bFR[1], bRR[1], nTip[1]];

        // 5. Airline icon(s) displayed right in front of the triangular tip
        //    Applies a progressive scale multiplier across apron zoom levels
        if (logoCodes && logoCodes.length > 0 && (scMult > 1.05 || this.metersPerPixel <= 3.2)) {
            let logoZoomMult = 1.0 + 0.40 * Math.max(0.0, Math.min(1.0, (2.6 - this.metersPerPixel) / 2.2));
            let rawLh = (scMult > 1.05 ? 22.5 : 17.8) * sc * logoZoomMult;
            let maxLhCap = (scMult > 1.05) ? 38 : 32;
            let logoH = Math.max(16, Math.min(maxLhCap, Math.round(rawLh / 2.0) * 2));
            let logoW = Math.round(logoH * 1.18);
            let maxLogos = (this.metersPerPixel <= 0.85 && scMult <= 1.05) ? 2 : 1;
            let shown = logoCodes.slice(0, maxLogos);
            let tipAlong = bodyFront + noseLen;
            for (let idxL = 0; idxL < shown.length; idxL++) {
                let lAlong = tipAlong + 3.2 + (logoH * 0.60) + idxL * (logoW + 2.5);
                let [lx, ly] = pt(lAlong, 0.0);
                let x0 = lx - logoW * 0.5;
                let y0 = ly - logoH * 0.5;
                this.drawAirlineRectTile(ctx, shown[idxL], x0, y0, logoW, logoH, stylesMap);
            }
        }

        return [Math.min(...allX), Math.min(...allY), Math.max(...allX), Math.max(...allY)];
    }

    drawChart() {
        if (this.isDragging) return;
        let canvas = this.querySelector("#LidoCanvas");
        if (!canvas) return;
        if (!this.canvasW || !this.canvasH) {
            this.updateCanvasMetrics();
        }
        let w = this.canvasW || 520;
        let h = this.canvasH || 400;
        let pad = this.basePad || 140;
        let bw = w + pad * 2;
        let bh = h + pad * 2;
        if (canvas.width !== bw || canvas.height !== bh) {
            canvas.width = bw;
            canvas.height = bh;
            canvas.style.width = bw + "px";
            canvas.style.height = bh + "px";
            canvas.style.left = (-pad) + "px";
            canvas.style.top = (-pad) + "px";
        }

        let ctx = canvas.getContext("2d");
        let cam = this.getCamaieu();
        let isDay = (this.themeMode === "day");
        let pal = isDay ? {
            bg: "#ECEAE2", grid: "#DFDDD4",
            apronFill: "#D5D8DC", apronStroke: "#9CA3AF",
            termFill: "#1F2937", termStroke: "#111827",
            termText: "#FFFFFF", apronText: "#334155",
            twyBorder: "#6B7280", twyFill: "#BFC4CA", twyCenter: "#D97706",
            twyLabelBg: "#D5D8DC", twyLabelFg: "#0F172A",
            rwyFill: "#1E293B", rwyStroke: "#0F172A", rwyCenter: "#FFFFFF",
            rwyCircleFill: "#0F293D", rwyCircleRing: "#0284C7",
            standBg: "#FFF7ED", standStroke: "#EA580C", standFg: "#9A3412",
            routeGlow: "#047857", routeMain: "#10B981", routeArrow: "#FFFFFF",
            rollout: "#0284C7", holdBar: "#EAB308"
        } : {
            bg: "#2B353E", grid: "#2F3A44",
            apronFill: "#465664", apronStroke: "#526474",
            termFill: "#070A0F", termStroke: "#1A242F",
            termText: "#FFFFFF", apronText: "#F1F5F9",
            twyBorder: "#3A4854", twyFill: "#4E6070", twyCenter: "#D9B44A",
            twyLabelBg: "#24303B", twyLabelFg: "#FFFFFF",
            rwyFill: "#080C11", rwyStroke: "#CBD5E1", rwyCenter: "#F8FAFC",
            rwyCircleFill: "#0C2B3D", rwyCircleRing: "#22D3EE",
            standBg: "#1D2630", standStroke: "#F0743E", standFg: "#FFFFFF",
            routeGlow: "#065F46", routeMain: "#10B981", routeArrow: "#ECFDF5",
            rollout: "#38BDF8", holdBar: "#FACC15"
        };

        let apt = this.currentData ? this.currentData[this.activePhase] : null;
        if (!apt) {
            ctx.fillStyle = pal.bg;
            ctx.fillRect(0, 0, bw, bh);
            return;
        }
        let fast = this.fastCharts[apt.icao];
        if (!fast && apt.chart_data) {
            fast = this.compileFastChart(apt.chart_data);
            this.fastCharts[apt.icao] = fast;
        }
        if (!fast) {
            ctx.fillStyle = pal.bg;
            ctx.fillRect(0, 0, bw, bh);
            return;
        }

        ctx.fillStyle = pal.bg;
        ctx.fillRect(0, 0, bw, bh);

        // 0. Batched Subtle Coordinate Grid
        ctx.beginPath();
        for (let gx = 0; gx < bw; gx += 90) {
            ctx.moveTo(gx, 0); ctx.lineTo(gx, bh);
        }
        for (let gy = 0; gy < bh; gy += 90) {
            ctx.moveTo(0, gy); ctx.lineTo(bw, gy);
        }
        ctx.strokeStyle = pal.grid;
        ctx.lineWidth = 1;
        ctx.stroke();

        let invMpp = 1.0 / this.metersPerPixel;
        let camXm = (this.centerLon - fast.refLon) * fast.mPerDegLon;
        let camYm = (this.centerLat - fast.refLat) * fast.mPerDegLat;
        let cx = bw * 0.5;
        let cy = bh * 0.5;

        let uAc = this.currentData ? this.currentData.user_aircraft : null;
        let isAirborne = this.isAirborneNow();
        let useHdgUp = Boolean(this.followAircraft && this.headingUp && !isAirborne && uAc && uAc.connected && uAc.heading != null);
        let acHdgS = useHdgUp ? ((this._followVisHdg != null && !isNaN(this._followVisHdg)) ? this._followVisHdg : parseFloat(uAc.heading)) : 0.0;
        let rotRad = useHdgUp ? (-acHdgS * Math.PI / 180.0) : 0.0;
        let cosR = useHdgUp ? Math.cos(rotRad) : 1.0;
        let sinR = useHdgUp ? Math.sin(rotRad) : 0.0;

        let halfSpanXm = (bw * (useHdgUp ? 0.76 : 0.53)) * this.metersPerPixel;
        let halfSpanYm = (bh * (useHdgUp ? 0.76 : 0.53)) * this.metersPerPixel;
        let minXm = camXm - halfSpanXm, maxXm = camXm + halfSpanXm;
        let minYm = camYm - halfSpanYm, maxYm = camYm + halfSpanYm;

        let mToXY = (xM, yM) => {
            let dx = (xM - camXm) * invMpp;
            let dy = -(yM - camYm) * invMpp;
            if (!useHdgUp) return [cx + dx, cy + dy];
            return [cx + (dx * cosR - dy * sinR), cy + (dx * sinR + dy * cosR)];
        };

        let toXY = (lat, lon) => mToXY(
            (lon - fast.refLon) * fast.mPerDegLon,
            (lat - fast.refLat) * fast.mPerDegLat
        );

        // 1. Aprons with Frustum Culling + Apron Label Candidates
        // Filled per-polygon so overlapping OSM/hull rings with opposite CW/CCW winding never cancel out
        let apronLabelCandidates = [];
        if (fast.aprons.length > 0) {
            ctx.fillStyle = pal.apronFill;
            for (let i = 0; i < fast.aprons.length; i++) {
                let item = fast.aprons[i];
                if (item.maxX < minXm || item.minX > maxXm || item.maxY < minYm || item.minY > maxYm) continue;
                let pts = item.pts;
                ctx.beginPath();
                let [sx0, sy0] = mToXY(pts[0][0], pts[0][1]);
                ctx.moveTo(sx0, sy0);
                for (let j = 1; j < pts.length; j++) {
                    let [sx, sy] = mToXY(pts[j][0], pts[j][1]);
                    ctx.lineTo(sx, sy);
                }
                ctx.closePath();
                ctx.fill();
                if (item.name && ((item.maxX - item.minX) * invMpp >= 55 || (item.maxY - item.minY) * invMpp >= 55)) {
                    let apU = item.name.toUpperCase();
                    if (apU.indexOf("APRON") !== -1 || apU.indexOf("AIRE") !== -1 || apU.indexOf("PARKING") !== -1 || apU.indexOf("RAMP") !== -1) {
                        let [axC, ayC] = mToXY(item.cxM, item.cyM);
                        apronLabelCandidates.push([apU, axC, ayC]);
                    }
                }
            }
        }

        // 2A. Batched Taxilanes
        let twyW = Math.max(2.5, Math.min(14.0, 18.0 * invMpp));
        ctx.lineCap = "butt";
        ctx.lineJoin = "miter";

        if (fast.taxilanes.length > 0) {
            ctx.beginPath();
            for (let i = 0; i < fast.taxilanes.length; i++) {
                let item = fast.taxilanes[i];
                if (item.maxX < minXm || item.minX > maxXm || item.maxY < minYm || item.minY > maxYm) continue;
                let pts = item.pts;
                let [sx0, sy0] = mToXY(pts[0][0], pts[0][1]);
                ctx.moveTo(sx0, sy0);
                for (let j = 1; j < pts.length; j++) {
                    let [sx, sy] = mToXY(pts[j][0], pts[j][1]);
                    ctx.lineTo(sx, sy);
                }
            }
            ctx.strokeStyle = pal.twyFill;
            ctx.lineWidth = Math.max(1.8, twyW * 0.65);
            ctx.stroke();
            if (this.metersPerPixel < 3.6) {
                ctx.strokeStyle = pal.twyCenter;
                ctx.lineWidth = 1.1;
                ctx.stroke();
            }
        }

        // 2B. Batched Main Taxiways with Frustum Culling
        if (fast.mainTaxiways.length > 0) {
            ctx.beginPath();
            for (let i = 0; i < fast.mainTaxiways.length; i++) {
                let item = fast.mainTaxiways[i];
                if (item.maxX < minXm || item.minX > maxXm || item.maxY < minYm || item.minY > maxYm) continue;
                let pts = item.pts;
                let [sx0, sy0] = mToXY(pts[0][0], pts[0][1]);
                ctx.moveTo(sx0, sy0);
                for (let j = 1; j < pts.length; j++) {
                    let [sx, sy] = mToXY(pts[j][0], pts[j][1]);
                    ctx.lineTo(sx, sy);
                }
            }
            if (this.metersPerPixel < 5.0) {
                ctx.strokeStyle = pal.twyBorder;
                ctx.lineWidth = twyW + 2.0;
                ctx.stroke();
            }
            ctx.strokeStyle = pal.twyFill;
            ctx.lineWidth = twyW;
            ctx.stroke();

            if (this.metersPerPixel < 3.6) {
                ctx.strokeStyle = pal.twyCenter;
                ctx.lineWidth = 1.2;
                ctx.stroke();
            }
        }

        // 3. Batched Terminal Buildings (Pitch-black Lido AMM silhouettes) & Terminal/Pier Labels
        let termPolyLabels = [];
        let seenTermLabels = {};
        if (fast.terminals.length > 0) {
            ctx.beginPath();
            for (let i = 0; i < fast.terminals.length; i++) {
                let item = fast.terminals[i];
                if (item.maxX < minXm || item.minX > maxXm || item.maxY < minYm || item.minY > maxYm) continue;
                let pts = item.pts;
                let [sx0, sy0] = mToXY(pts[0][0], pts[0][1]);
                ctx.moveTo(sx0, sy0);
                for (let j = 1; j < pts.length; j++) {
                    let [sx, sy] = mToXY(pts[j][0], pts[j][1]);
                    ctx.lineTo(sx, sy);
                }
                ctx.closePath();

                let rawTn = item.name || "";
                if (rawTn && ((item.maxX - item.minX) * invMpp >= 36 || (item.maxY - item.minY) * invMpp >= 36)) {
                    if (/terminal|term|orly\s*\d|hall|concourse|pier|sat|dock|jet[eé]e/i.test(rawTn) && !/sslia|pompier|fire|tower|tour\s+de|hangar|servair|fret|wfs/i.test(rawTn)) {
                        let cleanTn = rawTn.replace(/\s*\([^)]*\)/g, "").trim();
                        cleanTn = cleanTn.replace(/^(?:a[eé]rogare|a[eé]roport|b[aâ]timent)\s+(?:d['\u2019]|de\s+|du\s+)?/i, "").trim().toUpperCase();
                        if (/^ORLY\s*1\s*(?:ET|&|-|\/)\s*2$/i.test(cleanTn)) {
                            let swXM = item.minX + 0.34 * (item.maxX - item.minX);
                            let swYM = item.minY + 0.32 * (item.maxY - item.minY);
                            let neXM = item.minX + 0.66 * (item.maxX - item.minX);
                            let neYM = item.minY + 0.68 * (item.maxY - item.minY);
                            let [swX, swY] = mToXY(swXM, swYM);
                            let [neX, neY] = mToXY(neXM, neYM);
                            if (!seenTermLabels["ORLY 1"]) {
                                termPolyLabels.push(["ORLY 1", swX, swY]);
                                seenTermLabels["ORLY 1"] = true;
                            }
                            if (!seenTermLabels["ORLY 2"]) {
                                termPolyLabels.push(["ORLY 2", neX, neY]);
                                seenTermLabels["ORLY 2"] = true;
                            }
                        } else {
                            let mShort = cleanTn.match(/^((?:TERMINAL|TERM|PIER|CONCOURSE|HALL|SAT(?:ELLITE)?|DOCK|JET[EÉ]E)\s*(?:[0-9]{1,2}[A-Z]?|[A-Z]\b)?)/);
                            if (mShort && cleanTn.length > 16) {
                                cleanTn = mShort[1].trim();
                            } else if (cleanTn.length > 22) {
                                cleanTn = cleanTn.slice(0, 22).trim();
                            }
                            if (cleanTn && !seenTermLabels[cleanTn]) {
                                let [txC, tyC] = mToXY(item.cxM, item.cyM);
                                termPolyLabels.push([cleanTn, txC, tyC]);
                                seenTermLabels[cleanTn] = true;
                            }
                        }
                    }
                }
            }
            ctx.fillStyle = pal.termFill;
            ctx.fill();
            ctx.strokeStyle = pal.termStroke;
            ctx.lineWidth = 1.0;
            ctx.stroke();
        }

        // 4. Runways + Collect Threshold Badges
        let rwyW = Math.max(8.0, Math.min(34.0, 45.0 * invMpp));
        let activeRwy = (apt.selected_runway || "").toUpperCase();
        let rwyThresholdBadges = [];

        for (let i = 0; i < fast.runways.length; i++) {
            let rwy = fast.runways[i];
            let pts = rwy.mPts;
            ctx.beginPath();
            let [rx0, ry0] = mToXY(pts[0][0], pts[0][1]);
            ctx.moveTo(rx0, ry0);
            for (let j = 1; j < pts.length; j++) {
                let [rx, ry] = mToXY(pts[j][0], pts[j][1]);
                ctx.lineTo(rx, ry);
            }
            let isSel = rwy.ends && (activeRwy in rwy.ends);
            ctx.strokeStyle = isSel ? pal.rwyCircleRing : pal.rwyStroke;
            ctx.lineWidth = rwyW + 2.5;
            ctx.lineCap = "butt";
            ctx.stroke();

            ctx.strokeStyle = pal.rwyFill;
            ctx.lineWidth = rwyW;
            ctx.stroke();

            ctx.setLineDash([8, 8]);
            ctx.strokeStyle = pal.rwyCenter;
            ctx.lineWidth = 1.5;
            ctx.stroke();
            ctx.setLineDash([]);
        }

        // 4b. Lido Yellow Hold-Short Bars at Holding Points (strictly perpendicular & matched to taxiways)
        if (this.metersPerPixel <= 3.8 && fast.holdingPoints && fast.holdingPoints.length > 0) {
            let hbHalf = Math.max(3.8, Math.min(8.5, twyW * 0.52));
            let maxHoldDistM = Math.min(15.0, 18.0 * this.metersPerPixel);
            ctx.beginPath();
            for (let i = 0; i < fast.holdingPoints.length; i++) {
                let hp = fast.holdingPoints[i];
                if (hp.distM > maxHoldDistM) continue;
                if (hp.xM < minXm || hp.xM > maxXm || hp.yM < minYm || hp.yM > maxYm) continue;
                let [hx, hy] = mToXY(hp.xM, hp.yM);
                let stx = useHdgUp ? (hp.tx * cosR + hp.ty * sinR) : hp.tx;
                let sty = useHdgUp ? (hp.tx * sinR - hp.ty * cosR) : -hp.ty;
                let snx = -sty, sny = stx;
                ctx.moveTo(hx - snx * hbHalf, hy - sny * hbHalf);
                ctx.lineTo(hx + snx * hbHalf, hy + sny * hbHalf);
            }
            ctx.strokeStyle = pal.holdBar;
            ctx.lineWidth = 2.2;
            ctx.stroke();
        }

        // 5. Neighboring Stands (Authentic Lido AMM Oriented Pentagonal / Triangular-Nose Stand Tags)
        this.standHitboxes = [];
        this.rwyHitboxes = [];
        let gxPin = null, gyPin = null;
        if (apt.lat != null && apt.lon != null) {
            [gxPin, gyPin] = toXY(parseFloat(apt.lat), parseFloat(apt.lon));
        }

        let assignedGate = String(apt.gate || "").replace(/\s+/g, "").toUpperCase();
        let assignedNorm = assignedGate.replace(/^([A-Z]*)0+(\d+)/, "$1$2");
        let assignedDigits = assignedGate.replace(/\D+/g, "");

        let standTermGroups = {};
        let standApronGroups = {};
        let standsAll = fast.standsAll || [];

        for (let i = 0; i < standsAll.length; i++) {
            let st = standsAll[i];
            if (st.xM < minXm || st.xM > maxXm || st.yM < minYm || st.yM > maxYm) continue;
            let [sxG, syG] = mToXY(st.xM, st.yM);
            let visHdgG = useHdgUp ? (st.heading - acHdgS) : st.heading;
            let radG = (visHdgG - 90.0) * Math.PI / 180.0;
            let crG = Math.cos(radG), srG = Math.sin(radG);

            let rawT = st.terminal.trim();
            if (rawT) {
                let tU = rawT.replace(/\s*\([^)]*\)/g, "").trim().toUpperCase();
                if (
                    tU &&
                    tU !== "MAIN APRON" &&
                    tU !== "OTHER" &&
                    tU !== "CARGO APRON" &&
                    tU !== "GENERAL AVIATION" &&
                    !/^ORLY\s*1\s*(?:ET|&|-|\/)\s*2$/i.test(tU) &&
                    tU.indexOf("ZONE ") !== 0
                ) {
                    if (!standTermGroups[tU]) standTermGroups[tU] = [];
                    standTermGroups[tU].push([sxG, syG, crG, srG]);
                }
            }
            let mAp = st.disp.match(/^([A-Z])\d{1,3}[A-Z]?$/);
            if (mAp) {
                let apL = mAp[1];
                if (!standApronGroups[apL]) standApronGroups[apL] = [];
                standApronGroups[apL].push([sxG, syG, crG, srG]);
            }
        }

        // Dynamic LOD: Hide individual neighboring stands when zoomed out in global view (> 1.55 m/px)
        // so only terminal names, main taxiways, runways, and the assigned stand remain visible.
        let drawnStandBoxes = [];
        if (this.metersPerPixel <= 3.2) {
            let latThr = (this.metersPerPixel < 1.2) ? 11.5 : ((this.metersPerPixel <= 2.0) ? 14.5 : 20.0);
            let lonThr = (this.metersPerPixel < 1.2) ? 22.0 : 28.0;

            for (let i = 0; i < standsAll.length; i++) {
                let st = standsAll[i];
                if (st.xM < minXm || st.xM > maxXm || st.yM < minYm || st.yM > maxYm) continue;
                let stNorm = st.clean.replace(/^([A-Z]*)0+(\d+)/, "$1$2");
                if (st.clean === assignedGate || stNorm === assignedNorm || (assignedDigits && st.clean === assignedDigits)) continue;

                let [sx, sy] = mToXY(st.xM, st.yM);
                if (sx < 14 || sx > bw - 14 || sy < 14 || sy > bh - 14) continue;
                if (gxPin !== null && Math.hypot(sx - gxPin, sy - gyPin) < 16) continue;

                let visSHdg = useHdgUp ? (st.heading - acHdgS) : st.heading;
                let sRad = (visSHdg - 90.0) * Math.PI / 180.0;
                let cR = Math.cos(sRad), sR = Math.sin(sRad);
                let pX = -sR, pY = cR;

                let tooClose = false;
                for (let j = 0; j < drawnStandBoxes.length; j++) {
                    let [ox, oy] = drawnStandBoxes[j];
                    let ddx = sx - ox, ddy = sy - oy;
                    let dAlong = Math.abs(ddx * cR + ddy * sR);
                    let dAcross = Math.abs(ddx * pX + ddy * pY);
                    if (dAcross < latThr && dAlong < lonThr) {
                        tooClose = true;
                        break;
                    }
                }
                if (tooClose) continue;
                drawnStandBoxes.push([sx, sy]);

                let [bx0, by0, bx1, by1] = this.drawLidoStandTag(
                    ctx, sx, sy, st.disp, visSHdg,
                    pal.standBg, pal.standStroke, pal.standFg,
                    1.0, 1.6, st.airlines, fast.airlineStyles, pal.twyCenter
                );
                this.standHitboxes.push({
                    x0: bx0 - pad, y0: by0 - pad, x1: bx1 - pad, y1: by1 - pad,
                    ref: st.ref, displayLabel: st.displayLabel || st.disp, airlines: st.airlines, terminal: st.terminal || "", isAssigned: false, stylesMap: fast.airlineStyles
                });
            }
        }

        let uiSc = window.GF_STAND_TAG_SCALE || 1.0;
        // 5b. Draw Terminal / Pier Names & Apron Names (ORLY 1, ORLY 2, ORLY 3, ORLY 4, APRON B, etc.)
        let drawnAreaLabels = [];
        if (this.metersPerPixel <= 6.5) {
            let allTermLabels = termPolyLabels.slice();
            Object.keys(standTermGroups).forEach(tName => {
                let grp = standTermGroups[tName];
                if (grp.length < 2) return;
                let avgX = 0, avgY = 0, avgCr = 0, avgSr = 0;
                for (let i = 0; i < grp.length; i++) {
                    avgX += grp[i][0]; avgY += grp[i][1]; avgCr += grp[i][2]; avgSr += grp[i][3];
                }
                avgX /= grp.length; avgY /= grp.length; avgCr /= grp.length; avgSr /= grp.length;
                let normLen = Math.hypot(avgCr, avgSr) || 1.0;
                let shiftPx = Math.max(24.0, Math.min(52.0, 36.0 / Math.max(0.4, this.metersPerPixel)));
                allTermLabels.push([tName, avgX + (avgCr / normLen) * shiftPx, avgY + (avgSr / normLen) * shiftPx]);
            });

            ctx.font = "bold " + Math.round(10 * uiSc) + "px sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            for (let i = 0; i < allTermLabels.length; i++) {
                let [tLbl, txL, tyL] = allTermLabels[i];
                if (txL < pad + 35 || txL > bw - pad - 35 || tyL < pad + 25 || tyL > bh - pad - 25) continue;
                let dup = false;
                for (let j = 0; j < drawnAreaLabels.length; j++) {
                    if (drawnAreaLabels[j][0] === tLbl || Math.hypot(txL - drawnAreaLabels[j][1], tyL - drawnAreaLabels[j][2]) < 85.0) {
                        dup = true;
                        break;
                    }
                }
                if (dup) continue;
                drawnAreaLabels.push([tLbl, txL, tyL]);
                ctx.fillStyle = "#000000";
                ctx.fillText(tLbl, txL + 1, tyL + 1);
                ctx.fillStyle = pal.termText;
                ctx.fillText(tLbl, txL, tyL);
            }
        }

        if (this.metersPerPixel <= 3.0) {
            Object.keys(standApronGroups).sort().forEach(apLetter => {
                let grp = standApronGroups[apLetter];
                if (grp.length < 2) return;
                let apLbl = "APRON " + apLetter;
                let avgX = 0, avgY = 0, avgCr = 0, avgSr = 0;
                for (let i = 0; i < grp.length; i++) {
                    avgX += grp[i][0]; avgY += grp[i][1]; avgCr += grp[i][2]; avgSr += grp[i][3];
                }
                avgX /= grp.length; avgY /= grp.length; avgCr /= grp.length; avgSr /= grp.length;
                let normLen = Math.hypot(avgCr, avgSr) || 1.0;
                let backPx = Math.max(22.0, Math.min(44.0, 28.0 / Math.max(0.45, this.metersPerPixel)));
                let axL = avgX - (avgCr / normLen) * backPx;
                let ayL = avgY - (avgSr / normLen) * backPx;
                for (let j = 0; j < drawnStandBoxes.length; j++) {
                    if (Math.hypot(axL - drawnStandBoxes[j][0], ayL - drawnStandBoxes[j][1]) < 20.0) {
                        axL -= (avgCr / normLen) * 16.0;
                        ayL -= (avgSr / normLen) * 16.0;
                        break;
                    }
                }
                apronLabelCandidates.push([apLbl, axL, ayL]);
            });

            ctx.font = "bold " + Math.round(8 * uiSc) + "px sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            for (let i = 0; i < apronLabelCandidates.length; i++) {
                let [apLbl, axL, ayL] = apronLabelCandidates[i];
                if (axL < pad + 35 || axL > bw - pad - 35 || ayL < pad + 25 || ayL > bh - pad - 25) continue;
                let dup = false;
                for (let j = 0; j < drawnAreaLabels.length; j++) {
                    if (drawnAreaLabels[j][0] === apLbl || Math.hypot(axL - drawnAreaLabels[j][1], ayL - drawnAreaLabels[j][2]) < 70.0) {
                        dup = true;
                        break;
                    }
                }
                if (dup) continue;
                drawnAreaLabels.push([apLbl, axL, ayL]);
                ctx.fillStyle = "#090D14";
                ctx.fillText(apLbl, axL + 1, ayL + 1);
                ctx.fillStyle = pal.apronText;
                ctx.fillText(apLbl, axL, ayL);
            }
        }

        // 6. Active Taxi Route & Rollout + Directional Arrows
        let tr = apt.taxi_route || {};
        let rolloutPts = tr.rollout_points || [];
        if (rolloutPts.length >= 2) {
            ctx.beginPath();
            for (let i = 0; i < rolloutPts.length; i++) {
                let [x, y] = toXY(rolloutPts[i][0], rolloutPts[i][1]);
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            }
            ctx.setLineDash([8, 6]);
            ctx.strokeStyle = pal.rollout;
            ctx.lineWidth = 3.5;
            ctx.stroke();
            ctx.setLineDash([]);
        }

        let routePts = tr.route_points || [];
        let xyPts = [];
        if (routePts.length >= 2) {
            ctx.beginPath();
            for (let i = 0; i < routePts.length; i++) {
                let [x, y] = toXY(routePts[i][0], routePts[i][1]);
                xyPts.push([x, y]);
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            }
            let rw = Math.max(5.0, Math.min(11.0, 14.0 * invMpp));
            ctx.strokeStyle = pal.routeGlow;
            ctx.lineWidth = rw + 3.5;
            ctx.lineCap = "round";
            ctx.lineJoin = "round";
            ctx.stroke();

            ctx.strokeStyle = pal.routeMain;
            ctx.lineWidth = rw;
            ctx.stroke();

            // Batched Directional Chevrons along Route
            ctx.beginPath();
            let accum = 0.0;
            for (let i = 0; i < xyPts.length - 1; i++) {
                let [x1, y1] = xyPts[i];
                let [x2, y2] = xyPts[i + 1];
                let seg = Math.hypot(x2 - x1, y2 - y1);
                accum += seg;
                if (accum >= 70.0 && seg > 4.0) {
                    accum = 0.0;
                    let mx = (x1 + x2) * 0.5;
                    let my = (y1 + y2) * 0.5;
                    let ang = Math.atan2(y2 - y1, x2 - x1);
                    let sz = 5.8 * uiSc;
                    ctx.moveTo(mx + sz * Math.cos(ang), my + sz * Math.sin(ang));
                    ctx.lineTo(mx + sz * Math.cos(ang + 2.4), my + sz * Math.sin(ang + 2.4));
                    ctx.lineTo(mx + sz * Math.cos(ang - 2.4), my + sz * Math.sin(ang - 2.4));
                    ctx.closePath();
                }
            }
            ctx.fillStyle = pal.routeArrow;
            ctx.fill();
        }

        // 7. Taxiway Labels (Lido AMM bold white designators with dark halo + Route-Directional Selection Highlight)
        if (this.metersPerPixel < 8.5) {
            ctx.font = "bold " + Math.round(8.5 * uiSc) + "px sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            let hBox = Math.round(6 * uiSc);
            let customViaList = Array.isArray(apt.atc_taxi_via)
                ? apt.atc_taxi_via.map(x => String(x).replace(/[\s_\-]+/g, "").toUpperCase())
                : [];
            let isCustomTwyMode = Boolean(apt.custom_taxi_mode);
            let visTwyBadges = [];
            for (let i = 0; i < fast.twyLabels.length; i++) {
                let lbl = fast.twyLabels[i];
                let [mx, my] = mToXY(lbl.xM, lbl.yM);
                if (mx < 16 || mx > bw - 16 || my < 16 || my > bh - 16) continue;
                let refNorm = String(lbl.ref || "").replace(/[\s_\-]+/g, "").toUpperCase();
                visTwyBadges.push({ lbl: lbl, mx: mx, my: my, refNorm: refNorm });
            }

            let distToRoutePx = (px, py) => {
                if (xyPts.length < 2) return 0.0;
                let bestD = Infinity;
                for (let s = 0; s < xyPts.length - 1; s++) {
                    let [x1, y1] = xyPts[s];
                    let [x2, y2] = xyPts[s + 1];
                    let dx = x2 - x1, dy = y2 - y1;
                    let lSq = dx * dx + dy * dy;
                    let dS;
                    if (lSq <= 1e-6) {
                        dS = Math.hypot(px - x1, py - y1);
                    } else {
                        let tProj = Math.max(0.0, Math.min(1.0, ((px - x1) * dx + (py - y1) * dy) / lSq));
                        dS = Math.hypot(px - (x1 + tProj * dx), py - (y1 + tProj * dy));
                    }
                    if (dS < bestD) bestD = dS;
                }
                return bestD;
            };

            let selectedBadgeSet = {};
            let unusedBadgeSet = {};
            let unusedViaNorms = {};
            if (isCustomTwyMode && Array.isArray(tr.unused_via)) {
                let unusedIdxMapC = {};
                (Array.isArray(tr.unused_via_indices) ? tr.unused_via_indices : []).forEach(uIdx => {
                    unusedIdxMapC[Number(uIdx)] = true;
                });
                let usedNormsC = {};
                customViaList.forEach((cn, idxC) => {
                    if (!unusedIdxMapC[idxC]) usedNormsC[cn] = true;
                });
                tr.unused_via.forEach(uRef => {
                    let uN = String(uRef || "").replace(/[\s_\-]+/g, "").toUpperCase();
                    if (uN && !usedNormsC[uN]) unusedViaNorms[uN] = true;
                });
            }
            if (isCustomTwyMode && customViaList.length > 0) {
                let uniqReq = Array.from(new Set(customViaList));
                for (let rIdx = 0; rIdx < uniqReq.length; rIdx++) {
                    let reqN = uniqReq[rIdx];
                    let isUnusedRef = Boolean(unusedViaNorms[reqN]);
                    let cands = [];
                    for (let bIdx = 0; bIdx < visTwyBadges.length; bIdx++) {
                        let bItem = visTwyBadges[bIdx];
                        if (bItem.refNorm === reqN) {
                            cands.push({ idx: bIdx, d: distToRoutePx(bItem.mx, bItem.my) });
                        }
                    }
                    if (cands.length === 0) continue;
                    let onRoute = cands.filter(c => c.d <= 13.0 * uiSc);
                    if (onRoute.length > 0 && !isUnusedRef) {
                        onRoute.forEach(c => { selectedBadgeSet[c.idx] = true; });
                    } else {
                        cands.sort((a, b) => a.d - b.d);
                        selectedBadgeSet[cands[0].idx] = true;
                        if (isUnusedRef) unusedBadgeSet[cands[0].idx] = true;
                    }
                }
            }

            for (let bIdx = 0; bIdx < visTwyBadges.length; bIdx++) {
                let bItem = visTwyBadges[bIdx];
                let lbl = bItem.lbl;
                let mx = bItem.mx, my = bItem.my;
                let rw = Math.round(lbl.halfW * uiSc);
                let isSelTwy = Boolean(selectedBadgeSet[bIdx]);
                let isUnusedTwy = Boolean(unusedBadgeSet[bIdx]);
                if (isSelTwy && isUnusedTwy) {
                    ctx.fillStyle = "#B45309";
                    ctx.fillRect(mx - rw - 1, my - hBox - 1, (rw + 1) * 2, (hBox + 1) * 2);
                    ctx.fillStyle = "#FEF3C7";
                } else if (isSelTwy) {
                    ctx.fillStyle = "#10B981";
                    ctx.fillRect(mx - rw - 1, my - hBox - 1, (rw + 1) * 2, (hBox + 1) * 2);
                    ctx.strokeStyle = "#A7F3D0";
                    ctx.lineWidth = 1.3;
                    ctx.strokeRect(mx - rw - 1, my - hBox - 1, (rw + 1) * 2, (hBox + 1) * 2);
                    ctx.fillStyle = "#FFFFFF";
                } else {
                    ctx.fillStyle = pal.twyLabelBg;
                    ctx.fillRect(mx - rw, my - hBox, rw * 2, hBox * 2);
                    ctx.fillStyle = pal.twyLabelFg;
                }
                ctx.fillText(lbl.ref, mx, my);
                this.twyHitboxes.push({
                    x0: mx - rw - pad, y0: my - hBox - pad,
                    x1: mx + rw - pad, y1: my + hBox - pad,
                    ref: lbl.ref
                });
            }
        }

        // 7b. Interactive Circular Runway Badges (Viewport-Clamped Lido AMM Cyan-Ringed Circles)
        let clipSegRect = (x0, y0, x1, y1, xmin, ymin, xmax, ymax) => {
            let dx = x1 - x0, dy = y1 - y0;
            let t0 = 0.0, t1 = 1.0;
            let pq = [[-dx, x0 - xmin], [dx, xmax - x0], [-dy, y0 - ymin], [dy, ymax - y0]];
            for (let qIdx = 0; qIdx < 4; qIdx++) {
                let p = pq[qIdx][0], q = pq[qIdx][1];
                if (Math.abs(p) < 1e-9) {
                    if (q < 0.0) return null;
                } else {
                    let r = q / p;
                    if (p < 0.0) {
                        if (r > t1) return null;
                        if (r > t0) t0 = r;
                    } else {
                        if (r < t0) return null;
                        if (r < t1) t1 = r;
                    }
                }
            }
            return t0 <= t1 ? [t0, t1] : null;
        };

        let insetPx = Math.round(26 * uiSc);
        let rBx0 = pad + insetPx, rBx1 = Math.max(rBx0 + 1, pad + w - insetPx);
        let rBy0 = pad + insetPx, rBy1 = Math.max(rBy0 + 1, pad + h - insetPx);
        let minSepPx = 42.0 * uiSc;

        for (let i = 0; i < fast.runways.length; i++) {
            let rwy = fast.runways[i];
            let pts = rwy.mPts;
            let endKeys = Object.keys(rwy.ends || {});
            if (!pts || pts.length < 2 || endKeys.length === 0) continue;

            let p0M = pts[0], p1M = pts[pts.length - 1];
            let [x0, y0] = mToXY(p0M[0], p0M[1]);
            let [x1, y1] = mToXY(p1M[0], p1M[1]);
            let visClip = clipSegRect(x0, y0, x1, y1, pad - 12, pad - 12, pad + w + 12, pad + h + 12);
            if (!visClip) continue;

            let dx = x1 - x0, dy = y1 - y0;
            let safeClip = clipSegRect(x0, y0, x1, y1, rBx0, rBy0, rBx1, rBy1);
            let t0, t1, ps, pe;
            if (safeClip) {
                t0 = safeClip[0];
                t1 = safeClip[1];
                if (h > 96) {
                    let px0T = x0 + t0 * dx, py0T = y0 + t0 * dy;
                    let px1T = x0 + t1 * dx, py1T = y0 + t1 * dy;
                    let inLeg0 = (px0T > pad + w - 236 && py0T > pad + h - 44);
                    let inLeg1 = (px1T > pad + w - 236 && py1T > pad + h - 44);
                    if (inLeg0 || inLeg1) {
                        let altClip = clipSegRect(x0, y0, x1, y1, rBx0, rBy0, rBx1, pad + h - 46);
                        if (altClip) {
                            if (inLeg0) t0 = altClip[0];
                            if (inLeg1) t1 = altClip[1];
                            if (t0 > t1) { t0 = safeClip[0]; t1 = safeClip[1]; }
                        }
                    }
                }
                ps = [x0 + t0 * dx, y0 + t0 * dy];
                pe = [x0 + t1 * dx, y0 + t1 * dy];
            } else {
                let tm = 0.5 * (visClip[0] + visClip[1]);
                let pm = [
                    Math.max(rBx0, Math.min(rBx1, x0 + tm * dx)),
                    Math.max(rBy0, Math.min(rBy1, y0 + tm * dy))
                ];
                t0 = tm; t1 = tm; ps = pm; pe = pm;
            }

            let startSlot = null, endSlot = null;
            for (let k = 0; k < endKeys.length; k++) {
                let endId = endKeys[k];
                let eInfo = rwy.ends[endId];
                let d0 = Math.pow(eInfo.xM - p0M[0], 2) + Math.pow(eInfo.yM - p0M[1], 2);
                let d1 = Math.pow(eInfo.xM - p1M[0], 2) + Math.pow(eInfo.yM - p1M[1], 2);
                let slotObj = { endId: endId, isActive: (endId === activeRwy), heading: eInfo.heading || 0.0 };
                if (d0 <= d1) {
                    if (!startSlot) startSlot = slotObj;
                    else if (!endSlot) endSlot = slotObj;
                } else {
                    if (!endSlot) endSlot = slotObj;
                    else if (!startSlot) startSlot = slotObj;
                }
            }

            if (startSlot && endSlot) {
                let sepPx = Math.hypot(pe[0] - ps[0], pe[1] - ps[1]);
                if (sepPx < minSepPx) {
                    let mxS = 0.5 * (ps[0] + pe[0]), myS = 0.5 * (ps[1] + pe[1]);
                    if (t0 <= 1e-4 && t1 >= 1.0 - 1e-4) {
                        let segL = Math.hypot(dx, dy);
                        let uxS = segL > 1e-3 ? dx / segL : 1.0;
                        let uyS = segL > 1e-3 ? dy / segL : 0.0;
                        let halfSep = 20.0 * uiSc;
                        ps = [Math.max(rBx0, Math.min(rBx1, mxS - uxS * halfSep)), Math.max(rBy0, Math.min(rBy1, myS - uyS * halfSep))];
                        pe = [Math.max(rBx0, Math.min(rBx1, mxS + uxS * halfSep)), Math.max(rBy0, Math.min(rBy1, myS + uyS * halfSep))];
                        rwyThresholdBadges.push({ ex: ps[0], ey: ps[1], endId: startSlot.endId, isActive: startSlot.isActive, heading: startSlot.heading });
                        rwyThresholdBadges.push({ ex: pe[0], ey: pe[1], endId: endSlot.endId, isActive: endSlot.isActive, heading: endSlot.heading });
                    } else {
                        let chosen = (startSlot.isActive || (!endSlot.isActive && t0 <= (1.0 - t1))) ? startSlot : endSlot;
                        rwyThresholdBadges.push({ ex: mxS, ey: myS, endId: chosen.endId, isActive: chosen.isActive, heading: chosen.heading });
                    }
                } else {
                    rwyThresholdBadges.push({ ex: ps[0], ey: ps[1], endId: startSlot.endId, isActive: startSlot.isActive, heading: startSlot.heading });
                    rwyThresholdBadges.push({ ex: pe[0], ey: pe[1], endId: endSlot.endId, isActive: endSlot.isActive, heading: endSlot.heading });
                }
            } else if (startSlot) {
                rwyThresholdBadges.push({ ex: ps[0], ey: ps[1], endId: startSlot.endId, isActive: startSlot.isActive, heading: startSlot.heading });
            } else if (endSlot) {
                rwyThresholdBadges.push({ ex: pe[0], ey: pe[1], endId: endSlot.endId, isActive: endSlot.isActive, heading: endSlot.heading });
            }
        }

        for (let i = 0; i < rwyThresholdBadges.length; i++) {
            let b = rwyThresholdBadges[i];
            let ex = b.ex, ey = b.ey;
            let radC = Math.round((b.isActive ? 19 : 17) * uiSc);
            let fillC = b.isActive ? cam.s1 : pal.rwyCircleFill;
            let ringC = pal.rwyCircleRing;

            if (b.isActive) {
                ctx.beginPath();
                ctx.arc(ex, ey, radC + 3.5, 0, Math.PI * 2);
                ctx.strokeStyle = ringC;
                ctx.lineWidth = 1.0;
                ctx.stroke();
            }

            ctx.beginPath();
            ctx.arc(ex, ey, radC, 0, Math.PI * 2);
            ctx.fillStyle = fillC;
            ctx.fill();
            ctx.strokeStyle = ringC;
            ctx.lineWidth = 1.35;
            ctx.stroke();

            let visRHdg = useHdgUp ? (b.heading - acHdgS) : b.heading;
            let rRad = (visRHdg - 90.0) * Math.PI / 180.0;
            let txtRad = Math.atan2(Math.sin(rRad), Math.cos(rRad));
            if (txtRad > Math.PI * 0.5) txtRad -= Math.PI;
            else if (txtRad < -Math.PI * 0.5) txtRad += Math.PI;

            ctx.save();
            ctx.translate(ex, ey);
            ctx.rotate(txtRad);
            ctx.font = "bold " + Math.round(11.5 * uiSc) + "px sans-serif";
            ctx.fillStyle = "#FFFFFF";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(String(b.endId), 0, 0);
            ctx.restore();

            this.rwyHitboxes.push({
                x0: ex - radC - pad, y0: ey - radC - pad,
                x1: ex + radC - pad, y1: ey + radC - pad,
                endId: b.endId, isActive: b.isActive
            });
        }

        // 8. Assigned Gate Marker (Highlighted Lido AMM Directional Stand Tag + Airline Icon in front of tip)
        if (gxPin !== null && gyPin !== null) {
            let gateLbl = String(apt.gate_display || apt.gate || "GATE");
            let gateActionRef = String(apt.msfs_stand || apt.gate || "GATE");
            let gDisp = (gateLbl.indexOf("(") !== -1)
                ? gateLbl
                : (gateLbl.replace(/^(?:STAND|GATE|PARKING|RAMP|DOCK)\s*/i, "").replace(/\s+/g, "").toUpperCase() || gateLbl);
            let gHdg = apt.heading;
            let heroAl = String(apt.airline_code || "").trim().toUpperCase();
            if (!heroAl && this.currentData && this.currentData.airline) {
                let rawAl = String(this.currentData.airline);
                heroAl = rawAl.indexOf("-") !== -1 ? rawAl.split("-")[0].trim().toUpperCase() : rawAl.trim().toUpperCase().slice(0, 3);
            }
            let heroAls = (heroAl && heroAl !== "AIR" && heroAl !== "ANY") ? [heroAl] : [];
            let heroTerm = String(apt.terminal || "");

            for (let i = 0; i < standsAll.length; i++) {
                let st = standsAll[i];
                let stNorm = st.clean.replace(/^([A-Z]*)0+(\d+)/, "$1$2");
                if (st.clean === assignedGate || stNorm === assignedNorm || (assignedDigits && st.clean === assignedDigits)) {
                    if (gHdg == null && st.heading != null) gHdg = st.heading;
                    if (!heroTerm && st.terminal) heroTerm = st.terminal;
                    (st.airlines || []).forEach(a => {
                        let au = String(a).toUpperCase();
                        if (au && heroAls.indexOf(au) === -1) heroAls.push(au);
                    });
                    break;
                }
            }

            let visGHdg = (gHdg != null) ? (useHdgUp ? (parseFloat(gHdg) - acHdgS) : parseFloat(gHdg)) : 0.0;
            let [gx0, gy0, gx1, gy1] = this.drawLidoStandTag(
                ctx, gxPin, gyPin, gDisp, visGHdg,
                cam.s1, "#FFFFFF", "#FFFFFF",
                1.22, 2.4, heroAls, fast.airlineStyles, pal.twyCenter
            );
            this.standHitboxes.push({
                x0: gx0 - pad, y0: gy0 - pad, x1: gx1 - pad, y1: gy1 - pad,
                ref: gateActionRef, displayLabel: gateLbl, airlines: heroAls, terminal: heroTerm, isAssigned: true, stylesMap: fast.airlineStyles
            });
        }

        // 9. Live SimConnect User Aircraft Icon (only on ground)
        if (!isAirborne && uAc && uAc.connected && uAc.lat != null && uAc.lon != null) {
            let [ax, ay] = toXY(uAc.lat, uAc.lon);
            ctx.save();
            ctx.beginPath();
            ctx.arc(ax, ay, Math.round(18 * uiSc), 0, Math.PI * 2);
            ctx.setLineDash([4, 3]);
            ctx.strokeStyle = "#38BDF8";
            ctx.lineWidth = 2 * uiSc;
            ctx.stroke();
            ctx.setLineDash([]);

            ctx.translate(ax, ay);
            let visHdg = useHdgUp ? 0.0 : (uAc.heading || 0);
            ctx.rotate((visHdg * Math.PI) / 180.0);
            ctx.scale(uiSc, uiSc);
            ctx.beginPath();
            ctx.moveTo(0, -14);
            ctx.lineTo(3, -4);
            ctx.lineTo(13, 2);
            ctx.lineTo(13, 5);
            ctx.lineTo(3, 3);
            ctx.lineTo(2, 11);
            ctx.lineTo(6, 13);
            ctx.lineTo(6, 14);
            ctx.lineTo(0, 13);
            ctx.lineTo(-6, 14);
            ctx.lineTo(-6, 13);
            ctx.lineTo(-2, 11);
            ctx.lineTo(-3, 3);
            ctx.lineTo(-13, 5);
            ctx.lineTo(-13, 2);
            ctx.lineTo(-3, -4);
            ctx.closePath();
            ctx.fillStyle = "#38BDF8";
            ctx.fill();
            ctx.restore();
        }
    }
}

window.customElements.define("gsx-gatefinder-panel", GSXGateFinderPanel);
if (typeof checkAutoload === "function") {
    checkAutoload();
}
