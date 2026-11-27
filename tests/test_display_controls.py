"""Exercise animation controls and dialog acceptance without Tk windows."""
import unittest
import threading
from unittest.mock import Mock, patch
from test_support import make_display


class DisplayControlsTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        m, d = self.m, self.d
        m.frameSendToWebServer = None
        d.cancelCollage = Mock()
        d.root = Mock()
        d.animationMenu = Mock()
        d.repeatsMenu = Mock()

    def test_animation_start_stop(self):
        m, d = self.m, self.d
        d.animate = True
        d.transitionId = 42
        d.imageNameFrame = None
        d.textFrame = Mock()
        d.textLabel = Mock()
        text_frame, text_label = d.textFrame, d.textLabel
        d.screen = Mock()
        d.lastBorderColor = d.lastTextColor = 'white'
        d.getCurrentImageText = Mock(return_value='photo')
        d.getBrightness = Mock()
        d.paint = Mock()
        d.setMenu = Mock()
        d.isCurrentImageShown = Mock(return_value=False)
        d.getNextImage = Mock()
        d.configuredAnimationDuration = 123
        with patch.object(m, 'Frame') as frame, patch.object(m, 'Label') as label:
            d.toggleAnimation()
            self.assertFalse(d.animate)
            self.assertEqual(d.idToDelete, 42)
            self.assertEqual(d.transitionId, 0)
            self.assertEqual(d.animationDuration, 500)
            d.paint.assert_called_once()
            label.assert_called_once()
            d.setAnimation(False)
            frame.assert_called_once()
            d.toggleAnimation()
            self.assertTrue(d.animate)
            d.getNextImage.assert_called_once()
            self.assertEqual(d.animationDuration, 123)
            d.setMenu.assert_called_with(False)
            frame.return_value.destroy.assert_called_once()
            label.return_value.destroy.assert_not_called()
            text_frame.destroy.assert_called_once()
            text_label.destroy.assert_not_called()
            self.assertIsNone(d.textLabel)
            self.assertIsNone(d.imageNameLabel)
            self.assertIsNone(d.textFrame)
            self.assertIsNone(d.imageNameFrame)
            d.setAnimation(True)
            d.animationMenu = None
            d.setAnimation(True)

    def test_repeated_status_panel_cleanup(self):
        m, d = self.m, self.d
        d.animate = True
        d.animationMenu = None
        d.imageNameFrame = d.imageNameLabel = None
        d.textFrame = d.textLabel = None
        d.screen = Mock()
        d.lastBorderColor = d.lastTextColor = 'white'
        d.getCurrentImageText = Mock(return_value='photo')
        d.getBrightness = Mock()
        d.isCurrentImageShown = Mock(return_value=True)
        with patch.object(m, 'Frame', side_effect=lambda *a, **kw: Mock()), patch.object(m, 'Label', side_effect=lambda *a, **kw: Mock()):
            for _ in range(20):
                d.setAnimation(False)
                d._setTextStatus('sending')
                panels = (d.imageNameFrame, d.textFrame)
                d.setAnimation(True)
                d.setAnimation(True)
                for panel in panels:
                    panel.destroy.assert_called_once()
                self.assertIsNone(d.imageNameFrame)
                self.assertIsNone(d.imageNameLabel)
                self.assertIsNone(d.textFrame)
                self.assertIsNone(d.textLabel)

    def test_runtime_settings_do_not_mutate_configuration(self):
        m, d = self.m, self.d
        other = m.Display.__new__(m.Display)
        other.varLock = threading.RLock()
        m.SHOW_TIME = True
        m.ANIMATION_DURATION = 250
        d.showTime = other.showTime = m.SHOW_TIME
        other.configuredAnimationDuration = m.ANIMATION_DURATION
        d.screen = Mock()
        d.editFrame = d.dateTimeFrame = Mock()
        d.editFrameWidth = d.dateTimeFrameWidth = 100
        d.setAnimation = Mock()
        d.toggleTimeDisplay()
        self.assertNotEqual(d.showTime, other.showTime)
        self.assertEqual(other.showTime, m.SHOW_TIME)
        original = m.ANIMATION_DURATION
        d.setAnimationDuration(original + 100)
        self.assertEqual(d.animationDuration, original + 100)
        self.assertEqual(d.configuredAnimationDuration, original + 100)
        self.assertEqual(other.configuredAnimationDuration, original)
        self.assertEqual(m.ANIMATION_DURATION, original)

    def test_status_panel_layout(self):
        m, d = self.m, self.d
        d.screen = Mock()
        d.lastBorderColor = 'red'
        d.lastTextColor = 'white'
        for side in (m.TOP, m.BOTTOM):
            with self.subTest(side=side), patch.object(m, 'Frame') as frame, patch.object(m, 'Label') as label:
                panel, widget = d._createStatusPanel('status', side)
                frame.assert_called_once_with(d.screen, background='black',
                    highlightbackground='red', highlightcolor='red', highlightthickness=4)
                panel.pack.assert_called_once_with(side=side)
                label.assert_called_once_with(panel, background='black', foreground='white',
                    font=('bold testament', 20), text='status')
                widget.pack.assert_called_once_with(side=m.BOTTOM)
                self.assertIs(panel, frame.return_value)
                self.assertIs(widget, label.return_value)

    def test_duration_dialog(self):
        m, d = self.m, self.d
        d.setAnimation = Mock()
        d.viewDuration = 5
        with patch.object(m, 'NumberDialog') as dialog:
            dialog.return_value.value = None
            d.queryViewDuration()
            self.assertEqual(d.viewDuration, 5)
            dialog.return_value.value = 12
            d.queryViewDuration()
            self.assertEqual(d.viewDuration, 12)
            d.animationMenu.entryconfigure.assert_called_with(6, label='Duration: 12 s')

    def test_time_dialogs(self):
        m, d = self.m, self.d
        d.setAnimation = Mock()
        for query, attr in [('queryBrightnessNight', 'brightnessNight'), ('queryRepeatsNight', 'repeatsNight'), ('queryRepeatsWeekday', 'repeatsWeekday')]:
            with self.subTest(query=query), patch.object(m, 'TwoNumberDialog') as dialog:
                setattr(d, attr, [1, 2])
                for a, b in [(None, 8), (7, None)]:
                    dialog.return_value.value1 = a
                    dialog.return_value.value2 = b
                    getattr(d, query)()
                    self.assertEqual(getattr(d, attr), [1, 2])
                dialog.return_value.value1 = 7
                dialog.return_value.value2 = 8
                getattr(d, query)()
                self.assertEqual(getattr(d, attr), [7, 8])

    def test_visibility_confirmation(self):
        m, d = self.m, self.d
        d.setAnimation = Mock()
        d.toggleShow = Mock()
        with patch.object(m, 'ConfirmDialog') as dialog:
            dialog.return_value.oked = False
            d.queryToggleShown()
            d.toggleShow.assert_not_called()
            dialog.return_value.oked = True
            d.queryToggleShown()
            d.toggleShow.assert_called_once()
