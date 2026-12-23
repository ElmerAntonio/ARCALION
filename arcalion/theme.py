"""Colores, estilos y controles de la interfaz."""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font, ttk

BG, SURFACE, RAISED, LINE = "#0a1018", "#111b27", "#1a2838", "#28394d"
TEXT, MUTED = "#e9eff6", "#9bacbf"
BLUE, GREEN, AMBER, RED = "#5ba3ff", "#3ed6a0", "#f2b861", "#ff9189"
# Fondo, fondo al pasar el puntero y texto de cada clase de botón.
BUTTONS = {"primary": ("#14805a", "#199a6c", "#ffffff"), "accent": ("#2461d8", "#3374ee", "#ffffff"),
           "plain": (RAISED, "#25374c", TEXT)}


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
        self.font, self.px, self.over = fonts.bold if kind != "plain" else fonts.base, px, False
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
        border = TEXT if focused else LINE if self.kind == "plain" or self.state != "normal" else fill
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

    def cget(self, key: str):
        return getattr(self, key) if key in ("text", "state") else super().cget(key)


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
