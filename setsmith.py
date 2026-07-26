from __future__ import annotations

import json
import os
import re
import shutil
import sys
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, Menu, Canvas, Scrollbar

import customtkinter as ctk
from PIL import Image

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except ImportError:
    DND_AVAILABLE = False
    DND_FILES = None
    TkinterDnD = None

APP_NAME = "SetSmith"
APP_VERSION = "1.0.5"
SUPPORTED_IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
RARITIES = ["Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythic"]

BG = "#0b0911"
SIDEBAR = "#100d18"
CARD = "#171220"
CARD_2 = "#1d1728"
BORDER = "#30243e"
TEXT = "#f7f3ff"
MUTED = "#9e94aa"
PURPLE = "#8b5cf6"
PURPLE_HOVER = "#9f7aea"
DANGER = "#ef5d7a"
SUCCESS = "#4adeaa"

RARITY_COLORS = {
    "Common": "#78727f",
    "Uncommon": "#4ca56b",
    "Rare": "#4d86d8",
    "Epic": "#9b63dc",
    "Legendary": "#db9744",
    "Mythic": "#e05373",
}


def get_settings_path() -> Path:
    """Return a stable per-user location for SetSmith preferences."""
    if sys.platform.startswith("win"):
        base = Path(os.getenv("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_NAME / "settings.json"


def clean_display_name(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"^\d+px[-_ ]*", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[-_]+", " ", stem)
    stem = re.sub(r"\b(icon|image|img|final|transparent|render)\b", "", stem, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", stem).strip().title() or "Untitled Curio"


def slugify(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "_", value.strip().lower())
    return re.sub(r"_+", "_", value).strip("_") or "curio"


def unique_slug(base: str, used: set[str]) -> str:
    candidate, number = base, 2
    while candidate in used:
        candidate = f"{base}_{number}"
        number += 1
    return candidate


@dataclass
class CurioItem:
    uid: str
    source_path: str
    filename: str
    id: str
    name: str
    rarity: str = "Common"
    description: str = ""
    enabled: bool = True


class SetSmithApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        self.settings_path = get_settings_path()
        self.window_settings = self.load_window_settings()

        # SetSmith uses one stable layout size. The Curio gallery has its own
        # dedicated canvas and scrollbar, so content never depends on resizing
        # the entire application window.
        window_w = min(1440, max(1180, screen_w - 80))
        window_h = min(860, max(700, screen_h - 100))
        pos_x = max(0, (screen_w - window_w) // 2)
        pos_y = max(0, (screen_h - window_h) // 2)
        self.root.geometry(f"{window_w}x{window_h}+{pos_x}+{pos_y}")
        self.root.resizable(False, False)
        self.root.configure(bg=BG)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self.items: list[CurioItem] = []
        self.selected_uids: set[str] = set()
        self.active_uid: str | None = None
        self.icon_path = ""
        self.project_path = ""
        self.dirty = False
        self.card_widgets: dict[str, ctk.CTkFrame] = {}
        self.card_images: dict[str, ctk.CTkImage] = {}
        self.icon_image: ctk.CTkImage | None = None
        self.preview_image: ctk.CTkImage | None = None
        self.set_id_manual = False
        self.card_columns = 4
        self._resize_job = None
        self._settings_save_job = None
        self.context_uid = None
        self.card_menu = Menu(self.root, tearoff=0)
        self.card_menu.add_command(label="Rename", command=self.context_rename)
        self.card_menu.add_separator()
        self.card_menu.add_command(label="Remove from set", command=self.context_remove)
        self.card_menu.add_separator()
        self.card_menu.add_command(label="Open image", command=self.context_open_image)
        self.card_menu.add_command(label="Show in Explorer", command=self.context_show_folder)

        self.build_menu_bar()

        self.set_name = ctk.StringVar(value="New Set")
        self.set_id = ctk.StringVar(value="new_set")
        self.set_description = ctk.StringVar(value="")
        self.set_version = ctk.StringVar(value="1")
        self.boost_multiplier = ctk.StringVar(value="1.0")
        self.search_var = ctk.StringVar(value="")
        self.filter_var = ctk.StringVar(value="All rarities")
        self.status_filter_var = ctk.StringVar(value="All statuses")
        self.status_var = ctk.StringVar(value="Ready")
        self.count_var = ctk.StringVar(value="0 curios")
        self.stats_var = ctk.StringVar(value="Total Curios: 0\nEnabled: 0   Disabled: 0")
        self.last_saved_var = ctk.StringVar(value="Not saved yet")

        self.item_name = ctk.StringVar()
        self.item_id = ctk.StringVar()
        self.item_rarity = ctk.StringVar(value="Common")
        self.item_enabled = ctk.BooleanVar(value=True)

        self.build_ui()
        self.bind_events()
        self.refresh_cards()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Configure>", self.on_window_configure, add="+")
        if self.window_settings.get("maximized"):
            self.root.after(100, self.restore_maximized_state)

    def load_window_settings(self) -> dict:
        try:
            if self.settings_path.exists():
                data = json.loads(self.settings_path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError, TypeError):
            pass
        return {}

    def restore_maximized_state(self):
        try:
            if sys.platform.startswith("win"):
                self.root.state("zoomed")
            else:
                self.root.attributes("-zoomed", True)
        except Exception:
            pass

    def on_window_configure(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if self._settings_save_job is not None:
            self.root.after_cancel(self._settings_save_job)
        self._settings_save_job = self.root.after(500, self.save_window_settings)

    def save_window_settings(self):
        self._settings_save_job = None
        try:
            state = self.root.state()
            maximized = state == "zoomed"
            geometry = self.root.geometry()
            match = re.match(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$", geometry)
            if not match:
                return
            width, height, x, y = map(int, match.groups())
            data = {
                "width": width,
                "height": height,
                "x": x,
                "y": y,
                "maximized": maximized,
            }
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except (OSError, ValueError, RuntimeError):
            pass

    def build_menu_bar(self):
        menu_bar = Menu(self.root)
        file_menu = Menu(menu_bar, tearoff=0)
        file_menu.add_command(label="New Project", accelerator="Ctrl+N", command=self.new_project)
        file_menu.add_command(label="Open Project...", accelerator="Ctrl+O", command=self.open_project)
        file_menu.add_command(label="Import Existing Set...", command=self.import_existing_set)
        file_menu.add_separator()
        file_menu.add_command(label="Save Project", accelerator="Ctrl+S", command=self.save_project)
        file_menu.add_command(label="Save Project As...", command=lambda: self.save_project(save_as=True))
        file_menu.add_separator()
        file_menu.add_command(label="Export Set", accelerator="Ctrl+E", command=self.export_set)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.on_close)
        menu_bar.add_cascade(label="File", menu=file_menu)
        self.root.configure(menu=menu_bar)

    def build_ui(self):
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(1, weight=1)

        self.build_topbar()
        self.build_sidebar()
        self.build_workspace()
        self.build_inspector()
        self.build_statusbar()

    def build_topbar(self):
        top = ctk.CTkFrame(self.root, height=72, fg_color=BG, corner_radius=0)
        top.grid(row=0, column=0, columnspan=3, sticky="ew")
        top.grid_columnconfigure(1, weight=1)

        brand = ctk.CTkFrame(top, fg_color="transparent")
        brand.grid(row=0, column=0, padx=(24, 0), pady=16, sticky="w")
        ctk.CTkLabel(brand, text="SetSmith", font=ctk.CTkFont("Segoe UI", 25, "bold"), text_color=TEXT).pack(side="left")
        ctk.CTkLabel(brand, text="  /  Curio set builder", font=ctk.CTkFont("Segoe UI", 12), text_color=MUTED).pack(side="left", pady=(7, 0))
        ctk.CTkLabel(brand, textvariable=self.last_saved_var, font=ctk.CTkFont("Segoe UI", 10), text_color=MUTED).pack(side="left", padx=(14, 0), pady=(8, 0))

        actions = ctk.CTkFrame(top, fg_color="transparent")
        actions.grid(row=0, column=2, padx=24, pady=14, sticky="e")
        self.button(actions, "Open project", self.open_project, secondary=True, width=125).pack(side="left", padx=(0, 10))
        self.button(actions, "Save project", self.save_project, secondary=True, width=125).pack(side="left", padx=(0, 10))
        self.export_button = self.button(actions, "Export set", self.export_set, width=148)
        self.export_button.pack(side="left")

    def build_sidebar(self):
        side = ctk.CTkFrame(self.root, width=270, fg_color=SIDEBAR, corner_radius=0, border_width=0)
        side.grid(row=1, column=0, sticky="nsew")
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(side, text="SET DETAILS", text_color=MUTED, font=ctk.CTkFont("Segoe UI", 11, "bold")).grid(row=0, column=0, padx=20, pady=(20, 12), sticky="w")

        self.icon_card = ctk.CTkFrame(side, height=150, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=14)
        self.icon_card.grid(row=1, column=0, padx=18, sticky="ew")
        self.icon_card.grid_propagate(False)
        self.icon_label = ctk.CTkLabel(self.icon_card, text="Set icon\n\nClick to choose", text_color=MUTED, cursor="hand2")
        self.icon_label.pack(fill="both", expand=True, padx=8, pady=8)
        self.icon_label.bind("<Button-1>", lambda _: self.choose_icon())

        form = ctk.CTkFrame(side, fg_color="transparent")
        form.grid(row=2, column=0, padx=18, pady=(15, 0), sticky="ew")
        form.grid_columnconfigure(0, weight=1)
        self.field(form, 0, "Set name", self.set_name)
        self.field(form, 2, "Set ID", self.set_id)
        self.field(form, 4, "Description", self.set_description)

        compact = ctk.CTkFrame(form, fg_color="transparent")
        compact.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        compact.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(compact, text="Version", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(compact, text="Boost", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(row=0, column=1, padx=(8, 0), sticky="w")
        self.entry(compact, self.set_version).grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.entry(compact, self.boost_multiplier).grid(row=1, column=1, padx=(8, 0), sticky="ew", pady=(4, 0))

        stats = ctk.CTkFrame(side, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=12)
        stats.grid(row=3, column=0, padx=18, pady=(16, 0), sticky="ew")
        ctk.CTkLabel(stats, text="SET STATISTICS", text_color=MUTED, font=ctk.CTkFont("Segoe UI", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 5))
        ctk.CTkLabel(stats, textvariable=self.stats_var, text_color=TEXT, justify="left", anchor="w", font=ctk.CTkFont("Segoe UI", 11)).pack(fill="x", padx=12, pady=(0, 10))

        side.grid_rowconfigure(4, weight=1)
        lower = ctk.CTkFrame(side, fg_color="transparent")
        lower.grid(row=5, column=0, padx=18, pady=18, sticky="sew")
        self.button(lower, "Import existing set", self.import_existing_set, secondary=True).pack(fill="x", pady=(0, 8))
        self.button(lower, "New blank project", self.new_project, secondary=True).pack(fill="x")

    def build_workspace(self):
        work = ctk.CTkFrame(self.root, fg_color=BG, corner_radius=0)
        work.grid(row=1, column=1, sticky="nsew")
        work.grid_columnconfigure(0, weight=1)
        work.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(work, fg_color="transparent")
        header.grid(row=0, column=0, padx=22, pady=(18, 12), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Curios", font=ctk.CTkFont("Segoe UI", 20, "bold"), text_color=TEXT).grid(row=0, column=0, sticky="w")
        self.count_label = ctk.CTkLabel(header, textvariable=self.count_var, text_color=MUTED, font=ctk.CTkFont(size=12))
        self.count_label.grid(row=1, column=0, sticky="w")
        self.button(header, "+ Add images", self.add_images_dialog, width=120).grid(row=0, column=2, rowspan=2, sticky="e")

        tools = ctk.CTkFrame(work, fg_color="transparent")
        tools.grid(row=1, column=0, padx=22, sticky="ew")
        tools.grid_columnconfigure(0, weight=1)
        self.search = ctk.CTkEntry(tools, textvariable=self.search_var, placeholder_text="Search curios…", height=38, corner_radius=10,
                                   fg_color=CARD, border_color=BORDER, text_color=TEXT)
        self.search.grid(row=0, column=0, sticky="ew")
        self.filter_menu = ctk.CTkOptionMenu(tools, variable=self.filter_var, values=["All rarities"] + RARITIES,
                                             fg_color=CARD_2, button_color=CARD_2, button_hover_color=BORDER,
                                             text_color=TEXT, width=145, height=38, command=lambda _: self.refresh_cards())
        self.filter_menu.grid(row=0, column=1, padx=(10, 0))
        self.status_filter_menu = ctk.CTkOptionMenu(
            tools, variable=self.status_filter_var, values=["All statuses", "Enabled", "Disabled"],
            fg_color=CARD_2, button_color=CARD_2, button_hover_color=BORDER,
            text_color=TEXT, width=125, height=38, command=lambda _: self.refresh_cards()
        )
        self.status_filter_menu.grid(row=0, column=2, padx=(10, 0))

        self.bulk_bar = ctk.CTkFrame(work, fg_color="#191327", corner_radius=10, border_color=BORDER, border_width=1)
        self.bulk_text = ctk.CTkLabel(self.bulk_bar, text="", text_color=TEXT)
        self.bulk_text.pack(side="left", padx=12, pady=8)
        self.bulk_rarity = ctk.StringVar(value="Common")
        ctk.CTkOptionMenu(self.bulk_bar, variable=self.bulk_rarity, values=RARITIES, width=120, height=30,
                          fg_color=CARD_2, button_color=CARD_2, button_hover_color=BORDER).pack(side="right", padx=(6, 10), pady=6)
        self.button(self.bulk_bar, "Apply rarity", self.apply_bulk_rarity, secondary=True, width=105, height=30).pack(side="right", pady=6)
        self.button(self.bulk_bar, "Disable", lambda: self.set_bulk_enabled(False), secondary=True, width=72, height=30).pack(side="right", padx=(6, 0), pady=6)
        self.button(self.bulk_bar, "Enable", lambda: self.set_bulk_enabled(True), secondary=True, width=72, height=30).pack(side="right", padx=(6, 0), pady=6)
        self.button(self.bulk_bar, "Remove", self.remove_selected, danger=True, width=75, height=30).pack(side="right", padx=(6, 0), pady=6)

        # A real Tk canvas is used here instead of CTkScrollableFrame. This keeps
        # the gallery scrolling completely independent from the app window and
        # avoids CustomTkinter's unreliable nested mouse-wheel behavior.
        gallery_shell = ctk.CTkFrame(work, fg_color=CARD, corner_radius=14, border_color=BORDER, border_width=1)
        gallery_shell.grid(row=2, column=0, padx=(14, 10), pady=(10, 8), sticky="nsew")
        gallery_shell.grid_rowconfigure(0, weight=1)
        gallery_shell.grid_columnconfigure(0, weight=1)

        self.gallery_canvas = Canvas(gallery_shell, bg=CARD, highlightthickness=0, bd=0)
        self.gallery_canvas.grid(row=0, column=0, sticky="nsew", padx=(2, 0), pady=2)
        self.gallery_scrollbar = Scrollbar(gallery_shell, orient="vertical", command=self.gallery_canvas.yview)
        self.gallery_scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 3), pady=4)
        self.gallery_canvas.configure(yscrollcommand=self.gallery_scrollbar.set)

        self.cards_scroll = ctk.CTkFrame(self.gallery_canvas, fg_color="transparent", corner_radius=0)
        self.gallery_window = self.gallery_canvas.create_window((0, 0), window=self.cards_scroll, anchor="nw")
        self.cards_scroll.bind("<Configure>", self._update_gallery_scrollregion, add="+")
        self.gallery_canvas.bind("<Configure>", self._fit_gallery_width, add="+")
        self.gallery_canvas.bind("<MouseWheel>", self._gallery_mousewheel, add="+")
        self.gallery_canvas.bind("<Button-4>", lambda e: self._gallery_linux_scroll(-1), add="+")
        self.gallery_canvas.bind("<Button-5>", lambda e: self._gallery_linux_scroll(1), add="+")
        for col in range(self.card_columns):
            self.cards_scroll.grid_columnconfigure(col, weight=1, uniform="cards")

        self.empty_state = ctk.CTkFrame(self.cards_scroll, fg_color=CARD, corner_radius=16, border_color=BORDER, border_width=1)
        ctk.CTkLabel(self.empty_state, text="Drop your Curio images here", font=ctk.CTkFont("Segoe UI", 18, "bold"), text_color=TEXT).pack(pady=(44, 8))
        ctk.CTkLabel(self.empty_state, text="Drag in a folder or several PNGs, JPGs, or WEBPs.\nSetSmith will name and ID them automatically.",
                     font=ctk.CTkFont(size=12), text_color=MUTED, justify="center").pack()
        self.button(self.empty_state, "Choose images", self.add_images_dialog, width=130).pack(pady=(20, 44))

        if DND_AVAILABLE:
            for widget in (self.gallery_canvas, self.cards_scroll, self.empty_state):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self.on_drop)

    def build_inspector(self):
        inspector = ctk.CTkScrollableFrame(
            self.root, width=340, fg_color=SIDEBAR, corner_radius=0,
            scrollbar_button_color=CARD_2, scrollbar_button_hover_color=BORDER
        )
        inspector.grid(row=1, column=2, sticky="nsew")
        inspector.grid_columnconfigure(0, weight=1)
        self.inspector_scroll = inspector

        ctk.CTkLabel(inspector, text="CURIO EDITOR", text_color=MUTED, font=ctk.CTkFont("Segoe UI", 11, "bold")).grid(row=0, column=0, padx=20, pady=(20, 12), sticky="w")

        self.preview_frame = ctk.CTkFrame(inspector, height=210, fg_color=CARD, corner_radius=14, border_color=BORDER, border_width=1)
        self.preview_frame.grid(row=1, column=0, padx=18, sticky="ew")
        self.preview_frame.grid_propagate(False)
        self.preview_label = ctk.CTkLabel(self.preview_frame, text="Select a Curio", text_color=MUTED)
        self.preview_label.pack(fill="both", expand=True, padx=10, pady=10)

        self.editor_form = ctk.CTkFrame(inspector, fg_color="transparent")
        self.editor_form.grid(row=2, column=0, padx=18, pady=(12, 0), sticky="ew")
        self.editor_form.grid_columnconfigure(0, weight=1)
        self.field(self.editor_form, 0, "Display name", self.item_name)
        self.field(self.editor_form, 2, "Curio ID", self.item_id)
        ctk.CTkLabel(self.editor_form, text="Rarity", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(row=4, column=0, pady=(10, 4), sticky="w")
        self.rarity_menu = ctk.CTkOptionMenu(self.editor_form, variable=self.item_rarity, values=RARITIES, height=38,
                                             fg_color=CARD, button_color=CARD_2, button_hover_color=BORDER)
        self.rarity_menu.grid(row=5, column=0, sticky="ew")
        ctk.CTkLabel(self.editor_form, text="Description", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(row=6, column=0, pady=(10, 4), sticky="w")
        self.description_box = ctk.CTkTextbox(self.editor_form, height=94, fg_color=CARD, border_color=BORDER, border_width=1,
                                              corner_radius=10, text_color=TEXT)
        self.description_box.grid(row=7, column=0, sticky="ew")
        self.enabled_switch = ctk.CTkSwitch(self.editor_form, text="Enabled in game", variable=self.item_enabled,
                                            progress_color=PURPLE, button_color="#ffffff", text_color=TEXT)
        self.enabled_switch.grid(row=8, column=0, pady=(12, 0), sticky="w")

        actions = ctk.CTkFrame(inspector, fg_color="transparent")
        actions.grid(row=4, column=0, padx=18, pady=(18, 24), sticky="ew")
        self.apply_button = self.button(actions, "Apply changes", self.apply_item_changes)
        self.apply_button.pack(fill="x", pady=(0, 8))
        self.button(actions, "Reset name from filename", self.reset_item_name, secondary=True).pack(fill="x")
        self.set_editor_enabled(False)

    def build_statusbar(self):
        bar = ctk.CTkFrame(self.root, height=30, fg_color="#08070c", corner_radius=0)
        bar.grid(row=2, column=0, columnspan=3, sticky="ew")
        bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(bar, textvariable=self.status_var, text_color=MUTED, font=ctk.CTkFont(size=11)).grid(row=0, column=0, padx=18, pady=5, sticky="w")
        ctk.CTkLabel(bar, text=f"v{APP_VERSION}", text_color="#655d6e", font=ctk.CTkFont(size=10)).grid(row=0, column=2, padx=18, sticky="e")

    def field(self, parent, row, label, variable):
        ctk.CTkLabel(parent, text=label, text_color=MUTED, font=ctk.CTkFont(size=11)).grid(row=row, column=0, pady=(8 if row else 0, 4), sticky="w")
        self.entry(parent, variable).grid(row=row + 1, column=0, sticky="ew")

    def entry(self, parent, variable):
        return ctk.CTkEntry(parent, textvariable=variable, height=38, corner_radius=10, fg_color=CARD,
                            border_color=BORDER, text_color=TEXT)

    def button(self, parent, text, command, secondary=False, danger=False, width=0, height=38):
        color = DANGER if danger else (CARD_2 if secondary else PURPLE)
        hover = "#f17890" if danger else (BORDER if secondary else PURPLE_HOVER)
        return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=9,
                             fg_color=color, hover_color=hover, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12, "bold"))

    def bind_events(self):
        self.search_var.trace_add("write", lambda *_: self.refresh_cards())
        self.set_name.trace_add("write", self.on_set_name_changed)
        self.set_id.trace_add("write", lambda *_: self.mark_dirty())
        for var in (self.set_description, self.set_version, self.boost_multiplier):
            var.trace_add("write", lambda *_: self.mark_dirty())
        self.root.bind("<Control-s>", lambda _: self.save_project())
        self.root.bind("<Control-e>", lambda _: self.export_set())
        self.root.bind("<Control-o>", lambda _: self.open_project())
        self.root.bind("<Control-n>", lambda _: self.new_project())
        self.root.bind("<Delete>", lambda _: self.remove_selected())

    def _update_gallery_scrollregion(self, _event=None):
        self.root.update_idletasks()
        bbox = self.gallery_canvas.bbox(self.gallery_window)
        if bbox:
            self.gallery_canvas.configure(scrollregion=bbox)

    def _fit_gallery_width(self, event):
        self.gallery_canvas.itemconfigure(self.gallery_window, width=max(1, event.width))
        self._update_gallery_scrollregion()

    def _gallery_mousewheel(self, event):
        if event.delta:
            steps = -1 if event.delta > 0 else 1
            amount = max(1, abs(int(event.delta / 120)) or 1)
            self.gallery_canvas.yview_scroll(steps * amount * 3, "units")
        return "break"

    def _gallery_linux_scroll(self, direction):
        self.gallery_canvas.yview_scroll(direction * 3, "units")
        return "break"

    def _bind_gallery_widget(self, widget):
        # Bind every card child directly to the dedicated gallery canvas.
        widget.bind("<MouseWheel>", self._gallery_mousewheel, add="+")
        widget.bind("<Button-4>", lambda e: self._gallery_linux_scroll(-1), add="+")
        widget.bind("<Button-5>", lambda e: self._gallery_linux_scroll(1), add="+")
        for child in widget.winfo_children():
            self._bind_gallery_widget(child)

    def on_set_name_changed(self, *_):
        self.mark_dirty()
        if not self.set_id_manual:
            self.set_id.set(slugify(self.set_name.get()))

    def mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self.root.title(f"{APP_NAME} v{APP_VERSION}  •")

    def clear_dirty(self):
        self.dirty = False
        self.root.title(f"{APP_NAME} v{APP_VERSION}")

    def choose_icon(self):
        path = filedialog.askopenfilename(title="Choose set icon", filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")])
        if not path:
            return
        self.icon_path = path
        self.set_image_on_label(path, self.icon_label, (215, 132), "Set icon")
        self.mark_dirty()

    def add_images_dialog(self):
        paths = filedialog.askopenfilenames(title="Add Curio images", filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")])
        self.add_images(list(paths))

    def on_drop(self, event):
        paths = list(self.root.tk.splitlist(event.data))
        expanded = []
        for raw in paths:
            path = Path(raw)
            if path.is_dir():
                expanded.extend(str(p) for p in path.iterdir() if p.suffix.lower() in SUPPORTED_IMAGES)
            else:
                expanded.append(str(path))
        self.add_images(expanded)

    def add_images(self, paths):
        existing = {os.path.normcase(os.path.abspath(i.source_path)) for i in self.items}
        used_ids = {i.id for i in self.items}
        added = 0
        for raw in paths:
            path = Path(raw)
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_IMAGES:
                continue
            normalized = os.path.normcase(os.path.abspath(str(path)))
            if normalized in existing:
                continue
            name = clean_display_name(path.name)
            curio_id = unique_slug(slugify(name), used_ids)
            self.items.append(CurioItem(str(uuid.uuid4()), str(path.resolve()), path.name, curio_id, name))
            used_ids.add(curio_id)
            existing.add(normalized)
            added += 1
        if added:
            self.status_var.set(f"Added {added} image{'s' if added != 1 else ''}")
            self.mark_dirty()
            self.refresh_cards()

    def refresh_cards(self):
        for child in self.cards_scroll.winfo_children():
            child.grid_forget()
        self.card_widgets.clear()
        self.card_images.clear()

        query = self.search_var.get().strip().lower()
        rarity_filter = self.filter_var.get()
        status_filter = self.status_filter_var.get()
        visible = [i for i in self.items if (not query or query in i.name.lower() or query in i.id.lower()) and
                   (rarity_filter == "All rarities" or i.rarity == rarity_filter) and
                   (status_filter == "All statuses" or (status_filter == "Enabled" and i.enabled) or
                    (status_filter == "Disabled" and not i.enabled))]

        if not visible:
            self.empty_state.grid(row=0, column=0, columnspan=max(1, self.card_columns), padx=8, pady=10, sticky="ew")
        else:
            columns = max(1, self.card_columns)
            for col in range(self.card_columns):
                self.cards_scroll.grid_columnconfigure(col, weight=1, uniform="cards")
            for index, item in enumerate(visible):
                self.create_card(item, index // columns, index % columns)

        counts = {}
        for item in self.items:
            counts[item.rarity] = counts.get(item.rarity, 0) + 1
        detail = "  •  ".join(f"{v} {k}" for k, v in counts.items())
        self.count_var.set(f"{len(visible)} shown • {len(self.items)} total" + (f"  •  {detail}" if detail else ""))
        enabled_count = sum(1 for i in self.items if i.enabled)
        rarity_lines = [f"{rarity}: {sum(1 for i in self.items if i.rarity == rarity)}" for rarity in RARITIES if any(i.rarity == rarity for i in self.items)]
        self.stats_var.set(f"Total Curios: {len(self.items)}\nEnabled: {enabled_count}   Disabled: {len(self.items)-enabled_count}" + ("\n\n" + "\n".join(rarity_lines) if rarity_lines else ""))
        errors = self.validate()
        self.export_button.configure(text=f"Fix {len(errors)} issue{'s' if len(errors) != 1 else ''}" if errors else "Export set")
        self.update_bulk_bar()
        self.root.after_idle(self._update_gallery_scrollregion)

    def create_card(self, item, row, col):
        selected = item.uid in self.selected_uids
        status_color = SUCCESS if item.enabled else DANGER
        card = ctk.CTkFrame(self.cards_scroll, fg_color="#211832" if selected else CARD,
                            border_color=status_color, border_width=3 if selected else 2,
                            corner_radius=14, cursor="hand2")
        card.grid(row=row, column=col, padx=7, pady=7, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        self.card_widgets[item.uid] = card

        try:
            image = Image.open(item.source_path).convert("RGBA")
            thumb = ctk.CTkImage(light_image=image, dark_image=image, size=(118, 100))
            self.card_images[item.uid] = thumb
            image_label = ctk.CTkLabel(card, text="", image=thumb, height=112)
        except Exception:
            image_label = ctk.CTkLabel(card, text="Image unavailable", text_color=MUTED, height=112)
        image_label.grid(row=0, column=0, padx=10, pady=(10, 2), sticky="ew")

        ctk.CTkLabel(card, text=item.name, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13, "bold"),
                     anchor="w").grid(row=1, column=0, padx=12, pady=(3, 1), sticky="ew")
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.grid(row=2, column=0, padx=10, pady=(2, 10), sticky="ew")
        bottom.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(bottom, text=item.rarity, text_color="#ffffff", fg_color=RARITY_COLORS[item.rarity],
                     corner_radius=7, height=22, font=ctk.CTkFont(size=10, weight="bold")).grid(row=0, column=0, sticky="w")
        status_text = "Enabled" if item.enabled else "Disabled"
        ctk.CTkLabel(bottom, text=status_text, text_color=status_color, font=ctk.CTkFont(size=10, weight="bold"),
                     anchor="e").grid(row=0, column=1, padx=(8, 0), sticky="e")
        ctk.CTkLabel(card, text=item.id, text_color=MUTED, font=ctk.CTkFont(size=10), anchor="w").grid(
            row=3, column=0, padx=12, pady=(0, 10), sticky="ew")

        bound_widgets = [card, image_label] + list(card.winfo_children())
        for widget in bound_widgets:
            widget.bind("<Button-1>", lambda e, uid=item.uid: self.select_card(uid, e))
            widget.bind("<Button-3>", lambda e, uid=item.uid: self.show_card_menu(e, uid))
            widget.bind("<Double-Button-1>", lambda e, uid=item.uid: self.focus_item_name(uid))
        self._bind_gallery_widget(card)

    def show_card_menu(self, event, uid):
        self.context_uid = uid
        if uid not in self.selected_uids:
            self.selected_uids = {uid}
            self.active_uid = uid
            self.load_active_item()
            self.refresh_cards()
        try:
            self.card_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.card_menu.grab_release()

    def context_rename(self):
        if self.context_uid:
            self.focus_item_name(self.context_uid)

    def context_remove(self):
        item = self.get_item(self.context_uid)
        if item and messagebox.askyesno(APP_NAME, f'Remove "{item.name}" from this set?'):
            self.selected_uids = {item.uid}
            self.remove_selected(confirm=False)

    def context_open_image(self):
        item = self.get_item(self.context_uid)
        if item and Path(item.source_path).exists():
            if sys.platform.startswith("win"):
                os.startfile(item.source_path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                os.system(f'open "{item.source_path}"')
            else:
                os.system(f'xdg-open "{item.source_path}"')

    def context_show_folder(self):
        item = self.get_item(self.context_uid)
        if not item:
            return
        path = Path(item.source_path)
        if sys.platform.startswith("win"):
            os.system(f'explorer /select,"{path}"')
        else:
            self.open_folder(path.parent)

    def focus_item_name(self, uid):
        self.selected_uids = {uid}
        self.active_uid = uid
        self.load_active_item()
        self.refresh_cards()
        for child in self.editor_form.winfo_children():
            if isinstance(child, ctk.CTkEntry) and child.cget("textvariable") == str(self.item_name):
                child.focus_set()
                child.select_range(0, "end")
                break

    def select_card(self, uid, event=None):
        ctrl = bool(event and (event.state & 0x0004))
        if ctrl:
            if uid in self.selected_uids:
                self.selected_uids.remove(uid)
            else:
                self.selected_uids.add(uid)
        else:
            self.selected_uids = {uid}
        self.active_uid = uid if uid in self.selected_uids else (next(iter(self.selected_uids), None))
        self.load_active_item()
        self.refresh_cards()

    def load_active_item(self):
        item = self.get_item(self.active_uid)
        if not item:
            self.set_editor_enabled(False)
            self.preview_label.configure(image=None, text="Select a Curio")
            return
        self.set_editor_enabled(True)
        self.item_name.set(item.name)
        self.item_id.set(item.id)
        self.item_rarity.set(item.rarity)
        self.item_enabled.set(item.enabled)
        self.description_box.delete("1.0", "end")
        self.description_box.insert("1.0", item.description)
        self.set_image_on_label(item.source_path, self.preview_label, (285, 185), item.filename, preview=True)

    def set_editor_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for widget in self.editor_form.winfo_children():
            try:
                widget.configure(state=state)
            except Exception:
                pass
        self.apply_button.configure(state=state)

    def get_item(self, uid):
        return next((i for i in self.items if i.uid == uid), None)

    def apply_item_changes(self):
        item = self.get_item(self.active_uid)
        if not item:
            return
        name = self.item_name.get().strip()
        curio_id = slugify(self.item_id.get())
        if not name:
            messagebox.showerror(APP_NAME, "The display name cannot be empty.")
            return
        duplicate = next((i for i in self.items if i.uid != item.uid and i.id == curio_id), None)
        if duplicate:
            messagebox.showerror(APP_NAME, f'The ID "{curio_id}" is already used by {duplicate.name}.')
            return
        item.name = name
        item.id = curio_id
        item.rarity = self.item_rarity.get()
        item.description = self.description_box.get("1.0", "end").rstrip("\n")
        item.enabled = bool(self.item_enabled.get())
        self.status_var.set(f"Updated {item.name}")
        self.mark_dirty()
        self.refresh_cards()

    def reset_item_name(self):
        item = self.get_item(self.active_uid)
        if item:
            name = clean_display_name(item.filename)
            self.item_name.set(name)
            self.item_id.set(slugify(name))

    def update_bulk_bar(self):
        if len(self.selected_uids) > 1:
            self.bulk_text.configure(text=f"{len(self.selected_uids)} selected")
            self.bulk_bar.grid(row=3, column=0, padx=22, pady=(4, 8), sticky="ew")
        else:
            self.bulk_bar.grid_forget()

        # Important: cards_scroll is embedded in gallery_canvas with
        # create_window(). It must never be managed with grid/pack/place.
        # Doing so detaches it from the canvas and leaves the scrollbar
        # controlling an empty canvas.
        self.root.after_idle(self._update_gallery_scrollregion)

    def apply_bulk_rarity(self):
        for uid in self.selected_uids:
            item = self.get_item(uid)
            if item:
                item.rarity = self.bulk_rarity.get()
        self.mark_dirty()
        self.refresh_cards()

    def set_bulk_enabled(self, enabled):
        for uid in self.selected_uids:
            item = self.get_item(uid)
            if item:
                item.enabled = enabled
        self.status_var.set(f"{'Enabled' if enabled else 'Disabled'} {len(self.selected_uids)} Curio(s)")
        self.mark_dirty()
        self.load_active_item()
        self.refresh_cards()

    def remove_active_item(self):
        item = self.get_item(self.active_uid)
        if not item:
            return
        if not messagebox.askyesno(APP_NAME, f'Remove "{item.name}" from this set?'):
            return
        self.selected_uids = {item.uid}
        self.remove_selected(confirm=False)

    def remove_selected(self, confirm=True):
        if not self.selected_uids:
            return
        if confirm and not messagebox.askyesno(APP_NAME, f"Remove {len(self.selected_uids)} selected Curio(s)?"):
            return
        self.items = [i for i in self.items if i.uid not in self.selected_uids]
        self.selected_uids.clear()
        self.active_uid = None
        self.load_active_item()
        self.mark_dirty()
        self.refresh_cards()

    def set_image_on_label(self, path, label, size, fallback, preview=False):
        try:
            image = Image.open(path).convert("RGBA")
            ctk_image = ctk.CTkImage(light_image=image, dark_image=image, size=size)
            if preview:
                self.preview_image = ctk_image
            else:
                self.icon_image = ctk_image
            label.configure(image=ctk_image, text="")
        except Exception:
            label.configure(image=None, text=fallback)

    def save_project(self, save_as=False):
        path = self.project_path
        if save_as or not path:
            path = filedialog.asksaveasfilename(title="Save SetSmith project", defaultextension=".setsmith",
                                                filetypes=[("SetSmith project", "*.setsmith")])
        if not path:
            return False
        data = {
            "app_version": APP_VERSION,
            "set": {"name": self.set_name.get(), "id": self.set_id.get(), "description": self.set_description.get(),
                    "version": self.set_version.get(), "boost_multiplier": self.boost_multiplier.get(), "icon_path": self.icon_path},
            "items": [asdict(i) for i in self.items],
        }
        try:
            Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
            self.project_path = path
            self.clear_dirty()
            self.status_var.set(f"Saved {Path(path).name}")
            from datetime import datetime
            self.last_saved_var.set(f"Last saved: {datetime.now().strftime('%I:%M %p').lstrip('0')}")
            return True
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not save the project:\n\n{exc}")
            return False

    def open_project(self):
        if not self.confirm_discard_changes():
            return
        path = filedialog.askopenfilename(title="Open SetSmith project", filetypes=[("SetSmith project", "*.setsmith")])
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            info = data.get("set", {})
            self.set_name.set(info.get("name", "New Set"))
            self.set_id.set(info.get("id", "new_set"))
            self.set_description.set(info.get("description", ""))
            self.set_version.set(str(info.get("version", 1)))
            self.boost_multiplier.set(str(info.get("boost_multiplier", 1.0)))
            self.icon_path = info.get("icon_path", "")
            self.items = [CurioItem(**item) for item in data.get("items", [])]
            self.project_path = path
            if self.icon_path and Path(self.icon_path).exists():
                self.set_image_on_label(self.icon_path, self.icon_label, (215, 132), "Set icon")
            self.selected_uids.clear()
            self.active_uid = None
            self.refresh_cards()
            self.clear_dirty()
            self.last_saved_var.set(f"Opened: {Path(path).name}")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not open the project:\n\n{exc}")

    def import_existing_set(self):
        if not self.confirm_discard_changes():
            return
        folder = filedialog.askdirectory(title="Choose an existing Curio set folder")
        if not folder:
            return
        base = Path(folder)
        try:
            set_data = json.loads((base / "set.json").read_text(encoding="utf-8"))
            curios_data = json.loads((base / set_data.get("curios", "curios.json")).read_text(encoding="utf-8"))
            self.set_name.set(set_data.get("name", base.name))
            self.set_id.set(set_data.get("id", slugify(base.name)))
            self.set_description.set(set_data.get("description", ""))
            self.set_version.set(str(set_data.get("version", 1)))
            self.boost_multiplier.set(str(set_data.get("boost_multiplier", 1.0)))
            icon = base / set_data.get("icon", "icon.png")
            self.icon_path = str(icon.resolve()) if icon.exists() else ""
            self.items = []
            for raw in curios_data.get("curios", []):
                source = base / raw.get("image", "")
                self.items.append(CurioItem(str(uuid.uuid4()), str(source.resolve()), source.name,
                                            raw.get("id", slugify(source.stem)), raw.get("name", clean_display_name(source.name)),
                                            raw.get("rarity", "Common"), raw.get("description", ""), raw.get("enabled", True)))
            if self.icon_path:
                self.set_image_on_label(self.icon_path, self.icon_label, (215, 132), "Set icon")
            self.project_path = ""
            self.refresh_cards()
            self.mark_dirty()
            self.status_var.set(f"Imported {base.name}")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"That folder is not a valid Curio set:\n\n{exc}")

    def validate(self):
        errors = []
        if not self.set_name.get().strip(): errors.append("Set display name is missing.")
        if not self.icon_path or not Path(self.icon_path).is_file(): errors.append("Choose a valid set icon.")
        if not self.items: errors.append("The set has no Curios.")
        ids, filenames = set(), set()
        for item in self.items:
            if item.id in ids: errors.append(f'Duplicate Curio ID: "{item.id}".')
            ids.add(item.id)
            if item.filename.lower() in filenames: errors.append(f'Duplicate image filename: "{item.filename}".')
            filenames.add(item.filename.lower())
            if not Path(item.source_path).is_file(): errors.append(f"Missing image for {item.name}.")
        return errors

    def export_set(self):
        errors = self.validate()
        if errors:
            messagebox.showerror("Set cannot be exported", "\n".join(f"• {e}" for e in errors[:12]))
            return
        parent = filedialog.askdirectory(title="Choose where to export the finished set")
        if not parent:
            return
        target = Path(parent) / self.safe_folder_name(self.set_name.get().strip())
        if target.exists() and any(target.iterdir()):
            if not messagebox.askyesno(APP_NAME, f'"{target.name}" already exists. Replace it?'):
                return
            shutil.rmtree(target)
        try:
            images = target / "images"
            images.mkdir(parents=True)
            icon_source = Path(self.icon_path)
            icon_filename = "icon" + icon_source.suffix.lower()
            shutil.copy2(icon_source, target / icon_filename)
            for item in self.items:
                shutil.copy2(item.source_path, images / item.filename)
            set_id = slugify(self.set_id.get())
            set_json = {"format_version": 1, "id": set_id, "name": self.set_name.get().strip(),
                        "description": self.set_description.get(), "version": int(self.set_version.get()),
                        "icon": icon_filename, "curios": "curios.json", "boost_multiplier": float(self.boost_multiplier.get())}
            curios_json = {"format_version": 1, "set_id": set_id, "curios": [
                {"id": i.id, "name": i.name, "rarity": i.rarity, "description": i.description,
                 "image": f"images/{i.filename}", "enabled": i.enabled} for i in self.items]}
            (target / "set.json").write_text(json.dumps(set_json, indent=2), encoding="utf-8")
            (target / "curios.json").write_text(json.dumps(curios_json, indent=2), encoding="utf-8")
            self.status_var.set(f"Exported to {target}")
            if messagebox.askyesno("Export complete", "The set was exported successfully.\n\nOpen the folder now?"):
                self.open_folder(target)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"The set could not be exported:\n\n{exc}")

    def new_project(self):
        if not self.confirm_discard_changes(): return
        self.items.clear(); self.selected_uids.clear(); self.active_uid = None
        self.icon_path = ""; self.project_path = ""; self.set_id_manual = False
        self.set_name.set("New Set"); self.set_id.set("new_set"); self.set_description.set("")
        self.set_version.set("1"); self.boost_multiplier.set("1.0")
        self.icon_label.configure(image=None, text="Set icon\n\nClick to choose")
        self.load_active_item(); self.refresh_cards(); self.clear_dirty(); self.last_saved_var.set("Not saved yet"); self.status_var.set("New project")

    def confirm_discard_changes(self):
        if not self.dirty: return True
        result = messagebox.askyesnocancel(APP_NAME, "Save your current project before continuing?")
        if result is None: return False
        return self.save_project() if result else True

    def on_close(self):
        if self.confirm_discard_changes():
            if self._settings_save_job is not None:
                self.root.after_cancel(self._settings_save_job)
                self._settings_save_job = None
            self.save_window_settings()
            self.root.destroy()

    @staticmethod
    def safe_folder_name(name):
        return re.sub(r'[<>:"/\\|?*]', "", name).strip().rstrip(".") or "Curio Set"

    @staticmethod
    def open_folder(path):
        if sys.platform.startswith("win"): os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin": os.system(f'open "{path}"')
        else: os.system(f'xdg-open "{path}"')


def main():
    root = TkinterDnD.Tk() if DND_AVAILABLE else ctk.CTk()
    SetSmithApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
