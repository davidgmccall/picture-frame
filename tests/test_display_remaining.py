"""Exercise display labels, people selection and system callbacks headlessly."""
import unittest
from unittest.mock import Mock, MagicMock, call, patch
from test_support import make_display


class DisplayRemainingTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        d = self.d
        d.restartTS = 0
        d.screen = Mock()
        d.editFrame = Mock()
        d.photoStatus = Mock()
        d.canvas = Mock()
        d.lastBorderColor = d.lastTextColor = 'white'

    def test_labels(self):
        m, d = self.m, self.d
        d.currentImages = []
        d.getCurrentImagePath = Mock(return_value='long-photo-name.jpg')
        d.getCurrentImageIndex = Mock(return_value=2)
        d.get_num_displayed = Mock(return_value=5)
        d.getCurrentImageRotation = Mock(return_value=90)
        d.isCurrentImageShown = Mock(return_value=True)
        m.LOCAL_DIR = '/photos/'
        d.canvas = Mock()
        d.canvas.winfo_width.return_value = 25
        with patch.object(m.tkFont, 'Font') as font:
            font.return_value.measure.side_effect = len
            self.assertIn('⋯', d.getCurrentImageText())
        d.currentImages = [{}]
        d.textFrame = Mock()
        d.textLabel = Mock()
        text_frame = d.textFrame
        d.isShowingThisDay = Mock(return_value=True)
        with patch.object(m, 'datetime', wraps=m.datetime) as clock:
            clock.now.return_value = m.datetime(2026, 2, 3)
            d.addShowingDayYear(dict(year=2020, month=2, day=3), True)
            self.assertEqual(d.currentImages[-1]['dateText'], 'On this day · 2020/02/03')
            d.addShowingDayYear(dict(year=2020, month=2, day=2), True)
            self.assertEqual(d.currentImages[-1]['dateText'], 'Around this day · 2020/02/02')
        text_frame.destroy.assert_called_once()
        self.assertIsNone(d.textLabel)
        self.assertIsNone(d.textFrame)
        d.isShowingThisDay.return_value = False
        d.addShowingDayYear(dict(year=2021, month=4, day=5), False)
        self.assertEqual(d.currentImages[-1]['dateText'], '2021/04/05')

    def test_photo_information_reports_applied_exif_or_saved_rotation(self):
        m, d = self.m, self.d
        d.getCurrentImagePath = Mock(return_value='photo.jpg')
        d.getCurrentImageIndex = Mock(return_value=1)
        d.get_num_displayed = Mock(return_value=8)
        d.isCurrentImageShown = Mock(return_value=True)
        d.canvas.winfo_width.return_value = 1000
        for rotation, exif, mirrored, expected in (
            (0, 6, False, 'EXIF 90° clockwise'),
            (0, 4, False, 'EXIF mirrored vertically'),
            (0, 7, False, 'EXIF mirrored + 90° clockwise'),
            (0, 1, False, '∡0'),
            (0, 1, True, '∡0 · mirrored'),
            (-90, 6, False, '∡-90'),
        ):
            with self.subTest(rotation=rotation, exif=exif), patch.object(m.tkFont, 'Font') as font:
                font.return_value.measure.side_effect = len
                d.getCurrentImageRotation = Mock(return_value=rotation)
                d.currentImages = [{'exifOrientation': exif, 'manualMirror': mirrored}]
                self.assertTrue(d.getCurrentImageText().startswith(f' {expected} ✓'))

    def test_people(self):
        m, d = self.m, self.d
        class Var:
            def __init__(self, value=False): self.value = value
            def get(self): return self.value
            def set(self, value): self.value = value
        m.BooleanVar = type("BooleanVar", (Var,), {})
        any_var = Var('Family')
        d.people = {'Any': {'var': any_var}, 'A': {'var': m.BooleanVar(), 'menuIndex': 1}, 'B': {'var': m.BooleanVar(True), 'menuIndex': 2}}
        d.groups = {'Family': ['A']}
        d.peopleMenu = Mock()
        labels = {1: '∙Alice', 2: ' Bob'}
        d.peopleMenu.entrycget.side_effect = lambda index, key: labels[index]
        def configure(index, *, label):
            labels[index] = label
        d.peopleMenu.entryconfigure.side_effect = configure
        m.picturesDB5 = Mock()
        d.writeToWebServer = Mock()
        self.assertEqual(d.getGroupNames(), ['Family'])
        self.assertEqual(d.getPeopleNames(), ['A', 'B'])
        d.assignGroup()
        m.picturesDB5.assign_people.assert_called_with(['A'])
        self.assertFalse(d.people['B']['var'].get())
        self.assertEqual(labels, {1: '∙Alice', 2: ' Bob'})
        self.assertEqual(d.peopleMenu.mock_calls, [
            call.entrycget(1, 'label'), call.entryconfigure(1, label=' Alice'),
            call.entrycget(2, 'label'), call.entryconfigure(2, label=' Bob'),
            call.entrycget(1, 'label'), call.entryconfigure(1, label='∙Alice'),
        ])
        d.peopleMenu.reset_mock()
        d.people['B']['var'].set(True)
        d.assign_people()
        self.assertEqual(any_var.get(), 'Other')
        m.picturesDB5.assign_people.assert_called_with(['A', 'B'])
        self.assertEqual(labels, {1: '∙Alice', 2: '∙Bob'})
        self.assertEqual(d.peopleMenu.mock_calls, [
            call.entrycget(1, 'label'), call.entryconfigure(1, label='∙Alice'),
            call.entrycget(2, 'label'), call.entryconfigure(2, label='∙Bob'),
        ])
        any_var.set('Unknown')
        d.assignGroup()
        m.picturesDB5.assign_people.assert_called_with([])
        self.assertEqual(labels, {1: ' Alice', 2: ' Bob'})
        self.assertEqual([c.args[0] for c in d.writeToWebServer.call_args_list], [
            's:selectedGroup=Family\n', 'a:selectedPeople=["A"]\n',
            's:selectedGroup=Other\n', 'a:selectedPeople=["A", "B"]\n',
            's:selectedGroup=Unknown\n', 'a:selectedPeople=[]\n',
        ])

    def test_system_callbacks(self):
        m, d = self.m, self.d
        d._stop_display = Mock(return_value=False)
        with patch.object(m.os, 'execvp') as execute, patch.object(m.sys, 'argv', ['picture-frame.py', '--nopushover', 'a/./b']):
            d.restart()
            execute.assert_not_called()
            d._stop_display.return_value = True
            d.restart()
            execute.assert_called_once_with(m.sys.executable, [m.sys.executable, m.os.path.abspath(m.__file__), '--nopushover', 'a/./b'])
        d.reboot()
        self.assertEqual(d._stop_display.call_args.kwargs['command'],
                         ('/sbin/reboot', '--no-wall', 'now'))
        d.shutdown()
        self.assertEqual(d._stop_display.call_args.kwargs['command'],
                         ('/sbin/shutdown', '--no-wall', 'now'))
        d.editFrame = Mock()
        d.dateTimeFrame = Mock()
        d.dateTimeFrameWidth = 200
        d.dateTimeFrame.winfo_reqwidth.return_value = 250
        d.showTime = False
        d.toggleTimeDisplay()
        self.assertTrue(d.showTime)
        d.toggleTimeDisplay()
        self.assertFalse(d.showTime)

    def test_send_text(self):
        m, d = self.m, self.d
        d.textFrame = None
        d.currentImages = [{'dateText': '2020/02/03'}]
        d.saveCanvasAsImage = Mock(return_value='photo.png')
        with patch.object(m, 'Frame'), patch.object(m, 'Label') as label, patch.object(m, 'send_picture', return_value='mock-provider') as send:
            label.return_value = MagicMock()
            d.sendText('5550100', 'Test')
            send.assert_called_once()
            self.assertEqual(send.call_args.args[:3], ('photo.png', '5550100', '2020/02/03'))
            self.assertEqual(d.lastTextName, 'Test')
            self.assertEqual(d.lastTextNumber, '5550100')
            d.sendText('5550101', 'Other')
            d.textLabel.__setitem__.assert_called_with('text', 'Sending text to Other at 5550101 mock-provider')
            send.side_effect = RuntimeError('offline')
            d.sendText('5550102', 'Failure')
            m.logException.assert_called_once()
