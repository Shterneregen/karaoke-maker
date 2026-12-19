from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    src_root = Path(__file__).resolve().parents[1]
    src_root_str = str(src_root)
    if src_root_str not in sys.path:
        sys.path.insert(0, src_root_str)


def main():
    if sys.argv[1:2] == ["--classic"]:
        from karaoke_app.app import main as classic_main
        return classic_main(*sys.argv[2:4])

    from karaoke_app.presentation.qt.window import main as qt_main
    return qt_main()


if __name__ == "__main__":
    sys.exit(main())

