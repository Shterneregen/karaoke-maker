import sys
import unittest
from unittest.mock import Mock, patch

from karaoke_app.__main__ import main


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.qt = Mock(return_value=0)
        self.classic = Mock(return_value=None)
        modules = patch.dict(sys.modules, {
            "karaoke_app.presentation.qt.window": Mock(main=self.qt),
            "karaoke_app.app": Mock(main=self.classic),
        })
        modules.start()
        self.addCleanup(modules.stop)

    def test_default_and_explicit_qt(self):
        for args in ([], ["--qt"]):
            with self.subTest(args=args), patch.object(sys, "argv", ["KaraokeMaker.exe", *args]):
                self.assertEqual(main(), 0)
                self.qt.assert_called_once_with()
                self.qt.reset_mock()
                self.classic.assert_not_called()

    def test_classic_preserves_tab_and_project_arguments(self):
        for args in ([], ["tab_player"], ["video_tab", "My project/karaoke.words.json"]):
            with self.subTest(args=args), patch.object(sys, "argv", ["KaraokeMaker.exe", "--classic", *args]):
                self.assertIsNone(main())
                self.classic.assert_called_once_with(*args)
                self.classic.reset_mock()
                self.qt.assert_not_called()
