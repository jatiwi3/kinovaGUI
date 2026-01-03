from kinova_control import (
    execute_joint_position,
    move_gripper,
    forward_x,
    back_x,
    forward_y,
    back_y,
    hoch,
    grip,
    release
)

import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import threading
import queue
import pandas as pd
import time
import os
import utilities

KINOVA_ARGS = utilities.parseConnectionArguments()


# Für JPEG/Resize
from PIL import Image, ImageTk

USERS = ["Domenik", "Cedric", "Jannis", "Prof. Lasowski"]
CURRENT_GRIP = 0.45

BOXES = [
    ("Box 1", "1111", "Lückenfüller Beschreibung 1"),
    ("Box 2", "2222", "Lückenfüller Beschreibung 2"),
    ("Box 3", "3333", "Lückenfüller Beschreibung 3"),
    ("Box 4", "4444", "Lückenfüller Beschreibung 4"),
    ("Box 5", "5555", "Lückenfüller Beschreibung 5"),
    ("Box 6", "6666", "Lückenfüller Beschreibung 6"),
]

from collections import deque

class AblageFIFO:
    """
    FIFO über feste Ablage-Spots (hier 1 und 2).
    Speichert pro Spot optional, welche Box/ID dort liegt (für Anzeige/Debug).
    """
    def __init__(self, spots=(1, 2)):
        self.spots = list(spots)
        self.queue = deque()          # Reihenfolge belegter Spots (ältester links)
        self.occupied = {s: None for s in self.spots}  # spot -> payload (z.B. Box-ID)

    def has_free_spot(self) -> bool:
        return any(self.occupied[s] is None for s in self.spots)

    def has_any(self) -> bool:
        return len(self.queue) > 0

    def next_free_spot(self) -> int:
        for s in self.spots:
            if self.occupied[s] is None:
                return s
        raise RuntimeError("Keine freie Ablage verfügbar (beide Spots belegt).")

    def put(self, payload=None) -> int:
        """Belegt den nächsten freien Spot und hängt ihn ans Ende der FIFO."""
        s = self.next_free_spot()
        self.occupied[s] = payload
        self.queue.append(s)
        return s

    def pop_oldest(self) -> tuple[int, object]:
        """Gibt den ältesten belegten Spot frei und liefert (spot, payload)."""
        if not self.queue:
            raise RuntimeError("Keine Box in Ablage (beide Spots leer).")
        s = self.queue.popleft()
        payload = self.occupied[s]
        self.occupied[s] = None
        return s, payload


def resource_path(*parts: str) -> Path:
    """Pfad relativ zur .py Datei (funktioniert auch gut mit PyInstaller)."""
    base = Path(__file__).resolve().parent
    return base.joinpath(*parts)

def configs_dir() -> Path:
    return Path(__file__).resolve().parent / "Configs"

def setup_file_path() -> Path:
    return configs_dir() / "setup_boxes.txt"

CONFIG_DIR = Path(__file__).resolve().parent / "Configs"
POSITIONS_FILE = CONFIG_DIR / "Positionen_LagerANG.txt"

DEFAULT_ROWS = [
    ("Box 1", "1111", "Lückenfüller Beschreibung 1"),
    ("Box 2", "2222", "Lückenfüller Beschreibung 2"),
    ("Box 3", "3333", "Lückenfüller Beschreibung 3"),
    ("Box 4", "4444", "Lückenfüller Beschreibung 4"),
    ("Box 5", "5555", "Lückenfüller Beschreibung 5"),
    ("Box 6", "6666", "Lückenfüller Beschreibung 6"),
]

def ensure_setup_file_exists():
    configs_dir().mkdir(parents=True, exist_ok=True)
    fp = setup_file_path()
    if not fp.exists():
        save_setup_rows(DEFAULT_ROWS)

