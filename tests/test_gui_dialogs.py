import unittest
from unittest.mock import Mock, patch
from tkdialogs.dialogs import Dialog, TextDialog, NumberDialog, TwoNumberDialog

class DialogTests(unittest.TestCase):
    def test_apply(self):
        for cls, widgets, expected in [(TextDialog, {'entry': 'hello'}, {'text': 'hello'}), (NumberDialog, {'scale': 5}, {'value': 5}), (TwoNumberDialog, {'scale1': 3, 'scale2': 8}, {'value1': 3, 'value2': 8})]:
            with self.subTest(cls=cls):
                obj = cls.__new__(cls)
                for name, value in widgets.items():
                    setattr(obj, name, Mock(get=Mock(return_value=value)))
                obj.apply()
                self.assertTrue(obj.oked)
                for name, value in expected.items():
                    self.assertEqual(getattr(obj, name), value)

    def test_cancel(self):
        obj = Dialog.__new__(Dialog)
        obj.parent = Mock()
        obj.destroy = Mock()
        obj.cancel()
        obj.parent.focus_set.assert_called_once()
        obj.destroy.assert_called_once()

class DialogConstructionTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        from tkdialogs.dialogs import Toplevel
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.widgets = {name: self.stack.enter_context(patch('tkdialogs.dialogs.' + name))
                        for name in ('Frame', 'Button', 'Label', 'Entry', 'IntVar', 'Scale')}
        self.stack.enter_context(patch.object(Toplevel, '__init__', return_value=None))
        self.methods = {name: self.stack.enter_context(patch.object(Toplevel, name))
                        for name in ('transient', 'title', 'wait_visibility', 'grab_set', 'protocol', 'geometry', 'wait_window', 'bind', 'focus_set', 'withdraw', 'update_idletasks', 'destroy')}
        self.parent = Mock(winfo_screenwidth=Mock(return_value=800), winfo_screenheight=Mock(return_value=600), winfo_rootx=Mock(return_value=0), winfo_rooty=Mock(return_value=0), winfo_width=Mock(return_value=600))

    def test_base_dialog_and_ok(self):
        obj = Dialog(self.parent, title='Test')
        self.assertIs(obj.initial_focus, obj)
        self.methods['focus_set'].assert_called_once_with()
        self.methods['geometry'].assert_called_once_with('750x550+50+50')
        self.methods['title'].assert_called_once_with('Test')
        obj.ok()
        self.assertTrue(obj.oked)
        self.methods['destroy'].assert_called_once()

    def test_about_uses_menu_font_for_message_and_button(self):
        from tkdialogs.dialogs import AboutDialog
        with patch.object(AboutDialog, 'resizable') as resizable:
            AboutDialog(self.parent, 'Build information', font=('Example', 20))
        resizable.assert_called_once_with(False, False)
        labels = [call.kwargs for call in self.widgets['Label'].call_args_list]
        self.assertEqual([label['text'] for label in labels], ['Build information'])
        self.assertEqual([label['font'] for label in labels], [('Example', 20)])
        self.assertEqual(self.widgets['Button'].call_args.kwargs['text'], 'OK')
        self.assertEqual(self.widgets['Button'].call_args.kwargs['font'], ('Example', 20))
        bindings = dict(item.args for item in self.methods['bind'].call_args_list)
        for key in ('<Return>', '<Escape>'):
            bindings[key](None)
        self.assertEqual(self.methods['destroy'].call_count, 2)

    def test_confirmation_labels(self):
        from tkdialogs.dialogs import ConfirmDialog
        for text in (None, 'Continue?'):
            with self.subTest(text=text):
                ConfirmDialog(self.parent, text=text)
                self.assertEqual(self.widgets['Label'].call_args.kwargs['text'], text or 'Question?')

    def test_text_initialization_and_invalid_ok(self):
        obj = TextDialog(self.parent, text='initial')
        obj.entry.insert.assert_called_once_with(0, 'initial')
        obj.validate = Mock(return_value=False)
        obj.ok()
        self.assertFalse(obj.oked)
        self.methods['withdraw'].assert_not_called()
        TextDialog(self.parent)
        self.assertEqual(obj.entry.insert.call_count, 1)

    def test_numeric_defaults_and_explicit_bounds(self):
        for cls, values in ((NumberDialog, (5,)), (TwoNumberDialog, (5, 8))):
            for bounds in ({}, {'from_': 0, 'to_': 24}):
                with self.subTest(cls=cls, bounds=bounds):
                    obj = cls(self.parent, *values, **bounds)
                    self.assertEqual((obj.from_, obj.to_), (bounds.get('from_', 1), bounds.get('to_', 2000)))
                    self.assertEqual(self.widgets['Scale'].call_args.kwargs['length'], 400)

    def test_setup_failure_callback(self):
        error = RuntimeError('visibility')
        self.methods['wait_visibility'].side_effect = error
        callback = Mock()
        Dialog(self.parent, on_error=callback)
        callback.assert_called_once_with(error)

    def test_setup_failure_logging(self):
        self.methods['grab_set'].side_effect = RuntimeError('grab')
        with self.assertLogs('tkdialogs.dialogs', level='ERROR') as logs:
            Dialog(self.parent)
        self.assertIn('Dialog setup failed', logs.output[0])
