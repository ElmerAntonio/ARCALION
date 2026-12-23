"""Interfaz de escritorio de Arcalion."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .core import TYPES, catalog, copy_selected, create_session


def documents() -> Path:
    folder = Path.home() / "Documents"
    return folder if folder.is_dir() else Path.home()


def size_label(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


class App:
    def __init__(self, window: tk.Tk):
        self.win = window
        window.title("Arcalion — Tus datos merecen volver")
        window.geometry("1040x690")
        window.minsize(760, 510)
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.closing = False
        self.entries = []
        self.selected = set()
        self.nodes = {}
        self.node_members = {}
        self.source = None
        self.parent = documents()
        self.query = tk.StringVar()
        self.kind = tk.StringVar(value="Todos")
        self.status = tk.StringVar(value="Elige una carpeta o unidad para comenzar.")
        self.location = tk.StringVar(value="Sin origen seleccionado")
        self.destination = tk.StringVar(value=str(self.parent))
        self.total = tk.StringVar(value="0 seleccionados")
        self._build()
        self.query.trace_add("write", lambda *_: self.render())
        self.kind.trace_add("write", lambda *_: self.render())
        self.win.after(100, self.poll)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self):
        style = ttk.Style(self.win)
        style.theme_use("clam")
        style.configure(".", font=("Arial", 10), background="#f2f6f8", foreground="#10283f")
        style.configure("TButton", padding=(12, 7))
        style.configure("Primary.TButton", background="#087f8c", foreground="white", padding=(16, 9))
        style.map("Primary.TButton", background=[("active", "#066873"), ("disabled", "#9caeb8")])
        style.configure("Treeview", background="white", fieldbackground="white", rowheight=26)
        style.configure("Treeview.Heading", background="#dde8ec", font=("Arial", 10, "bold"))
        header = tk.Frame(self.win, bg="#10283f", padx=22, pady=13)
        header.pack(fill="x")
        tk.Label(header, text="ARCALION", bg="#10283f", fg="white", font=("Arial", 22, "bold")).pack(anchor="w")
        tk.Label(header, text="Tus datos merecen volver", bg="#10283f", fg="#f2b84b", font=("Arial", 10)).pack(anchor="w")
        body = ttk.Frame(self.win, padding=16)
        body.pack(fill="both", expand=True)
        source_bar = ttk.Frame(body)
        source_bar.pack(fill="x")
        self.choose = ttk.Button(source_bar, text="Elegir origen", command=self.choose_source)
        self.choose.pack(side="left")
        ttk.Label(source_bar, textvariable=self.location).pack(side="left", padx=12)
        filters = ttk.Frame(body)
        filters.pack(fill="x", pady=(14, 8))
        ttk.Label(filters, text="Buscar").pack(side="left")
        ttk.Entry(filters, textvariable=self.query, width=24).pack(side="left", padx=(6, 12))
        ttk.Combobox(filters, textvariable=self.kind, state="readonly", width=14,
                     values=["Todos", *TYPES, "Otros"]).pack(side="left")
        self.all_btn = ttk.Button(filters, text="Seleccionar todo", command=lambda: self.select_all(True))
        self.all_btn.pack(side="right")
        self.none_btn = ttk.Button(filters, text="Quitar selección", command=lambda: self.select_all(False))
        self.none_btn.pack(side="right", padx=6)
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("check", "type", "size"), show="tree headings")
        for col, label, width, stretch in [
            ("#0", "Carpeta / archivo", 520, True), ("check", "Elegir", 65, False),
            ("type", "Tipo", 110, False), ("size", "Tamaño", 95, False),
        ]:
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, stretch=stretch, anchor="w" if col == "#0" else "center")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<Button-1>", self.toggle)
        self.tree.bind("<space>", self.toggle_focused)
        ttk.Label(body, text="Pulsa la casilla de una carpeta o archivo para cambiar su selección.").pack(anchor="w", pady=(5, 0))
        foot = ttk.Frame(body)
        foot.pack(fill="x", pady=(12, 0))
        ttk.Label(foot, text="Guardar en").pack(side="left")
        ttk.Label(foot, textvariable=self.destination).pack(side="left", padx=8)
        self.dest_btn = ttk.Button(foot, text="Cambiar", command=self.choose_destination)
        self.dest_btn.pack(side="left")
        ttk.Label(foot, textvariable=self.total).pack(side="right")
        self.bar = ttk.Progressbar(body, mode="determinate")
        self.bar.pack(fill="x", pady=(12, 5))
        bottom = ttk.Frame(body)
        bottom.pack(fill="x")
        ttk.Label(bottom, textvariable=self.status, wraplength=540).pack(side="left")
        self.go = ttk.Button(bottom, text="Guardar selección", style="Primary.TButton", command=self.start_copy)
        self.go.pack(side="right")
        self.cancel = ttk.Button(bottom, text="Cancelar", command=self.cancel_work, state="disabled")
        self.cancel.pack(side="right", padx=6)
        self.go.configure(state="disabled")

    def set_busy(self, value):
        self.busy = value
        for button in (self.choose, self.all_btn, self.none_btn, self.dest_btn):
            button.configure(state="disabled" if value else "normal")
        self.cancel.configure(state="normal" if value else "disabled")
        self.update_total()

    def choose_source(self):
        folder = filedialog.askdirectory(title="Elegir carpeta o unidad de origen", mustexist=True)
        if not folder:
            return
        self.source = Path(folder)
        self.location.set(str(self.source))
        self.entries = []
        self.selected.clear()
        self.render()
        self.stop.clear()
        self.set_busy(True)
        self.status.set("Leyendo la lista de archivos accesibles…")
        self.bar.configure(mode="indeterminate")
        self.bar.start(12)

        def worker():
            try:
                entries, errors = catalog(self.source, self.stop)
                self.events.put(("catalog", entries, errors))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def choose_destination(self):
        folder = filedialog.askdirectory(title="Carpeta para guardar las copias", initialdir=str(self.parent))
        if folder:
            self.parent = Path(folder)
            self.destination.set(folder)

    def render(self):
        if not hasattr(self, "tree"):
            return
        self.tree.delete(*self.tree.get_children())
        self.nodes = {}
        self.node_members = {}
        query, kind = self.query.get().casefold(), self.kind.get()
        for i, entry in enumerate(self.entries):
            if kind != "Todos" and entry.category != kind:
                continue
            if query and query not in str(entry.relative).casefold():
                continue
            parent = ""
            parts = entry.relative.parts
            for depth in range(1, len(parts)):
                key = str(Path(*parts[:depth]))
                if key not in self.nodes:
                    node = self.tree.insert(parent, "end", text=parts[depth - 1], values=("", "Carpeta", ""))
                    self.nodes[key] = node
                    self.node_members[node] = set()
                parent = self.nodes[key]
                self.node_members[parent].add(i)
            node = self.tree.insert(parent, "end", text=parts[-1], values=("", entry.category, size_label(entry.size)))
            self.node_members[node] = {i}
        self.refresh_checks()

    def refresh_checks(self):
        for node, members in self.node_members.items():
            n = len(members & self.selected)
            mark = "☑" if n == len(members) else "◩" if n else "☐"
            self.tree.set(node, "check", mark)
        self.update_total()

    def update_total(self):
        self.total.set(f"{len(self.selected)} seleccionados")
        self.go.configure(state="normal" if self.selected and not self.busy else "disabled")

    def toggle(self, event):
        if self.busy or self.tree.identify_column(event.x) != "#1":
            return
        self.toggle_node(self.tree.identify_row(event.y))

    def toggle_focused(self, _):
        if not self.busy:
            self.toggle_node(self.tree.focus())
        return "break"

    def toggle_node(self, node):
        members = self.node_members.get(node, set())
        if members <= self.selected:
            self.selected.difference_update(members)
        else:
            self.selected.update(members)
        self.refresh_checks()

    def select_all(self, value):
        if self.busy:
            return
        if value:
            self.selected = set(range(len(self.entries)))
        else:
            self.selected.clear()
        self.refresh_checks()

    def start_copy(self):
        if self.busy or not self.selected:
            return
        chosen = [self.entries[i] for i in sorted(self.selected)]
        self.stop.clear()
        self.set_busy(True)
        self.bar.configure(mode="determinate", maximum=len(chosen), value=0)
        self.status.set("Guardando y verificando archivos…")
        parent = self.parent

        def worker():
            try:
                target = create_session(parent)
                counts = copy_selected(chosen, target, self.stop,
                                       lambda n, state: self.events.put(("progress", n, state)))
                self.events.put(("done", target, counts))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def cancel_work(self):
        self.stop.set()
        self.status.set("Cancelando al terminar la lectura actual…")

    def poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "progress":
                    self.bar.configure(value=event[1])
                    self.status.set(f"Archivo {event[1]} · {event[2]}")
                elif kind == "catalog":
                    self.bar.stop()
                    self.bar.configure(mode="determinate", value=0)
                    self.entries, errors = event[1:]
                    self.selected = set(range(len(self.entries)))
                    self.set_busy(False)
                    self.render()
                    self.status.set(f"{len(self.entries)} archivos detectados. {len(errors)} avisos de lectura.")
                elif kind == "done":
                    self.set_busy(False)
                    target, counts = event[1:]
                    self.status.set(f"Guardados: {counts['Verificado']} · Fallos: {counts['Falló']} · {target}")
                elif kind == "error":
                    self.bar.stop()
                    self.set_busy(False)
                    self.status.set("No se pudo completar la operación.")
                    if not self.closing:
                        messagebox.showerror("Arcalion", event[1], parent=self.win)
        except queue.Empty:
            pass
        if self.closing and not self.busy:
            self.win.destroy()
        else:
            self.win.after(100, self.poll)

    def close(self):
        if self.busy:
            self.closing = True
            self.cancel_work()
        else:
            self.win.destroy()


def main():
    window = tk.Tk()
    App(window)
    window.mainloop()
