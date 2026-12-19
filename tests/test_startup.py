import sys
import unittest
from unittest.mock import Mock, patch

from karaoke_app.__main__ import main


class StartupTests(unittest.TestCase):
    def test_entry_point_returns_qt_exit_code(self):
        window = Mock()
        window.main.return_value = 7
        with patch.dict(sys.modules, {"karaoke_app.presentation.qt.window": window}):
            self.assertEqual(main(), 7)
        window.main.assert_called_once_with()
