"""
ui.py - 1:1 SimBrief Saved Airframe GUI for Windows (CustomTkinter)
===================================================================
Replicates the exact 2-column, 6-card layout and field order of SimBrief's
"Saved Airframes" editor in 100% English:
- Left Column  : Airframe Info, Airframe Equipment, Airframe Text Entries
- Right Column : Airframe Weights, Airframe Fuel Planning, Airframe Performance
Every field box supports 1-click Copy-to-Clipboard with visual green feedback,
plus direct in-place editing & SQLite persistence via "Save Airframe".
"""

from __future__ import annotations
import os
import json
import subprocess
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import List, Optional, Dict, Tuple
import customtkinter as ctk

from scanner import MSFS2024FleetScanner, detect_msfs_package_directories
from database import AirframeDatabase, SimBriefAirframeProfile, get_resource_path

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# Dark Avionics + SimBrief Card Theme Colors
BG_MAIN = "#0B0F19"
BG_PANEL = "#111827"
BG_SB_CANVAS = "#161F30"
BG_SB_CARD = "#1E293B"
BG_SB_FIELD = "#0F172A"
BG_SB_DISABLED = "#172033"
SB_GREEN_BANNER = "#15803D"
SB_GREEN_FLASH = "#10B981"
ACCENT_BLUE = "#0284C7"
ACCENT_CYAN = "#38BDF8"
TEXT_PRIMARY = "#F8FAFC"
TEXT_LABEL = "#CBD5E1"
TEXT_MUTED = "#94A3B8"
BORDER_CARD = "#334155"
BORDER_FIELD = "#475569"


class EditAirframeDialog(ctk.CTkToplevel):
    """Modal dialog to create a new airframe or edit an existing airframe in SQLite."""

    def __init__(
        self,
        parent: "AirframeStudioApp",
        profile: Optional[SimBriefAirframeProfile] = None,
        is_new: bool = False,
    ):
        super().__init__(parent)
        self.parent_app = parent
        self.profile = profile
        self.is_new = is_new

        if is_new or profile is None:
            self.title("New Airframe — Airframe Profile Studio")
        else:
            self.title(f"Edit Airframe — {profile.registration} ({profile.icao_type})")

        self.geometry("640x710")
        self.configure(fg_color=BG_PANEL)
        self.transient(parent)
        self.grab_set()

        icon_p = get_resource_path("icon.ico")
        if os.path.isfile(icon_p):
            try:
                self.after(200, lambda: self.iconbitmap(icon_p))
            except Exception:
                pass

        self.entries: Dict[str, ctk.CTkEntry] = {}
        self._build_form()

    def _build_form(self) -> None:
        p = self.profile
        title_str = (
            "➕  Create New Airframe Profile in SQLite"
            if self.is_new or p is None
            else f"✏️  Edit Airframe Operational Data: {p.airline_name} • {p.registration}"
        )
        header = ctk.CTkLabel(
            self,
            text=title_str,
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=ACCENT_CYAN,
        )
        header.pack(padx=20, pady=(16, 10), anchor="w")

        scroll = ctk.CTkScrollableFrame(self, fg_color=BG_SB_CARD, corner_radius=8)
        scroll.pack(fill="both", expand=True, padx=20, pady=6)
        scroll.grid_columnconfigure(1, weight=1)

        fields = [
            ("registration", "Civil Registration (Tail Number):", p.registration if p and not self.is_new else "F-HXXX"),
            ("airline_icao", "Airline ICAO Code (3-letter):", p.airline_icao if p else "AFR"),
            ("icao_type", "ICAO Aircraft Code:", p.icao_type if p else "A320"),
            ("fin_number", "Fin Number (Fleet Number):", p.fin_number if p and not self.is_new else "301"),
            ("selcal_code", "SELCAL Code (4 letters):", p.selcal_compact if p and not self.is_new else "ABCD"),
            ("hex_code", "Mode-S HEX Code (24-bit):", p.hex_code if p and not self.is_new else "399100"),
            ("msn", "Manufacturer Serial Number (MSN):", p.msn if p and not self.is_new else "6000"),
            ("engine_type", "Engine Type:", p.engine_type if p else "CFM56-5B4/P"),
            ("fuel_factor", "Fuel Factor (e.g. P02, P00, M01):", p.fuel_factor if p else "P01"),
            ("cabin_layout_code", "Cabin LOPA Code (e.g. C12Y162):", p.cabin_layout_code if p else "C12Y162"),
            ("max_pax", "Max Passengers:", str(p.max_pax if p else 174)),
            ("oew_kg", "Empty Weight - OEW [KG]:", str(p.oew_kg if p else 42600)),
            ("mzfw_kg", "Max Zero Fuel Weight - MZFW [KG]:", str(p.mzfw_kg if p else 62500)),
            ("mtow_kg", "Max Takeoff Weight - MTOW [KG]:", str(p.mtow_kg if p else 77000)),
            ("mlw_kg", "Max Landing Weight - MLW [KG]:", str(p.mlw_kg if p else 66000)),
            ("comment", "Comments / Airframe Notes:", p.airframe_name_comment if p and not self.is_new else ""),
        ]

        for row_idx, (key, label_txt, val) in enumerate(fields):
            lbl = ctk.CTkLabel(
                scroll,
                text=label_txt,
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=TEXT_PRIMARY,
            )
            lbl.grid(row=row_idx, column=0, padx=(12, 10), pady=5, sticky="w")

            ent = ctk.CTkEntry(
                scroll,
                fg_color=BG_SB_FIELD,
                border_color=BORDER_FIELD,
                text_color=TEXT_PRIMARY,
                height=30,
            )
            ent.insert(0, str(val))
            ent.grid(row=row_idx, column=1, padx=(0, 12), pady=5, sticky="ew")
            self.entries[key] = ent

        btn_bar = ctk.CTkFrame(self, fg_color="transparent")
        btn_bar.pack(fill="x", padx=20, pady=(10, 16))

        cancel_btn = ctk.CTkButton(
            btn_bar,
            text="Cancel",
            fg_color="#374151",
            hover_color="#4B5563",
            width=120,
            command=self.destroy,
        )
        cancel_btn.pack(side="right", padx=(8, 0))

        save_btn = ctk.CTkButton(
            btn_bar,
            text="💾 Save Airframe",
            fg_color=SB_GREEN_BANNER,
            hover_color="#166534",
            font=ctk.CTkFont(size=13, weight="bold"),
            width=190,
            command=self._on_save,
        )
        save_btn.pack(side="right")

    def _on_save(self) -> None:
        try:
            new_reg = self.entries["registration"].get().strip().upper()
            orig_reg = new_reg if (self.is_new or self.profile is None) else self.profile.registration

            self.parent_app.db.update_airframe_profile(
                original_registration=orig_reg,
                new_registration=new_reg,
                fin_number=self.entries["fin_number"].get(),
                selcal_code=self.entries["selcal_code"].get(),
                hex_code=self.entries["hex_code"].get(),
                msn=self.entries["msn"].get(),
                engine_type=self.entries["engine_type"].get(),
                fuel_factor=self.entries["fuel_factor"].get(),
                cabin_layout_code=self.entries["cabin_layout_code"].get(),
                max_pax=int(self.entries["max_pax"].get().strip()),
                oew_kg=int(self.entries["oew_kg"].get().strip()),
                mzfw_kg=int(self.entries["mzfw_kg"].get().strip()),
                mtow_kg=int(self.entries["mtow_kg"].get().strip()),
                mlw_kg=int(self.entries["mlw_kg"].get().strip()),
                comment=self.entries["comment"].get(),
                airline_icao=self.entries["airline_icao"].get(),
                icao_type=self.entries["icao_type"].get(),
            )
            meta = self.parent_app.db.get_distinct_airlines_and_types()
            self.parent_app.airline_combo.configure(values=["ALL"] + meta["airlines"])
            self.parent_app.type_combo.configure(values=["ALL"] + meta["types"])
            self.parent_app.refresh_table(select_registration=new_reg)
            self.parent_app.set_banner_message(
                f"ⓘ Airframe {new_reg} saved to SQLite database.", is_highlight=True
            )
            self.destroy()
        except ValueError as exc:
            messagebox.showerror("Validation Error", f"Please verify numeric weight/passenger fields:\n{exc}", parent=self)