def load_setup_rows() -> list[tuple[str, str, str]]:
    ensure_setup_file_exists()
    rows: list[tuple[str, str, str]] = []
    for line in setup_file_path().read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        # Fallback: wenn jemand aus Versehen ; benutzt
        if len(parts) < 3 and ";" in line:
            parts = line.split(";")
        # auf 3 Spalten bringen
        while len(parts) < 3:
            parts.append("")
        box, id_, desc = parts[0].strip(), parts[1].strip(), parts[2].strip()
        rows.append((box, id_, desc))
    return rows

def save_setup_rows(rows: list[tuple[str, str, str]]):
    ensure_setup_file_exists()
    content = "\n".join(f"{b}\t{i}\t{d}" for b, i, d in rows) + "\n"
    setup_file_path().write_text(content, encoding="utf-8")

def load_box_mapping() -> dict[str, str]:
    """
    Liefert Mapping:
    ID -> Box-Name
    z.B. "1111" -> "Box 1"
    """
    rows = load_setup_rows()  # nutzt deine bestehende Funktion
    mapping = {}
    for box_name, box_id, _desc in rows:
        mapping[box_id.strip()] = box_name.strip()
    return mapping

def resolve_box_action(action: str, box_id: str) -> str:
    """
    action: 'holen' oder 'wegbringen'
    box_id: '1111' ... '7777'

    Rückgabe z.B.:
    'Holen Box 1'
    """
    mapping = load_box_mapping()

    if box_id not in mapping:
        raise ValueError(f"Unbekannte Box-ID: {box_id}")

    box_name = mapping[box_id]

    if action == "holen":
        return f"Holen {box_name}"
    elif action == "wegbringen":
        return f"Wegbringen {box_name}"
    else:
        raise ValueError(f"Unbekannte Aktion: {action}")

class FlowApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("FLOW")
        self.geometry("800x520")
        self.minsize(700, 450)

        # --- Bilder laden & merken (sonst werden sie von Tk "gegc" und verschwinden) ---
        self.images = {}
        self._load_images()

        # App-Icon (Fenster-Icon)
        # iconbitmap nimmt am liebsten .ico – png geht teils auch, aber ist Windows-abhängig
        # -> Wenn du ein .ico hast: self.iconbitmap(resource_path("Bilder", "Flow_icon.ico"))
        try:
            self.iconphoto(True, self.images["flow_icon"])  # PNG als Icon (klappt oft)
        except Exception:
            pass

        self.selected_user = tk.StringVar(value="")
        self.ablage = AblageFIFO(spots=(1, 2))

        container = ttk.Frame(self, padding=12)
        container.pack(fill="both", expand=True)

        self.frames = {}
        for F in (UserSelectFrame, ProductFrame, SetupFrame, ProductActionFrame):
            frame = F(parent=container, app=self)
            self.frames[F.__name__] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self.show("UserSelectFrame")

    def _load_images(self):
        # Icons (PNG)
        self.images["flow_icon"] = self._load_png("Flow_icon.png", (64, 64))
        self.images["user_icon"] = self._load_png("User_icon.png", (44, 44))
        self.images["add_icon"] = self._load_png("Add_icon.png", (44, 44))

        # Produktbilder (JPEG)
        self.images["produkt1"] = self._load_img("Produkt1.jpeg", (180, 120))
        self.images["produkt2"] = self._load_img("Produkt2.jpeg", (180, 120))
        self.images["produkt3"] = self._load_img("Produkt3.jpeg", (180, 120))

    def _load_png(self, filename: str, size: tuple[int, int]) -> tk.PhotoImage:
        p = resource_path("Bilder", filename)
        img = Image.open(p).convert("RGBA").resize(size, Image.LANCZOS)
        return ImageTk.PhotoImage(img)

    def _load_img(self, filename: str, size: tuple[int, int]) -> ImageTk.PhotoImage:
        p = resource_path("Bilder", filename)
        img = Image.open(p).convert("RGB").resize(size, Image.LANCZOS)
        return ImageTk.PhotoImage(img)

    def show(self, name: str):
        self.frames[name].tkraise()

