"""Interfaz de escritorio de Arcalion."""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from .core import (CANCELLED, FAILED, FILE_ISSUE, FOLDER_ISSUE, TYPES, VERIFIED, catalog,
                   copy_selected, create_session, existing, explain, free_space)
from .folders import documents, open_folder
from .model import ALL_KINDS, Folder, Selection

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


class Details(tk.Toplevel):
    """Lista consultable que no bloquea la ventana principal."""

    def __init__(self, app: App, title: str, summary: str, headings: tuple[str, str, str],
                 rows: list[tuple[str, str, str]], action: tuple[str, object] | None = None):
        super().__init__(app.win, background="#f2f6f8")
        self.title(f"Arcalion — {title}")
        self.geometry(f"{app.px(820)}x{app.px(420)}")
        self.transient(app.win)
        self.rows = rows
        body = ttk.Frame(self, padding=app.px(14))
        body.pack(fill="both", expand=True)
        if len(rows) > DETAIL_ROWS:
            summary += f"\nSe muestran {DETAIL_ROWS:,} de {len(rows):,}. «Copiar lista» incluye todos."
        ttk.Label(body, text=summary, wraplength=app.px(780), justify="left").pack(anchor="w", pady=(0, app.px(8)))
        buttons = ttk.Frame(body)
        buttons.pack(side="bottom", fill="x", pady=(app.px(10), 0))
        ttk.Button(buttons, text="Cerrar", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Copiar lista", command=self.copy).pack(side="right", padx=app.px(6))
        if action:
            ttk.Button(buttons, text=action[0], command=action[1]).pack(side="left")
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

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append("\n".join("\t".join(printable(cell) for cell in row) for row in self.rows))


class App:
    def __init__(self, window: tk.Tk):
        self.win = window
        self.scale = max(1.0, window.winfo_fpixels("1i") / 96)
        window.title("Arcalion — Tus datos merecen volver")
        window.geometry(f"{self.px(1040)}x{self.px(690)}")
        window.minsize(self.px(820), self.px(540))
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = ""              # "", "catalog" o "copy"
        self.closing = False
        self.work = None            # avance más reciente, escrito por el hilo de trabajo
        self.model = Selection()
        self.items = {}             # fila -> carpeta o índice de archivo
        self.more = {}              # fila «Mostrar más» -> (carpeta, posición)
        self.marks = {}             # fila -> marca dibujada
        self.opened = set()         # carpetas desplegadas por el usuario
        self.source = None
        self.parent = documents()
        self.free = None
        self.issues = []
        self.outcome = None
        self.details = None
        self.filter_job = None
        self.query = tk.StringVar()
        self.kind = tk.StringVar(value=ALL_KINDS)
        self.status = tk.StringVar(value="Elige una carpeta o unidad para comenzar.")
        self.location = tk.StringVar(value="Sin origen seleccionado")
        self.destination = tk.StringVar()
        self.space = tk.StringVar()
        self.total = tk.StringVar()
        self.scope = tk.StringVar()
        self._build()
        self.query.trace_add("write", lambda *_: self.schedule_filter())
        self.kind.trace_add("write", lambda *_: self.apply_filter())
        self.show_destination()
        self.update_total()
        self.win.after(100, self.poll)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

    def px(self, n: int) -> int:
        return round(n * self.scale)

    def _build(self):
        px = self.px
        base = font.nametofont("TkDefaultFont")
        base.configure(size=10 if sys.platform != "darwin" else 13)
        family, size = base.actual("family"), base.cget("size")
        bold = (family, size, "bold")
        style = ttk.Style(self.win)
        style.theme_use("clam")
        style.configure(".", font=base, background="#f2f6f8", foreground="#10283f")
        style.configure("TButton", padding=(px(12), px(7)))
        style.configure("Primary.TButton", background="#087f8c", foreground="white", font=bold, padding=(px(16), px(9)))
        style.map("Primary.TButton", background=[("disabled", "#64798a"), ("active", "#066873")],
                  foreground=[("disabled", "white")])
        style.configure("TProgressbar", background="#087f8c", troughcolor="#dde8ec", bordercolor="#dde8ec",
                        lightcolor="#087f8c", darkcolor="#087f8c", thickness=px(8))
        style.configure("Scope.TLabel", foreground="#8a4b00")
        style.configure("Muted.TLabel", foreground="#4d6375")
        style.configure("Total.TLabel", font=bold)
        style.configure("Treeview", background="white", fieldbackground="white",
                        rowheight=base.metrics("linespace") + px(10))
        style.map("Treeview", background=[("selected", "#cfe6ea")], foreground=[("selected", "#10283f")])
        style.configure("Treeview.Heading", background="#dde8ec", font=bold)
        header = tk.Frame(self.win, bg="#10283f", padx=px(22), pady=px(13))
        header.pack(fill="x")
        tk.Label(header, text="ARCALION", bg="#10283f", fg="white", font=(family, size + 12, "bold")).pack(anchor="w")
        tk.Label(header, text="Tus datos merecen volver", bg="#10283f", fg="#f2b84b", font=base).pack(anchor="w")
        body = ttk.Frame(self.win, padding=px(16))
        body.pack(fill="both", expand=True)

        source_bar = ttk.Frame(body)
        source_bar.pack(fill="x")
        self.choose = ttk.Button(source_bar, text="Elegir origen", command=self.choose_source)
        self.choose.pack(side="left")
        ttk.Label(source_bar, textvariable=self.location).pack(side="left", padx=px(12))

        filters = ttk.Frame(body)
        filters.pack(fill="x", pady=(px(14), px(4)))
        ttk.Label(filters, text="Buscar").pack(side="left")
        self.search = ttk.Entry(filters, textvariable=self.query, width=24)
        self.search.pack(side="left", padx=(px(6), px(8)))
        self.kinds = ttk.Combobox(filters, textvariable=self.kind, state="readonly", width=13,
                                  values=[ALL_KINDS, *TYPES, "Otros"])
        self.kinds.pack(side="left")
        self.clear_btn = ttk.Button(filters, text="Limpiar filtro", command=self.clear_filter)
        self.all_btn = ttk.Button(filters, command=lambda: self.select_visible(True))
        self.all_btn.pack(side="right")
        self.none_btn = ttk.Button(filters, command=lambda: self.select_visible(False))
        self.none_btn.pack(side="right", padx=px(6))
        self.scope_label = ttk.Label(body, textvariable=self.scope, wraplength=px(780), justify="left")
        self.scope_label.pack(anchor="w", pady=(0, px(4)))

        # Las barras inferiores se colocan antes que la lista para que sigan a
        # la vista cuando la ventana es pequeña.
        bottom = ttk.Frame(body)
        bottom.pack(side="bottom", fill="x")
        self.go = ttk.Button(bottom, text="Guardar selección", style="Primary.TButton", command=self.start_copy)
        self.go.pack(side="right")
        self.cancel = ttk.Button(bottom, text="Cancelar", command=self.cancel_work, state="disabled")
        self.cancel.pack(side="right", padx=px(6))
        self.details_btn = ttk.Button(bottom, command=self.show_details)
        self.open_btn = ttk.Button(bottom, text="Abrir carpeta", command=self.open_result)
        ttk.Label(body, textvariable=self.status, wraplength=px(780), justify="left").pack(
            side="bottom", anchor="w", pady=(0, px(8)))
        self.bar = ttk.Progressbar(body, mode="determinate", maximum=1000)
        self.bar.pack(side="bottom", fill="x", pady=(px(10), px(6)))
        foot = ttk.Frame(body)
        foot.pack(side="bottom", fill="x", pady=(px(10), 0))
        ttk.Label(foot, textvariable=self.total, style="Total.TLabel").pack(side="right")
        ttk.Label(foot, text="Guardar en").pack(side="left")
        ttk.Label(foot, textvariable=self.destination).pack(side="left", padx=px(8))
        self.dest_btn = ttk.Button(foot, text="Cambiar", command=self.choose_destination)
        self.dest_btn.pack(side="left")
        ttk.Label(foot, textvariable=self.space, style="Muted.TLabel").pack(side="left", padx=px(8))

        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("type", "size"), show="tree headings", selectmode="browse")
        for col, label, width in (("#0", "Carpeta / archivo", 620), ("type", "Tipo", 120), ("size", "Tamaño", 110)):
            self.tree.heading(col, text=label, anchor="e" if col == "size" else "w")
            self.tree.column(col, width=px(width), stretch=col == "#0", anchor="e" if col == "size" else "w")
        self.tree.tag_configure("more", foreground="#087f8c")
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

    # Estado general

    def set_busy(self, value: str):
        self.busy = value
        state = "disabled" if value else "normal"
        for button in (self.choose, self.dest_btn, self.search, self.clear_btn):
            button.configure(state=state)
        self.kinds.configure(state="disabled" if value else "readonly")
        self.cancel.configure(state="normal" if value else "disabled")
        self.update_total()

    def update_total(self):
        model = self.model
        self.total.set(f"{model.selected_count:,} de {files_label(len(model.entries))} · "
                       f"{size_label(model.selected_size)}")
        shown = model.visible_count
        self.scope_label.configure(style="Scope.TLabel" if model.filtered else "Muted.TLabel")
        if model.filtered:
            self.all_btn.configure(text=f"Seleccionar resultados ({shown:,})")
            self.none_btn.configure(text="Quitar resultados")
            text = f"El filtro muestra {shown:,} de {files_label(len(model.entries))}. Las casillas y los botones afectan solo a estos."
            if model.hidden_selected:
                text += f" También se guardarán {model.hidden_selected:,} que el filtro oculta."
            self.scope.set(text)
            if not self.clear_btn.winfo_manager():
                self.clear_btn.pack(side="left", padx=self.px(6))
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
                row = self.tree.insert(parent, "end", text=f"{mark}  {printable(entry.relative.name)}",
                                       values=(entry.category, size_label(entry.size)))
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

    def load(self, folder: Path):
        self.source = folder
        self.location.set(shorten(printable(str(folder)), 90))
        self.model = Selection()
        self.opened.clear()
        self.issues, self.outcome = [], None
        self.hide_results()
        self.clear_filter()
        self.stop.clear()
        self.work = None
        self.set_busy("catalog")
        self.status.set("Leyendo la lista de archivos accesibles…")
        self.bar.configure(mode="indeterminate")
        self.bar.start(12)
        self.refresh_space()

        def count(found):
            self.work = found

        def worker():
            try:
                entries, issues = catalog(folder, self.stop, count)
                self.events.put(("catalog", Selection(entries), issues))
            except Exception as exc:
                self.events.put(("error", f"No se pudo leer el origen.\n\n{explain(exc)}"))

        threading.Thread(target=worker, daemon=True).start()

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
        parent, source = self.parent, self.source
        self.free = None
        self.space.set("")

        def worker():
            free, same = free_space(parent), False
            try:
                same = source is not None and os.stat(existing(parent)).st_dev == os.stat(source).st_dev
            except OSError:
                pass
            self.events.put(("space", parent, source, free, same))

        threading.Thread(target=worker, daemon=True).start()

    # Copia

    def start_copy(self):
        if self.busy or not self.model.selected_count:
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
            rows = [(r.status, str(r.entry.path), r.detail) for r in self.outcome.results if r.status != VERIFIED]
            summary = "Estos archivos no se guardaron. Los originales no se han modificado."
            self.details = Details(self, "Archivos no guardados", summary, ("Estado", "Archivo", "Motivo"), rows,
                                   ("Seleccionar solo estos", self.select_missing))
        else:
            rows = [(issue.kind, issue.path, issue.detail) for issue in self.issues]
            summary = "Estos elementos no aparecen en la lista. El resto se puede guardar con normalidad."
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
        button.pack(side="left", padx=(0, self.px(6)))

    def on_catalog(self, model, issues):
        self.model, self.issues = model, issues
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

    def on_done(self, outcome):
        self.outcome = outcome
        self.set_busy("")
        counts = outcome.counts
        parts = [f"Guardados y verificados: {counts[VERIFIED]:,}"]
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
        missing = counts[FAILED] + counts[CANCELLED]
        if missing:
            self.show_button(self.details_btn, f"Ver no guardados ({missing:,})")
        self.refresh_space()

    def on_error(self, message):
        self.set_busy("")
        self.status.set("No se pudo completar la operación.")
        if not self.closing:
            messagebox.showerror("Arcalion", message, parent=self.win)

    def on_space_known(self, parent, source, free, same):
        if (parent, source) != (self.parent, self.source):
            return      # respuesta de una carpeta que ya no es la elegida
        self.free = free
        parts = [f"Libre: {size_label(free)}"] if free is not None else []
        if same:
            parts.append("misma unidad que el origen")
        self.space.set(" · ".join(parts))

    def show_progress(self):
        if self.work is None or self.stop.is_set():
            return
        if self.busy == "catalog":
            self.status.set(f"Leyendo… {files_label(self.work)} hasta ahora.")
        elif self.busy == "copy":
            finished, total, done, size = self.work
            self.bar.configure(value=1000 * (done / size if size else finished / total))
            self.status.set(f"Guardando y verificando: {finished:,} de {files_label(total)} · "
                            f"{size_label(done / 2)} de {size_label(size / 2)}")

    def poll(self):
        handlers = {"catalog": self.on_catalog, "done": self.on_done,
                    "error": self.on_error, "space": self.on_space_known}
        try:
            while True:
                kind, *values = self.events.get_nowait()
                if kind != "space":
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
        elif self.busy == "catalog" or messagebox.askyesno(
                "Arcalion", "Hay una copia en curso.\n\n¿Cancelarla y cerrar? Lo ya verificado se conserva.",
                parent=self.win):
            self.closing = True
            self.cancel_work()


def sharp_text():
    """Pide a Windows texto nítido en pantallas con escala mayor del 100 %."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (OSError, AttributeError):
            pass


def main():
    sharp_text()
    window = tk.Tk()
    App(window)
    window.mainloop()
