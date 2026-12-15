import unittest
from unittest.mock import Mock, patch
from pictureframe import gui_menus

class MenuTests(unittest.TestCase):
    @patch('pictureframe.gui_menus.Menu')
    @patch("pictureframe.gui_menus.BooleanVar")
    def test_bindings(self, boolean_var, menu):
        menu.side_effect = lambda *args, **kwargs: Mock()
        root, main, display, reset, event = [Mock() for _ in range(5)]
        gui_menus.populate_and_bind(root, main, display, reset, event, 'v2.2.0')
        main.add_cascade.assert_any_call(label='Schedule', menu=display.getRepeatsMenu.return_value)
        bindings = dict(c.args for c in root.bind.call_args_list)
        for key, method in [('<space>', 'next'), ('<Delete>', 'prior'), ('<Home>', 'home'), ('<Escape>', 'quit')]:
            bindings[key](None)
            getattr(display, method).assert_called_once_with()
        root.protocol.assert_called_once_with('WM_DELETE_WINDOW', display.quit)
        self.assertEqual(len(main.add_cascade.call_args_list), 8)
        help_menu = main.add_cascade.call_args_list[-1].kwargs['menu']
        descriptions = [entry.kwargs for entry in help_menu.add_command.call_args_list]
        self.assertEqual(descriptions[:2], [
            {'label': 'Press and hold', 'accelerator': 'Toggle menus and slideshow'},
            {'label': 'Double or triple tap', 'accelerator': 'Send photo to the selected recipient'},
        ])
        self.assertEqual(len(descriptions), 3)
        about = descriptions[-1]
        self.assertEqual((about['label'], about['accelerator']), ('About Picture Frame', 'v2.2.0'))
        about['command']()
        display.showAbout.assert_called_once_with()

    def test_version_uses_bundled_file_and_has_a_fallback(self):
        with patch.object(gui_menus.Path, 'read_text', return_value='2.2.0+dev\n'):
            self.assertEqual(gui_menus.read_version(), 'v2.2.0+dev')
        with patch.object(gui_menus.Path, 'read_text', return_value='\n'):
            self.assertEqual(gui_menus.read_version(), 'Version unavailable')
        with patch.object(gui_menus.Path, 'read_text', side_effect=FileNotFoundError):
            self.assertEqual(gui_menus.read_version(), 'Version unavailable')

    @patch('pictureframe.gui_menus.Menu')
    def test_cached_animation_menu(self, menu):
        display = Mock(animationMenu=None)
        result = gui_menus.getAnimationMenu(display, Mock(), Mock())
        self.assertIs(result, gui_menus.getAnimationMenu(display, Mock(), Mock()))
        self.assertEqual(menu.call_count, 2)
        display.setAnimation.assert_called_once_with(display.animate)
        display.setAllowCollage.assert_called_once_with(display.allowCollage)

    def test_mouse_release_cancels(self):
        display = Mock(menuJob='job')
        gui_menus.rootMouseReleased(None, display)
        display.root.after_cancel.assert_called_once_with('job')
        self.assertIsNone(display.menuJob)

    def test_long_press(self):
        display = Mock(menuJob=None, sendTextJob=None)
        reset = Mock()
        gui_menus.rootMousePressed(Mock(y=41), display, reset)
        delay, callback = display.root.after.call_args.args
        self.assertEqual(delay, 1500)
        callback()
        reset.assert_called_once()
        display.toggleMenu.assert_called_once()
        display.toggleAnimation.assert_called_once()
        self.assertIsNone(display.menuJob)

    def test_double_tap(self):
        display = Mock(menuJob=None, sendTextJob=None)
        gui_menus.rootMouseDouble(None, display)
        delay, callback = display.root.after.call_args.args
        self.assertEqual(delay, 500)
        callback()
        display.sendText.assert_called_once_with(display.lastTextNumber, display.lastTextName)
        self.assertIsNone(display.sendTextJob)

    def test_no_recipient_shortcut(self):
        display = Mock(lastTextNumber=None)
        gui_menus.rootMouseDouble(None, display)
        display.root.after.assert_not_called()

    @patch('pictureframe.gui_menus.Menu')
    def test_menu_commands_and_cache(self, menu):
        for name, methods, args in [
            ('Animation', ['toggleAnimation','next','prior','home','end','queryViewDuration','toggleCollage'], ()),
            ('Repeats', ['queryBrightnessNight','queryRepeatsNight','queryRepeatsWeekday','toggleHomeToday'], ()),
            ('Image', ['queryToggleShown','rotateM90','rotate90','rotate180','reviewDoNotShowImages','reviewTextOnlyPhotos','keepTextPhoto'], ()),
            ('Text', ['sendText']*3, ({'One':'111','Two':'222','Three':'333'},)),
        ]:
            with self.subTest(menu=name):
                display = Mock()
                setattr(display, name.lower()+'Menu', None)
                menu.reset_mock()
                menu.side_effect = lambda *args, **kwargs: Mock()
                builder = getattr(gui_menus, 'get'+name+'Menu')
                result = builder(display, Mock(), Mock(), *args)
                self.assertIs(result, builder(display, Mock(), Mock(), *args))
                self.assertEqual(menu.call_count, 2 if name == 'Animation' else 1)
                calls = result.add_command.call_args_list
                self.assertEqual(len(calls), len(methods))
                for call, method in zip(calls, methods, strict=True):
                    call.kwargs['command']()
                    if name != 'Text':
                        getattr(display, method).assert_called_once_with()
                if name == 'Text':
                    self.assertEqual([c.args for c in display.sendText.call_args_list], [('111','One'),('222','Two'),('333','Three')])
                if name == 'Animation':
                    submenu = result.add_cascade.call_args.kwargs
                    self.assertEqual(submenu['label'], 'Force Collage')
                    commands = [entry.kwargs for entry in submenu['menu'].add_command.call_args_list]
                    self.assertEqual([command['label'] for command in commands], [
                        'Two-Photo Split', 'Three-Photo Layout', 'Four Photos', 'Five Photos',
                        'Six-Photo Grid', 'Nine-Photo Grid', 'Random Collage',
                    ])
                    for command, layout in zip(commands[:-1], (
                        gui_menus.TWO_PHOTO_SPLIT, gui_menus.THREE_PHOTO_LAYOUT,
                        gui_menus.FOUR_PHOTO_LAYOUT, gui_menus.FIVE_PHOTO_LAYOUT,
                        gui_menus.SIX_PHOTO_GRID, gui_menus.NINE_PHOTO_GRID,
                    ), strict=True):
                        command['command']()
                        display.forceCollage.assert_called_with(layout=layout)
                    commands[-1]['command']()
                    display.forceCollage.assert_called_with()

    @patch('pictureframe.gui_menus.BooleanVar')
    @patch('pictureframe.gui_menus.StringVar')
    @patch('pictureframe.gui_menus.Menu')
    def test_people_groups(self, menu, stringvar, booleanvar):
        display, write = Mock(), Mock()
        display.getGroupNames.return_value = ["Family"]
        display.getPeopleNames.return_value = ["alice", "bob"]
        menu.side_effect = lambda *a, **k: Mock()
        result = gui_menus.getPeopleMenu(display, Mock(), lambda: [('Family','alice'),('Family','bob')], lambda: [('alice',),('amy',),('bob',),('carol',),('dan',)], write)
        self.assertEqual(display.groups, {'Family': {'alice','bob'}})
        self.assertEqual(display.people['alice']['menuIndex'], 3)
        self.assertEqual(display.people['dan']['menuIndex'], 4)
        self.assertEqual([c.kwargs['label'] for c in result.add_cascade.call_args_list], ['  A⋯C','  D⋯D'])
        stringvar.return_value.set.assert_called_once_with('Any')
        self.assertEqual(booleanvar.call_count, 5)
        self.assertEqual([c.args[0] for c in write.call_args_list], ['a:groupNames=["Family"]\n', 'a:peopleNames=["alice", "bob"]\n'])

    def test_mouse_guards_and_replacement(self):
        display = Mock(menuJob=None, sendTextJob='pending')
        reset = Mock()
        for event in (None, Mock(y=40), Mock(y=41)):
            gui_menus.rootMousePressed(event, display, reset)
        display.root.after.assert_not_called()
        gui_menus.rootMouseTriple(None, display)
        display.root.after_cancel.assert_called_once_with('pending')
        display.root.after.call_args.args[1]()
        self.assertIsNone(display.sendTextJob)

    @patch('pictureframe.gui_menus.Menu')
    @patch("pictureframe.gui_menus.BooleanVar")
    def test_remaining_bindings(self, boolean_var, menu):
        root, main, display, reset, event = [Mock() for _ in range(5)]
        display.menuJob = display.sendTextJob = None
        gui_menus.populate_and_bind(root, main, display, reset, event, 'v2.2.0')
        for call in root.bind.call_args_list:
            key, callback = call.args
            callback(Mock(y=50))
        event.assert_called_once()
        display.setAnimation.assert_any_call(True)
