"""Interfaz de escritorio de Arcalion."""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import theme
from .core import (CANCELLED, DAMAGED, FAILED, FILE_ISSUE, FOLDER_ISSUE, TYPES, VERIFIED, catalog, copy_selected,
                   create_session, existing, explain, free_space)
from .drives import Drive, drives, restart_as_admin, same_drive
from .folders import documents, open_folder
from .model import ALL_KINDS, Folder, Selection
from .recovery.common import FAIR, POOR
from .recovery.scan import scan
from .recovery.source import Source

PAGE = 500              # filas que se añaden de una vez dentro de una carpeta
AUTO_EXPAND = 200       # resultados de búsqueda que se muestran ya desplegados
DETAIL_ROWS = 1000      # filas de la ventana de detalles
FILTER_DELAY = 180      # milisegundos de espera al escribir en el buscador
MARKS = {True: "☑", False: "☐", None: "◩"}


def size_label(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def files_label(n: int) -> str:
    return f"{n:,} archivo" + ("" if n == 1 else "s")


def shorten(text: str, limit: int = 70) -> str:
    """Recorta por el centro: el principio y el final identifican mejor una ruta."""
    if len(text) <= limit:
        return text
    head = limit // 3
    return f"{text[:head]}…{text[-(limit - head - 1):]}"


def printable(text: str) -> str:
    """Hace visible cualquier nombre, incluso los que no son texto válido."""
    text = text.encode("utf-8", "replace").decode("utf-8")
    return "".join(c if c.isprintable() else "�" for c in text)


def issues_summary(issues) -> str:
    parts = []
    for kind, one, many in ((FOLDER_ISSUE, "carpeta sin leer", "carpetas sin leer"),
                            (FILE_ISSUE, "archivo sin leer", "archivos sin leer")):
        count = sum(issue.kind == kind for issue in issues)
        if count:
            parts.append(f"{count:,} {one if count == 1 else many}")
    omitted = sum(issue.kind not in (FOLDER_ISSUE, FILE_ISSUE) for issue in issues)
    if omitted:
        parts.append(f"{omitted:,} " + ("enlace omitido" if omitted == 1 else "enlaces u otros elementos omitidos"))
    return " · ".join(parts)


def can_be_saved(entry) -> bool:
    return entry.quality != POOR


class Details(tk.Toplevel):
    """Lista consultable que no bloquea la ventana principal."""

    def __init__(self, app: App, title: str, summary: str, headings: tuple[str, str, str],
                 rows: list[tuple[str, str, str]], action: tuple[str, object] | None = None):
        super().__init__(app.win, background=theme.BG)
        self.title(f"Arcalion — {title}")
        self.geometry(f"{app.px(820)}x{app.px(420)}")
        self.transient(app.win)
        self.rows = rows
        body = tk.Frame(self, background=theme.BG, padx=app.px(16), pady=app.px(16))
        body.pack(fill="both", expand=True)
        if len(rows) > DETAIL_ROWS:
            summary += f"\nSe muestran {DETAIL_ROWS:,} de {len(rows):,}. «Copiar lista» incluye todos."
        ttk.Label(body, text=summary, wraplength=app.px(780), justify="left").pack(anchor="w", pady=(0, app.px(8)))
        buttons = tk.Frame(body, background=theme.BG)
        buttons.pack(side="bottom", fill="x", pady=(app.px(10), 0))
        app.button(buttons, "Cerrar", self.destroy).pack(side="right")
        app.button(buttons, "Copiar lista", self.copy).pack(side="right", padx=app.px(6))
        if action:
            app.button(buttons, *action, "accent").pack(side="left")
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        self.table = ttk.Treeview(frame, columns=("a", "b", "c"), show="headings")
        for column, heading, width in zip("abc", headings, (140, 360, 250)):
            self.table.heading(column, text=heading, anchor="w")
            self.table.column(column, width=app.px(width), stretch=column != "a")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        for row in rows[:DETAIL_ROWS]:
            self.table.insert("", "end", values=[printable(cell) for cell in row])
        self.bind("<Escape>", lambda _: self.destroy())
        theme.dark_title(self)

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append("\n".join("\t".join(printable(cell) for cell in row) for row in self.rows))


class App:
    def __init__(self, window: tk.Tk):
        self.win = window
        self.scale = max(1.0, window.winfo_fpixels("1i") / 96)
        window.title("Arcalion — Tus datos merecen volver")
        window.geometry(f"{self.px(1080)}x{self.px(720)}")
        window.minsize(self.px(860), self.px(600))
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = ""              # "", "catalog", "scan" o "copy"
        self.closing = False
        self.work = None            # avance más reciente, escrito por el hilo de trabajo
        self.model = Selection()
        self.items = {}             # fila -> carpeta o índice de archivo
        self.more = {}              # fila «Mostrar más» -> (carpeta, posición)
        self.marks = {}             # fila -> marca dibujada
        self.opened = set()         # carpetas desplegadas por el usuario
        self.source = None          # carpeta que se copia
        self.drive = None           # unidad que se recupera
        self.reader = None          # lectura abierta de esa unidad
        self.parent = documents()
        self.free = None
        self.same = None            # si el destino está en la unidad que se recupera
        self.issues = []            # filas de avisos: clase, ubicación y motivo
        self.outcome = None
        self.details = None
        self.filter_job = None
        self.query = tk.StringVar()
        self.kind = tk.StringVar(value=ALL_KINDS)
        self.status = tk.StringVar()
        self.location = tk.StringVar()
        self.destination = tk.StringVar()
        self.space = tk.StringVar()
        self.total = tk.StringVar()
        self.scope = tk.StringVar()
        self.fonts = theme.Fonts(window)
        theme.apply(window, self.fonts, self.px)
        self._build_header()
        self.home = tk.Frame(window, background=theme.BG, padx=self.px(24))
        self.page = tk.Frame(window, background=theme.BG, padx=self.px(24))
        self._build_home()
        self._build_page()
        self.query.trace_add("write", lambda *_: self.schedule_filter())
        self.kind.trace_add("write", lambda *_: self.apply_filter())
        self.show_destination()
        self.update_total()
        self.go_home()
        self.win.after(100, self.poll)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        theme.dark_title(window)

    def px(self, n: int) -> int:
        return round(n * self.scale)

    # Construcción

    def button(self, parent, text: str, command, kind: str = "plain", state: str = "normal") -> theme.Button:
        return theme.Button(parent, text, command, kind, self.fonts, self.px, state)

    def label(self, parent, text="", color=theme.TEXT, style=None, **options) -> tk.Label:
        key = "textvariable" if isinstance(text, tk.Variable) else "text"
        return tk.Label(parent, **{key: text}, background=parent.cget("background"), foreground=color,
                        font=style or self.fonts.base, justify="left", anchor="w", **options)

    def frame(self, parent) -> tk.Frame:
        return tk.Frame(parent, background=parent.cget("background"))

    def _build_header(self):
        px = self.px
        header = tk.Frame(self.win, background=theme.SURFACE, padx=px(24), pady=px(12))
        header.pack(fill="x")
        self.label(header, "ARCALION", style=self.fonts.heading).pack(side="left")
        self.label(header, "Tus datos merecen volver", theme.GREEN).pack(side="left", padx=px(14))
        self.back_btn = self.button(header, "Volver al inicio", self.go_home)

    def _build_home(self):
        px, home = self.px, self.home
        self.label(home, "¿Dónde están tus archivos?", style=self.fonts.title).pack(anchor="w", pady=(px(22), px(4)))
        self.label(home, "Recupera archivos borrados de una unidad, o copia los que todavía puedes ver.",
                   theme.MUTED).pack(anchor="w", pady=(0, px(16)))
        self.label(home, "Arcalion solo lee el origen. Si borraste algo por error, no guardes nada más en esa unidad "
                   "hasta recuperarlo.", theme.MUTED, wraplength=px(780)).pack(side="bottom", anchor="w", pady=px(16))
        others = self.frame(home)
        others.pack(side="bottom", fill="x", pady=(px(14), 0))
        self.button(others, "Elegir una carpeta", self.choose_source).pack(side="left")
        self.button(others, "Abrir imagen de disco", self.choose_image).pack(side="left", padx=px(8))
        self.button(others, "Actualizar unidades", self.refresh_drives).pack(side="right")
        area = self.frame(home)
        area.pack(fill="both", expand=True)
        self.board = tk.Canvas(area, background=theme.BG, highlightthickness=0)
        bar = ttk.Scrollbar(area, orient="vertical", command=self.board.yview)
        self.board.configure(yscrollcommand=bar.set)
        self.cards = self.frame(self.board)
        inner = self.board.create_window(0, 0, window=self.cards, anchor="nw")

        def fit(_=None):
            self.board.itemconfigure(inner, width=self.board.winfo_width())
            self.board.configure(scrollregion=(0, 0, 0, self.cards.winfo_reqheight()))
            if self.cards.winfo_reqheight() > self.board.winfo_height() > 1:
                bar.pack(side="right", fill="y", before=self.board)
            else:
                bar.pack_forget()

        self.board.pack(side="left", fill="both", expand=True)
        self.board.bind("<Configure>", fit)
        self.cards.bind("<Configure>", fit)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.win.bind(event, self.on_wheel, add="+")

    def on_wheel(self, event):
        if not self.home.winfo_manager() or self.cards.winfo_reqheight() <= self.board.winfo_height():
            return
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        self.board.yview_scroll(-2 if up else 2, "units")

    def _build_page(self):
        px, page = self.px, self.page
        top = self.frame(page)
        top.pack(fill="x", pady=(px(16), 0))
        self.deep_btn = self.button(top, "Búsqueda profunda", self.start_deep, "accent")
        self.label(top, self.location, style=self.fonts.heading).pack(side="left")

        filters = self.frame(page)
        filters.pack(fill="x", pady=(px(14), px(6)))
        self.label(filters, "Buscar", theme.MUTED).pack(side="left")
        self.search = ttk.Entry(filters, textvariable=self.query, width=24, font=self.fonts.base)
        self.search.pack(side="left", padx=px(8))
        self.kinds = ttk.Combobox(filters, textvariable=self.kind, state="readonly", width=13, font=self.fonts.base,
                                  values=[ALL_KINDS, *TYPES, "Otros"])
        self.kinds.pack(side="left")
        self.clear_btn = self.button(filters, "Limpiar filtro", self.clear_filter)
        self.all_btn = self.button(filters, "Seleccionar todo", lambda: self.select_visible(True))
        self.all_btn.pack(side="right")
        self.none_btn = self.button(filters, "Quitar selección", lambda: self.select_visible(False))
        self.none_btn.pack(side="right", padx=px(8))
        self.scope_label = self.label(page, self.scope, theme.MUTED, wraplength=px(800))
        self.scope_label.pack(anchor="w", pady=(0, px(6)))

        # Las barras inferiores se colocan antes que la lista para que sigan a
        # la vista cuando la ventana es pequeña.
        bottom = self.frame(page)
        bottom.pack(side="bottom", fill="x", pady=(0, px(16)))
        self.go = self.button(bottom, "Guardar selección", self.start_copy, "primary", "disabled")
        self.go.pack(side="right")
        self.cancel = self.button(bottom, "Cancelar", self.cancel_work, state="disabled")
        self.cancel.pack(side="right", padx=px(8))
        self.open_btn = self.button(bottom, "Abrir carpeta", self.open_result)
        self.details_btn = self.button(bottom, "Ver avisos", self.show_details)
        self.label(page, self.status, wraplength=px(800)).pack(side="bottom", anchor="w", pady=(0, px(10)))
        self.bar = ttk.Progressbar(page, mode="determinate", maximum=1000)
        self.bar.pack(side="bottom", fill="x", pady=(px(12), px(8)))
        foot = self.frame(page)
        foot.pack(side="bottom", fill="x", pady=(px(12), 0))
        self.label(foot, self.total, style=self.fonts.bold).pack(side="right")
        self.label(foot, "Guardar en", theme.MUTED).pack(side="left")
        self.label(foot, self.destination).pack(side="left", padx=px(8))
        self.dest_btn = self.button(foot, "Cambiar", self.choose_destination)
        self.dest_btn.pack(side="left")
        self.space_label = self.label(foot, self.space, theme.MUTED)
        self.space_label.pack(side="left", padx=px(10))

        frame = tk.Frame(page, background=theme.SURFACE)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("type", "size", "state"), show="tree headings", selectmode="browse")
        for col, text, width in (("#0", "Carpeta / archivo", 480), ("type", "Tipo", 120), ("size", "Tamaño", 100),
                                 ("state", "Estado", 280)):
            self.tree.heading(col, text=text, anchor="e" if col == "size" else "w")
            self.tree.column(col, width=px(width), stretch=col in ("#0", "state"), anchor="e" if col == "size" else "w")
        for tag, color in (("more", theme.BLUE), (FAIR, theme.AMBER), (POOR, theme.RED)):
            self.tree.tag_configure(tag, foreground=color)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<space>", self.on_space)
        self.tree.bind("<<TreeviewOpen>>", self.on_open)
        self.tree.bind("<<TreeviewClose>>", self.on_close)
        for key in ("<Control-f>", "<Command-f>") if sys.platform == "darwin" else ("<Control-f>",):
            self.win.bind(key, lambda _: self.search.focus_set())
        self.search.bind("<Escape>", lambda _: self.clear_filter())

    # Inicio

    def go_home(self):
        if self.busy:
            return
        self.hide_results()
        self.close_reader()
        self.model = Selection()
        self.outcome = None
        self.page.pack_forget()
        self.back_btn.pack_forget()
        self.home.pack(fill="both", expand=True)
        self.refresh_drives()

    def open_page(self, title: str):
        self.location.set(shorten(printable(title), 80))
        self.home.pack_forget()
        self.back_btn.pack(side="right")
        self.page.pack(fill="both", expand=True)
        self.tree.configure(displaycolumns=("type", "size", "state") if self.drive else ("type", "size"))

    def refresh_drives(self):
        self.show_drives(None)

        def worker():
            self.events.put(("drives", drives()))

        threading.Thread(target=worker, daemon=True).start()

    def show_drives(self, found: list[Drive] | None):
        px = self.px
        for card in self.cards.winfo_children():
            card.destroy()
        if not found:
            text = "Buscando unidades…" if found is None else \
                "No se detectaron unidades. Puedes elegir una carpeta o abrir una imagen de disco."
            self.label(self.cards, text, theme.MUTED).pack(anchor="w", pady=px(12))
            return
        for drive in found:
            card = tk.Frame(self.cards, background=theme.SURFACE, padx=px(18), pady=px(13),
                            highlightbackground=theme.LINE, highlightthickness=1)
            card.pack(fill="x", pady=(0, px(8)))
            self.button(card, "Recuperar borrados", lambda d=drive: self.recover(d), "primary").pack(side="right")
            if drive.mount:
                self.button(card, "Copiar archivos", lambda d=drive: self.load(Path(d.mount))).pack(side="right", padx=px(8))
            about = [size_label(drive.size) if drive.size else "", drive.system,
                     "Disco completo, con todas sus particiones" if drive.whole else "Extraíble" if drive.removable else ""]
            texts = self.frame(card)
            texts.pack(side="left")
            self.label(texts, shorten(printable(drive.name), 45), style=self.fonts.heading).pack(anchor="w")
            self.label(texts, " · ".join(filter(None, about)), theme.MUTED).pack(anchor="w", pady=(px(3), 0))

    # Estado general

    def set_busy(self, value: str):
        self.busy = value
        state = "disabled" if value else "normal"
        for button in (self.back_btn, self.deep_btn, self.dest_btn, self.search, self.clear_btn):
            button.configure(state=state)
        self.kinds.configure(state="disabled" if value else "readonly")
        self.cancel.configure(state="normal" if value else "disabled")
        self.update_total()

    def update_total(self):
        model = self.model
        self.total.set(f"{model.selected_count:,} de {files_label(len(model.entries))} · "
                       f"{size_label(model.selected_size)}")
        shown = model.visible_count
        self.scope_label.configure(foreground=theme.AMBER if model.filtered else theme.MUTED)
        if model.filtered:
            self.all_btn.configure(text=f"Seleccionar resultados ({shown:,})")
            self.none_btn.configure(text="Quitar resultados")
            text = f"El filtro muestra {shown:,} de {files_label(len(model.entries))}. Las casillas y los botones afectan solo a estos."
            if model.hidden_selected:
                text += f" También se guardarán {model.hidden_selected:,} que el filtro oculta."
            self.scope.set(text)
            if not self.clear_btn.winfo_manager():
                self.clear_btn.pack(side="left", padx=self.px(8))
        else:
            self.all_btn.configure(text="Seleccionar todo")
            self.none_btn.configure(text="Quitar selección")
            self.scope.set("Pulsa un archivo o una carpeta para marcarlo. Usa la flecha para ver su contenido."
                           if model.entries else "")
            self.clear_btn.pack_forget()
        enabled = "normal" if shown and not self.busy else "disabled"
        self.all_btn.configure(state=enabled)
        self.none_btn.configure(state=enabled)
        self.go.configure(text=f"Guardar {files_label(model.selected_count)}" if model.selected_count else "Guardar selección",
                          state="normal" if model.selected_count and not self.busy else "disabled")

    # Lista: solo se crean las filas de las carpetas desplegadas

    def render(self):
        self.tree.delete(*self.tree.get_children())
        self.items, self.more, self.marks = {}, {}, {}
        expand = self.model.filtered and self.model.visible_count <= AUTO_EXPAND
        self.fill("", self.model.root, 0, expand)
        self.update_total()

    def fill(self, parent: str, folder: Folder, start: int, expand: bool = False):
        children = self.model.children(folder)
        for item in children[start:start + PAGE]:
            mark = MARKS[self.model.state(item)]
            if isinstance(item, Folder):
                row = self.tree.insert(parent, "end", text=f"{mark}  {printable(item.name)}", values=(
                    files_label(item.visible), size_label(item.visible_size)))
                self.items[row] = item
                if expand or item in self.opened:
                    self.fill(row, item, 0, expand)
                    self.tree.item(row, open=True)
                else:
                    self.tree.insert(row, "end")    # fila provisional: activa la flecha
            else:
                entry = self.model.entries[item]
                quality = entry.quality if entry.recovered else ""
                row = self.tree.insert(parent, "end", text=f"{mark}  {printable(entry.relative.name)}", tags=(quality,),
                                       values=(entry.category, size_label(entry.size),
                                               " · ".join(filter(None, (quality, getattr(entry, "note", ""))))))
                self.items[row] = item
            self.marks[row] = mark
        left = len(children) - start - PAGE
        if left > 0:
            row = self.tree.insert(parent, "end", text=f"Mostrar {min(left, PAGE):,} más (quedan {left:,})", tags=("more",))
            self.more[row] = (folder, start + PAGE)

    def on_open(self, _=None):
        row = self.tree.focus()
        folder = self.items.get(row)
        if not isinstance(folder, Folder):
            return
        self.opened.add(folder)
        first = self.tree.get_children(row)
        if first and first[0] not in self.items and first[0] not in self.more:
            self.tree.delete(*first)
            self.fill(row, folder, 0)

    def on_close(self, _=None):
        self.opened.discard(self.items.get(self.tree.focus()))

    def show_more(self, row: str):
        folder, start = self.more.pop(row)
        parent = self.tree.parent(row)
        self.tree.delete(row)
        self.fill(parent, folder, start)

    def refresh_marks(self):
        for row, item in self.items.items():
            mark = MARKS[self.model.state(item)]
            if mark != self.marks[row]:
                self.marks[row] = mark
                self.tree.item(row, text=mark + self.tree.item(row, "text")[1:])
        self.update_total()

    # Selección

    def on_click(self, event):
        # La flecha despliega; el resto de la fila marca o desmarca.
        if self.tree.identify_region(event.x, event.y) not in ("tree", "cell") \
                or "indicator" in self.tree.identify_element(event.x, event.y):
            return
        self.activate(self.tree.identify_row(event.y))

    def on_space(self, _):
        self.activate(self.tree.focus())
        return "break"

    def activate(self, row: str):
        if row in self.more:
            self.show_more(row)
        elif row in self.items and not self.busy:
            self.model.toggle(self.items[row])
            self.refresh_marks()

    def select_visible(self, value: bool):
        if not self.busy:
            self.model.set_visible(value)
            self.refresh_marks()

    # Filtro

    def schedule_filter(self):
        if self.filter_job:
            self.win.after_cancel(self.filter_job)
        self.filter_job = self.win.after(FILTER_DELAY, self.apply_filter)

    def apply_filter(self):
        if self.filter_job:
            self.win.after_cancel(self.filter_job)
            self.filter_job = None
        self.model.set_filter(self.query.get(), self.kind.get())
        self.render()

    def clear_filter(self):
        self.query.set("")
        self.kind.set(ALL_KINDS)
        self.apply_filter()

    # Origen y destino

    def choose_source(self):
        folder = filedialog.askdirectory(title="Elegir carpeta o unidad de origen", mustexist=True, parent=self.win)
        if folder:
            self.load(Path(folder))

    def choose_image(self):
        name = filedialog.askopenfilename(title="Abrir imagen de disco", parent=self.win, filetypes=[
            ("Imágenes de disco", "*.img *.dd *.raw *.bin *.iso *.001"), ("Todos los archivos", "*")])
        if name:
            self.recover(Drive(name, Path(name).name, 0))

    def close_reader(self):
        if self.reader is not None:
            self.reader.close()
            self.reader = None

    def begin(self, kind: str, title: str, message: str):
        """Prepara la pantalla para leer un origen nuevo."""
        self.open_page(title)
        self.model = Selection()
        self.opened.clear()
        self.issues, self.outcome = [], None
        self.hide_results()
        self.close_reader()
        self.clear_filter()
        self.stop.clear()
        self.work = None
        self.deep_btn.pack_forget()
        self.set_busy(kind)
        self.status.set(message)
        self.bar.configure(mode="indeterminate")
        self.bar.start(12)
        self.refresh_space()

    def load(self, folder: Path):
        """Lista los archivos que el sistema puede ver en una carpeta."""
        self.source, self.drive = folder, None
        self.begin("catalog", str(folder), "Leyendo la lista de archivos accesibles…")

        def count(found):
            self.work = found

        def worker():
            try:
                entries, issues = catalog(folder, self.stop, count)
                self.events.put(("catalog", Selection(entries), issues))
            except Exception as exc:
                self.events.put(("error", f"No se pudo leer el origen.\n\n{explain(exc)}"))

        threading.Thread(target=worker, daemon=True).start()

    def recover(self, drive: Drive, deep: bool = False):
        """Lee la unidad directamente para encontrar archivos borrados."""
        self.source, self.drive = None, drive
        self.begin("scan", f"Recuperar de {drive.name}", "Buscando archivos borrados…")

        def progress(fraction, count, label):
            self.work = (fraction, count, label)

        def worker():
            source = None
            try:
                source = Source(drive.device)
                result = scan(source, deep, self.stop, progress)
                # Se marca lo que el sistema ya no puede entregar. Lo que sigue
                # disponible solo se marca si la unidad no se puede abrir.
                model = Selection(result.entries, lambda e: can_be_saved(e) and (e.deleted or not drive.mount))
                self.events.put(("scan", model, result, source))
            except PermissionError:
                self.events.put(("permission", drive))
            except Exception as exc:
                if source is not None:
                    source.close()
                self.events.put(("error", f"No se pudo leer la unidad.\n\n{explain(exc)}"))

        threading.Thread(target=worker, daemon=True).start()

    def start_deep(self):
        if not self.busy and self.drive:
            self.recover(self.drive, True)

    def choose_destination(self) -> bool:
        folder = filedialog.askdirectory(title="Carpeta para guardar las copias", initialdir=str(self.parent),
                                         parent=self.win)
        if folder:
            self.parent = Path(folder)
            self.show_destination()
        return bool(folder)

    def show_destination(self):
        self.destination.set(shorten(printable(str(self.parent)), 45))
        self.refresh_space()

    def refresh_space(self):
        """Consulta el espacio aparte: una unidad de red puede tardar en responder."""
        parent, source, drive = self.parent, self.source, self.drive
        self.free = self.same = None
        self.space.set("")

        def worker():
            free, same = free_space(parent), None
            try:
                if drive:
                    same = same_drive(drive.device, parent)
                elif source:
                    same = os.stat(existing(parent)).st_dev == os.stat(source).st_dev
            except OSError:
                pass
            self.events.put(("space", (parent, source, drive), free, same))

        threading.Thread(target=worker, daemon=True).start()

    # Copia

    def safe_destination(self) -> bool:
        """Impide escribir en la unidad que se recupera: destruiría lo que falta por salvar."""
        same = same_drive(self.drive.device, self.parent) if self.same is None else self.same
        if same is None:
            return messagebox.askyesno(
                "Comprueba el destino", f"Vas a guardar en:\n{self.parent}\n\nNo se pudo comprobar si está en la misma "
                "unidad que recuperas. Guardar ahí podría destruir tus archivos.\n\n¿Está en otra unidad?",
                icon="warning", default="no", parent=self.win)
        if same:
            messagebox.showinfo(
                "Elige otra unidad", "La carpeta de destino está en la misma unidad que recuperas. Guardar ahí podría "
                "destruir los archivos borrados.\n\nElige una carpeta en otra unidad, por ejemplo una memoria USB.",
                parent=self.win)
            self.choose_destination()
            return False
        return True

    def start_copy(self):
        if self.busy or not self.model.selected_count:
            return
        if self.drive and not self.safe_destination():
            return
        needed = self.model.selected_size
        if self.free is not None and needed > self.free:
            answer = messagebox.askyesnocancel(
                "No hay espacio suficiente",
                f"La selección ocupa {size_label(needed)} y quedan {size_label(self.free)} en el destino.\n\n"
                "¿Quieres elegir otra carpeta?\n\n"
                "Sí: elegir otra carpeta.\nNo: guardar los archivos que quepan.", parent=self.win)
            if answer is None:
                return
            if answer:
                self.choose_destination()
                return
        chosen = self.model.chosen()
        self.outcome = None
        self.hide_results()
        self.stop.clear()
        self.work = None
        self.set_busy("copy")
        self.bar.configure(mode="determinate", value=0)
        self.status.set("Guardando y verificando archivos…")
        parent, total = self.parent, len(chosen)
        total_bytes = 2 * sum(entry.size for entry in chosen)

        def worker():
            finished = settled = moving = 0     # archivos, bytes ya cerrados y bytes del archivo actual

            def publish():
                self.work = (finished, total, min(settled + moving, total_bytes), total_bytes)

            def advance(count):
                nonlocal moving
                moving = min(moving + count, 2 * chosen[finished].size)
                publish()

            def progress(index, _):
                nonlocal finished, settled, moving
                settled += 2 * chosen[finished].size
                finished, moving = index, 0
                publish()

            try:
                target = create_session(parent)
                self.events.put(("done", copy_selected(chosen, target, self.stop, progress, advance)))
            except Exception as exc:
                self.events.put(("error", f"No se pudo guardar en el destino.\n\n{explain(exc)}"))

        threading.Thread(target=worker, daemon=True).start()

    def cancel_work(self):
        self.stop.set()
        self.cancel.configure(state="disabled")
        self.status.set("Cancelando. Se espera a que termine la lectura actual…")

    # Resultados

    def hide_results(self):
        self.details_btn.pack_forget()
        self.open_btn.pack_forget()
        if self.details is not None:
            self.details.destroy()
            self.details = None

    def show_details(self):
        if self.details is not None:
            self.details.destroy()
        if self.outcome:
            damaged = self.outcome[DAMAGED]
            rows = [(r.status, str(r.entry.relative if r.entry.recovered else r.entry.path), r.detail) for r in self.outcome.results if r.status != VERIFIED]
            summary = "Estos archivos no se guardaron. Los originales no se han modificado."
            if damaged:
                summary = "«Con daños» significa que se guardó lo que quedaba del archivo, y puede que no abra bien. " \
                          "«Falló» significa que no se pudo guardar."
            self.details = Details(self, "Archivos con problemas", summary, ("Estado", "Archivo", "Motivo"), rows,
                                   ("Seleccionar solo estos", self.select_missing))
        else:
            rows = self.issues
            summary = "Estos elementos no se pudieron leer por completo. El resto se puede guardar con normalidad."
            self.details = Details(self, "Avisos de lectura", summary, ("Aviso", "Ubicación", "Motivo"), rows)

    def select_missing(self):
        if self.busy or not self.outcome:
            return
        self.model.select_only(r.entry for r in self.outcome.results if r.status != VERIFIED)
        self.clear_filter()
        self.details.destroy()
        self.status.set("Seleccionados los archivos que faltan. Puedes guardarlos de nuevo.")

    def open_result(self):
        try:
            open_folder(self.outcome.destination)
        except OSError as exc:
            self.status.set(f"No se pudo abrir la carpeta: {explain(exc)}")

    def show_button(self, button, text=None):
        if text:
            button.configure(text=text)
        button.pack(side="left", padx=(0, self.px(8)))

    def on_catalog(self, model, issues):
        self.model = model
        self.issues = [(issue.kind, issue.path, issue.detail) for issue in issues]
        self.set_busy("")
        self.render()
        text = f"{files_label(len(model.entries))} en la lista."
        if self.stop.is_set():
            text = f"Lectura cancelada: la lista está incompleta. {text}"
        elif not model.entries:
            text = "No se encontraron archivos en este origen."
        if issues:
            text += f" {issues_summary(issues)}."
            self.show_button(self.details_btn, f"Ver avisos ({len(issues):,})")
        self.status.set(text)

    def on_scan(self, model, result, source):
        self.model, self.reader = model, source
        self.issues = [("Aviso", where, why) for where, why in result.issues]
        if result.bad_bytes:
            self.issues.insert(0, ("Daño físico", self.drive.name, f"{size_label(result.bad_bytes)} que el disco no pudo leer"))
        self.set_busy("")
        self.render()
        lost = [entry for entry in result.entries if entry.deleted]
        poor = sum(not can_be_saved(entry) for entry in lost)
        parts = []
        if not result.complete:
            parts.append("Búsqueda cancelada: la lista está incompleta.")
        if lost:
            parts.append(f"{files_label(len(lost))} por recuperar: {len(lost) - poor:,} con posibilidades"
                         + (f" y {poor:,} muy dañados o perdidos." if poor else "."))
        else:
            parts.append("No se encontraron archivos borrados.")
        if result.bad_bytes:
            parts.append("La unidad tiene daños físicos: guarda primero lo más importante y deja de usarla.")
        if not result.deep:
            parts.append("¿Falta algo? Prueba la búsqueda profunda: tarda más y encuentra también lo que perdió su nombre.")
            self.deep_btn.pack(side="right")
        self.status.set(" ".join(parts))
        if self.issues:
            self.show_button(self.details_btn, f"Ver avisos ({len(self.issues):,})")

    def on_permission(self, drive):
        self.set_busy("")
        self.go_home()
        if sys.platform == "win32":
            if messagebox.askokcancel(
                    "Se necesita permiso", "Windows pide permiso de administrador para leer la unidad directamente. "
                    "Arcalion solo la leerá.\n\nSe abrirá de nuevo y comenzará la búsqueda.", parent=self.win) \
                    and restart_as_admin(drive.device):
                self.win.destroy()
            return
        messagebox.showinfo(
            "Se necesita permiso", "Para leer la unidad directamente, abre Arcalion desde la terminal con permiso de "
            f"administrador:\n\nsudo {Path(sys.executable).name} -m arcalion", parent=self.win)

    def on_done(self, outcome):
        self.outcome = outcome
        self.set_busy("")
        counts = outcome.counts
        parts = [f"Guardados y verificados: {counts[VERIFIED]:,}"]
        if outcome[DAMAGED]:
            parts.append(f"Guardados con daños: {outcome[DAMAGED]:,}")
        if counts[FAILED]:
            parts.append(f"Fallos: {counts[FAILED]:,}")
        if counts[CANCELLED]:
            parts.append(f"Cancelados: {counts[CANCELLED]:,}")
        text = " · ".join(parts) + f"\n{shorten(printable(str(outcome.destination)), 60)}"
        if outcome.report_error:
            text += f"\nEl informe CSV quedó incompleto: {outcome.report_error}."
        self.status.set(text)
        self.bar.configure(value=0 if counts[CANCELLED] else 1000)
        self.show_button(self.open_btn)
        problems = counts[FAILED] + counts[CANCELLED] + outcome[DAMAGED]
        if problems:
            self.show_button(self.details_btn, f"Ver problemas ({problems:,})")
        self.refresh_space()

    def on_error(self, message):
        was_reading = self.busy != "copy"
        self.set_busy("")
        self.status.set("No se pudo completar la operación.")
        if not self.closing:
            messagebox.showerror("Arcalion", message, parent=self.win)
            if was_reading:
                self.go_home()

    def on_space_known(self, asked, free, same):
        if asked != (self.parent, self.source, self.drive):
            return      # respuesta de una carpeta que ya no es la elegida
        self.free, self.same = free, same
        parts = [f"Libre: {size_label(free)}"] if free is not None else []
        if same:
            parts.append("elige otra unidad" if self.drive else "misma unidad que el origen")
        self.space.set(" · ".join(parts))
        self.space_label.configure(foreground=theme.AMBER if same and self.drive else theme.MUTED)

    def show_progress(self):
        if self.work is None or self.stop.is_set():
            return
        if self.busy == "catalog":
            self.status.set(f"Leyendo… {files_label(self.work)} hasta ahora.")
        elif self.busy == "scan":
            fraction, count, label = self.work
            if fraction:
                if str(self.bar.cget("mode")) != "determinate":
                    self.bar.stop()
                    self.bar.configure(mode="determinate")
                self.bar.configure(value=1000 * fraction)
            self.status.set(f"{label}… " + (f"{fraction:.0%} · " if fraction else "") + f"{files_label(count)} hasta ahora.")
        elif self.busy == "copy":
            finished, total, done, size = self.work
            self.bar.configure(value=1000 * (done / size if size else finished / total))
            self.status.set(f"Guardando y verificando: {finished:,} de {files_label(total)} · "
                            f"{size_label(done / 2)} de {size_label(size / 2)}")

    def poll(self):
        handlers = {"catalog": self.on_catalog, "done": self.on_done, "scan": self.on_scan,
                    "permission": self.on_permission, "drives": self.show_drives,
                    "error": self.on_error, "space": self.on_space_known}
        try:
            while True:
                kind, *values = self.events.get_nowait()
                if kind not in ("space", "drives"):
                    self.bar.stop()
                    self.bar.configure(mode="determinate", value=0)
                handlers[kind](*values)
        except queue.Empty:
            self.show_progress()
        if self.closing and not self.busy:
            self.win.destroy()
        else:
            self.win.after(100, self.poll)

    def close(self):
        if not self.busy:
            self.win.destroy()
        elif self.closing:
            # Una unidad dañada puede dejar una lectura sin respuesta.
            if messagebox.askyesno("Arcalion", "El dispositivo todavía no responde.\n\n¿Cerrar de todos modos? "
                                   "Puede quedar un archivo temporal .parcial en el destino.", parent=self.win):
                self.win.destroy()
        elif self.busy != "copy" or messagebox.askyesno(
                "Arcalion", "Hay una copia en curso.\n\n¿Cancelarla y cerrar? Lo ya verificado se conserva.",
                parent=self.win):
            self.closing = True
            self.cancel_work()


def main(arguments: list[str] | None = None):
    arguments = sys.argv[1:] if arguments is None else arguments
    theme.sharp_text()
    window = tk.Tk()
    app = App(window)
    # Así continúa la búsqueda al reabrirse con permiso de administrador.
    if len(arguments) == 2 and arguments[0] == "--unidad":
        found = next((d for d in drives() if d.device.casefold() == arguments[1].casefold()), None)
        app.recover(found or Drive(arguments[1], arguments[1], 0))
    window.mainloop()