class UserSelectFrame(ttk.Frame):
    def __init__(self, parent, app: FlowApp):
        super().__init__(parent)
        self.app = app

        title = ttk.Label(self, text="Willkommen bei FLOW", font=("Segoe UI", 22, "bold"))
        title.pack(pady=(10, 20))

        # Logo/Icon oben
        logo = ttk.Label(self, image=self.app.images["flow_icon"])
        logo.pack(pady=(0, 10))

        card = ttk.Frame(self, padding=18)
        card.pack(expand=True)

        ttk.Label(card, text="Bitte User auswählen:", font=("Segoe UI", 12)).pack(pady=(0, 10))

        grid = ttk.Frame(card)
        grid.pack()

        for i, user in enumerate(USERS):
            btn = ttk.Button(
                grid,
                text=user,
                image=self.app.images["user_icon"],
                compound="left",
                command=lambda u=user: self.choose_user(u),
            )
            r, c = divmod(i, 2)
            btn.grid(row=r, column=c, padx=12, pady=12, ipadx=14, ipady=10, sticky="ew")

        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

    def choose_user(self, user: str):
        self.app.selected_user.set(user)
        self.app.show("ProductFrame")

class ProductFrame(ttk.Frame):
    def __init__(self, parent, app: FlowApp):
        super().__init__(parent)
        self.app = app

        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 8))

        self.title_lbl = ttk.Label(header, text="", font=("Segoe UI", 18, "bold"))
        self.title_lbl.pack(side="left")

        ttk.Button(header, text="← User wechseln", command=lambda: app.show("UserSelectFrame")).pack(side="right")

        ttk.Separator(self).pack(fill="x", pady=10)

        center = ttk.Frame(self, padding=10)
        center.pack(expand=True)

        # Produkt-Kacheln (Bild + Button)
        grid = ttk.Frame(center)
        grid.pack()

        self._product_tile(
            grid, 0, "Produkt 1", app.images["produkt1"],
            lambda: self.open_product("Produkt 1")
        )
        self._product_tile(
            grid, 1, "Produkt 2", app.images["produkt2"],
            lambda: self.open_product("Produkt 2")
        )
        self._product_tile(
            grid, 2, "Produkt 3", app.images["produkt3"],
            lambda: self.open_product("Produkt 3")
        )

        # Setup Button mit Add Icon
        setup = ttk.Button(
            center,
            text="Setup",
            image=app.images["add_icon"],
            compound="left",
            command=lambda: app.show("SetupFrame"),
        )
        setup.pack(pady=18, ipadx=16, ipady=10)

        self.status = ttk.Label(self, text="", font=("Segoe UI", 10))
        self.status.pack()

        self.app.selected_user.trace_add("write", self.refresh_title)
        self.refresh_title()

    def _product_tile(self, parent, col: int, title: str, img, cmd):
        tile = ttk.Frame(parent, padding=10)
        tile.grid(row=0, column=col, padx=12, pady=12, sticky="n")

        ttk.Label(tile, image=img).pack()
        ttk.Button(tile, text=title, command=cmd).pack(pady=(8, 0), ipadx=10, ipady=6)

    def refresh_title(self, *args):
        u = self.app.selected_user.get().strip()
        self.title_lbl.config(text=f"User: {u}" if u else "User:")

    def fake_action(self, name: str):
        self.status.config(text=f"{name} geklickt (Platzhalter).")

    def open_product(self, name: str):
        frame: ProductActionFrame = self.app.frames["ProductActionFrame"]
        frame.set_product(name)
        self.app.show("ProductActionFrame")

