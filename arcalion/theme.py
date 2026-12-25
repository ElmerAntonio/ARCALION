"""Colores, estilos y controles de la interfaz."""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import font, ttk

BG, SURFACE, RAISED, LINE = "#0a1018", "#111b27", "#1a2838", "#28394d"
TEXT, MUTED = "#e9eff6", "#9bacbf"
BLUE, GREEN, AMBER, RED = "#5ba3ff", "#3ed6a0", "#f2b861", "#ff9189"
# Fondo, fondo al pasar el puntero y texto de cada clase de botón.
BUTTONS = {"primary": ("#14805a", "#199a6c", "#ffffff"), "accent": ("#2461d8", "#3374ee", "#ffffff"),
           "plain": (RAISED, "#25374c", TEXT), "tab": (BG, RAISED, MUTED), "chip": (BG, RAISED, MUTED)}


class Fonts:
    def __init__(self, window: tk.Tk):
        base = font.nametofont("TkDefaultFont", window)
        base.configure(size=13 if sys.platform == "darwin" else 10)
        family, size = base.actual("family"), base.cget("size")
        self.base = base
        self.bold = font.Font(window, family=family, size=size, weight="bold")
        self.title = font.Font(window, family=family, size=size + 9, weight="bold")
        self.heading = font.Font(window, family=family, size=size + 2, weight="bold")


class Button(tk.Canvas):
    """Botón redondeado que también se maneja con el teclado."""

    def __init__(self, parent, text: str, command, kind: str, fonts: Fonts, px, state: str = "normal"):
        super().__init__(parent, highlightthickness=0, borderwidth=0, background=parent.cget("background"), takefocus=1)
        self.text, self.command, self.kind, self.state = text, command, kind, state
        self.on, self.color = False, ""
        self.font, self.px, self.over = fonts.bold if kind in ("primary", "accent", "tab") else fonts.base, px, False
        for event, over in (("<Enter>", True), ("<Leave>", False)):
            self.bind(event, lambda _, over=over: self._hover(over))
        self.bind("<ButtonRelease-1>", self._release)
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda _: self.invoke())
        for event in ("<FocusIn>", "<FocusOut>", "<Configure>"):
            self.bind(event, lambda _: self._draw())
        self._measure()

    def _measure(self) -> None:
        super().configure(width=self.font.measure(self.text) + self.px(32), height=self.font.metrics("linespace") + self.px(17))
        self._draw()

    def _hover(self, over: bool) -> None:
        self.over = over
        self._draw()

    def _release(self, event) -> None:
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.invoke()

    def invoke(self) -> None:
        if self.state == "normal":
            self.command()

    def _draw(self) -> None:
        normal, over, text = BUTTONS[self.kind]
        fill = over if self.over else normal
        if self.state != "normal":
            fill, text = SURFACE, "#6d7f93"
        width, height = max(self.winfo_width(), int(self["width"])), max(self.winfo_height(), int(self["height"]))
        if self.winfo_width() > 1:
            width, height = self.winfo_width(), self.winfo_height()
        r, a, b = self.px(9), 1, 2
        self.delete("all")
        points = [a + r, a, width - b - r, a, width - b, a, width - b, a + r, width - b, height - b - r, width - b, height - b,
                  width - b - r, height - b, a + r, height - b, a, height - b, a, height - b - r, a, a + r, a, a]
        focused = self.focus_get_safe() is self
        if self.kind in ("tab", "chip") and self.on:
            fill, text = RAISED, self.color or TEXT
        border = TEXT if focused else LINE if self.kind in ("plain", "chip") or self.state != "normal" else fill
        self.create_polygon(points, smooth=True, fill=fill, outline=border, width=2 if focused else 1)
        self.create_text(width / 2, height / 2, text=self.text, fill=text, font=self.font)
        super().configure(cursor="hand2" if self.state == "normal" else "")

    def focus_get_safe(self):
        try:
            return self.focus_get()
        except KeyError:        # el foco está en una ventana del sistema
            return None

    def configure(self, text: str | None = None, state: str | None = None, **options) -> None:
        if options:
            super().configure(**options)
        if state is not None and state != self.state:
            self.state = state
            super().configure(takefocus=state == "normal")
            self._draw()
        if text is not None and text != self.text:
            self.text = text
            self._measure()

    def turn(self, on: bool, color: str = "") -> None:
        """Marca la opción activa de un grupo."""
        self.on, self.color = on, color
        self._draw()

    def cget(self, key: str):
        return getattr(self, key) if key in ("text", "state") else super().cget(key)


