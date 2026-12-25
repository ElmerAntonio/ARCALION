"""Interfaz de escritorio de Arcalion."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import casefile, preview, theme
from .core import (CANCELLED, DAMAGED, FAILED, FILE_ISSUE, FOLDER_ISSUE, TYPES, VERIFIED, catalog, copy_selected,
                   create_session, existing, explain, free_space)
from .drives import Drive, drives, restart_as_admin, same_drive, terminal_command
from .folders import documents, open_folder
from .model import ALL_KINDS, NAME, SIZE, STATE, Folder, Selection
from .recovery.common import FAIR, GOOD, POOR
from .recovery.evidence import acquire, hash_source, known_hashes, now, open_source
from .recovery.scan import BITS, DEEP, QUICK, scan
from .recovery.words import Words

PAGE = 500              # filas que se añaden de una vez dentro de una carpeta
AUTO_EXPAND = 200       # resultados de búsqueda que se muestran ya desplegados
DETAIL_ROWS = 1000      # filas de la ventana de detalles
FILTER_DELAY = 180      # milisegundos de espera al escribir en el buscador
NORMAL, FORENSIC = "normal", "forense"
LEVELS = {QUICK: ("Rápido", ["De segundos a pocos minutos.", "Primero consulta registros y la papelera."]),
          DEEP: ("Completo", ["De minutos a varias horas.", "Busca también por contenido. Útil tras un formateo."]),
          BITS: ("Exhaustivo", ["Muchas horas, incluso días.", "Revisa desplazamientos bit a bit. Puede tardar horas o días."])}
MEANING = {GOOD: "Buena: su espacio sigue libre y el contenido parece correcto.",
           FAIR: "Regular: no se puede confirmar que esté completo. Compruébalo aquí antes de decidir.",
           POOR: "Mala: se perdió todo o parte de su contenido. Guárdalo solo si no tienes otra copia."}
HEADINGS = {"#0": ("Carpeta / archivo", NAME), "size": ("Tamaño", SIZE), "state": ("Estado", STATE)}
COLORS = {GOOD: theme.GREEN, FAIR: theme.AMBER, POOR: theme.RED}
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


def printable_lines(text: str) -> str:
    return "\n".join(printable(line) for line in text.split("\n"))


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


def time_label(seconds: float) -> str:
    if seconds < 90:
        return "un minuto" if seconds > 30 else "menos de un minuto"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutos"
    return f"{round(seconds / 3600)} horas" if seconds < 172800 else f"{round(seconds / 86400)} días"


def expected(size: int, level: int) -> tuple[float, float]:
    """Segundos previstos, del caso rápido al lento.

    Una unidad entrega de 25 a 150 MB por segundo. El nivel exhaustivo procesa
    además entre 8 y 20 MB por segundo, y puede dedicar una hora a unir fragmentos.
    """
    low, high = size / 150e6, size / 25e6 + 120
    return (low, high) if level < BITS else (low + size / 20e6, high + size / 8e6 + 3600)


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


class CaseForm(tk.Toplevel):
    """Datos opcionales del caso. Aparecen en el informe y en la cadena de custodia."""

    def __init__(self, app: App):
        super().__init__(app.win, background=theme.BG, padx=app.px(20), pady=app.px(18))
        self.app, self.values = app, {}
        self.title("Arcalion — Datos del caso")
        self.transient(app.win)
        self.resizable(False, False)
        app.label(self, "Son opcionales. Aparecen en el informe y en la cadena de custodia.", theme.MUTED).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, app.px(12)))
        for row, (key, name) in enumerate(casefile.FIELDS, 1):
            app.label(self, name).grid(row=row, column=0, sticky="w", padx=(0, app.px(14)), pady=app.px(4))
            self.values[key] = tk.StringVar(self, app.case.get(key, ""))
            field = ttk.Entry(self, textvariable=self.values[key], width=44, font=app.fonts.base)
            field.grid(row=row, column=1, pady=app.px(4))
            if row == 1:
                field.focus_set()
        app.label(self, "Palabras a buscar").grid(row=7, column=0, sticky="w", padx=(0, app.px(14)), pady=app.px(4))
        self.words = tk.StringVar(self, app.words)
        ttk.Entry(self, textvariable=self.words, width=44, font=app.fonts.base).grid(row=7, column=1, pady=app.px(4))
        app.label(self, "Separadas por comas. Se buscan en los niveles Completo y Exhaustivo.", theme.MUTED).grid(
            row=8, column=1, sticky="w")
        buttons = app.frame(self)
        buttons.grid(row=9, column=0, columnspan=2, sticky="e", pady=(app.px(14), 0))
        app.button(buttons, "Cancelar", self.destroy).pack(side="left", padx=app.px(8))
        app.button(buttons, "Guardar datos", self.save, "primary").pack(side="left")
        self.bind("<Escape>", lambda _: self.destroy())
        theme.dark_title(self)

    def save(self):
        self.app.case = {key: value.get().strip() for key, value in self.values.items() if value.get().strip()}
        self.app.words = self.words.get().strip()
        self.destroy()


class App:
    def __init__(self, window: tk.Tk):
        self.win = window
        self.compact = False        # ventana baja: se oculta lo menos necesario
        self.scale = max(1.0, window.winfo_fpixels("1i") / 96)
        window.title("Arcalion — Tus datos merecen volver")
        # En pantallas pequeñas o con mucha escala, la ventana no debe salirse.
        room = window.winfo_screenwidth() - self.px(16), window.winfo_screenheight() - self.px(80)
        width, height = min(self.px(1080), room[0]), min(self.px(720), room[1])
        window.geometry(f"{width}x{height}")
        window.minsize(min(self.px(860), width), min(self.px(600), height))
        theme.window_icon(window)
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = ""              # "", "catalog", "scan", "copy", "image" o "verify"
        self.closing = False
        self.work = None            # avance más reciente, escrito por el hilo de trabajo
        self.model = Selection()
        self.items = {}             # fila -> carpeta o índice de archivo
        self.more = {}              # fila «Mostrar más» -> (carpeta, posición)
        self.marks = {}             # fila -> marca dibujada
        self.found_drives = None    # unidades detectadas; None mientras se buscan
        self.opened = set()         # carpetas desplegadas por el usuario
        self.source = None          # carpeta que se copia
        self.drive = None           # unidad que se recupera
        self.reader = None          # lectura abierta de esa unidad
        self.found = None           # resultado de la última búsqueda
        self.image = None           # copia de una unidad recién creada
        self.case = {}              # datos opcionales del caso
        self.trail = []             # acciones para la cadena de custodia
        self.words = ""             # palabras que se buscan, separadas por comas
        self.mode = NORMAL
        self.level = QUICK
        self.quality = ""           # estado que muestra el filtro
        self.pending = "--unidad"   # qué se intentaba hacer si falta permiso
        self.phase = ("", 0.0, 0.0)     # etapa actual, cuándo empezó y en qué punto
        self.parent = documents()
        self.free = None
        self.same = None            # si el destino está en la unidad que se recupera
        self.issues = []            # filas de avisos: clase, ubicación y motivo
        self.outcome = None
        self.details = None
        self.filter_job = None
        self.watching = False       # si se muestra el panel de vista previa
        self.current = None         # archivo que muestra el panel
        self.looking = None         # vista previa en curso: archivo y señal para detenerla
        self.look_job = None
        self.picture = None         # Tk no conserva la imagen por su cuenta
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
        window.bind("<Configure>", self.adapt, add="+")
        self.query.trace_add("write", lambda *_: self.schedule_filter())
        self.kind.trace_add("write", lambda *_: self.apply_filter())
        self.show_destination()
        self.update_total()
        self.set_mode(NORMAL)
        self.go_home()
        self.poll_job = self.win.after(100, self.poll)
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

    def adapt(self, event):
        """Con poca altura, la lista y las unidades tienen prioridad sobre los textos de ayuda."""
        if event.widget is not self.win or (event.height < self.px(590)) == self.compact:
            return
        self.compact = not self.compact
        for choice in self.choices.values():
            for line in choice.lines[1:]:
                if self.compact:
                    line.pack_forget()
                else:
                    line.pack(fill="x", pady=(self.px(2), 0))
        if self.compact:
            for part in (self.advice, self.side_about, self.side_state):
                part.pack_forget()
        else:
            self.advice.pack(side="bottom", anchor="w", pady=self.px(12), before=self.others)
            self.side_about.pack(anchor="w", pady=(self.px(2), self.px(6)), after=self.side_name)
            self.side_state.pack(anchor="w", pady=(0, self.px(6)), after=self.side_about)
        self.arrange()

    def fit_columns(self, _=None):
        """Reparte el ancho. Si falta sitio, se oculta el tipo, que ya se deduce del nombre."""
        room = self.tree.winfo_width()
        if room < 2:
            return
        shown = [*(("type",) if room >= self.px(600) else ()), "size", *(("state",) if self.drive else ())]
        widths = {"type": self.px(110), "size": self.px(90), "state": max(self.px(120), room * 3 // 10)}
        self.tree.configure(displaycolumns=shown)
        for column in shown:
            self.tree.column(column, width=widths[column])
        self.tree.column("#0", width=max(self.px(140), room - sum(widths[column] for column in shown) - 2))

    def arrange(self):
        """En una ventana baja, muestra la ayuda y la barra de avance solo cuando hacen falta."""
        if self.compact and not self.model.filtered:
            self.scope_label.pack_forget()
        elif not self.scope_label.winfo_manager():
            self.scope_label.pack(fill="x", pady=(0, self.px(6)), before=self.area)
        if self.compact and not self.busy:
            self.bar.pack_forget()
        elif not self.bar.winfo_manager():
            self.bar.pack(side="bottom", fill="x", pady=(self.px(12), self.px(8)), after=self.status_label)

    def fluid(self, label: tk.Label, margin: int = 48) -> tk.Label:
        """Ajusta las líneas de un texto al ancho de la ventana."""
        def fit(event):
            if event.widget is self.win:
                label.configure(wraplength=max(self.px(200), event.width - self.px(margin)))

        self.win.bind("<Configure>", fit, add="+")
        return label

    def frame(self, parent) -> tk.Frame:
        return tk.Frame(parent, background=parent.cget("background"))

    def _build_header(self):
        px = self.px
        header = tk.Frame(self.win, background=theme.SURFACE, padx=px(24), pady=px(11))
        header.pack(fill="x")
        theme.mark(header, px).pack(side="left", padx=(0, px(10)))
        self.label(header, "ARCALION", style=self.fonts.heading).pack(side="left")
        self.label(header, "Tus datos merecen volver", theme.MUTED).pack(side="left", padx=px(14))
        self.back_btn = self.button(header, "Volver al inicio", self.go_home)
        self.tabs = tk.Frame(header, background=theme.SURFACE)
        self.mode_btns = {}
        for mode, name in ((NORMAL, "Normal"), (FORENSIC, "Forense")):
            self.mode_btns[mode] = self.button(self.tabs, name, lambda m=mode: self.set_mode(m), "tab")
            self.mode_btns[mode].pack(side="left", padx=(px(6), 0))

    def _build_home(self):
        px, home = self.px, self.home
        self.headline = self.label(home, style=self.fonts.title)
        self.headline.pack(anchor="w", pady=(px(18), px(2)))
        self.lead = self.fluid(self.label(home, color=theme.MUTED))
        self.lead.pack(anchor="w", pady=(0, px(14)))
        levels = self.frame(home)
        levels.pack(fill="x", pady=(0, px(14)))
        self.choices = {}
        for column, (level, (name, lines)) in enumerate(LEVELS.items()):
            levels.columnconfigure(column, weight=1, uniform="nivel")
            choice = theme.Choice(levels, name, lines, lambda n=level: self.set_level(n), self.fonts, px)
            choice.grid(row=0, column=column, sticky="nsew", padx=(0 if not column else px(10), 0))
            self.choices[level] = choice
        self.advice = self.fluid(self.label(home, "Arcalion solo lee el origen. Si borraste algo por error, no guardes nada más en esa "
                              "unidad hasta recuperarlo.", theme.MUTED))
        self.advice.pack(side="bottom", anchor="w", pady=px(12))
        self.others = self.frame(home)
        self.others.pack(side="bottom", fill="x", pady=px(10))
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
        self.deep_btn = self.button(top, "Buscar más a fondo", self.start_deep, "accent")
        self.case_btn = self.button(top, "Datos del caso", lambda: CaseForm(self))
        self.view_btn = self.button(top, "Ver vista previa", self.toggle_view, "chip")
        self.label(top, self.location, style=self.fonts.heading).pack(side="left")

        filters = self.filters = self.frame(page)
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
        self.chips = self.frame(page)
        self.chip_btns = {}
        for quality in ("", GOOD, FAIR, POOR):
            self.chip_btns[quality] = self.button(self.chips, quality or "Todos", lambda q=quality: self.show_quality(q), "chip")
            self.chip_btns[quality].pack(side="left", padx=(0, px(6)))

        # Las barras inferiores se colocan antes que la lista para que sigan a
        # la vista cuando la ventana es pequeña.
        bottom = self.frame(page)
        bottom.pack(side="bottom", fill="x", pady=(0, px(16)))
        self.go = self.button(bottom, "Guardar selección", self.start_copy, "primary", "disabled")
        self.go.pack(side="right")
        self.cancel = self.button(bottom, "Cancelar", self.cancel_work, state="disabled")
        self.cancel.pack(side="right", padx=px(8))
        self.open_btn = self.button(bottom, "Abrir carpeta", self.open_result)
        self.words_btn = self.button(bottom, "Palabras encontradas", self.show_words)
        self.details_btn = self.button(bottom, "Ver avisos", self.show_details)
        self.status_label = self.fluid(self.label(page, self.status))
        self.status_label.pack(side="bottom", anchor="w", pady=(0, px(10)))
        self.bar = ttk.Progressbar(page, mode="determinate", maximum=1000)
        self.bar.pack(side="bottom", fill="x", pady=(px(12), px(8)))
        foot = self.foot = self.frame(page)
        foot.pack(side="bottom", fill="x", pady=(px(12), 0))
        self.label(foot, self.total, style=self.fonts.bold).pack(side="right")
        self.label(foot, "Guardar en", theme.MUTED).pack(side="left")
        self.label(foot, self.destination).pack(side="left", padx=px(8))
        self.dest_btn = self.button(foot, "Cambiar", self.choose_destination)
        self.dest_btn.pack(side="left")
        self.space_label = self.label(foot, self.space, theme.MUTED)
        self.space_label.pack(side="left", padx=px(10))

        # El panel va junto a los filtros por estado y la lista, para aprovechar el alto.
        self._build_side()
        self.scope_label = self.label(page, self.scope, theme.MUTED)
        self.scope_label.bind("<Configure>", lambda event: self.scope_label.configure(wraplength=max(px(200), event.width - 4)))
        self.scope_label.pack(fill="x", pady=(0, px(6)))
        frame = self.area = tk.Frame(page, background=theme.SURFACE)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("type", "size", "state"), show="tree headings", selectmode="browse")
        for col, text, width in (("#0", "Carpeta / archivo", 480), ("type", "Tipo", 120), ("size", "Tamaño", 100),
                                 ("state", "Estado", 280)):
            self.tree.heading(col, text=text, anchor="e" if col == "size" else "w")
            if col in HEADINGS:
                self.tree.heading(col, command=lambda order=HEADINGS[col][1]: self.sort(order))
            self.tree.column(col, width=px(width), stretch=col in ("#0", "state"), anchor="e" if col == "size" else "w")
        for tag, color in (("more", theme.BLUE), (FAIR, theme.AMBER), (POOR, theme.RED)):
            self.tree.tag_configure(tag, foreground=color)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.notice = tk.Text(frame, background=theme.SURFACE, foreground=theme.TEXT, font=self.fonts.base, wrap="word",
                              borderwidth=0, highlightthickness=0, padx=px(20), pady=px(18), state="disabled", spacing1=px(3))
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<Configure>", self.fit_columns)
        self.tree.bind("<space>", self.on_space)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_selected())
        self.tree.bind("<<TreeviewOpen>>", self.on_open)
        self.tree.bind("<<TreeviewClose>>", self.on_close)
        for key in ("<Control-f>", "<Command-f>") if sys.platform == "darwin" else ("<Control-f>",):
            self.win.bind(key, lambda _: self.search.focus_set())
        self.search.bind("<Escape>", lambda _: self.clear_filter())

    def _build_side(self):
        """Panel que ayuda a decidir si vale la pena guardar un archivo."""
        px = self.px
        self.side = tk.Frame(self.page, background=theme.SURFACE, width=px(300), padx=px(14), pady=px(12))
        self.side.pack_propagate(False)
        self.mark_btn = self.button(self.side, "Marcar para guardar", self.mark_current)
        self.mark_btn.pack(side="bottom", fill="x", pady=(px(8), 0))
        wrap = px(270)
        self.side_name = self.label(self.side, style=self.fonts.bold, wraplength=wrap)
        self.side_name.pack(anchor="w")
        self.side_about = self.label(self.side, color=theme.MUTED, wraplength=wrap)
        self.side_about.pack(anchor="w", pady=(px(2), px(6)))
        self.side_state = self.label(self.side, wraplength=wrap)
        self.side_state.pack(anchor="w", pady=(0, px(6)))
        self.side_note = self.label(self.side, color=theme.AMBER, wraplength=wrap)
        self.side_note.pack(anchor="w")
        self.side_image = tk.Label(self.side, background=theme.SURFACE, borderwidth=0)
        self.side_text = tk.Text(self.side, background=theme.BG, foreground=theme.TEXT, font=self.fonts.base, wrap="word",
                                 borderwidth=0, highlightthickness=1, highlightbackground=theme.LINE, highlightcolor=theme.BLUE,
                                 padx=px(8), pady=px(6), state="disabled", width=1, height=1)

    # Inicio

    def set_mode(self, mode: str):
        """Normal recupera sin papeleo. Forense documenta cada paso."""
        self.mode = mode
        forensic = mode == FORENSIC
        for name, button in self.mode_btns.items():
            button.turn(name == mode, theme.BLUE if forensic else theme.GREEN)
        self.headline.configure(text="Análisis forense" if forensic else "¿Dónde están tus archivos?")
        self.lead.configure(text="Copia exacta, cadena de custodia, línea de tiempo e informe. Todo queda documentado."
                            if forensic else "Recuperar busca archivos borrados; Copiar archivos guarda lo que aún puedes abrir. Elige una unidad y revisa los resultados antes de guardarlos.")
        for button in self.others.winfo_children():
            button.destroy()
        actions = [("Abrir imagen de disco", self.choose_image)]
        actions = [("Datos del caso", lambda: CaseForm(self)), *actions, ("Verificar expediente", self.choose_case)] if forensic \
            else [("Copiar una carpeta", self.choose_source), *actions]
        for text, command in actions:
            self.button(self.others, text, command).pack(side="left", padx=(0, self.px(8)))
        self.button(self.others, "Actualizar unidades", self.refresh_drives).pack(side="right")
        self.set_level(DEEP if forensic else QUICK)
        if self.home.winfo_manager():
            self.show_drives(self.found_drives)

    def set_level(self, level: int):
        self.level = level
        for number, choice in self.choices.items():
            choice.choose(number == level, theme.BLUE if self.mode == FORENSIC else theme.GREEN)

    def go_home(self):
        if self.busy:
            return
        self.hide_results()
        self.close_reader()
        self.model = Selection()
        self.outcome = None
        self.image = self.found = None
        self.hide_notice()
        self.page.pack_forget()
        self.back_btn.pack_forget()
        self.tabs.pack(side="right")
        self.home.pack(fill="both", expand=True)
        self.refresh_drives()

    def open_page(self, title: str):
        self.location.set(shorten(printable(title), 80))
        self.home.pack_forget()
        self.tabs.pack_forget()
        self.back_btn.pack(side="right")
        self.page.pack(fill="both", expand=True)
        self.fit_columns()

    def refresh_drives(self):
        self.show_drives(None)

        def worker():
            self.events.put(("drives", drives()))

        threading.Thread(target=worker, daemon=True).start()

    def show_drives(self, found: list[Drive] | None):
        self.found_drives = found
        px = self.px
        for card in self.cards.winfo_children():
            card.destroy()
        if not found:
            text = "Buscando unidades…" if found is None else \
                "No se detectaron unidades. Puedes elegir una carpeta o abrir una imagen de disco."
            self.label(self.cards, text, theme.MUTED).pack(anchor="w", pady=px(12))
            return
        self.label(self.cards, "Unidades y dispositivos", style=self.fonts.heading).pack(anchor="w", pady=(self.px(2), self.px(8)))
        for drive in found:
            card = theme.Card(self.cards, px)
            card.pack(fill="x", pady=(0, px(8)))
            box = card.inner
            theme.drive_icon(box, "whole" if drive.whole else "usb" if drive.removable else "disk", px).pack(
                side="left", padx=(0, px(14)))
            if self.mode == FORENSIC:
                self.button(box, "Analizar", lambda d=drive: self.recover(d), "accent").pack(side="right")
                self.button(box, "Crear imagen", lambda d=drive: self.make_image(d)).pack(side="right", padx=px(8))
            else:
                self.button(box, "Recuperar", lambda d=drive: self.recover(d), "primary").pack(side="right")
                if drive.mount:
                    self.button(box, "Copiar archivos", lambda d=drive: self.load(Path(d.mount))).pack(side="right", padx=px(8))
            about = [size_label(drive.size) if drive.size else "", drive.system,
                     "Disco completo, con todas sus particiones" if drive.whole else "Extraíble" if drive.removable else ""]
            texts = self.frame(box)
            texts.pack(side="left")
            self.label(texts, shorten(printable(drive.name), 45), style=self.fonts.heading).pack(anchor="w")
            line = self.frame(texts)
            line.pack(anchor="w", pady=(px(3), 0))
            self.label(line, " · ".join(filter(None, about)), theme.MUTED).pack(side="left")
            if drive.mount:
                theme.capacity(line, drive.used, px).pack(side="left", padx=px(12))

    # Estado general

    def set_busy(self, value: str):
        self.busy = value
        if value:
            self.stop_looking()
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
            self.scope.set("" if not model.entries else
                           "Pulsa la casilla para marcar, o el nombre para verlo a la derecha." if self.watching else
                           "Pulsa un archivo o una carpeta para marcarlo. Usa la flecha para ver su contenido.")
            self.clear_btn.pack_forget()
        if not model.entries or self.notice.winfo_manager():
            self.view_btn.pack_forget()
        elif not self.view_btn.winfo_manager():
            self.view_btn.pack(side="right", padx=(self.px(8), 0))
        self.paint_mark()
        self.arrange()
        enabled = "normal" if shown and not self.busy else "disabled"
        self.all_btn.configure(state=enabled)
        self.none_btn.configure(state=enabled)
        if self.image:
            self.go.configure(text="Buscar en la imagen", state="disabled" if self.busy else "normal")
            return
        self.go.configure(text=f"Guardar {files_label(model.selected_count)}" if model.selected_count else "Guardar selección",
                          state="normal" if model.selected_count and not self.busy else "disabled")

    # Lista: solo se crean las filas de las carpetas desplegadas

    def render(self):
        self.tree.delete(*self.tree.get_children())
        self.items, self.more, self.marks = {}, {}, {}
        expand = self.model.filtered and self.model.visible_count <= AUTO_EXPAND
        self.fill("", self.model.root, 0, expand)
        self.paint_headings()
        self.paint_chips()
        self.show_selected()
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

    def sort(self, order: str):
        if not self.busy:
            self.model.sort(order)
            self.render()

    def paint_headings(self):
        for column, (text, order) in HEADINGS.items():
            active = order == self.model.order
            self.tree.heading(column, text=text + (" ▼" if self.model.backwards else " ▲") * active)

    # Selección

    def on_click(self, event):
        # La flecha despliega; el resto de la fila marca o desmarca. Con la vista
        # previa abierta solo marca la casilla, para poder mirar sin desmarcar.
        if self.tree.identify_region(event.x, event.y) not in ("tree", "cell") \
                or "indicator" in self.tree.identify_element(event.x, event.y):
            return
        row = self.tree.identify_row(event.y)
        if not self.watching or row in self.more or self.on_box(event.x, event.y):
            self.activate(row)

    def on_box(self, x: int, y: int) -> bool:
        """Si un punto está sobre la casilla, que es la primera letra del texto de la fila."""
        if self.tree.identify_column(x) != "#0":
            return False
        back = x - max(self.px(16), self.fonts.base.measure(MARKS[True] + " "))
        return "text" not in self.tree.identify_element(back, y) or self.tree.identify_column(back) != "#0"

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

    # Vista previa

    def toggle_view(self):
        self.watching = not self.watching
        self.view_btn.configure(text="Ocultar vista previa" if self.watching else "Ver vista previa")
        self.view_btn.turn(self.watching, theme.BLUE)
        if self.watching:
            self.show_side()
        else:
            self.side.pack_forget()
        self.update_total()
        self.show_selected()

    def first(self, *widgets):
        """El primero que está a la vista, o la lista. Sirve para colocar algo delante."""
        return next((widget for widget in widgets if widget.winfo_manager()), self.area)

    def show_side(self):
        self.side.pack(side="right", fill="y", padx=(self.px(12), 0), before=self.first(self.chips, self.scope_label))

    def show_selected(self):
        """Muestra los datos del archivo elegido y pide su vista previa."""
        chosen = self.tree.selection()
        item = self.items.get(chosen[0]) if chosen else None
        self.current = item if isinstance(item, int) else None
        self.stop_looking()
        if not self.watching:
            return
        self.side_image.pack_forget()
        self.side_text.pack_forget()
        self.picture = None
        self.paint_mark()
        if self.current is None:
            self.side_name.configure(text="Vista previa")
            self.side_about.configure(text="Elige un archivo de la lista para verlo antes de guardarlo.")
            self.side_state.configure(text="")
            self.side_note.configure(text="")
            return
        entry = self.model.entries[self.current]
        self.side_name.configure(text=shorten(printable(entry.relative.name), 60))
        about = [f"{entry.category} · {size_label(entry.size)}"]
        moment = getattr(entry, "mtime", None)
        if moment:
            try:
                about.append("Modificado: " + time.strftime("%d/%m/%Y %H:%M", time.localtime(moment)))
            except (ValueError, OverflowError, OSError):
                pass        # fecha imposible en un registro dañado
        if entry.recovered:
            about.append(f"Hallado por: {entry.method}")
        self.side_about.configure(text="\n".join(about))
        quality = entry.quality if entry.recovered else ""
        note = f" {entry.note}." if quality and entry.note else ""
        self.side_state.configure(text=MEANING.get(quality, "") + note, foreground=COLORS.get(quality, theme.TEXT))
        if self.busy:
            self.side_note.configure(text="La vista previa estará disponible al terminar.", foreground=theme.MUTED)
            return
        self.side_note.configure(text="Abriendo la vista previa…", foreground=theme.MUTED)
        self.look_job = self.win.after(120, self.start_looking)

    def stop_looking(self):
        if self.look_job:
            self.win.after_cancel(self.look_job)
            self.look_job = None
        if self.looking:
            self.looking[1].set()

    def start_looking(self):
        """Un solo hilo a la vez: si la unidad no responde, no se acumulan lecturas."""
        self.look_job = None
        if self.looking or self.busy or self.current is None or not self.watching:
            return      # el hilo anterior avisa al terminar y se vuelve a intentar
        entry, stop = self.model.entries[self.current], threading.Event()
        self.looking = entry, stop
        self.win.update_idletasks()
        used = sum(part.winfo_reqheight() for part in (self.side_name, self.side_about, self.side_state, self.mark_btn)
                   if part.winfo_manager())
        box = self.px(270), max(self.px(40), min(self.px(400), self.side.winfo_height() - used - self.px(62 if self.compact else 84)))

        def worker():
            self.events.put(("preview", entry, preview.look(entry, box, stop)))

        threading.Thread(target=worker, daemon=True).start()

    def on_preview(self, entry, result):
        self.looking = None
        if self.current is None or not self.watching or self.busy:
            return
        if result is None or self.model.entries[self.current] is not entry:
            self.start_looking()
            return
        self.side_note.configure(text=result.note, foreground=theme.AMBER if result.kind == preview.IMAGE else theme.MUTED)
        if result.kind == preview.IMAGE:
            try:
                self.picture = tk.PhotoImage(master=self.win, data=result.png)
            except tk.TclError:
                self.side_note.configure(text="No se pudo mostrar la imagen.")
                return
            self.side_image.configure(image=self.picture)
            self.side_image.pack(anchor="w", pady=(self.px(6), 0))
            self.side_about.configure(text=self.side_about.cget("text") + f"\n{result.width:,} × {result.height:,} píxeles")
        elif result.text:
            self.side_text.configure(state="normal", font="TkFixedFont" if result.kind == preview.BYTES else self.fonts.base)
            self.side_text.delete("1.0", "end")
            self.side_text.insert("1.0", result.text)
            self.side_text.configure(state="disabled")
            self.side_text.pack(fill="both", expand=True, pady=(self.px(6), 0))

    def mark_current(self):
        if self.current is not None and not self.busy:
            self.model.toggle(self.current)
            self.refresh_marks()

    def paint_mark(self):
        if not self.watching:
            return
        ready = self.current is not None and self.current < len(self.model.entries)
        marked = ready and self.model.state(self.current)
        self.mark_btn.configure(text="No guardar este archivo" if marked else "Marcar para guardar",
                                state="normal" if ready and not self.busy else "disabled")

    # Filtro

    def schedule_filter(self):
        if self.filter_job:
            self.win.after_cancel(self.filter_job)
        self.filter_job = self.win.after(FILTER_DELAY, self.apply_filter)

    def apply_filter(self):
        if self.filter_job:
            self.win.after_cancel(self.filter_job)
            self.filter_job = None
        self.model.set_filter(self.query.get(), self.kind.get(), self.quality)
        self.render()

    def show_quality(self, quality: str):
        if not self.busy:
            self.quality = quality
            self.apply_filter()

    def paint_chips(self):
        """Recuento por estado, que también sirve de filtro."""
        if not self.found or not self.model.entries:
            self.chips.pack_forget()
            return
        for quality, button in self.chip_btns.items():
            count = sum(not quality or entry.quality == quality for entry in self.model.entries)
            button.configure(text=f"{quality or 'Todos'}  {count:,}")
            button.turn(quality == self.quality, COLORS.get(quality, theme.TEXT))
        if not self.chips.winfo_manager():
            self.chips.pack(anchor="w", pady=(0, self.px(6)), before=self.first(self.scope_label))
            if self.side.winfo_manager():
                self.show_side()

    def clear_filter(self):
        self.quality = ""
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
            ("Imágenes de disco", "*.img *.dd *.raw *.bin *.iso *.001 *.E01 *.e01"), ("Todos los archivos", "*")])
        if name:
            self.recover(Drive(name, Path(name).name, 0))

    def close_reader(self):
        self.current = None
        self.stop_looking()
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
        self.image = self.found = None
        self.hide_notice()
        self.case_btn.pack_forget()
        if self.drive and self.mode == FORENSIC:
            self.case_btn.pack(side="right", padx=(self.px(8), 0))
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

    def recover(self, drive: Drive, level: int | None = None):
        """Lee la unidad directamente para encontrar archivos borrados."""
        level = self.level if level is None else level
        if level == BITS and not self.accept_wait(drive):
            return
        self.level = level
        self.source, self.drive = None, drive
        self.pending = "--unidad"
        words = Words([word.strip() for word in self.words.split(",")]) if self.mode == FORENSIC and self.words else None
        self.trail = [(now(), "evidencia abierta", {"origen": drive.device, "nombre": drive.name, "serie": drive.serial,
                                                    "modo": "solo lectura"})]
        self.begin("scan", f"{drive.name} · Nivel {LEVELS[level][0].lower()}", "Buscando archivos borrados…")

        # En un análisis forense interesa todo. En el modo normal solo lo que el
        # sistema ya no puede entregar, salvo que la unidad no se pueda abrir.
        everything = self.mode == FORENSIC or not drive.mount

        def progress(fraction, count, label):
            self.work = (fraction, count, label)

        def worker():
            source = None
            try:
                source = open_source(drive.device)
                result = scan(source, level, self.stop, progress, words)
                model = Selection(result.entries, lambda e: can_be_saved(e) and (everything or e.deleted or e.recycled))
                self.events.put(("scan", model, result, source))
            except PermissionError:
                self.events.put(("permission", drive))
            except Exception as exc:
                if source is not None:
                    source.close()
                self.events.put(("error", f"No se pudo leer la unidad.\n\n{explain(exc)}"))

        threading.Thread(target=worker, daemon=True).start()

    def accept_wait(self, drive: Drive) -> bool:
        """Deja claro cuánto puede durar el nivel exhaustivo antes de empezar."""
        size = drive.size
        if not size:
            try:
                size = os.path.getsize(drive.device)
            except OSError:
                size = 0
        low, high = expected(size, BITS)
        return messagebox.askokcancel(
            "Esta búsqueda es muy larga",
            f"El nivel exhaustivo revisa la unidad bit a bit y prueba miles de combinaciones para unir fragmentos.\n\n"
            f"Unidad: {drive.name}, {size_label(size)}\n"
            f"Estimación aproximada: entre {time_label(low)} y {time_label(high)}\n\n"
            "La velocidad y el estado de la unidad pueden cambiar la estimación. Mantén el equipo conectado a la corriente y sin suspenderse. Puedes cancelar cuando quieras: "
            "se conserva la lista de lo encontrado hasta ese momento.\n\n¿Quieres empezar?", icon="warning", parent=self.win)

    # Imagen forense

    def make_image(self, drive: Drive):
        """Copia la unidad completa a un archivo, con sus huellas y su cadena de custodia."""
        if self.busy:
            return
        folder = filedialog.askdirectory(title="Carpeta para la imagen, en otra unidad", initialdir=str(self.parent),
                                         parent=self.win)
        if not folder:
            return
        self.parent = Path(folder)
        self.show_destination()
        self.source, self.drive = None, drive
        if not self.safe_destination(False):
            self.drive = None
            return
        self.pending = "--imagen"
        self.begin("image", f"Imagen de {drive.name}", "Preparando la copia…")
        self.show_notice("Se está copiando la unidad completa, incluido el espacio libre, donde quedan los archivos borrados.\n\n"
                         "Puede tardar horas en discos grandes. No desconectes la unidad.")
        parent, case = self.parent, dict(self.case)

        def progress(fraction, label):
            self.work = (fraction, None, label)

        def worker():
            source = target = None
            try:
                source = open_source(drive.device)
                free = free_space(parent)
                if free is not None and free < source.size + (1 << 20):
                    raise OSError(f"La unidad ocupa {size_label(source.size)} y en el destino quedan {size_label(free)}")
                target = create_session(parent)
                result = acquire(source, target, self.stop, progress, drive.name, drive.serial)
                evidence = self.evidence(drive, source.size, result.hashes)
                self.events.put(("image", result, casefile.close_acquisition(result, case, evidence)))
            except PermissionError:
                self.events.put(("permission", drive))
            except InterruptedError:
                self.events.put(("stopped", "Se canceló la copia y se eliminó la imagen incompleta."))
            except Exception as exc:
                self.events.put(("error", f"No se pudo crear la imagen.\n\n{explain(exc)}"))
            finally:
                if source is not None:
                    source.close()
                if target is not None:
                    try:
                        target.rmdir()      # solo se elimina si quedó vacía
                    except OSError:
                        pass

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def evidence(drive: Drive, size: int, hashes: dict) -> dict:
        return {"Unidad": drive.name, "Origen": drive.device, "Número de serie": drive.serial, "Formato": drive.system,
                "Tamaño": f"{size:,} bytes",
                **(hashes or {"Huella de la unidad": "No calculada. Se obtiene al crear una imagen"})}

    def show_notice(self, text: str):
        self.notice.configure(state="normal")
        self.notice.delete("1.0", "end")
        self.notice.insert("1.0", printable_lines(text))
        self.notice.configure(state="disabled")
        self.notice.place(x=0, y=0, relwidth=1, relheight=1)
        self.view_btn.pack_forget()
        self.side.pack_forget()
        self.filters.pack_forget()
        self.chips.pack_forget()
        self.foot.pack_forget()
        self.go.pack_forget()

    def hide_notice(self):
        if self.notice.winfo_manager():
            self.notice.place_forget()
            if self.watching:
                self.show_side()
            self.filters.pack(fill="x", pady=(self.px(14), self.px(6)),
                              before=self.first(self.side, self.chips, self.scope_label))
            self.foot.pack(side="bottom", fill="x", pady=(self.px(12), 0), after=self.status_label)
            self.show_go()

    def show_go(self):
        self.go.pack(side="right", before=self.cancel)

    def on_image(self, result, seal):
        self.image = result.image
        self.outcome = None
        self.set_busy("")
        good = result.verified and not result.bad
        lines = ["Imagen completa y verificada." if good else
                 "Imagen creada, pero la unidad tiene partes ilegibles." if result.verified else
                 "La unidad se desconectó. Se conservó lo que se alcanzó a copiar.", "",
                 f"Archivo: {result.image}", f"Tamaño: {result.size:,} bytes"]
        lines += [f"{name}: {value}" for name, value in result.hashes.items()]
        if result.bad:
            lines.append(f"Ilegible: {result.bad_bytes:,} bytes en {len(result.bad):,} tramos, rellenados con ceros")
        lines += ["", f"Sello de custodia: {seal}", "",
                  "Anota el sello fuera de este equipo. Desde ahora trabaja con la imagen y guarda la unidad original."]
        self.show_notice("\n".join(lines))
        self.show_go()
        self.bar.configure(value=1000)
        self.status.set("Imagen terminada. Puedes buscar archivos borrados en ella sin volver a tocar la unidad.")
        self.show_button(self.open_btn)

    def on_stopped(self, message):
        self.set_busy("")
        if not self.closing:
            self.go_home()
            messagebox.showinfo("Arcalion", message, parent=self.win)

    # Verificación

    def choose_case(self):
        name = filedialog.askopenfilename(
            title="Elegir la cadena de custodia o una imagen", parent=self.win,
            filetypes=[("Expedientes e imágenes", f"{casefile.CUSTODY} *.E01 *.e01 *.dd"), ("Todos los archivos", "*")])
        if name:
            self.verify(Path(name))

    def verify(self, path: Path):
        """Comprueba que un expediente o una imagen no cambiaron."""
        self.source, self.drive = None, None
        self.begin("verify", f"Verificar {path.name}", "Verificando…")
        self.show_notice("Comprobando las huellas…")

        def progress(fraction):
            self.work = (fraction, None, "Verificando")

        def worker():
            try:
                if path.name == casefile.CUSTODY:
                    check = casefile.verify(path.parent, progress, self.stop)
                    lines = [f"{name}: {why}" for name, why in check.problems]
                    good = not lines
                    text = "El expediente está íntegro." if good else "El expediente NO está íntegro."
                    lines = [f"Archivos comprobados: {check.files:,}", *([f"Sello: {check.seal}", "", "Compáralo con el que anotaste. "
                             "Si no es el mismo, el expediente se rehízo."] if good else ["", *lines[:200]])]
                else:
                    with open_source(str(path)) as source:
                        expected = known_hashes(source)
                        found = hash_source(source, self.stop, lambda done: progress(done / source.size))
                        damaged = sum(end - start for start, end in source.bad)
                    known = {name: value for name, value in expected.items() if name in found}
                    good = bool(known) and all(found[name] == value for name, value in known.items()) and not damaged
                    text = "La imagen está íntegra." if good else "La imagen NO coincide con sus huellas." if known else \
                        "La imagen no trae huellas con las que compararla."
                    lines = [f"{name}: {value}" for name, value in found.items()]
                    lines += [f"{name} registrado: {value}" for name, value in known.items()]
                    if damaged:
                        lines.append(f"Bloques dañados: {damaged:,} bytes")
                self.events.put(("verified", good, text, lines))
            except InterruptedError:
                self.events.put(("stopped", "Se canceló la verificación."))
            except Exception as exc:
                self.events.put(("error", f"No se pudo verificar.\n\n{explain(exc)}"))

        threading.Thread(target=worker, daemon=True).start()

    def on_verified(self, good, text, lines):
        self.set_busy("")
        self.show_notice("\n".join([text, "", *lines]))
        self.bar.configure(value=1000 if good else 0)
        self.status.set(text)

    def start_deep(self):
        if not self.busy and self.drive:
            self.recover(self.drive, min(BITS, self.found.level + 1 if self.found else DEEP))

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

    def safe_destination(self, choose: bool = True) -> bool:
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
            if choose:
                self.choose_destination()
            return False
        return True

    def start_copy(self):
        if self.image and not self.busy:
            self.recover(Drive(str(self.image), self.image.name, self.image.stat().st_size))
            return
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
        drive, found, reader = self.drive, self.found, self.reader
        case, trail, forensic = dict(self.case), list(self.trail), self.mode == FORENSIC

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
                outcome = copy_selected(chosen, target, self.stop, progress, advance)
                seal, problem = "", ""
                if drive and found and forensic:
                    try:
                        seal = casefile.close_recovery(outcome, found, case, self.evidence(
                            drive, reader.size, known_hashes(reader)), trail)
                    except Exception as exc:
                        problem = explain(exc)      # los archivos ya están a salvo
                self.events.put(("done", outcome, seal, problem))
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
        self.words_btn.pack_forget()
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
            open_folder(self.outcome.destination if self.outcome else self.image.parent)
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
        self.model, self.reader, self.found = model, source, result
        self.issues = [("Aviso", where, why) for where, why in result.issues]
        if result.bad_bytes:
            self.issues.insert(0, ("Daño físico", self.drive.name, f"{size_label(result.bad_bytes)} que el disco no pudo leer"))
        self.set_busy("")
        self.render()
        lost = [entry for entry in result.entries if entry.deleted]
        disguised = sum(bool(entry.actual) for entry in result.entries)
        self.trail.append((now(), "búsqueda", {
            "nivel": LEVELS[result.level][0], "palabras": self.words, "apariciones": len(result.hits), "completa": result.complete, "sistemas": result.systems, "archivos": len(result.entries),
            "borrados": len(lost), "bytes_ilegibles": result.bad_bytes, "huellas_conocidas": known_hashes(source)}))
        poor = sum(not can_be_saved(entry) for entry in lost)
        parts = []
        if not result.complete:
            parts.append("Búsqueda cancelada: la lista está incompleta.")
        if lost:
            parts.append(f"{files_label(len(lost))} por recuperar: {len(lost) - poor:,} con posibilidades"
                         + (f" y {poor:,} muy dañados o perdidos." if poor else "."))
        else:
            parts.append("No se encontraron archivos borrados.")
        if disguised:
            parts.append(f"{files_label(disguised)} con una extensión que no corresponde a su contenido.")
        if result.bad_bytes:
            parts.append("La unidad tiene daños físicos: guarda primero lo más importante y deja de usarla.")
        if result.level < BITS:
            following = result.level + 1
            self.deep_btn.configure(text=f"Buscar a nivel {LEVELS[following][0].lower()}")
            self.deep_btn.pack(side="right")
            parts.append("¿Falta algo? El nivel completo recorre toda la unidad y tarda más." if following == DEEP else
                         "¿Falta algo? Queda el nivel exhaustivo, que puede tardar muchas horas.")
        self.status.set(" ".join(parts))
        if self.issues:
            self.show_button(self.details_btn, f"Ver avisos ({len(self.issues):,})")
        if result.hits:
            self.show_button(self.words_btn, f"Palabras encontradas ({len(result.hits):,})")

    def show_words(self):
        if self.details is not None:
            self.details.destroy()
        rows = [(hit.word, hit.file or f"Espacio libre, byte {hit.offset:,}", hit.context) for hit in self.found.hits]
        self.details = Details(self, "Palabras encontradas", "Apariciones en toda la unidad, también en espacio libre.",
                               ("Palabra", "Dónde", "Texto cercano"), rows)

    def on_permission(self, drive):
        self.set_busy("")
        self.go_home()
        if sys.platform == "win32":
            if messagebox.askokcancel(
                    "Se necesita permiso", "Windows pide permiso de administrador para leer la unidad directamente. "
                    "Arcalion solo la leerá.\n\nSe abrirá de nuevo y continuará.", parent=self.win) \
                    and restart_as_admin([self.pending, drive.device, self.mode, str(self.level)]):
                self.leave()
            return
        messagebox.showinfo(
            "Se necesita permiso", "Para leer la unidad directamente, abre Arcalion desde la terminal con permiso de "
            f"administrador:\n\n{terminal_command()}", parent=self.win)

    def on_done(self, outcome, seal="", problem=""):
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
        if seal:
            text += f"\nExpediente creado. Sello: {seal}"
        elif problem:
            text += f"\nNo se pudo crear el expediente: {problem}."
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
        elif self.busy in ("scan", "image", "verify"):
            fraction, count, label = self.work
            if label != self.phase[0]:
                self.phase = (label, time.monotonic(), fraction)
            if fraction:
                if str(self.bar.cget("mode")) != "determinate":
                    self.bar.stop()
                    self.bar.configure(mode="determinate")
                self.bar.configure(value=1000 * fraction)
            self.status.set(f"{label}… " + " · ".join(filter(None, (
                f"{fraction:.0%}" if fraction else "", "" if count is None else f"{files_label(count)} hasta ahora",
                self.remaining(fraction)))))
        elif self.busy == "copy":
            finished, total, done, size = self.work
            self.bar.configure(value=1000 * (done / size if size else finished / total))
            self.status.set(f"Guardando y verificando: {finished:,} de {files_label(total)} · "
                            f"{size_label(done / 2)} de {size_label(size / 2)}")

    def remaining(self, fraction: float) -> str:
        """Tiempo que falta para terminar la etapa, cuando ya se puede calcular."""
        _, start, first = self.phase
        elapsed, advanced = time.monotonic() - start, fraction - first
        if elapsed < 8 or advanced < 0.005 or not 0 < fraction < 1:
            return ""
        return f"faltan unos {time_label(elapsed * (1 - fraction) / advanced)}"

    def poll(self):
        handlers = {"catalog": self.on_catalog, "done": self.on_done, "scan": self.on_scan,
                    "permission": self.on_permission, "image": self.on_image, "stopped": self.on_stopped, "verified": self.on_verified,
                    "drives": self.show_drives, "preview": self.on_preview,
                    "error": self.on_error, "space": self.on_space_known}
        try:
            while True:
                kind, *values = self.events.get_nowait()
                if kind not in ("space", "drives", "preview"):
                    self.bar.stop()
                    self.bar.configure(mode="determinate", value=0)
                handlers[kind](*values)
        except queue.Empty:
            self.show_progress()
        if self.closing and not self.busy:
            self.leave()
        else:
            self.poll_job = self.win.after(100, self.poll)

    def leave(self):
        self.stop_looking()
        self.win.after_cancel(self.poll_job)
        self.win.destroy()

    def close(self):
        if not self.busy:
            self.leave()
        elif self.closing:
            # Una unidad dañada puede dejar una lectura sin respuesta.
            if messagebox.askyesno("Arcalion", "El dispositivo todavía no responde.\n\n¿Cerrar de todos modos? "
                                   "Puede quedar un archivo temporal .parcial en el destino.", parent=self.win):
                self.leave()
        elif self.busy != "copy" or messagebox.askyesno(
                "Arcalion", "Hay una copia en curso.\n\n¿Cancelarla y cerrar? Lo ya verificado se conserva.",
                parent=self.win):
            self.closing = True
            self.cancel_work()


def main(arguments: list[str] | None = None):
    arguments = sys.argv[1:] if arguments is None else arguments
    theme.sharp_text()
    if len(arguments) == 2 and arguments[0] == "--comprobar":
        from .selftest import run
        return run(Path(arguments[1]))
    window = tk.Tk()

    def failed(kind, error, _):
        # Sin consola, un fallo interno pasaría inadvertido.
        messagebox.showerror("Arcalion", "Algo no funcionó y la acción no se completó. Tus archivos originales no se han "
                             f"modificado.\n\n{kind.__name__}: {explain(error) if isinstance(error, OSError) else error}", parent=window)

    window.report_callback_exception = failed
    app = App(window)
    # Así continúa la búsqueda al reabrirse con permiso de administrador.
    if len(arguments) >= 2 and arguments[0] in ("--unidad", "--imagen"):
        if len(arguments) == 4 and arguments[2] in (NORMAL, FORENSIC) and arguments[3] in ("0", "1", "2"):
            app.set_mode(arguments[2])
            app.set_level(int(arguments[3]))
        found = next((d for d in drives() if d.device.casefold() == arguments[1].casefold()), None)
        (app.recover if arguments[0] == "--unidad" else app.make_image)(found or Drive(arguments[1], arguments[1], 0))
    window.mainloop()
