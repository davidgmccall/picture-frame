"""Exercise navigation methods without importing the GUI or external SDKs."""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock
from pictureframe import photo_queries

ROOT = Path(__file__).resolve().parents[1]


def load_functions(filename, names, namespace, class_name=None):
    tree = ast.parse((ROOT / filename).read_text())
    body = tree.body
    if class_name:
        body = next(node.body for node in body if isinstance(node, ast.ClassDef) and node.name == class_name)
    funcs = [node for node in body if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=funcs, type_ignores=[]), filename, 'exec'), namespace)
    return namespace


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.display = Mock()
        self.display.getCurrentImageData.return_value = {'id': 1}
        self.navigate = load_functions('picture-frame.py', {'_navigate'}, dict(picturesDB5=self.db, FRAME_DB='db', logger=Mock()), 'Display')['_navigate']

    def test_no_matching_picture(self):
        for direction in ('next', 'prior', 'home', 'end'):
            with self.subTest(direction=direction):
                getattr(self.db, direction).return_value = None
                self.navigate(self.display, direction)
        self.display.setCurrentImageData.assert_not_called()
        self.display.showCurrentImage.assert_not_called()

    def test_no_current_picture(self):
        self.display.getCurrentImageData.return_value = None
        for direction in ('next', 'prior'):
            self.navigate(self.display, direction)
            getattr(self.db, direction).assert_not_called()
        self.display.showCurrentImage.assert_not_called()

    def test_valid_picture(self):
        row = {'id': 2}
        self.db.next.return_value = row
        self.navigate(self.display, 'next')
        self.display.setCurrentImageData.assert_called_once_with(row, False)
        self.display.showCurrentImage.assert_called_once_with()

    def test_database_boundaries(self):
        ns = load_functions('picturesDB5.py', {'prior', 'end'}, dict(photo_queries=photo_queries, IN_REVIEW=False, PEOPLE=(), fetchone=Mock(return_value=None), fetchall=Mock(return_value=[]), get_shown_index=Mock()))
        self.assertIsNone(ns['prior']('db', {'lastShownTS': 1}))
        ns['get_shown_index'].assert_not_called()
        self.assertIsNone(ns['end']('db', None))
