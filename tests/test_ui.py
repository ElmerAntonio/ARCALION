"""Pruebas de la interfaz real. Se omiten si no hay Tkinter o pantalla."""
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    import tkinter as tk
    from arcalion import ui
    tk.Tk().destroy()
except (ImportError, RuntimeError) as exc:
    raise unittest.SkipTest(f"Tkinter no está disponible: {exc}")
except tk.TclError as exc:
    raise unittest.SkipTest(f"No hay pantalla: {exc}")


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.source = self.root / "origen"
        for name in ("Fotos/uno.jpg", "Fotos/dos.jpg", "nota.txt"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"contenido")
        self.win = tk.Tk()
        self.app = ui.App(self.win)
        self.addCleanup(self.destroy)
        self.app.parent = self.root / "destino"
        self.app.show_destination()

    def destroy(self):
        self.app.stop.set()
        try:
            # Sin esto quedan avisos de tareas pendientes al cerrar.
            for job in self.win.tk.splitlist(self.win.tk.call("after", "info")):
                self.win.after_cancel(job)
            self.win.destroy()
        except tk.TclError:
            pass

    def wait(self, condition, seconds=20):
        limit = time.time() + seconds
        while not condition():
            self.assertLess(time.time(), limit, "La interfaz no terminó a tiempo")
            self.win.update()
            time.sleep(0.005)
        self.win.update()

    def load(self):
        self.app.load(self.source)
        self.wait(lambda: not self.app.busy)

    def row(self, name):
        return next(r for r in self.app.items if self.app.tree.item(r, "text").endswith("  " + name))

    def save(self):
        self.app.start_copy()
        self.wait(lambda: not self.app.busy)

    def test_choose_select_and_save(self):
        self.load()
        self.assertEqual(self.app.go.cget("text"), "Guardar 3 archivos")
        self.app.activate(self.row("nota.txt"))
        self.save()
        outcome = self.app.outcome
        self.assertEqual(outcome.counts["Verificado"], 2)
        self.assertEqual(sorted(p.name for p in (outcome.destination / "Fotos").iterdir()), ["dos.jpg", "uno.jpg"])
        self.assertTrue(self.app.open_btn.winfo_manager())
        self.assertFalse(self.app.details_btn.winfo_manager())

    def test_folder_rows_are_created_when_opened(self):
        self.load()
        self.assertEqual(len(self.app.items), 2)
        row = self.row("Fotos")
        self.app.tree.focus(row)
        self.app.on_open()
        self.assertEqual(len(self.app.items), 4)
        self.app.activate(self.row("uno.jpg"))
        self.assertTrue(self.app.tree.item(row, "text").startswith("◩"))

    def test_mouse_click_marks_the_row_and_the_arrow_does_not(self):
        self.load()
        self.app.tree.see(self.row("Fotos"))
        self.win.update()
        row = self.row("Fotos")
        x, y, _, height = self.app.tree.bbox(row, "#0")
        y += height // 2
        arrow = next(p for p in range(x, x + 60) if "indicator" in self.app.tree.identify_element(p, y))
        self.app.on_click(SimpleNamespace(x=arrow, y=y))
        self.assertEqual(self.app.model.selected_count, 3)
        self.app.on_click(SimpleNamespace(x=arrow + 60, y=y))
        self.assertEqual(self.app.model.selected_count, 1)

    def test_filter_makes_its_scope_evident(self):
        self.load()
        self.app.query.set("NOTA")
        self.wait(lambda: self.app.model.filtered)
        self.assertIn("(1)", self.app.all_btn.cget("text"))
        self.assertIn("También se guardarán 2 que el filtro oculta", self.app.scope.get())
        self.app.select_visible(False)
        self.assertEqual(self.app.model.selected_count, 2)
        self.app.clear_filter()
        self.assertEqual(self.app.all_btn.cget("text"), "Seleccionar todo")

    def test_folder_with_many_files_is_shown_in_pages(self):
        with mock.patch.object(ui, "PAGE", 1):
            self.load()
            self.assertEqual((len(self.app.items), len(self.app.more)), (1, 1))
            self.app.activate(next(iter(self.app.more)))
            self.assertEqual((len(self.app.items), len(self.app.more)), (2, 0))

    def test_failures_can_be_reviewed_and_selected_again(self):
        self.load()
        (self.source / "nota.txt").unlink()
        self.save()
        self.assertIn("Fallos: 1", self.app.status.get())
        self.app.show_details()
        self.assertEqual([Path(r[1]).name for r in self.app.details.rows], ["nota.txt"])
        self.app.select_missing()
        self.assertEqual([e.relative.name for e in self.app.model.chosen()], ["nota.txt"])

    def test_reading_issues_do_not_interrupt(self):
        issue = ui.catalog.__globals__["Issue"](ui.FOLDER_ISSUE, "/x/cerrada", "Sin permiso de acceso")
        with mock.patch.object(ui, "catalog", return_value=([], [issue])), \
                mock.patch.object(ui.messagebox, "showerror") as dialog:
            self.load()
        dialog.assert_not_called()
        self.assertIn("1 carpeta sin leer", self.app.status.get())
        self.app.show_details()
        self.assertEqual(self.app.details.rows, [(ui.FOLDER_ISSUE, "/x/cerrada", "Sin permiso de acceso")])

    def test_cancelled_copy(self):
        self.load()
        real = ui.copy_selected

        def cancelled(*args):
            self.app.stop.set()
            return real(*args)

        with mock.patch.object(ui, "copy_selected", cancelled):
            self.save()
        self.assertIn("Cancelados: 3", self.app.status.get())

    def test_not_enough_space_asks_before_starting(self):
        self.load()
        self.app.free = 1
        with mock.patch.object(ui.messagebox, "askyesnocancel", return_value=None) as question:
            self.app.start_copy()
        question.assert_called_once()
        self.assertFalse(self.app.busy)
        self.assertFalse((self.root / "destino").exists())

    def test_unavailable_source(self):
        with mock.patch.object(ui.messagebox, "showerror") as dialog:
            self.app.load(self.root / "no existe")
            self.wait(lambda: not self.app.busy)
        dialog.assert_called_once()

    def test_labels(self):
        self.assertEqual(ui.files_label(1), "1 archivo")
        self.assertEqual(ui.files_label(1200), "1,200 archivos")
        self.assertEqual(len(ui.shorten("a" * 200, 50)), 50)
        self.assertEqual(ui.printable("a\udcf1\nb"), "a?�b")


if __name__ == "__main__":
    unittest.main()