def rounded(canvas: tk.Canvas, x0: float, y0: float, x1: float, y1: float, r: float, **options) -> int:
    points = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
              x0, y0 + r, x0, y0]
    return canvas.create_polygon(points, smooth=True, **options)


class Card(tk.Canvas):
    """Panel redondeado. Lo que se muestra dentro va en ``inner``."""

    def __init__(self, parent, px, fill: str = SURFACE, border: str = LINE):
        super().__init__(parent, highlightthickness=0, borderwidth=0, background=parent.cget("background"))
        self.px, self.fill, self.border = px, fill, border
        self.inner = tk.Frame(self, background=fill)
        self.place_at = self.create_window(px(18), px(13), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _: self.configure(height=self.inner.winfo_reqheight() + px(26)))
        self.bind("<Configure>", self._fit)

    def _fit(self, event) -> None:
        self.itemconfigure(self.place_at, width=event.width - self.px(36))
        self.paint(event.width, event.height)

    def paint(self, width: int, height: int) -> None:
        self.delete("panel")
        rounded(self, 1, 1, width - 2, height - 2, self.px(13), fill=self.fill, outline=self.border, tags="panel")
        self.tag_lower("panel")


class Choice(Card):
    """Opción grande que se elige con el ratón o el teclado."""

    def __init__(self, parent, title: str, lines: list[str], command, fonts: Fonts, px):
        super().__init__(parent, px)
        self.command, self.chosen, self.color = command, False, GREEN
        super().configure(takefocus=1, cursor="hand2")
        self.title = tk.Label(self.inner, text=title, font=fonts.heading, foreground=TEXT, background=SURFACE, anchor="w")
        self.title.pack(fill="x")
        self.lines = [tk.Label(self.inner, text=line, font=fonts.base, foreground=MUTED, background=SURFACE, anchor="w",
                               justify="left") for line in lines]
        for line in self.lines:
            line.pack(fill="x", pady=(px(2), 0))
        for part in (self, self.inner, self.title, *self.lines):
            part.bind("<Button-1>", lambda _: self.command())
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda _: self.command())
        for event in ("<FocusIn>", "<FocusOut>"):
            self.bind(event, lambda _: self.choose(self.chosen, self.color))
        self.bind("<Configure>", lambda event: [line.configure(wraplength=max(px(80), event.width - px(40)))
                                                for line in self.lines], add="+")

    def choose(self, chosen: bool, color: str) -> None:
        self.chosen, self.color = chosen, color
        self.fill = RAISED if chosen else SURFACE
        self.border = TEXT if self.focus_displayof() is self else color if chosen else LINE
        for part in (self.inner, self.title, *self.lines):
            part.configure(background=self.fill)
        self.title.configure(foreground=color if chosen else TEXT)
        self.paint(self.winfo_width(), self.winfo_height())


def mark(parent, px) -> tk.Canvas:
    """Emblema: un arco que guarda un dato."""
    size = px(26)
    canvas = tk.Canvas(parent, width=size, height=size, highlightthickness=0, background=parent.cget("background"))
    u = size / 26
    canvas.create_arc(3 * u, 3 * u, 23 * u, 25 * u, start=0, extent=180, style="arc", outline=GREEN, width=3 * u)
    canvas.create_line(3 * u, 14 * u, 3 * u, 23 * u, fill=GREEN, width=3 * u, capstyle="round")
    canvas.create_line(23 * u, 14 * u, 23 * u, 23 * u, fill=BLUE, width=3 * u, capstyle="round")
    canvas.create_rectangle(10 * u, 13 * u, 16 * u, 23 * u, fill=BLUE, outline="")
    return canvas


