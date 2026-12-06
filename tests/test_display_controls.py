"""Exercise animation controls and dialog acceptance without Tk windows."""
import unittest
import threading
from unittest.mock import call, Mock, patch
from test_support import make_display


class DisplayControlsTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        d = self.d

        d.cancelCollage = Mock()
        d.editFrame = Mock()
        d.photoStatus = Mock()
        d.canvas = Mock()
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

    def test_manual_step_stops_push_before_paint_and_navigation(self):
        d = self.d
        d.animate = True
        d.transitionId = 42
        d._transition_push = (100, 80), 5, 100
        d.getBrightness = Mock()
        d._updateAnimationStatusPanels = Mock()
        d._navigate = Mock()

        def paint():
            self.assertFalse(d.animate)
            self.assertEqual((d.transitionId, d.idToDelete), (0, 42))
            self.assertNotIn('_transition_push', vars(d))
            d._navigate.assert_not_called()

        d.paint = Mock(side_effect=paint)
        d.next()
        d.paint.assert_called_once_with()
        d._navigate.assert_called_once_with('next')

    def test_animation_without_menu_preserves_transition_and_duration(self):
        m, d = self.m, self.d
        d.animate, d.animationMenu = True, None
        d.animationDuration, d.transitionId, d.idToDelete = 123, 42, 7
        d.imageNameFrame = d.imageNameLabel = None
        d.textFrame = d.textLabel = None
        d.getBrightness = Mock()
        d.getCurrentImageText = Mock(return_value='photo')
        d._createStatusPanel = Mock(return_value=(Mock(), Mock()))
        d.paint, d.setMenu = Mock(), Mock()
        d.isCurrentImageShown = Mock(return_value=True)
        d.getNextImage = Mock()
        with patch.object(m.image_transitions, 'clear_prepared') as clear, \
                patch.object(m.Display, 'writeToWebServer') as web, \
                patch.object(m.time, 'time', return_value=123):
            d.setAnimation(False)
            clear.assert_called_once_with(d)
            self.assertEqual(web.call_args_list, [call('i:start=123\n'), call('b:running=False\n')])
            d._createStatusPanel.assert_called_once_with('photo', m.BOTTOM)
            panel = d.imageNameFrame
            d.setAnimation(True)
            panel.destroy.assert_called_once_with()
            self.assertIsNone(d.imageNameFrame)
            self.assertIsNone(d.imageNameLabel)
            self.assertEqual(web.call_args_list, [call('i:start=123\n'), call('b:running=False\n'),
                                                 call('i:start=123\n'), call('b:running=True\n')])
        self.assertEqual((d.animationDuration, d.transitionId, d.idToDelete), (123, 42, 7))
        self.assertEqual(d.getBrightness.call_count, 2)
        d.paint.assert_not_called()
        d.setMenu.assert_not_called()
        d.getNextImage.assert_not_called()

    def test_runtime_settings_do_not_mutate_configuration(self):
        m, d = self.m, self.d
        other = m.Display.__new__(m.Display)
        other.webServerProcess = None
        other.varLock = threading.RLock()
        m.SHOW_TIME = True
        m.ANIMATION_DURATION = 250
        d.showTime = other.showTime = m.SHOW_TIME
        other.configuredAnimationDuration = m.ANIMATION_DURATION
        d.screen = Mock()
        d.editFrame = d.dateTimeFrame = Mock()
        d.dateTimeFrameWidth = 100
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

    def test_information_pane_keeps_configured_minimum_and_grows(self):
        d = self.d
        d.screen = Mock()
        d.dateTimeFrame = Mock()
        d.dateTimeFrameWidth = 420
        d.showTime = False
        d.animate = False
        d.dateTimeFrame.winfo_reqwidth.return_value = 300
        d.toggleTimeDisplay()
        self.assertTrue(d.showTime)
        d.dateTimeFrame.update_idletasks.assert_called_once_with()
        d.screen.paneconfig.assert_called_once_with(d.dateTimeFrame, hide=False)
        d.screen.reset_mock()
        d.dateTimeFrame.winfo_reqwidth.return_value = 530
        d._growInfoPane()
        self.assertEqual(d.dateTimeFrameWidth, 530)
        d.screen.paneconfig.assert_called_once_with(d.dateTimeFrame, width=530, minsize=530)
        d.screen.reset_mock()
        d.dateTimeFrame.winfo_reqwidth.return_value = 320
        d._growInfoPane()
        d.screen.paneconfig.assert_not_called()
        d.toggleTimeDisplay()
        d.screen.paneconfig.assert_called_once_with(d.dateTimeFrame, hide=True)
        self.assertFalse(d.showTime)
        d.screen.reset_mock()
        d.dateTimeFrame.winfo_reqwidth.return_value = 600
        d.toggleTimeDisplay()
        self.assertEqual(d.dateTimeFrameWidth, 600)
        self.assertEqual(d.screen.paneconfig.call_args_list, [
            call(d.dateTimeFrame, width=600, minsize=600),
            call(d.dateTimeFrame, hide=False)])
        self.assertFalse(d.animate)

    def test_collage_menu_updates_instance_only(self):
        m, d = self.m, self.d
        m.ALLOW_COLLAGE = True
        second = m.Display.__new__(m.Display)
        second.webServerProcess = None
        d.allowCollage = second.allowCollage = m.ALLOW_COLLAGE
        d.animate = False
        d.setAnimation = Mock()
        d.toggleCollage()
        self.assertFalse(d.allowCollage)
        d.animationMenu.entryconfigure.assert_called_with(8, label='Allow Collage: No')
        d.toggleCollage()
        self.assertTrue(d.allowCollage)
        d.animationMenu.entryconfigure.assert_called_with(8, label='Allow Collage: Yes')
        self.assertTrue(second.allowCollage)
        self.assertTrue(m.ALLOW_COLLAGE)
        self.assertFalse(d.animate)
        d.setAnimation.assert_not_called()
        d.cancelCollage.assert_not_called()

    def test_status_panel_layout(self):
        m, d = self.m, self.d
        d.lastBorderColor = 'red'
        d.lastTextColor = 'white'
        for side in (m.TOP, m.BOTTOM):
            with self.subTest(side=side), patch.object(m, 'Frame') as frame, patch.object(m, 'Label') as label:
                panel, widget = d._createStatusPanel('status', side)
                parent = d.photoStatus if side == m.BOTTOM else d.editFrame
                frame.assert_called_once_with(parent, background='black',
                    highlightbackground='red', highlightcolor='red', highlightthickness=4)
                if side == m.BOTTOM:
                    panel.pack.assert_called_once_with(side=m.BOTTOM)
                else:
                    panel.place.assert_called_once_with(relx=.5, rely=0, anchor='n')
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
