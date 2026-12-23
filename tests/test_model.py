import time
import unittest
from pathlib import Path

from arcalion.core import Entry, category
from arcalion.model import Selection


def entries(*names):
    return [Entry(Path("/origen") / n, Path(n), 10, category(Path(n))) for n in names]


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.model = Selection(entries(
            "Fotos/Playa/uno.jpg", "Fotos/Playa/notas.txt", "Fotos/dos.jpg", "Información.pdf"))

    def names(self, items):
        return [i.name if not isinstance(i, int) else self.model.entries[i].relative.name for i in items]

    def folder(self, *path):
        folder = self.model.root
        for name in path:
            folder = next(f for f in folder.folders if f.name == name)
        return folder

    def test_everything_starts_selected(self):
        self.assertEqual((self.model.selected_count, self.model.selected_size), (4, 40))
        self.assertIs(self.model.state(self.model.root), True)

    def test_folders_come_first(self):
        self.assertEqual(self.names(self.model.children(self.model.root)), ["Fotos", "Información.pdf"])

    def test_partial_folder(self):
        self.model.toggle(0)
        self.assertIsNone(self.model.state(self.folder("Fotos", "Playa")))
        self.assertIsNone(self.model.state(self.folder("Fotos")))
        self.model.toggle(self.folder("Fotos"))
        self.assertIs(self.model.state(self.folder("Fotos")), True)
        self.model.toggle(self.folder("Fotos"))
        self.assertEqual([e.relative.name for e in self.model.chosen()], ["Información.pdf"])

    def test_single_change_matches_full_count(self):
        self.model.toggle(1)
        quick = [(f.visible, f.chosen) for f in self.model._folders], self.model.selected_count, self.model.selected_size
        self.model._recount()
        self.assertEqual(quick, ([(f.visible, f.chosen) for f in self.model._folders],
                                 self.model.selected_count, self.model.selected_size))

    def test_actions_only_affect_filtered_results(self):
        self.model.set_filter("", "Fotos")
        self.assertEqual(self.model.visible_count, 2)
        self.model.set_visible(False)
        self.assertEqual({e.relative.name for e in self.model.chosen()}, {"notas.txt", "Información.pdf"})
        self.assertEqual(self.model.hidden_selected, 2)

    def test_filtered_folder_only_changes_its_visible_files(self):
        self.model.set_filter("", "Fotos")
        self.model.toggle(self.folder("Fotos"))
        self.model.set_filter("", "Todos")
        self.assertIsNone(self.model.state(self.folder("Fotos")))
        self.assertEqual(self.model.hidden_selected, 0)

    def test_search_ignores_case_and_accents(self):
        for query in ("informacion", "INFORMACIÓN", "informacio\u0301n"):
            self.model.set_filter(query, "Todos")
            self.assertEqual(self.names(self.model.children(self.model.root)), ["Información.pdf"])

    def test_select_only(self):
        self.model.select_only([self.model.entries[2]])
        self.assertEqual(self.model.chosen(), [self.model.entries[2]])

    def test_empty(self):
        model = Selection()
        self.assertIs(model.state(model.root), False)
        self.assertEqual(model.children(model.root), [])

    def test_large_catalog_stays_quick(self):
        model = Selection(entries(*(f"c{n // 100}/s{n % 4}/archivo {n}.jpg" for n in range(100_000))))
        start = time.perf_counter()
        model.set_filter("archivo 1", "Fotos")
        model.set_visible(False)
        # Tarda unas centésimas. El margen evita fallos en equipos lentos.
        self.assertLess(time.perf_counter() - start, 3)
        self.assertEqual(model.selected_count, 100_000 - model.visible_count)


if __name__ == "__main__":
    unittest.main()