class AirframeStudioApp(ctk.CTk):
    """Main Window of Airframe Profile Studio (MSFS 2024 / SimBrief 1:1 Layout)."""

    def __init__(self, db: AirframeDatabase):
        super().__init__()
        self.db = db
        self.scan_dirs: List[str] = detect_msfs_package_directories()
        self.profiles: List[SimBriefAirframeProfile] = []
        self.selected_profile: Optional[SimBriefAirframeProfile] = None

        # Stores StringVars and CTkEntry widgets keyed by SimBrief field ID
        self.sb_vars: Dict[str, tk.StringVar] = {}
        self.sb_entries: Dict[str, ctk.CTkEntry] = {}
        self.sb_labels: Dict[str, str] = {}
        self.sort_reverse: Dict[str, bool] = {}

        self.title("Airframe Profile Studio — MSFS 2024 & SimBrief 1:1 Saved Airframe Manager")
        self.geometry("1680x940")
        self.minsize(1360, 780)
        self.configure(fg_color=BG_MAIN)

        icon_path = get_resource_path("icon.ico")
        if os.path.isfile(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        self._configure_treeview_style()
        self._build_top_bar()
        self._build_filter_bar()
        self._build_main_split_view()
        self._build_status_bar()

        # Run initial MSFS 2024 scan automatically on startup
        self.after(150, self.run_msfs_scan)

    def _configure_treeview_style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Fleet.Treeview",
            background=BG_PANEL,
            foreground=TEXT_PRIMARY,
            fieldbackground=BG_PANEL,
            rowheight=29,
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Fleet.Treeview.Heading",
            background=BG_SB_CARD,
            foreground=ACCENT_CYAN,
            borderwidth=1,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Fleet.Treeview",
            background=[("selected", ACCENT_BLUE)],
            foreground=[("selected", "#FFFFFF")],
        )

    # ------------------------------------------------------------------------
    # TOP COMMAND & FILTER BARS
    # ------------------------------------------------------------------------

    def _build_top_bar(self) -> None:
        top_frame = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=8, border_width=1, border_color=BORDER_CARD)
        top_frame.pack(fill="x", padx=12, pady=(10, 4))

        title_box = ctk.CTkFrame(top_frame, fg_color="transparent")
        title_box.pack(side="left", padx=14, pady=8)

        ctk.CTkLabel(
            title_box,
            text="✈️  AIRFRAME PROFILE STUDIO  —  MSFS 2024 / SIMBRIEF 1:1",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_box,
            text="MSFS 2024 Local Fleet Scanner (aircraft.cfg & livery.cfg) • SQLite Airline SOPs, Cabin LOPA, FIN & SELCAL • Exact 1:1 SimBrief Saved Airframe Layout",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
        ).pack(anchor="w")

        btn_scan = ctk.CTkButton(
            top_frame,
            text="🔄 Scan MSFS 2024 Fleet",
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=ACCENT_BLUE,
            hover_color="#0369A1",
            height=34,
            width=195,
            command=self.run_msfs_scan,
        )
        btn_scan.pack(side="right", padx=(6, 12), pady=8)

        btn_add_dir = ctk.CTkButton(
            top_frame,
            text="📁 Community Folder...",
            font=ctk.CTkFont(size=12),
            fg_color=BG_SB_CARD,
            hover_color="#334155",
            border_width=1,
            border_color=BORDER_CARD,
            height=34,
            width=165,
            command=self.choose_custom_directory,
        )
        btn_add_dir.pack(side="right", padx=4, pady=8)

        btn_new = ctk.CTkButton(
            top_frame,
            text="➕ New Airframe",
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=SB_GREEN_BANNER,
            hover_color="#166534",
            height=34,
            width=140,
            command=self.open_new_modal,
        )
        btn_new.pack(side="right", padx=4, pady=8)

    def _build_filter_bar(self) -> None:
        filter_frame = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=8, border_width=1, border_color=BORDER_CARD)
        filter_frame.pack(fill="x", padx=12, pady=3)

        ctk.CTkLabel(filter_frame, text="🔍 Search:", font=ctk.CTkFont(size=12, weight="bold")).pack(
            side="left", padx=(12, 6), pady=6
        )
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_table())
        search_entry = ctk.CTkEntry(
            filter_frame,
            textvariable=self.search_var,
            placeholder_text="Registration (F-GKXS), SELCAL (BJGQ), FIN, Airline...",
            width=260,
            height=28,
            fg_color=BG_SB_FIELD,
            border_color=BORDER_FIELD,
        )
        search_entry.pack(side="left", padx=(0, 12), pady=6)

        ctk.CTkLabel(filter_frame, text="Airline:", font=ctk.CTkFont(size=12, weight="bold")).pack(
            side="left", padx=(4, 6), pady=6
        )
        self.airline_filter_var = tk.StringVar(value="ALL")
        self.airline_combo = ctk.CTkOptionMenu(
            filter_frame,
            variable=self.airline_filter_var,
            values=["ALL"],
            width=105,
            height=28,
            fg_color=BG_SB_CARD,
            button_color=ACCENT_BLUE,
            command=lambda _: self.refresh_table(),
        )
        self.airline_combo.pack(side="left", padx=(0, 12), pady=6)

        ctk.CTkLabel(filter_frame, text="ICAO Type:", font=ctk.CTkFont(size=12, weight="bold")).pack(
            side="left", padx=(4, 6), pady=6
        )
        self.type_filter_var = tk.StringVar(value="ALL")
        self.type_combo = ctk.CTkOptionMenu(
            filter_frame,
            variable=self.type_filter_var,
            values=["ALL"],
            width=100,
            height=28,
            fg_color=BG_SB_CARD,
            button_color=ACCENT_BLUE,
            command=lambda _: self.refresh_table(),
        )
        self.type_combo.pack(side="left", padx=(0, 12), pady=6)

        self.installed_only_var = tk.BooleanVar(value=True)
        chk_installed = ctk.CTkSwitch(
            filter_frame,
            text="Installed in MSFS 2024 Only",
            variable=self.installed_only_var,
            progress_color=SB_GREEN_FLASH,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.refresh_table,
        )
        chk_installed.pack(side="left", padx=8, pady=6)

        self.fleet_counter_lbl = ctk.CTkLabel(
            filter_frame,
            text="0 airframes",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=ACCENT_CYAN,
        )
        self.fleet_counter_lbl.pack(side="right", padx=14, pady=6)

    # ------------------------------------------------------------------------
    # MAIN SPLIT VIEW: LEFT FLEET TABLE + RIGHT 1:1 SIMBRIEF 6-CARD LAYOUT
    # ------------------------------------------------------------------------

    def _build_main_split_view(self) -> None:
        main_split = ctk.CTkFrame(self, fg_color="transparent")
        main_split.pack(fill="both", expand=True, padx=12, pady=4)
        main_split.grid_columnconfigure(0, weight=36)
        main_split.grid_columnconfigure(1, weight=64)
        main_split.grid_rowconfigure(0, weight=1)

        # ====================================================================
        # LEFT PANEL: DETECTED MSFS 2024 FLEET TABLE
        # ====================================================================
        left_card = ctk.CTkFrame(main_split, fg_color=BG_PANEL, corner_radius=8, border_width=1, border_color=BORDER_CARD)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        left_header = ctk.CTkFrame(left_card, fg_color="transparent")
        left_header.pack(fill="x", padx=10, pady=(8, 4))
        ctk.CTkLabel(
            left_header,
            text="📋 DETECTED MSFS 2024 FLEET (CLICK HEADER TO SORT)",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=ACCENT_CYAN,
        ).pack(side="left")

        tree_container = ctk.CTkFrame(left_card, fg_color=BG_PANEL)
        tree_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        columns = ("reg", "fin", "airline", "type", "engine", "cabin", "selcal")
        self.tree = ttk.Treeview(
            tree_container,
            columns=columns,
            show="headings",
            style="Fleet.Treeview",
            selectmode="browse",
        )

        col_specs = [
            ("reg", "Reg.", 74, "center"),
            ("fin", "FIN", 46, "center"),
            ("airline", "Airline", 130, "w"),
            ("type", "ICAO", 52, "center"),
            ("engine", "Engine Type", 112, "w"),
            ("cabin", "Cabin (Pax)", 98, "center"),
            ("selcal", "SELCAL", 64, "center"),
        ]
        for col_id, heading, width, anchor in col_specs:
            self.tree.heading(col_id, text=heading, command=lambda c=col_id: self._sort_tree_column(c))
            self.tree.column(col_id, width=width, anchor=anchor, stretch=(col_id in ("airline", "engine")))

        vsb = ttk.Scrollbar(tree_container, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda _e: self.open_edit_modal())

        # ====================================================================
        # RIGHT PANEL: EXACT 1:1 SIMBRIEF SAVED AIRFRAME VIEW
        # ====================================================================
        right_card = ctk.CTkFrame(main_split, fg_color=BG_SB_CANVAS, corner_radius=8, border_width=1, border_color=BORDER_CARD)
        right_card.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        # 1. SimBrief Top Action Toolbar (Save Airframe | Share/Open in SimBrief | Copy Airframe | Undo Changes | Edit Modal | MSFS Folder)
        sb_toolbar = ctk.CTkFrame(right_card, fg_color=BG_PANEL, corner_radius=6, border_width=1, border_color=BORDER_CARD)
        sb_toolbar.pack(fill="x", padx=10, pady=(8, 6))

        toolbar_buttons = [
            ("💾 Save Airframe", self.save_inline_changes, SB_GREEN_BANNER, "#166534"),
            ("🌐 Open in SimBrief", self.open_in_simbrief_web, ACCENT_BLUE, "#0369A1"),
            ("📋 Copy Airframe", self.copy_full_summary_to_clipboard, BG_SB_CARD, "#334155"),
            ("↩ Undo Changes", self.undo_inline_changes, BG_SB_CARD, "#334155"),
            ("✏️ Full Editor", self.open_edit_modal, BG_SB_CARD, "#334155"),
            ("📂 MSFS Folder", self.open_livery_folder, BG_SB_CARD, "#334155"),
            ("📤 Export JSON", self.export_selected_json, BG_SB_CARD, "#334155"),
        ]
        for btn_txt, btn_cmd, fg_c, hov_c in toolbar_buttons:
            b = ctk.CTkButton(
                sb_toolbar,
                text=btn_txt,
                fg_color=fg_c,
                hover_color=hov_c,
                font=ctk.CTkFont(size=11, weight="bold"),
                height=28,
                width=124,
                command=btn_cmd,
            )
            b.pack(side="left", padx=4, pady=5)

        # 2. SimBrief Green Notification Banner
        self.sb_banner_frame = ctk.CTkFrame(right_card, fg_color=SB_GREEN_BANNER, corner_radius=6)
        self.sb_banner_frame.pack(fill="x", padx=10, pady=(0, 6))

        self.sb_banner_lbl = ctk.CTkLabel(
            self.sb_banner_frame,
            text="ⓘ Click any field box below to copy its value to the clipboard — or edit values and click 'Save Airframe'",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#FFFFFF",
            anchor="w",
        )
        self.sb_banner_lbl.pack(side="left", padx=12, pady=5)

        self.sb_internal_id_lbl = ctk.CTkLabel(
            self.sb_banner_frame,
            text="",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color="#DCFCE7",
            anchor="e",
        )
        self.sb_internal_id_lbl.pack(side="right", padx=12, pady=5)

        # 3. Scrollable 2-Column Canvas containing the 6 SimBrief Cards
        self.sb_canvas = ctk.CTkScrollableFrame(right_card, fg_color="transparent")
        self.sb_canvas.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.sb_canvas.grid_columnconfigure(0, weight=1, uniform="sb_col")
        self.sb_canvas.grid_columnconfigure(1, weight=1, uniform="sb_col")

        self._build_card_1_airframe_info(parent=self.sb_canvas, grid_row=0, grid_col=0)
        self._build_card_4_airframe_weights(parent=self.sb_canvas, grid_row=0, grid_col=1)
        self._build_card_2_airframe_equipment(parent=self.sb_canvas, grid_row=1, grid_col=0)
        self._build_card_5_airframe_fuel_planning(parent=self.sb_canvas, grid_row=1, grid_col=1)
        self._build_card_3_airframe_text_entries(parent=self.sb_canvas, grid_row=2, grid_col=0)
        self._build_card_6_airframe_performance(parent=self.sb_canvas, grid_row=2, grid_col=1)

    # ------------------------------------------------------------------------
    # HELPER TO BUILD SIMBRIEF-STYLE CARDS & CLICK-TO-COPY FIELD BOXES
    # ------------------------------------------------------------------------

    def _create_sb_card(
        self,
        parent: ctk.CTkFrame,
        grid_row: int,
        grid_col: int,
        title: str,
        subtitle: str = "",
        right_note: str = "",
    ) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            parent,
            fg_color=BG_SB_CARD,
            corner_radius=8,
            border_width=1,
            border_color=BORDER_CARD,
        )
        card.grid(row=grid_row, column=grid_col, sticky="nsew", padx=5, pady=5)

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=12, pady=(8, 4))

        ctk.CTkLabel(
            hdr,
            text=title,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left")

        if subtitle:
            ctk.CTkLabel(
                hdr,
                text=f"  -  {subtitle}",
                font=ctk.CTkFont(size=11),
                text_color=TEXT_MUTED,
            ).pack(side="left")

        if right_note:
            ctk.CTkLabel(
                hdr,
                text=right_note,
                font=ctk.CTkFont(size=10),
                text_color=TEXT_MUTED,
            ).pack(side="right")

        sep = ctk.CTkFrame(card, fg_color=BORDER_CARD, height=1)
        sep.pack(fill="x", padx=10, pady=(0, 6))

        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        return body

    def _add_sb_row(
        self,
        body: ctk.CTkFrame,
        fields: List[Tuple[str, str, int, bool]],
    ) -> None:
        """
        Adds a horizontal row of SimBrief fields inside `body`.
        Each tuple in `fields` is: (field_key, label_text, weight, is_editable)
        """
        row_frame = ctk.CTkFrame(body, fg_color="transparent")
        row_frame.pack(fill="x", pady=3)

        for idx, (f_key, f_label, col_weight, is_editable) in enumerate(fields):
            row_frame.grid_columnconfigure(idx, weight=col_weight, uniform="row_u")

            cell = ctk.CTkFrame(row_frame, fg_color="transparent")
            cell.grid(row=0, column=idx, sticky="ew", padx=4, pady=2)

            lbl = ctk.CTkLabel(
                cell,
                text=f_label,
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color=TEXT_LABEL,
                anchor="center",
            )
            lbl.pack(fill="x", pady=(0, 2))

            var = tk.StringVar(value="")
            self.sb_vars[f_key] = var
            self.sb_labels[f_key] = f_label

            ent = ctk.CTkEntry(
                cell,
                textvariable=var,
                justify="center",
                height=28,
                state="normal" if is_editable else "readonly",
                fg_color=BG_SB_FIELD if is_editable else BG_SB_DISABLED,
                border_color=BORDER_FIELD,
                border_width=1,
                text_color=TEXT_PRIMARY if is_editable else TEXT_MUTED,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            )
            ent.pack(fill="x")

            # Click-to-copy binding on every field box & label
            ent.bind("<Button-1>", lambda _e, k=f_key: self.copy_sb_field(k), add="+")
            lbl.bind("<Button-1>", lambda _e, k=f_key: self.copy_sb_field(k), add="+")

            self.sb_entries[f_key] = ent

    # ------------------------------------------------------------------------
    # THE 6 SIMBRIEF CARDS (1:1 EXACT ORDER & DISPOSITION)
    # ------------------------------------------------------------------------

    def _build_card_1_airframe_info(self, parent: ctk.CTkFrame, grid_row: int, grid_col: int) -> None:
        body = self._create_sb_card(
            parent,
            grid_row=grid_row,
            grid_col=grid_col,
            title="Airframe Info",
            subtitle='Click "Save Airframe" to save these options',
        )
        # Row 1: Base Type | ICAO Code | Civil Registration | Fin Number | SELCAL Code | Mode-S Code
        self._add_sb_row(
            body,
            [
                ("base_type", "Base Type", 1, False),
                ("icao_code", "ICAO Code", 1, True),
                ("civil_registration", "Civil Registration", 1, True),
                ("fin_number", "Fin Number", 1, True),
                ("selcal_code", "SELCAL Code", 1, True),
                ("mode_s_code", "Mode-S Code", 1, True),
            ],
        )
        # Row 2: OFP Layout | Flight Rules | Type of Flight | Plan Units | Max Div [NM] | Min Rwy [FT]
        self._add_sb_row(
            body,
            [
                ("ofp_layout", "OFP Layout", 1, False),
                ("flight_rules", "Flight Rules", 1, False),
                ("type_of_flight", "Type of Flight", 1, False),
                ("plan_units", "Plan Units", 1, False),
                ("max_div_nm", "Max Div [NM]", 1, False),
                ("min_rwy_ft", "Min Rwy [FT]", 1, False),
            ],
        )
        # Row 3: Aircraft Name (1) | Engine Type (1) | Comments (2)
        self._add_sb_row(
            body,
            [
                ("aircraft_name", "Aircraft Name", 1, False),
                ("engine_type", "Engine Type", 1, True),
                ("comments", "Comments", 2, True),
            ],
        )

    def _build_card_4_airframe_weights(self, parent: ctk.CTkFrame, grid_row: int, grid_col: int) -> None:
        body = self._create_sb_card(
            parent,
            grid_row=grid_row,
            grid_col=grid_col,
            title="Airframe Weights",
            subtitle="All weights in [KG]",
        )
        # Row 1: Weight Units | Max Passengers | Passenger Weight [KG] | Baggage Weight [KG]
        self._add_sb_row(
            body,
            [
                ("weight_units", "Weight Units", 1, False),
                ("max_passengers", "Max Passengers", 1, True),
                ("passenger_weight_kg", "Passenger Weight [KG]", 1, False),
                ("baggage_weight_kg", "Baggage Weight [KG]", 1, False),
            ],
        )
        # Row 2: Empty Weight [KG] | Max Zero Fuel Weight [KG] | Max Takeoff Weight [KG] | Max Landing Weight [KG]
        self._add_sb_row(
            body,
            [
                ("empty_weight_kg", "Empty Weight [KG]", 1, True),
                ("mzfw_kg", "Max Zero Fuel Weight [KG]", 1, True),
                ("mtow_kg", "Max Takeoff Weight [KG]", 1, True),
                ("mlw_kg", "Max Landing Weight [KG]", 1, True),
            ],
        )
        # Row 3: Max Fuel Capacity [KG] (1) | Max Cargo Weight [KG] (1) | Default Freight Mode (2)
        self._add_sb_row(
            body,
            [
                ("max_fuel_kg", "Max Fuel Capacity [KG]", 1, False),
                ("max_cargo_kg", "Max Cargo Weight [KG]", 1, False),
                ("default_freight_mode", "Default Freight Mode", 2, False),
            ],
        )

    def _build_card_2_airframe_equipment(self, parent: ctk.CTkFrame, grid_row: int, grid_col: int) -> None:
        body = self._create_sb_card(
            parent,
            grid_row=grid_row,
            grid_col=grid_col,
            title="Airframe Equipment",
        )
        # Row 1: Performance Code | Weight Category | ETOPS Threshold | ETOPS Certification
        self._add_sb_row(
            body,
            [
                ("performance_code", "Performance Code", 1, False),
                ("weight_category", "Weight Category", 1, False),
                ("etops_threshold", "ETOPS Threshold", 1, False),
                ("etops_certification", "ETOPS Certification", 1, False),
            ],
        )
        # Row 2: ICAO Equipment (2) | Transponder (1) | PBN Capability (1)
        self._add_sb_row(
            body,
            [
                ("icao_equipment", "ICAO Equipment", 2, False),
                ("transponder", "Transponder", 1, False),
                ("pbn_capability", "PBN Capability", 1, False),
            ],
        )
        # Row 3: Extra FPL Info (Item 18) (full width)
        self._add_sb_row(
            body,
            [
                ("extra_fpl_info", "Extra FPL Info (Item 18)", 1, False),
            ],
        )

    def _build_card_5_airframe_fuel_planning(self, parent: ctk.CTkFrame, grid_row: int, grid_col: int) -> None:
        body = self._create_sb_card(
            parent,
            grid_row=grid_row,
            grid_col=grid_col,
            title="Airframe Fuel Planning",
        )
        # Row 1: Contingency Fuel | Reserve Fuel | Taxi Fuel [KG] | Block Fuel [KG]
        self._add_sb_row(
            body,
            [
                ("contingency_fuel", "Contingency Fuel", 1, False),
                ("reserve_fuel", "Reserve Fuel", 1, False),
                ("taxi_fuel_kg", "Taxi Fuel [KG]", 1, False),
                ("block_fuel_kg", "Block Fuel [KG]", 1, False),
            ],
        )
        # Row 2: Arrival Fuel [KG] | MEL Fuel [KG] | ATC Fuel [KG] | WXX Fuel [KG]
        self._add_sb_row(
            body,
            [
                ("arrival_fuel_kg", "Arrival Fuel [KG]", 1, False),
                ("mel_fuel_kg", "MEL Fuel [KG]", 1, False),
                ("atc_fuel_kg", "ATC Fuel [KG]", 1, False),
                ("wxx_fuel_kg", "WXX Fuel [KG]", 1, False),
            ],
        )
        # Row 3: EXTRA [KG] | Tankering [KG] | empty spacers to match 4-col width
        self._add_sb_row(
            body,
            [
                ("extra_fuel_kg", "EXTRA [KG]", 1, False),
                ("tankering_kg", "Tankering [KG]", 1, False),
                ("max_payload_calc", "Max Payload (MZFW-OEW) [KG]", 2, False),
            ],
        )

    def _build_card_3_airframe_text_entries(self, parent: ctk.CTkFrame, grid_row: int, grid_col: int) -> None:
        body = self._create_sb_card(
            parent,
            grid_row=grid_row,
            grid_col=grid_col,
            title="Airframe Text Entries",
        )
        lbl = ctk.CTkLabel(
            body,
            text="Dispatcher Remarks",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=TEXT_LABEL,
            anchor="w",
        )
        lbl.pack(fill="x", padx=4, pady=(2, 2))

        self.remarks_textbox = ctk.CTkTextbox(
            body,
            height=76,
            fg_color=BG_SB_FIELD,
            border_color=BORDER_FIELD,
            border_width=1,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Consolas", size=11),
        )
        self.remarks_textbox.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.remarks_textbox.bind("<Button-1>", lambda _e: self._copy_remarks(), add="+")

    def _build_card_6_airframe_performance(self, parent: ctk.CTkFrame, grid_row: int, grid_col: int) -> None:
        body = self._create_sb_card(
            parent,
            grid_row=grid_row,
            grid_col=grid_col,
            title="Airframe Performance",
        )
        # Row 1: Fuel Factor | Cruise Level Offset | Service Ceiling [Feet] | Default Cruise Profile
        self._add_sb_row(
            body,
            [
                ("fuel_factor", "Fuel Factor", 1, True),
                ("cruise_level_offset", "Cruise Level Offset", 1, False),
                ("service_ceiling_ft", "Service Ceiling [Feet]", 1, False),
                ("default_cruise_profile", "Default Cruise Profile", 1, False),
            ],
        )
        # Row 2: Default Climb Profile | Default Descent Profile | Takeoff Thrust [LBF] | T/O Thrust Flat Rating
        self._add_sb_row(
            body,
            [
                ("default_climb_profile", "Default Climb Profile", 1, False),
                ("default_descent_profile", "Default Descent Profile", 1, False),
                ("takeoff_thrust_lbf", "Takeoff Thrust [LBF]", 1, False),
                ("to_thrust_flat_rating", "T/O Thrust Flat Rating", 1, False),
            ],
        )

    def _build_status_bar(self) -> None:
        status_frame = ctk.CTkFrame(self, fg_color=BG_PANEL, height=26, corner_radius=6)
        status_frame.pack(fill="x", padx=12, pady=(0, 8))

        self.status_lbl = ctk.CTkLabel(
            status_frame,
            text="Ready.",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
        )
        self.status_lbl.pack(side="left", padx=12, pady=3)

    # ------------------------------------------------------------------------
    # FLEET SCANNING, TABLE POPULATION & 1:1 SIMBRIEF FILLING
    # ------------------------------------------------------------------------

    def set_banner_message(self, text: str, is_highlight: bool = False) -> None:
        self.sb_banner_lbl.configure(text=text)
        self.sb_banner_frame.configure(fg_color=SB_GREEN_FLASH if is_highlight else SB_GREEN_BANNER)
        if is_highlight:
            self.after(1200, lambda: self.sb_banner_frame.configure(fg_color=SB_GREEN_BANNER))

    def choose_custom_directory(self) -> None:
        folder = filedialog.askdirectory(title="Select MSFS 2024 Community or Official Folder")
        if folder and os.path.isdir(folder):
            if folder not in self.scan_dirs:
                self.scan_dirs.append(folder)
            self.run_msfs_scan()

    def run_msfs_scan(self) -> None:
        self.status_lbl.configure(text="Scanning MSFS 2024 directories...")
        self.update_idletasks()

        scanner = MSFS2024FleetScanner(self.scan_dirs)
        scanned_airframes = scanner.scan_all()
        stats = self.db.sync_scanned_fleet(scanned_airframes)

        meta = self.db.get_distinct_airlines_and_types()
        self.airline_combo.configure(values=["ALL"] + meta["airlines"])
        self.type_combo.configure(values=["ALL"] + meta["types"])

        self.refresh_table()
        dirs_str = ", ".join(os.path.basename(d) for d in self.scan_dirs[:3])
        self.status_lbl.configure(
            text=(
                f"✓ MSFS 2024 Scan Complete ({dirs_str}): "
                f"{stats['total_scanned']} airliners detected | "
                f"{stats['matched_curated']} matched with verified 1:1 real profiles | "
                f"{stats['newly_registered']} newly added to SQLite."
            )
        )

    def _sort_tree_column(self, col: str) -> None:
        items = [(self.tree.set(k, col), k) for k in self.tree.get_children("")]
        rev = self.sort_reverse.get(col, False)
        items.sort(reverse=rev)
        for index, (_, k) in enumerate(items):
            self.tree.move(k, "", index)
        self.sort_reverse[col] = not rev

    def refresh_table(self, select_registration: Optional[str] = None) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

        self.profiles = self.db.get_all_profiles(
            installed_only=self.installed_only_var.get(),
            airline_filter=self.airline_filter_var.get(),
            type_filter=self.type_filter_var.get(),
            search_query=self.search_var.get(),
        )

        installed_count = sum(1 for p in self.profiles if p.is_installed)
        curated_count = sum(1 for p in self.profiles if p.is_curated)
        self.fleet_counter_lbl.configure(
            text=f"{len(self.profiles)} shown  •  {installed_count} installed in MSFS  •  {curated_count} verified 1:1 profiles"
        )

        target_iid = None
        for prof in self.profiles:
            cabin_str = f"{prof.cabin_layout_code} ({prof.max_pax})"
            iid = prof.registration
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    prof.registration,
                    prof.fin_number,
                    f"{prof.airline_icao} - {prof.airline_name}",
                    prof.icao_type,
                    prof.engine_type,
                    cabin_str,
                    prof.selcal_compact,
                ),
            )
            if select_registration and prof.registration == select_registration:
                target_iid = iid

        if target_iid is None and self.profiles:
            target_iid = self.profiles[0].registration

        if target_iid:
            self.tree.selection_set(target_iid)
            self.tree.see(target_iid)
            self._display_profile(target_iid)

    def _on_tree_select(self, _event: object = None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        self._display_profile(sel[0])

    def _display_profile(self, registration: str) -> None:
        prof = next((p for p in self.profiles if p.registration == registration), None)
        if not prof:
            return
        self.selected_profile = prof

        self.sb_internal_id_lbl.configure(
            text=f"{prof.airline_name} ({prof.airline_icao}) • MSN {prof.msn} • Cabin {prof.cabin_layout_code}"
        )
        self.set_banner_message(
            f"ⓘ Loaded {prof.registration} ({prof.simbrief_aircraft_name}) — Click any field below to copy its value to the clipboard"
        )

        # Populate all 6 SimBrief cards in exact 1:1 format
        values_map = {
            # Card 1: Airframe Info
            "base_type": prof.icao_type,
            "icao_code": prof.icao_type,
            "civil_registration": prof.registration,
            "fin_number": prof.fin_number,
            "selcal_code": prof.selcal_compact,
            "mode_s_code": prof.hex_code,
            "ofp_layout": prof.ofp_layout,
            "flight_rules": "IFR",
            "type_of_flight": "Scheduled",
            "plan_units": "Kilograms",
            "max_div_nm": prof.max_div_nm,
            "min_rwy_ft": prof.min_rwy_ft,
            "aircraft_name": prof.simbrief_aircraft_name,
            "engine_type": prof.engine_type,
            "comments": prof.simbrief_comments_field,
            # Card 4: Airframe Weights
            "weight_units": "Kilograms",
            "max_passengers": str(prof.max_pax),
            "passenger_weight_kg": str(prof.standard_pax_weight_kg),
            "baggage_weight_kg": str(prof.standard_bag_weight_kg),
            "empty_weight_kg": str(prof.oew_kg),
            "mzfw_kg": str(prof.mzfw_kg),
            "mtow_kg": str(prof.mtow_kg),
            "mlw_kg": str(prof.mlw_kg),
            "max_fuel_kg": str(prof.max_fuel_kg),
            "max_cargo_kg": str(prof.max_cargo_kg),
            "default_freight_mode": "Default (None)",
            # Card 2: Airframe Equipment
            "performance_code": prof.performance_code,
            "weight_category": prof.weight_category,
            "etops_threshold": prof.etops_threshold,
            "etops_certification": prof.etops_certification,
            "icao_equipment": prof.icao_equipment_only,
            "transponder": prof.transponder_only,
            "pbn_capability": prof.pbn_capability,
            "extra_fpl_info": "DAT/V RMK/SIMBRIEF",
            # Card 5: Airframe Fuel Planning
            "contingency_fuel": prof.contingency_rule,
            "reserve_fuel": prof.reserve_rule,
            "taxi_fuel_kg": "AUTO",
            "block_fuel_kg": "AUTO",
            "arrival_fuel_kg": "AUTO",
            "mel_fuel_kg": "0",
            "atc_fuel_kg": "0",
            "wxx_fuel_kg": "0",
            "extra_fuel_kg": "0",
            "tankering_kg": "0",
            "max_payload_calc": f"{prof.max_payload_kg}",
            # Card 6: Airframe Performance
            "fuel_factor": prof.fuel_factor,
            "cruise_level_offset": "P0000",
            "service_ceiling_ft": str(prof.ceiling_ft),
            "default_cruise_profile": "CI / Auto",
            "default_climb_profile": prof.climb_profile,
            "default_descent_profile": prof.descent_profile,
            "takeoff_thrust_lbf": prof.takeoff_thrust_lbf,
            "to_thrust_flat_rating": prof.flat_rating_c,
        }

        for k, val in values_map.items():
            if k in self.sb_vars:
                self.sb_vars[k].set(val)

        # Card 3: Airframe Text Entries (Dispatcher Remarks)
        self.remarks_textbox.delete("1.0", "end")
        self.remarks_textbox.insert("1.0", prof.dispatcher_remarks)

    # ------------------------------------------------------------------------
    # CLICK-TO-COPY, INLINE SAVE, UNDO, EXPORT & SIMBRIEF WEB
    # ------------------------------------------------------------------------

    def copy_sb_field(self, field_key: str) -> None:
        if field_key not in self.sb_vars:
            return
        val = self.sb_vars[field_key].get().strip()
        label = self.sb_labels.get(field_key, field_key)
        self.clipboard_clear()
        self.clipboard_append(val)

        ent = self.sb_entries.get(field_key)
        if ent:
            ent.configure(border_color=SB_GREEN_FLASH, border_width=2)
            self.after(900, lambda e=ent: e.configure(border_color=BORDER_FIELD, border_width=1))

        self.set_banner_message(f'ⓘ Copied "{val}" ({label}) to clipboard!', is_highlight=True)
        self.status_lbl.configure(text=f'📋 Copied {label}: "{val}"')

    def _copy_remarks(self) -> None:
        val = self.remarks_textbox.get("1.0", "end").strip()
        if not val:
            return
        self.clipboard_clear()
        self.clipboard_append(val)
        self.set_banner_message('ⓘ Copied "Dispatcher Remarks" to clipboard!', is_highlight=True)
        self.status_lbl.configure(text=f'📋 Copied Dispatcher Remarks: "{val}"')

    def save_inline_changes(self) -> None:
        """Saves any inline edits made directly in the 6 SimBrief cards to SQLite."""
        if not self.selected_profile:
            return
        p = self.selected_profile
        try:
            new_reg = self.sb_vars["civil_registration"].get().strip().upper()
            new_icao = self.sb_vars["icao_code"].get().strip().upper()
            new_fin = self.sb_vars["fin_number"].get().strip().upper()
            new_selcal = self.sb_vars["selcal_code"].get().strip().upper()
            new_hex = self.sb_vars["mode_s_code"].get().strip().upper()
            new_engine = self.sb_vars["engine_type"].get().strip()
            new_comments = self.sb_vars["comments"].get().strip()
            new_max_pax = int(self.sb_vars["max_passengers"].get().strip())
            new_oew = int(self.sb_vars["empty_weight_kg"].get().strip())
            new_mzfw = int(self.sb_vars["mzfw_kg"].get().strip())
            new_mtow = int(self.sb_vars["mtow_kg"].get().strip())
            new_mlw = int(self.sb_vars["mlw_kg"].get().strip())
            new_ff = self.sb_vars["fuel_factor"].get().strip().upper()

            self.db.update_airframe_profile(
                original_registration=p.registration,
                new_registration=new_reg,
                fin_number=new_fin,
                selcal_code=new_selcal,
                hex_code=new_hex,
                msn=p.msn,
                engine_type=new_engine,
                fuel_factor=new_ff,
                cabin_layout_code=p.cabin_layout_code,
                max_pax=new_max_pax,
                oew_kg=new_oew,
                mzfw_kg=new_mzfw,
                mtow_kg=new_mtow,
                mlw_kg=new_mlw,
                comment=new_comments,
                airline_icao=p.airline_icao,
                icao_type=new_icao,
            )
            self.refresh_table(select_registration=new_reg)
            self.set_banner_message(f"ⓘ This airframe ({new_reg}) was saved to SQLite database.", is_highlight=True)
            self.status_lbl.configure(text=f"✓ Saved inline changes for {new_reg} to SQLite.")
        except ValueError as exc:
            messagebox.showerror("Validation Error", f"Invalid numeric value in weight or passenger fields:\n{exc}", parent=self)

    def undo_inline_changes(self) -> None:
        if self.selected_profile:
            self._display_profile(self.selected_profile.registration)
            self.set_banner_message(f"ⓘ Reverted unsaved changes for {self.selected_profile.registration}.")

    def copy_full_summary_to_clipboard(self) -> None:
        if not self.selected_profile:
            return
        p = self.selected_profile
        text = json.dumps(p.to_simbrief_dict(), indent=2, ensure_ascii=False)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.set_banner_message(f"ⓘ Copied full 1:1 SimBrief profile ({p.registration}) to clipboard!", is_highlight=True)
        self.status_lbl.configure(text=f"✓ Copied complete SimBrief profile of {p.registration} to clipboard.")

    def export_selected_json(self) -> None:
        if not self.selected_profile:
            return
        p = self.selected_profile
        default_name = f"SimBrief_Airframe_{p.airline_icao}_{p.registration}.json"
        out_path = filedialog.asksaveasfilename(
            title="Export SimBrief Airframe Profile to JSON",
            initialfile=default_name,
            defaultextension=".json",
            filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
        )
        if not out_path:
            return
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(p.to_simbrief_dict(), f, indent=4, ensure_ascii=False)
        self.set_banner_message(f"ⓘ Exported {p.registration} to {os.path.basename(out_path)}", is_highlight=True)
        self.status_lbl.configure(text=f"✓ Exported JSON profile: {out_path}")

    def open_in_simbrief_web(self) -> None:
        if not self.selected_profile:
            return
        url = self.selected_profile.build_simbrief_dispatch_url()
        webbrowser.open(url)
        self.status_lbl.configure(
            text=f"🌐 Opening pre-filled SimBrief airframe options for {self.selected_profile.registration} in browser..."
        )

    def open_livery_folder(self) -> None:
        if not self.selected_profile or not self.selected_profile.msfs_cfg_path:
            messagebox.showinfo(
                "MSFS 2024 Folder",
                "No local MSFS 2024 aircraft.cfg or livery.cfg file is linked to this airframe.",
                parent=self,
            )
            return
        folder = os.path.dirname(self.selected_profile.msfs_cfg_path)
        if os.path.isdir(folder):
            subprocess.Popen(["explorer", folder])
            self.status_lbl.configure(text=f"📂 Opened folder: {folder}")

    def open_edit_modal(self) -> None:
        if not self.selected_profile:
            return
        EditAirframeDialog(self, self.selected_profile, is_new=False)

    def open_new_modal(self) -> None:
        EditAirframeDialog(self, self.selected_profile, is_new=True)
