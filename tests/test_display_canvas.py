"""Canvas layout and painting tests without a Tk window."""
import unittest
import time
from tkinter import CENTER, NE, NW, SE, SW
from unittest.mock import Mock, patch, call
from PIL import Image
from pictureframe import display_presentation
from test_support import make_display


class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        self.d.canvas = Mock()
        self.d.photoStatus = Mock()
        self.d.setImage = Mock(return_value=True)

    def test_collage_layouts(self):
        d, m = self.d, self.m
        for n, expected in [(4, [(50, 40, NE), (50, 40, NW), (50, 40, SW), (50, 40, SE)]), (5, [(0, 0, NW), (100, 0, NE), (100, 80, SE), (0, 80, SW), (50, 40, CENTER)])]:
            for count in range(n):
                with self.subTest(n=n, count=count), patch.object(m.ImageTk, 'PhotoImage', side_effect=lambda x: x):
                    d.collage = dict(count=count, numImages=n, scale=.5)
                    d.currentImages = [dict(resized=i, canvasID=i) for i in range(n)]
                    d.canvas.reset_mock()
                    d.setImage.reset_mock()
                    d.createCanvasImages(50, 40, 100, 80)
                    positions = expected if count == 0 else [expected[count]]
                    self.assertEqual(d.canvas.coords.call_args_list, [call(n-1-i, x, y) for i,(x,y,a) in enumerate(positions)])
                    self.assertEqual(d.canvas.itemconfig.call_args_list, [call(n-1-i, image=n-1-i, anchor=a) for i,(x,y,a) in enumerate(positions)])
                    self.assertEqual(d.canvas.tag_raise.call_args_list, [call(n-1-i) for i in range(len(positions))])
                    d.canvas.create_image.assert_not_called()
                    d.canvas.delete.assert_not_called()
                    self.assertEqual(d.setImage.call_args_list, [call(50,40,-1-i) for i in range(len(positions))])
        m.logException.assert_not_called()

    def test_partial_collage_layout(self):
        d, m = self.d, self.m
        for n, scale, anchors in [(4, .5, (NE, NW)),
                                  (5, .4, (NW, NE))]:
            with self.subTest(n=n), patch.object(m.ImageTk, 'PhotoImage', side_effect=lambda x: x):
                d.collage = dict(count=0, numImages=n, scale=scale)
                d.currentImages = [dict(resized=i, canvasID=i) for i in range(2)]
                d.canvas.reset_mock()
                d.setImage.reset_mock()
                d.createCanvasImages(50, 40, 100, 80)
                self.assertEqual(d.setImage.call_args_list,
                                 [call(100*scale, 80*scale, -1), call(100*scale, 80*scale, -2)])
                self.assertEqual(d.canvas.itemconfig.call_args_list,
                                 [call(1, image=1, anchor=anchors[0]), call(0, image=0, anchor=anchors[1])])
                positions = [(50, 40), (50, 40)] if n == 4 else [(0, 0), (100, 0)]
                self.assertEqual(d.canvas.coords.call_args_list,
                                 [call(1-i, *pos) for i, pos in enumerate(positions)])
        m.logException.assert_not_called()

    def test_two_photo_split_centers_photos_in_cells_for_each_orientation(self):
        d, m = self.d, self.m
        cases = (
            (((30, 60), (40, 60)), ((25, 40), (75, 40)), (50, 80)),
            (((60, 30), (60, 40)), ((50, 20), (50, 60)), (100, 40)),
            (((30, 60), (60, 30)), ((25, 40), (75, 40)), (50, 80)),
            (((10, 90), (180, 30)), ((50, 20), (50, 60)), (100, 40)),
        )
        for sizes, (first, second), cell_size in cases:
            with self.subTest(sizes=sizes):
                d.collage = dict(count=0, numImages=2, scale=.5)
                d.currentImages = [{'original': Mock(size=size)} for size in sizes]
                d._updateCanvasImage = Mock()
                d.setImage.reset_mock()
                d.createCanvasImages(50, 40, 108, 88)
                self.assertEqual(d._updateCanvasImage.call_args_list, [
                    call(-1, *second, CENTER, clip=cell_size),
                    call(-2, *first, CENTER, clip=cell_size),
                ])
                self.assertEqual(d.setImage.call_args_list, [
                    call(*cell_size, -1), call(*cell_size, -2),
                ])
        m.logException.assert_not_called()

    def test_two_photo_split_grows_both_photos_past_cell_bounds(self):
        d = self.d
        d.collage = dict(count=0, numImages=2, scale=.5)
        d.currentImages = [{'original': Mock(size=(30, 60))} for _ in range(2)]
        d._updateCanvasImage = Mock()
        for growth, (width, height) in ((-2, (45, 72)), (4, (47.5, 76)), (16, (55, 88))):
            with self.subTest(growth=growth):
                d.setImage.reset_mock()
                d._updateCanvasImage.reset_mock()
                d.createCanvasImages(50, 40, 100 + growth, 80 + growth)
                for request, index in zip(d.setImage.call_args_list, (-1, -2), strict=True):
                    resized_width, resized_height, slot = request.args
                    self.assertAlmostEqual(resized_width, width)
                    self.assertAlmostEqual(resized_height, height)
                    self.assertEqual(slot, index)
                self.assertEqual(d._updateCanvasImage.call_args_list, [
                    call(-1, 75, 40, CENTER, clip=(50, 80)),
                    call(-2, 25, 40, CENTER, clip=(50, 80)),
                ])

    def test_three_photo_layout_uses_left_then_top_right_then_bottom_right(self):
        d = self.d
        d._updateCanvasImage = Mock()
        slots = [(25, 40, (50, 81)), (75, 20, (51, 40)), (75, 60, (51, 41))]
        for count in (2, 1, 0):
            with self.subTest(count=count):
                d.collage = dict(count=count, numImages=3, scale=.5)
                d.currentImages = [{} for _ in range(3 - count)]
                d._updateCanvasImage.reset_mock()
                d.createCanvasImages(50.5, 40.5, 120, 100)
                visible = slots[:3 - count] if count == 0 else slots[2 - count:3 - count]
                self.assertEqual(d._updateCanvasImage.call_args_list, [
                    call(-index, x, y, CENTER, clip=clip)
                    for index, (x, y, clip) in enumerate(reversed(visible), 1)
                ])

    def test_large_grid_cells_cover_viewport_once(self):
        for width, height, count, columns, rows in (
            (101, 81, 6, 3, 2), (81, 101, 6, 2, 3),
            (81, 81, 6, 3, 2), (101, 81, 9, 3, 3), (81, 101, 9, 3, 3),
        ):
            with self.subTest(width=width, height=height, count=count):
                cells = display_presentation._grid_cells(width, height, count)
                self.assertEqual(len(cells), count)
                pixels = set()
                for x, y, w, h in reversed(cells):
                    self.assertGreater(w, 0)
                    self.assertGreater(h, 0)
                    left, top = x - w // 2, y - h // 2
                    area = {(i, j) for i in range(left, left+w) for j in range(top, top+h)}
                    self.assertFalse(pixels & area)
                    pixels.update(area)
                self.assertEqual(pixels, {(i,j) for i in range(width) for j in range(height)})
                self.assertEqual(len({c[0] for c in cells}), columns)
                self.assertEqual(len({c[1] for c in cells}), rows)
                self.assertEqual(list(reversed(cells)), sorted(cells, key=lambda c: (c[1], c[0])))

    def test_large_grid_progressive_slots_and_final_paint(self):
        d = self.d
        d._updateCanvasImage = Mock()
        for width, height, n in ((101, 81, 6), (81, 101, 6), (101, 81, 9)):
            cells = display_presentation._grid_cells(width, height, n)
            for count in range(n - 1, -1, -1):
                with self.subTest(n=n, count=count, width=width):
                    d.collage = dict(count=count, numImages=n, scale=1/3)
                    d.currentImages = [{} for _ in range(n-count)]
                    d._updateCanvasImage.reset_mock()
                    d.setImage.reset_mock()
                    d.createCanvasImages(width/2, height/2, width, height)
                    visible = cells if count == 0 else cells[count:count+1]
                    self.assertEqual(d._updateCanvasImage.call_args_list, [
                        call(-i, x, y, CENTER, clip=(w,h))
                        for i, (x,y,w,h) in enumerate(visible, 1)
                    ])
                    self.assertEqual(d.setImage.call_args_list, [
                        call(w*.9, h*.9, -i)
                        for i, (_,_,w,h) in enumerate(visible, 1)
                    ])

    def test_split_photo_clipping_centers_pixels_and_reuses_matching_bounds(self):
        d, m = self.d, self.m
        for size, clip, expected, offset in (
            ((12, 8), (8, 8), (8, 8), (2, 0)),
            ((8, 12), (8, 8), (8, 8), (0, 2)),
            ((8, 8), (12, 12), (8, 8), (0, 0)),
        ):
            with self.subTest(size=size, clip=clip), Image.new('RGB', size) as source:
                source.putpixel(offset, (255, 0, 0))
                d.currentImages = [{'resized': source}]
                with patch.object(m.ImageTk, 'PhotoImage',
                                  side_effect=lambda image: (image.size, image.getpixel((0, 0)))) as factory:
                    d._updateCanvasImage(-1, 50, 40, CENTER, clip=clip)
                    d._updateCanvasImage(-1, 50, 40, CENTER, clip=clip)
                    self.assertEqual(d.currentImages[-1]['canvas'], (expected, (255, 0, 0)))
                    factory.assert_called_once()

    def test_collage_badge_stays_with_photo_and_hides_when_too_small(self):
        canvas = self.d.canvas
        canvas.winfo_width.return_value = 300
        canvas.winfo_height.return_value = 200
        canvas.create_text.side_effect = (4, 5)
        canvas.coords.return_value = [300, 0]
        image = Image.new("RGB", (200, 120), "white")
        self.addCleanup(image.close)
        info = dict(canvasID=3, canvasAnchor=NE, resized=image)
        bounds = {3: (160, -10, 320, 90), 5: (208, 12, 290, 30)}
        canvas.bbox.side_effect = bounds.__getitem__
        display_presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        canvas.coords.assert_any_call(5, 292, 8)
        canvas.coords.assert_any_call(4, 294, 10)
        self.assertEqual(info["dateColors"], ("#161616", "#fafafa"))
        self.assertEqual(info['dateBadge'], (4, 5))
        bounds[3] = (260, 0, 300, 20)
        display_presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        canvas.itemconfigure.assert_any_call(4, state='hidden')
        canvas.itemconfigure.assert_any_call(5, state='hidden')
        self.assertEqual(canvas.create_text.call_count, 2)
        canvas.create_rectangle.assert_not_called()
        display_presentation.remove_photo_date_badge(canvas, info)
        canvas.delete.assert_called_once_with(4, 5)
        self.assertNotIn('dateBadge', info)

    def test_center_photo_date_stays_centered_as_zoom_rounding_changes(self):
        canvas = self.d.canvas
        canvas.winfo_width.return_value = 301
        canvas.winfo_height.return_value = 201
        canvas.coords.return_value = [150.5, 100.5]
        canvas.create_text.side_effect = (4, 5)
        image = Image.new("RGB", (100, 80), "black")
        self.addCleanup(image.close)
        info = dict(canvasID=3, canvasAnchor=CENTER, resized=image)
        bounds = {3: (100, 60, 200, 140), 5: (115, 113, 185, 132)}
        canvas.bbox.side_effect = bounds.__getitem__
        display_presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        bounds[3] = (100, 60, 202, 142)
        display_presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        canvas.coords.assert_any_call(5, 150.5, 132)
        canvas.coords.assert_any_call(5, 150.5, 134)
        anchors = [entry.kwargs['anchor'] for entry in canvas.itemconfigure.call_args_list
                   if 'anchor' in entry.kwargs]
        self.assertEqual(info['dateColors'], ('#fafafa', '#161616'))
        self.assertEqual(anchors, ['s', 's', 's', 's'])

    def test_anniversary_label_wraps_into_two_lines_on_a_narrow_photo(self):
        canvas = self.d.canvas
        canvas.winfo_width.return_value = 300
        canvas.winfo_height.return_value = 200
        canvas.coords.return_value = [150, 100]
        canvas.create_text.side_effect = (4, 5)
        image = Image.new("RGB", (175, 150), "black")
        self.addCleanup(image.close)
        info = dict(canvasID=3, canvasAnchor=CENTER, resized=image)
        canvas.bbox.side_effect = [(63, 25, 238, 175), (24, 148, 276, 167), (83, 125, 217, 167)]
        display_presentation.place_photo_date_badge(canvas, info, 'Around this day · 2022/12/04')
        canvas.itemconfigure.assert_any_call(5, text='Around this day\n2022/12/04', justify='center')
        self.assertTrue(info['dateBadgeWrapped'])

    def test_canvas_publication_places_the_date_for_single_and_collage_photos(self):
        d = self.d
        d.collage = dict(count=0, numImages=2)
        d.currentImages = [dict(dateText='2024/02/29'), dict(dateText='2019/03/02')]
        with patch.object(display_presentation, 'publish_canvas_image'), patch.object(
            display_presentation, 'place_photo_date_badge',
        ) as place:
            d._updateCanvasImage(-2, 25, 40, CENTER, clip=(50, 80))
            place.assert_called_once_with(d.canvas, d.currentImages[0], '2024/02/29')
            d.collage = self.m.NO_COLLAGE.copy()
            d.currentImages = [d.currentImages[1]]
            d._updateCanvasImage(-1, 50, 40, CENTER)
            place.assert_called_with(d.canvas, d.currentImages[0], '2019/03/02')
            self.assertEqual(place.call_count, 2)

    def test_empty_photo_status_container_is_unmapped(self):
        d = self.d
        d.photoStatus.pack_slaves.return_value = []
        d._syncPhotoStatus()
        d.photoStatus.place_forget.assert_called_once()
        d.photoStatus.place.assert_not_called()

    def test_date_metadata_belongs_to_the_photo_and_unknown_dates_are_empty(self):
        d = self.d
        d.currentImages = [dict(dateText='2020/02/03'), {}]
        d.isShowingThisDay = Mock(return_value=False)
        d.textFrame = None
        d.addShowingDayYear(dict(year=2024, month=2, day=29), False)
        self.assertEqual([photo['dateText'] for photo in d.currentImages],
                         ['2020/02/03', '2024/02/29'])
        d.addShowingDayYear(dict(year=None, month=None, day=None), False)
        self.assertEqual(d.currentImages[-1]['dateText'], '')

    def test_single_and_failures(self):
        d,m = self.d,self.m
        d.collage = dict(count=-1)
        d.currentImages = [dict(resized='photo')]
        with patch.object(m.ImageTk,'PhotoImage',return_value='tkphoto') as photo:
            d.createCanvasImages(50,40,100,80)
            d.canvas.create_image.assert_called_once_with(50,40,image='tkphoto',anchor=CENTER)
            d.setImage.assert_called_once_with(100,80,-1)
            d.canvas.reset_mock()
            d.setImage.return_value=False
            d.createCanvasImages(50,40,100,80)
            d.canvas.create_image.assert_not_called()
            m.logger.error.assert_called_once()
            d.setImage.return_value=True
            d.currentImages[0]['resized'] = 'different photo'
            photo.side_effect=ValueError('bad image')
            d.createCanvasImages(50,40,100,80)
            m.logException.assert_called_once()
            d.collage=dict(count=0,numImages=5,scale=.5)
            d.currentImages=[]
            d.createCanvasImages(50,40,100,80)
            d.collage={}
            d.createCanvasImages(50,40,100,80)
            self.assertEqual(m.logException.call_count,2)

    def test_collage_canvas_failure_stops_remaining_slots(self):
        d, m = self.d, self.m
        d.collage = dict(count=0, numImages=4, scale=.5)
        d.currentImages = [dict(resized=object(), canvasID=i) for i in range(4)]
        error = RuntimeError('canvas unavailable')
        d.canvas.itemconfig.side_effect = error
        with patch.object(m.ImageTk, 'PhotoImage') as photo:
            d.createCanvasImages(50, 40, 100, 80)
        d.setImage.assert_called_once_with(50, 40, -1)
        photo.assert_called_once_with(d.currentImages[-1]['resized'])
        d.canvas.coords.assert_called_once_with(3, 50, 40)
        d.canvas.tag_raise.assert_not_called()
        self.assertNotIn('canvasSource', d.currentImages[-1])
        m.logException.assert_called_once_with(error, 'createCanvasImages: currentImages[-1] of #4')

    def test_failed_replacement_retains_previous_photo_for_retry(self):
        d, m = self.d, self.m
        old_source, old_photo, new_source = object(), object(), object()
        info = dict(resized=new_source, canvasID=7, canvas=old_photo,
                    canvasSource=old_source, canvasAnchor=CENTER)
        d.currentImages = [info]
        d.collage = dict(count=-1)
        error = RuntimeError('configuration failed')
        d.canvas.itemconfig.side_effect = error
        with patch.object(m.ImageTk, 'PhotoImage') as factory:
            d.createCanvasImages(50, 40, 100, 80)
            self.assertIs(info['canvas'], old_photo)
            self.assertIs(info['canvasSource'], old_source)
            self.assertEqual(info['canvasID'], 7)
            d.canvas.tag_raise.assert_not_called()
            m.logException.assert_called_once_with(error, 'createCanvasImages: currentImages[-1] of #1')
            d.canvas.itemconfig.side_effect = None
            d.createCanvasImages(50, 40, 100, 80)
            self.assertEqual(factory.call_args_list, [call(new_source), call(new_source)])
            self.assertIs(info['canvasSource'], new_source)
            self.assertIs(info['canvas'], factory.return_value)
            d.canvas.tag_raise.assert_called_once_with(7)

    def test_reuse_photo_until_source_changes(self):
        d, m = self.d, self.m
        d.collage = dict(count=-1)
        source = object()
        d.currentImages = [dict(resized=source)]
        with patch.object(m.ImageTk, 'PhotoImage') as photo:
            d.createCanvasImages(50, 40, 100, 80)
            d.createCanvasImages(60, 45, 100, 80)
            photo.assert_called_once_with(source)
            item = d.currentImages[0]['canvasID']
            d.canvas.coords.assert_called_once_with(item, 60, 45)
            d.canvas.tag_raise.assert_called_once_with(item)
            d.canvas.itemconfig.assert_not_called()
            replacement = object()
            d.currentImages[0]['resized'] = replacement
            d.createCanvasImages(60, 45, 100, 80)
            self.assertEqual(photo.call_args_list, [call(source), call(replacement)])
            self.assertIs(d.currentImages[0]['canvasSource'], replacement)
            d.canvas.itemconfig.assert_called_once_with(item, image=photo.return_value, anchor=CENTER)
            d.canvas.itemconfig.reset_mock()
            d.collage = dict(count=1, numImages=4, scale=.5)
            d.createCanvasImages(60, 45, 100, 80)
            d.canvas.itemconfig.assert_called_once_with(item, image=photo.return_value, anchor=NW)
            self.assertEqual(photo.call_count, 2)

    def test_redraw_skips_paint_when_animation_waits(self):
        d = self.d
        d.transitionId = 0
        d.stepAnimation = Mock(return_value=False)
        d.paint = Mock()
        d.transition = Mock()
        d.redraw()
        d.stepAnimation.assert_called_once_with()
        d.paint.assert_not_called()
        d.transition.assert_not_called()

    def test_paint(self):
        d,m=self.d,self.m
        d.animate=True
        d.paintCount=0
        d.canvas.winfo_width.return_value=100
        d.canvas.winfo_height.return_value=80
        d.haveCurrentImage=Mock(return_value=True)
        d.createCanvasImages=Mock()
        d.idToDelete=42
        d.transitionImage='old'
        d.configuredAnimationDuration=m.ANIMATION_DURATION
        d.setInsideTemp=Mock()
        d.showTime=True
        d._growInfoPane=Mock()
        for name in ('timeLabel','dayLabel','dateLabel','outsideTempLabel','forecastLabel','forecastLabelIcon','minMaxLabel','sunriseLabel','sunsetLabel'):
            setattr(d,name,{'text': ''})
        d.forecastLabelIcon['image'] = ''
        d.outsideTemp=50
        d.forecast='Clear'
        d.forecastIcon='icon'
        d.minTemp=30
        d.maxTemp=60
        d.sunrise=d.sunset=time.struct_time((2026,1,1,7,30,0,3,1,-1))
        d.collage = m.NO_COLLAGE.copy()
        d.paint()
        d.createCanvasImages.assert_called_once_with(50,40,102,82)
        d._growInfoPane.assert_called_once_with()
        d.canvas.delete.assert_called_once_with(42)
        self.assertIsNone(d.idToDelete)
        self.assertIsNone(d.transitionImage)
        self.assertEqual(d.outsideTempLabel['text'],'50°')
        self.assertEqual(d.minMaxLabel['text'],'30°/60°')
        self.assertEqual(d.forecastLabelIcon['image'],'icon')
        self.assertEqual(d.sunriseLabel['text'],'7:30am')
        d.animate=False
        # A mapping spy records writes while retaining Tk-like string lookup.
        from unittest.mock import MagicMock
        icon_label = MagicMock()
        icon_label.__getitem__.return_value = 'icon'
        d.forecastLabelIcon = icon_label
        d.paint()
        icon_label.__setitem__.assert_not_called()
        d.forecastIcon = 'new-icon'
        d.paint()
        icon_label.__setitem__.assert_called_once_with('image', 'new-icon')
        d.forecastIcon=d.sunrise=d.sunset=None
        d.paint()
        self.assertEqual(d.paintCount,2)
        d.canvas.delete.assert_called_once()
        d.createCanvasImages.reset_mock()
        d.canvas.winfo_width.return_value=1
        d.paint()
        d.createCanvasImages.assert_not_called()
        d.canvas.winfo_width.return_value=100
        d.canvas.winfo_height.return_value=1
        d.paint()
        d.createCanvasImages.assert_not_called()
        d.canvas.winfo_height.return_value=80
        d.haveCurrentImage.return_value=False
        d.showTime=False
        d._growInfoPane.reset_mock()
        d.paint()
        d._growInfoPane.assert_not_called()
        d.createCanvasImages.assert_not_called()

    def test_paint_updates_information_when_canvas_too_small(self):
        d = self.d
        d.animate = False
        d.paintCount = 0
        d.canvas.winfo_width.return_value = 10
        d.canvas.winfo_height.return_value = 80
        d.haveCurrentImage = Mock(return_value=True)
        d.createCanvasImages = Mock()
        d.idToDelete = 42
        d.showTime = False
        d.setInsideTemp = Mock()
        for name in ('timeLabel', 'dayLabel', 'dateLabel', 'outsideTempLabel',
                     'forecastLabel', 'minMaxLabel'):
            setattr(d, name, {'text': ''})
        d.outsideTemp, d.forecast, d.minTemp, d.maxTemp = 50, 'Clear', 30, 60
        d.forecastIcon = d.sunrise = d.sunset = None
        d.paint()
        d.createCanvasImages.assert_not_called()
        d.canvas.delete.assert_not_called()
        d.canvas.update_idletasks.assert_not_called()
        d.haveCurrentImage.assert_not_called()
        self.assertEqual(d.idToDelete, 42)
        d.setInsideTemp.assert_called_once_with()
        self.assertEqual(d.forecastLabel['text'], 'Clear')
        self.assertEqual(d.outsideTempLabel['text'], '50°')

    def test_unchanged_label_text(self):
        from unittest.mock import MagicMock
        label = MagicMock()
        label.__getitem__.return_value = "Clear"
        self.d._setLabelText(label, "Clear")
        label.__setitem__.assert_not_called()
        self.d._setLabelText(label, "Rain")
        label.__setitem__.assert_called_once_with("text", "Rain")

    def test_save_canvas(self):
        d,m=self.d,self.m
        m.MMS_DIR='/fake/mms/'
        m.WEB_DIR='/fake/web/'
        d.collage=dict(count=0)
        with patch.object(m.Image,'open') as op:
            self.assertEqual(d.saveCanvasAsImage(),'/fake/mms/cur.jpg')
            d.canvas.postscript.assert_called_once_with(file='/fake/mms/cur.eps')
            op.assert_called_once_with('/fake/mms/cur.eps')
            op.return_value.__enter__.return_value.thumbnail.assert_called_once_with((500,500))
            op.return_value.__enter__.return_value.save.assert_called_once_with('/fake/mms/cur.jpg')
            op.return_value.__exit__.assert_called_once_with(None, None, None)
        d.collage=dict(count=-1)
        d.currentImage=Mock(return_value='photo')
        with patch.object(m.image_processing,'save_mms_picture') as save:
            d.saveCanvasAsImage()
            save.assert_called_once_with('photo','/fake/mms/cur.jpg')
            save.side_effect=ValueError('save')
            d.saveCanvasAsImage()
            m.logException.assert_called_once()