class ProductActionFrame(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app

        self.product_name = tk.StringVar(value="")

        self.held_action_name = None  # z.B. "Holen Box 4" / "Wegbringen Box 2"
        self.held_box_id = None  # z.B. "4444"

        # ---------- Header ----------
        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 10))

        self.title_lbl = ttk.Label(top, text="", font=("Segoe UI", 18, "bold"))
        self.title_lbl.pack(side="left")

        ttk.Button(
            top,
            text="← Zurück",
            command=lambda: app.show("ProductFrame")
        ).pack(side="right")

        ttk.Separator(self).pack(fill="x", pady=10)

        # ---------- Content ----------
        content = ttk.Frame(self, padding=10)
        content.pack(expand=True, fill="both")

        # --- Box holen ---
        holen_frame = ttk.LabelFrame(content, text="Box holen", padding=10)
        holen_frame.grid(row=0, column=0, padx=10, pady=10, sticky="n")

        self._create_box_buttons(
            holen_frame,
            action="holen"
        )

        # --- Box wegbringen ---
        wegbringen_frame = ttk.LabelFrame(content, text="Box wegbringen", padding=10)
        wegbringen_frame.grid(row=0, column=1, padx=10, pady=10, sticky="n")

        self._create_box_buttons(
            wegbringen_frame,
            action="wegbringen"
        )

        # --- Aktionen ---
        action_frame = ttk.LabelFrame(content, text="Aktion", padding=10)
        action_frame.grid(row=1, column=0, columnspan=2, pady=20)

        ttk.Button(
            action_frame,
            text="Greifen",
            command=lambda: self._action("Greifen")
        ).grid(row=0, column=0, padx=20, ipadx=20, ipady=10)

        ttk.Button(
            action_frame,
            text="Ablegen",
            command=lambda: self._action("Ablegen")
        ).grid(row=0, column=1, padx=20, ipadx=20, ipady=10)

        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)

        self.status_var = tk.StringVar(value="Bereit")
        self.status_queue = queue.Queue()

        ttk.Label(
            self,
            textvariable=self.status_var,
            foreground="blue",
            font=("Segoe UI", 11, "italic")
        ).pack(anchor="w", pady=(8, 0))

        self.after(100, self._poll_status_queue)

    def set_product(self, name: str):
        self.product_name.set(name)
        self.title_lbl.config(text=f"{name} – Aktionen")

    def _create_box_buttons(self, parent, action: str):
        box_ids = ["1111", "2222", "3333", "4444", "5555", "6666", "7777"]

        for i, box_id in enumerate(box_ids):
            ttk.Button(
                parent,
                text=f"Box {box_id}",
                command=lambda b=box_id: self._box_action(action, b),
                width=14
            ).grid(row=i // 2, column=i % 2, padx=6, pady=6, sticky="ew")

    def _box_action(self, action: str, box_id: str):
        try:
            resolved = resolve_box_action(action, box_id)
            self.status_var.set(f"Starte: {resolved}")

            threading.Thread(
                target=run_robot_action,
                args=(resolved, self.status_queue),
                daemon=True
            ).start()

            # ✅ HIER – NACH "Box holen"
            if action == "holen":
                self.held_action_name = resolved
                self.held_box_id = box_id

        except Exception as e:
            messagebox.showerror("Fehler", str(e))

    def _action(self, name: str):
        try:
            if name == "Ablegen":
                if not self.held_action_name:
                    messagebox.showwarning("Hinweis", "Keine Box geholt. Erst 'Box holen' klicken.")
                    return

                # freien Spot wählen (1 sonst 2)
                spot = self.app.ablage.put(payload=self.held_box_id)
                action_name = f"Ablegen Ablage {spot}"

                self.status_var.set(f"Starte: {action_name}")
                threading.Thread(
                    target=run_robot_action,
                    args=(action_name, self.status_queue),
                    daemon=True
                ).start()

                # Nach dem Ablegen ist nichts mehr "in der Hand"
                self.held_action_name = None
                self.held_box_id = None

            elif name == "Greifen":
                # ältesten belegten Spot holen (FIFO)
                spot, payload = self.app.ablage.pop_oldest()
                action_name = f"Greifen Ablage {spot}"

                self.status_var.set(f"Starte: {action_name}")
                threading.Thread(
                    target=run_robot_action,
                    args=(action_name, self.status_queue),
                    daemon=True
                ).start()

                # Nach dem Greifen hast du wieder etwas "in der Hand"
                # (payload ist z.B. die Box-ID, falls du sie weiter verwenden willst)
                self.held_action_name = action_name
                self.held_box_id = payload

            else:
                print(f"[{self.product_name.get()}] Aktion: {name}")

        except Exception as e:
            messagebox.showerror("Fehler", str(e))

    def _poll_status_queue(self):
        try:
            while True:
                msg = self.status_queue.get_nowait()
                self.status_var.set(msg)
        except queue.Empty:
            pass
        self.after(100, self._poll_status_queue)

class SetupFrame(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 10))

        ttk.Label(top, text="Setup", font=("Segoe UI", 18, "bold")).pack(side="left")
        ttk.Button(top, text="← Zurück", command=lambda: app.show("ProductFrame")).pack(side="right")

        ttk.Separator(self).pack(fill="x", pady=10)

        # Buttons
        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=(0, 10))

        ttk.Button(actions, text="Neu laden", command=self.reload_table).pack(side="left")
        ttk.Button(actions, text="Speichern", command=self.save_table).pack(side="left", padx=8)

        self.info_lbl = ttk.Label(actions, text="")
        self.info_lbl.pack(side="right")

        # Table
        table_frame = ttk.Frame(self)
        table_frame.pack(fill="both", expand=True)

        self.columns = ("box", "id", "beschreibung")
        self.tree = ttk.Treeview(table_frame, columns=self.columns, show="headings", height=12)
        self.tree.heading("box", text="Box")
        self.tree.heading("id", text="ID")
        self.tree.heading("beschreibung", text="Beschreibung")

        self.tree.column("box", width=140, anchor="w")
        self.tree.column("id", width=110, anchor="center")
        self.tree.column("beschreibung", width=520, anchor="w")

        vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")

        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        # Editing helper
        self._edit_entry: tk.Entry | None = None
        self._edit_item = None
        self._edit_col = None

        self.tree.bind("<Double-1>", self._on_double_click)

        # Initial load
        self.reload_table()

    def reload_table(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

        rows = load_setup_rows()
        if not rows:
            rows = DEFAULT_ROWS

        for row in rows:
            self.tree.insert("", "end", values=row)

        self.info_lbl.config(text=str(setup_file_path()))

    def save_table(self):
        rows: list[tuple[str, str, str]] = []
        for item in self.tree.get_children():
            vals = self.tree.item(item, "values")
            box = str(vals[0]).strip()
            id_ = str(vals[1]).strip()
            desc = str(vals[2]).strip()
            rows.append((box, id_, desc))

        # Optional: Basic validation
        if len(rows) < 1:
            messagebox.showwarning("Hinweis", "Keine Zeilen zum Speichern vorhanden.")
            return

        save_setup_rows(rows)
        messagebox.showinfo("Gespeichert", f"Gespeichert nach:\n{setup_file_path()}")

    def _on_double_click(self, event):
        # welche Zelle?
        region = self.tree.identify("region", event.x, event.y)
        if region != "cell":
            return

        item = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)  # "#1", "#2", "#3"
        if not item or not col:
            return

        col_index = int(col.replace("#", "")) - 1
        column_id = self.columns[col_index]

        # Bounding box der Zelle
        x, y, w, h = self.tree.bbox(item, col)
        if w <= 0 or h <= 0:
            return

        # alten Editor schließen
        self._close_editor(commit=False)

        # aktuellen Wert holen
        old_value = self.tree.set(item, column_id)

        # Entry über die Zelle legen
        self._edit_entry = tk.Entry(self.tree)
        self._edit_entry.insert(0, old_value)
        self._edit_entry.select_range(0, tk.END)
        self._edit_entry.focus_set()

        self._edit_item = item
        self._edit_col = column_id

        self._edit_entry.place(x=x, y=y, width=w, height=h)

        # Enter = übernehmen, Esc = abbrechen, Fokusverlust = übernehmen
        self._edit_entry.bind("<Return>", lambda e: self._close_editor(commit=True))
        self._edit_entry.bind("<Escape>", lambda e: self._close_editor(commit=False))
        self._edit_entry.bind("<FocusOut>", lambda e: self._close_editor(commit=True))

    def _close_editor(self, commit: bool):
        if not self._edit_entry:
            return

        if commit and self._edit_item and self._edit_col:
            new_value = self._edit_entry.get().strip()
            self.tree.set(self._edit_item, self._edit_col, new_value)

        self._edit_entry.destroy()
        self._edit_entry = None
        self._edit_item = None
        self._edit_col = None

