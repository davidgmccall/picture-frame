"""Exercise automatic and manual collage selection without a GUI."""
from pictureframe.collage_state import (
    FIVE_COLLAGE, FIVE_PHOTO_LAYOUT, FOUR_COLLAGE, FOUR_PHOTO_LAYOUT,
    THREE_COLLAGE, THREE_PHOTO_LAYOUT, TWO_COLLAGE, TWO_PHOTO_SPLIT,
    SIX_COLLAGE, SIX_PHOTO_GRID, NINE_COLLAGE, NINE_PHOTO_GRID,
)
import unittest
import threading
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime

from PIL import Image
from pictureframe import photo_selection
from unittest.mock import Mock, patch
from test_support import make_display


class CollageSelectionTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        d = self.d
        d.collage = self.m.NO_COLLAGE.copy()
        d.allowCollage = False
        d.animationMenu = None
        d.currentImages = []
        d.currentImageData = None
        d.haveCurrentImage = Mock(return_value=True)
        d.isShowingThisDay = Mock(return_value=False)
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = False
        d.getNextImage = Mock()
        d.transition = Mock()
        d.setAnimation = Mock()
        d.viewStartTS = 0
        d.viewDuration = self.m.VIEW_DURATION = 10

    def test_worker_snapshot_and_unlocked_image_load(self):
        d = self.d
        d.isShowingThisDay.return_value = True
        d.collage = FOUR_COLLAGE.copy()
        observed = []

        def load():
            worker = threading.Thread(target=lambda: observed.append(d._anniversaryCollageActive()))
            worker.start()
            worker.join(1)
            self.assertFalse(worker.is_alive(), "Image loading holds the state lock")
            return False

        d.getNextImage.side_effect = load
        self.assertFalse(d._advanceCollage())
        self.assertEqual(observed, [True])
        self.assertEqual(d.collage, FOUR_COLLAGE)
        d.cancelCollage()
        self.assertFalse(d._anniversaryCollageActive())

    def test_automatic_selection(self):
        d, m = self.d, self.m
        for anniversary in (False, True):
            for draw, count in enumerate((-1, -1, 1, 2, 3, 4)):
                with self.subTest(anniversary=anniversary, draw=draw), patch.object(
                    d, 'allowCollage', True,
                ), patch.object(m.time, 'time', return_value=100), patch.object(
                    m.secrets, 'randbelow', return_value=draw,
                ) as rand:
                    d.collage = m.NO_COLLAGE.copy()
                    d.isShowingThisDay.return_value = anniversary
                    d.stepAnimation()
                    self.assertEqual(d.collage['count'], count)
                    self.assertEqual(d.collage['numImages'], max(1, draw))
                    rand.assert_called_once_with(6)

    def test_completed_collage_draws_next_layout_without_an_extra_single_photo(self):
        d, m = self.d, self.m
        d.allowCollage = True
        d.collage = dict(FOUR_COLLAGE, count=0)
        with patch.object(m.secrets, 'randbelow', return_value=2) as rand:
            self.assertTrue(d._advanceCollage())
        self.assertEqual(d.collage, TWO_COLLAGE)
        rand.assert_called_once_with(6)

    def test_automatic_three_photo_choice_is_reused_while_worker_prepares_rows(self):
        d, m = self.d, self.m
        d.allowCollage = True
        d.getNextImage.side_effect = [False, True]
        with patch.object(m.secrets, 'randbelow', return_value=3) as rand:
            self.assertFalse(d._advanceCollage())
            self.assertEqual(d.collage, m.NO_COLLAGE)
            self.assertTrue(d._advanceCollage())
            self.assertEqual(d.collage, THREE_COLLAGE)
            rand.assert_called_once_with(6)
            self.assertFalse(d._retryThreePhotoStart)

    def test_toggle_automatic_collages_during_playback(self):
        d, m = self.d, self.m
        with patch.object(m.secrets, 'randbelow', return_value=4) as rand:
            self.assertTrue(d._advanceCollage())
            self.assertEqual(d.collage, m.NO_COLLAGE)
            rand.assert_not_called()
            d.toggleCollage()
            self.assertTrue(d.allowCollage)
            self.assertTrue(d._advanceCollage())
            self.assertEqual(d.collage['count'], 3)
            d.toggleCollage()
            self.assertFalse(d.allowCollage)
            for count in (2, 1, 0, -1, -1):
                self.assertTrue(d._advanceCollage())
                self.assertEqual(d.collage['count'], count)
            rand.assert_called_once_with(6)
            d.setAnimation.assert_not_called()

    def test_manual_collage_when_disabled(self):
        d, m = self.d, self.m
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=2) as rand:
            d.forceCollage()
            d.setAnimation.assert_called_once_with(True)
            for count in (3, 2, 1, 0, -1):
                self.assertEqual(d.stepAnimation(), count >= 0)
                self.assertEqual(d.collage['count'], count)
                self.assertEqual(d.viewDuration, 1 if count > 0 else 10)
            self.assertFalse(d.stepAnimation())
            rand.assert_called_once_with(4)
            self.assertFalse(d._forceCollage)

    def test_random_collage_has_one_draw_for_each_size(self):
        d, m = self.d, self.m
        for draw, template in enumerate((TWO_COLLAGE, THREE_COLLAGE, FOUR_COLLAGE, FIVE_COLLAGE)):
            with self.subTest(draw=draw), patch.object(m.secrets, 'randbelow', return_value=draw) as rand:
                d.forceCollage()
                self.assertTrue(d._advanceCollage())
                self.assertEqual(d.collage, template)
                rand.assert_called_once_with(4)

    def test_random_three_photo_request_keeps_its_choice_while_loading(self):
        d, m = self.d, self.m
        d.getNextImage.side_effect = [False, True]
        d.forceCollage()
        with patch.object(m.secrets, 'randbelow', return_value=1) as rand:
            self.assertFalse(d._advanceCollage())
            self.assertTrue(d._advanceCollage())
            self.assertEqual(d.collage, THREE_COLLAGE)
            self.assertFalse(d._forceCollage)
            rand.assert_called_once_with(4)

    def test_force_four_or_five_photos_directly_with_automatic_collages_off(self):
        d, m = self.d, self.m
        with patch.object(m.secrets, 'randbelow') as rand:
            for layout, template in ((FOUR_PHOTO_LAYOUT, FOUR_COLLAGE), (FIVE_PHOTO_LAYOUT, FIVE_COLLAGE)):
                d.forceCollage(layout=layout)
                self.assertTrue(d._advanceCollage())
                self.assertEqual(d.collage, template)
                self.assertIsNot(d.collage, template)
            rand.assert_not_called()

    def test_large_manual_grids_complete_without_automatic_selection(self):
        d, m = self.d, self.m
        for layout, template in ((SIX_PHOTO_GRID, SIX_COLLAGE), (NINE_PHOTO_GRID, NINE_COLLAGE)):
            with self.subTest(layout=layout), patch.object(m.secrets, 'randbelow') as rand:
                d.forceCollage(layout=layout)
                d.getNextImage.side_effect = [False, True] + [True] * template['numImages']
                self.assertFalse(d._advanceCollage())
                self.assertEqual(d.collage, m.NO_COLLAGE)
                self.assertEqual(d._forceCollage, layout)
                for count in range(template['count'], -2, -1):
                    self.assertTrue(d._advanceCollage())
                    self.assertEqual(d.collage, dict(template, count=count))
                self.assertEqual(template['count'], template['numImages'] - 1)
                self.assertFalse(d._forceCollage)
                rand.assert_not_called()

    def test_collage_templates_are_not_mutated(self):
        d, m = self.d, self.m
        for template, draw in ((FOUR_COLLAGE, 2), (FIVE_COLLAGE, 3)):
            with self.subTest(draw=draw), patch.object(d, 'allowCollage', False), patch.object(m.secrets, 'randbelow', return_value=draw):
                original = template.copy()
                d.forceCollage()
                self.assertTrue(d._advanceCollage())
                self.assertIsNot(d.collage, template)
                self.assertTrue(d._advanceCollage())
                self.assertEqual(template, original)
                d.cancelCollage()
                self.assertIsNot(d.collage, m.NO_COLLAGE)
                self.assertEqual(d.collage, m.NO_COLLAGE)

    def test_force_two_photo_split_loads_exactly_two_slots_without_random_selection(self):
        d, m = self.d, self.m
        with patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow') as rand:
            d.forceCollage(layout=TWO_PHOTO_SPLIT)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage, TWO_COLLAGE)
            self.assertIsNot(d.collage, TWO_COLLAGE)
            self.assertEqual(d.viewDuration, 1)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 0)
            self.assertEqual(d.getNextImage.call_count, 2)
            self.assertEqual(d.viewDuration, 10)
            self.assertFalse(d.stepAnimation())
            self.assertEqual(d.collage['count'], -1)
            d.transition.assert_called_once_with()
            rand.assert_not_called()

    def test_force_three_photo_layout_loads_three_slots_when_automatic_is_off(self):
        d, m = self.d, self.m
        with patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow') as rand:
            d.forceCollage(layout=THREE_PHOTO_LAYOUT)
            for count, duration in ((2, 1), (1, 1), (0, 10)):
                self.assertTrue(d.stepAnimation())
                self.assertEqual(d.collage, dict(THREE_COLLAGE, count=count))
                self.assertEqual(d.viewDuration, duration)
            self.assertEqual(d.getNextImage.call_count, 3)
            self.assertFalse(d.stepAnimation())
            d.transition.assert_called_once_with()
            rand.assert_not_called()

    def test_three_photo_worker_respects_rotation_and_eligible_fallback(self):
        d, m = self.d, self.m
        d.threadQuit = False
        with TemporaryDirectory() as tmp:
            rows = []
            for index, (size, rotation) in enumerate((
                ((50, 80), 90), ((80, 50), -90), ((60, 60), 0), ((90, 40), 0),
            )):
                path = f'{index}.png'
                with Image.new('RGB', size) as photo:
                    photo.save(Path(tmp) / path)
                rows.append(dict(id=index, path=path, rotation=rotation))
            missing = dict(id=99, path="missing.png", rotation=0)
            for inventory, expected in (([missing, *rows], [1, 0, 3]), (rows[:3], [1, 0, 2]),
                                        (rows[:1], [0, 0, 0]), ([], [])):
                with self.subTest(expected=expected), patch.object(m, 'LOCAL_DIR', tmp), patch.object(
                    m.picturesDB5, 'get_older_than', return_value=inventory,
                ):
                    request = (object(), 3)
                    d._threePhotoRequest = request
                    d._prepareThreePhotoRows(request, datetime.now())
                    self.assertIsNone(d._threePhotoRequest)
                    self.assertEqual([row['id'] for row in d._threePhotoRows], expected)
            self.assertIsNone(photo_selection.displayed_orientation(Path(tmp) / 'missing.png', 0))

    def test_three_photo_worker_prefers_stored_dimensions_without_reading_headers(self):
        d, m = self.d, self.m
        d.threadQuit = False
        inventory = [
            dict(id=1, path='landscape.jpg', width=80, height=40, rotation=180),
            dict(id=2, path='rotated.jpg', width=80, height=40, rotation=90),
            dict(id=3, path='second.jpg', width=90, height=40, rotation=180),
        ]
        request = (object(), 3)
        d._threePhotoRequest = request
        with patch.object(m, 'LOCAL_DIR', '/photos'), patch.object(
            m.picturesDB5, 'get_older_than', return_value=inventory,
        ), patch.object(photo_selection, 'read_photo_dimensions') as read:
            d._prepareThreePhotoRows(request, datetime.now())
        self.assertEqual([row['id'] for row in d._threePhotoRows], [2, 1, 3])
        read.assert_not_called()

    def test_three_photo_orientation_uses_exif_only_for_zero_saved_rotation(self):
        with TemporaryDirectory() as tmp, Image.new('RGB', (80, 50)) as photo:
            filename = Path(tmp) / 'tagged.png'
            exif = photo.getexif()
            for tag, expected in ((1, 'landscape'), (2, 'landscape'), (6, 'portrait'), (7, 'portrait')):
                with self.subTest(tag=tag):
                    exif[274] = tag
                    photo.save(filename, exif=exif)
                    self.assertEqual(photo_selection.displayed_orientation(filename, 0, (80, 50)), expected)
                    self.assertEqual(photo_selection.displayed_orientation(filename, 180, (80, 50)), 'landscape')
                    self.assertEqual(photo_selection.displayed_orientation(
                        filename, 0, (80, 50), manual_mirror=0), 'landscape')

    def test_three_photo_slot_requests_then_consumes_a_worker_plan(self):
        d = self.d
        d.setCurrentImageData = Mock()
        d.update_last_shown_ts = Mock()
        d.showCurrentImage = Mock(return_value=True)
        self.assertFalse(d._loadNextThreePhotoSlot(2))
        self.assertEqual(d._threePhotoRequest[1], 3)
        d._threePhotoRows = [dict(id=1), dict(id=2), dict(id=3)]
        for count, ident in zip((2, 1, 0), (1, 2, 3)):
            self.assertTrue(d._loadNextThreePhotoSlot(count))
            d.setCurrentImageData.assert_called_with(dict(id=ident), False)
        self.assertIsNone(d._threePhotoRows)
        self.assertEqual(d.showCurrentImage.call_count, 3)

    def test_three_photo_empty_plan_cancels_and_failed_load_retries(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent.is_set.return_value = False
        d.getNextImage = m.Display.getNextImage.__get__(d)
        d.forceCollage(layout=THREE_PHOTO_LAYOUT)
        d._threePhotoRows = []
        self.assertFalse(d._advanceCollage())
        self.assertEqual(d.collage, m.NO_COLLAGE)
        self.assertFalse(d._forceCollage)

        d.forceCollage(layout=THREE_PHOTO_LAYOUT)
        d._threePhotoRows = [dict(id=1)]
        d.setCurrentImageData = Mock()
        d.update_last_shown_ts = Mock()
        d.showCurrentImage = Mock(return_value=False)
        self.assertFalse(d._advanceCollage())
        self.assertIsNone(d._threePhotoRows)
        self.assertEqual(d._forceCollage, THREE_PHOTO_LAYOUT)

    def test_three_photo_worker_ignores_unavailable_rows_and_cancelled_requests(self):
        d, m = self.d, self.m
        d.threadQuit = False
        request = (object(), 3)
        d._threePhotoRequest = request
        d._unavailablePaths = Mock(return_value=('unavailable.jpg',))
        rows = [dict(path='unavailable.jpg'), dict(path='unused.jpg')]
        def cancel_on_next_row():
            yield rows[0]
            d._threePhotoRequest = None
            yield rows[1]
        with patch.object(m.picturesDB5, 'get_older_than', return_value=cancel_on_next_row()), patch.object(
            photo_selection, 'displayed_orientation',
        ) as orientation:
            d._prepareThreePhotoRows(request, datetime.now())
        orientation.assert_not_called()
        self.assertIsNone(d._threePhotoRows)
        d.imageThreadEvent.clear.assert_not_called()

    def test_selection_worker_processes_explicit_collage_request(self):
        d = self.d
        d.threadQuit = False
        request = (object(), 3)
        d._threePhotoRequest = request
        def finish(current, _older):
            self.assertIs(current, request)
            d.threadQuit = True
        d._prepareThreePhotoRows = Mock(side_effect=finish)
        d.determineNextImage()
        d._prepareThreePhotoRows.assert_called_once()

    def test_cancel_pending(self):
        d = self.d
        d.forceCollage()
        d.cancelCollage()
        self.assertFalse(d._forceCollage)

    def test_cancel_empty_collage_resets_state(self):
        d, m = self.d, self.m
        d.collage = FIVE_COLLAGE.copy()
        d._forceCollage = True
        d.cancelCollage()
        self.assertEqual(d.collage, m.NO_COLLAGE)
        self.assertFalse(d._forceCollage)
        self.assertEqual(d.currentImages, [])

    def test_five_image_collage_completes(self):
        d, m = self.d, self.m
        d.forceCollage()
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=3):
            for count in (4, 3, 2, 1, 0, -1):
                self.assertEqual(d.stepAnimation(), count >= 0)
                self.assertEqual(d.collage['count'], count)
                self.assertEqual(d.viewDuration, 1 if count > 0 else 10)
            d.transition.assert_called_once()
            self.assertEqual(d.getNextImage.call_count, 6)

    def test_animation_waits_at_duration_boundary(self):
        d, m = self.d, self.m
        with patch.object(m.time, 'time', return_value=10):
            self.assertTrue(d.stepAnimation())
        d.imageThreadEvent.is_set.assert_not_called()
        d.getNextImage.assert_not_called()

    def test_expired_animation_checks_worker_once(self):
        d, m = self.d, self.m
        d.imageThreadEvent.is_set.return_value = True
        with patch.object(m.time, 'time', return_value=100):
            self.assertTrue(d.stepAnimation())
        d.imageThreadEvent.is_set.assert_called_once_with()
        d.getNextImage.assert_not_called()

    def test_pending_worker_does_not_skip_collage_slot(self):
        d, m = self.d, self.m
        d.forceCollage()
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=2):
            d.imageThreadEvent.is_set.return_value = True
            self.assertTrue(d.stepAnimation())
            self.assertTrue(d._forceCollage)
            self.assertEqual(d.collage['count'], -1)
            d.getNextImage.assert_not_called()
            d.imageThreadEvent.is_set.return_value = False
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            d.imageThreadEvent.is_set.return_value = True
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            d.getNextImage.assert_called_once()
            d.imageThreadEvent.is_set.return_value = False
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 2)

    def test_failed_load_preserves_first_and_subsequent_slots(self):
        d, m = self.d, self.m
        d.forceCollage()
        d.getNextImage.side_effect = [False, True, False, True]
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=2):
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], -1)
            self.assertTrue(d._forceCollage)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            self.assertFalse(d._forceCollage)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 2)

    def test_image_load_result_reaches_animation(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.animate = True
        d.copyNextToCurrentData = Mock()
        d.openImage = Mock(return_value=False)
        d.getNextImage = m.Display.getNextImage.__get__(d)
        self.assertFalse(d.getNextImage())
        d.openImage.return_value = True
        d.isCurrentImageShown = Mock(return_value=True)
        d.getCurrentImageIndex = Mock(return_value=1)
        d.get_num_displayed = Mock(return_value=2)
        with patch.object(m.Display, 'writeToWebServer'):
            self.assertTrue(d.getNextImage())
