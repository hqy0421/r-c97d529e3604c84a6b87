"""Live Tk flow for the native-frame seam controls."""

from pathlib import Path
import tkinter as tk
import unittest

from framecadence.desktop import Workbench
from framecadence.exchange import load_project
from framecadence.session import Session

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def button(root, text):
    return next(widget for widget in descendants(root)
                if widget.winfo_class() == "TButton" and widget.cget("text") == text)


class DesktopSeamFlow(unittest.TestCase):
    def test_seam_controls_apply_cross_inspect_reject_and_clear(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        bench = Workbench(root, Session(load_project(EXAMPLES / "seam.json")))
        root.update()

        notebook = next(widget for widget in descendants(root) if widget.winfo_class() == "TNotebook")
        notebook.select(1)
        root.update()
        self.assertEqual(bench.reel_form["seam_at"].get(), "8")
        self.assertEqual(bench.reel_form["seam_cadence"].get(), "3 2")

        # The crossing program frame shows the new rhythm's first frame with
        # continuous parity (top, then bottom on the following global field).
        notebook.select(0)
        root.update()
        bench.go_to.set("7")
        button(root, "Go").invoke()
        root.update()
        rows = [bench.fields.item(item, "values") for item in bench.fields.get_children()]
        self.assertEqual([(row[0], int(row[1]), int(row[2]), int(row[4])) for row in rows],
                         [("top", 20, 8, 1), ("bottom", 21, 8, 2)])

        # Move the seam to frame 9 with the same tail rhythm.
        notebook.select(1)
        root.update()
        bench.reel_form["seam_at"].set("9")
        button(root, "Apply seam").invoke()
        root.update()
        reel = bench.session.project.reel("S")
        self.assertEqual((reel.seam.at, reel.seam.cadence), (9, (3, 2)))
        self.assertEqual(bench.status.get(), "Reel interpretation applied to every use.")

        # An adjustment that pushes the tail shot past the available units is
        # refused: the previous seam explanation and pictures stay in place.
        bench.reel_form["seam_at"].set("1")
        bench.reel_form["seam_cadence"].set("2")
        button(root, "Apply seam").invoke()
        root.update()
        self.assertIn("exceeds", bench.status.get())
        self.assertEqual(bench.session.project.reel("S").seam.at, 9)

        # Clear the seam through its button and return to one rhythm.
        button(root, "Clear seam").invoke()
        root.update()
        self.assertIsNone(bench.session.project.reel("S").seam)
        self.assertEqual(bench.reel_form["seam_at"].get(), "")
        self.assertEqual(bench.status.get(),
                         "Seam removed; the original rhythm runs through the reel.")


if __name__ == "__main__":
    unittest.main()