def load_positions_ang():
    df = pd.read_csv(POSITIONS_FILE, sep=";", encoding="utf-8-sig")
    df["Position"] = df["Position"].astype(str).str.strip()
    joint_cols = [c for c in df.columns if c.startswith("J")]
    return df, joint_cols

def run_robot_action(action_name: str, status_queue: queue.Queue):
    """
    Läuft im Thread!
    """
    global CURRENT_GRIP

    try:
        status_queue.put(f"Starte {action_name}")

        # 1) Aktionen laden
        actions = load_action_sequence(action_name)
        status_queue.put(f"{len(actions)} Schritte geladen")

        # 2) Positionen laden
        pos_df, joint_cols = load_positions_ang()
        pos_lookup = {
            row["Position"]: row for _, row in pos_df.iterrows()
        }

        # 3) Verbindung (Kinova)
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        import utilities
        from kortex_api.autogen.client_stubs.BaseClientRpc import BaseClient

        with utilities.DeviceConnection.createTcpConnection(KINOVA_ARGS) as router:
            base = BaseClient(router)

            for raw_step in actions:
                step = raw_step.strip()
                status_queue.put(f"Aktuell: {step}")

                # --- RELATIVE / SPEZIAL-AKTIONEN ZUERST ---
                if step == "ForwardX":
                    forward_x(base, CURRENT_GRIP)

                elif step == "BackX":
                    back_x(base, CURRENT_GRIP)

                elif step == "ForwardY":
                    forward_y(base, CURRENT_GRIP)

                elif step == "BackY":
                    back_y(base, CURRENT_GRIP)

                elif step == "Hoch":
                    hoch(base, CURRENT_GRIP)

                elif step == "Grip":
                    CURRENT_GRIP = grip(base)
                    move_gripper(base, CURRENT_GRIP)

                elif step == "Release":
                    CURRENT_GRIP = release(base)
                    move_gripper(base, CURRENT_GRIP)

                # --- ANGULAR POSITIONEN ---
                elif step in pos_lookup:
                    row = pos_lookup[step]
                    joint_values = [
                        float(row[c]) for c in joint_cols
                        if not pd.isna(row[c])
                    ]
                    execute_joint_position(
                        base,
                        joint_values,
                        gripper_pos=CURRENT_GRIP
                    )

                # --- UNBEKANNT ---
                else:
                    status_queue.put(f"⚠ Unbekannter Schritt: '{step}'")

        status_queue.put("Fertig ✅")

    except Exception as e:
        status_queue.put(f"Fehler ❌: {e}")

def load_action_sequence(action_name: str) -> list[str]:
    """
    action_name z.B. 'Holen Box 1'
    Datei: 'Holen Box 1.txt'
    """
    file_path = CONFIG_DIR / f"{action_name}.txt"

    if not file_path.exists():
        raise FileNotFoundError(f"Aktionsdatei fehlt: {file_path}")

    lines = file_path.read_text(encoding="utf-8").splitlines()
    return [l.strip() for l in lines if l.strip()]

if __name__ == "__main__":
    FlowApp().mainloop()