def drive_icon(parent, kind: str, px) -> tk.Canvas:
    """Icono de línea: «usb», «disk» o «whole»."""
    size = px(34)
    canvas = tk.Canvas(parent, width=size, height=size, highlightthickness=0, background=parent.cget("background"))
    u, line = size / 34, {"fill": "", "outline": BLUE, "width": max(1, 2 * size / 34)}
    if kind == "usb":
        rounded(canvas, 9 * u, 12 * u, 25 * u, 32 * u, 4 * u, **line)
        canvas.create_rectangle(12 * u, 3 * u, 22 * u, 12 * u, **line)
        canvas.create_line(15 * u, 7 * u, 15 * u, 8 * u, fill=BLUE, width=line["width"])
        canvas.create_line(19 * u, 7 * u, 19 * u, 8 * u, fill=BLUE, width=line["width"])
    else:
        rounded(canvas, 4 * u, 6 * u, 30 * u, 29 * u, 5 * u, **line)
        canvas.create_line(4 * u, 21 * u, 30 * u, 21 * u, fill=BLUE, width=line["width"])
        canvas.create_oval(23 * u, 24 * u, 25 * u, 26 * u, fill=GREEN, outline=GREEN)
        if kind == "whole":
            for x in (12, 21):
                canvas.create_line(x * u, 6 * u, x * u, 21 * u, fill=BLUE, width=line["width"])
    return canvas


def capacity(parent, used: float, px) -> tk.Canvas:
    """Barra del espacio ocupado."""
    width, height = px(170), px(6)
    canvas = tk.Canvas(parent, width=width, height=height, highlightthickness=0, background=parent.cget("background"))
    rounded(canvas, 0, 0, width, height, height / 2, fill=LINE, outline="")
    if used > 0.02:
        rounded(canvas, 0, 0, max(height * 2, width * min(1, used)), height, height / 2,
                fill=AMBER if used > 0.9 else BLUE, outline="")
    return canvas


def apply(window: tk.Tk, fonts: Fonts, px) -> None:
    window.configure(background=BG)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure(".", font=fonts.base, background=BG, foreground=TEXT, bordercolor=LINE, lightcolor=LINE,
                    darkcolor=LINE, troughcolor=SURFACE, focuscolor=BLUE)
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT, borderwidth=0,
                    rowheight=fonts.base.metrics("linespace") + px(12))
    style.map("Treeview", background=[("selected", "#1c3654")], foreground=[])
    style.configure("Treeview.Heading", background=RAISED, foreground=MUTED, relief="flat", padding=(px(6), px(7)))
    style.map("Treeview.Heading", background=[("active", RAISED)])
    style.configure("TProgressbar", background=GREEN, troughcolor=SURFACE, bordercolor=SURFACE, lightcolor=GREEN,
                    darkcolor=GREEN, thickness=px(6))
    style.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, insertcolor=TEXT, padding=px(7))
    style.map("TEntry", bordercolor=[("focus", BLUE)], lightcolor=[("focus", BLUE)], foreground=[("disabled", MUTED)],
              fieldbackground=[("disabled", BG)])
    style.configure("TCombobox", fieldbackground=SURFACE, background=RAISED, foreground=TEXT, arrowcolor=TEXT, padding=px(6))
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE), ("disabled", BG)], foreground=[("disabled", MUTED)],
              selectbackground=[("readonly", SURFACE)], selectforeground=[("readonly", TEXT)],
              bordercolor=[("focus", BLUE)], background=[("active", LINE)])
    for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(name, background=LINE, troughcolor=SURFACE, bordercolor=SURFACE, arrowcolor=MUTED, relief="flat")
        style.map(name, background=[("disabled", SURFACE), ("active", "#3a5069")])
    for option, value in (("background", SURFACE), ("foreground", TEXT), ("selectBackground", "#2461d8"), ("selectForeground", TEXT)):
        window.option_add(f"*TCombobox*Listbox.{option}", value)


def window_icon(window: tk.Tk) -> None:
    try:
        window.iconphoto(True, tk.PhotoImage(master=window, file=str(Path(__file__).with_name("icono.png"))))
    except (tk.TclError, OSError):
        pass        # el icono no es imprescindible


def dark_title(window: tk.Misc) -> None:
    """Barra de título oscura en Windows 10 y 11."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        window.update_idletasks()
        handle, value = ctypes.windll.user32.GetParent(window.winfo_id()), ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(value), 4)
    except (OSError, AttributeError):
        pass


def sharp_text() -> None:
    """Pide a Windows texto nítido en pantallas con escala mayor del 100 %."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (OSError, AttributeError):
            pass
