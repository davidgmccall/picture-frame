"""Canvas layout and painting tests without a Tk window."""
import unittest
import time
from unittest.mock import Mock, patch, call
from test_support import make_display


class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        self.d.canvas = Mock()
        self.d.setImage = Mock(return_value=True)

    def test_collage_layouts(self):
        d, m = self.d, self.m
        for n, expected in [(4, [(50, 40, m.NE), (50, 40, m.NW), (50, 40, m.SW), (50, 40, m.SE)]), (5, [(0, 0, m.NW), (100, 0, m.NE), (100, 80, m.SE), (0, 80, m.SW), (50, 40, m.CENTER)])]:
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
        for n, scale, anchors in [(4, .5, (m.NE, m.NW)),
                                  (5, .4, (m.NW, m.NE))]:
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

    def test_single_and_failures(self):
        d,m = self.d,self.m
        d.collage = dict(count=-1)
        d.currentImages = [dict(resized='photo')]
        with patch.object(m.ImageTk,'PhotoImage',return_value='tkphoto') as photo:
            d.createCanvasImages(50,40,100,80)
            d.canvas.create_image.assert_called_once_with(50,40,image='tkphoto',anchor=m.CENTER)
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
            d.canvas.itemconfig.assert_called_once_with(item, image=photo.return_value, anchor=m.CENTER)
            d.canvas.itemconfig.reset_mock()
            d.collage = dict(count=1, numImages=4, scale=.5)
            d.createCanvasImages(60, 45, 100, 80)
            d.canvas.itemconfig.assert_called_once_with(item, image=photo.return_value, anchor=m.NW)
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
        for name in ('timeLabel','dayLabel','dateLabel','outsideTempLabel','forecastLabel','forecastLabelIcon','minMaxLabel','sunriseLabel','sunsetLabel'):
            setattr(d,name,{'text': ''})
        d.forecastLabelIcon['image'] = ''
        d.outsideTemp=50
        d.forecast='Clear'
        d.forecastIcon='icon'
        d.minTemp=30
        d.maxTemp=60
        d.sunrise=d.sunset=time.struct_time((2026,1,1,7,30,0,3,1,-1))
        d.paint()
        d.createCanvasImages.assert_called_once_with(50,40,102,82)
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
        d.paint()
        d.createCanvasImages.assert_not_called()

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
            op.assert_called_once_with('/fake/web/cur.eps')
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
