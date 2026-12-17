from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    src_root = Path(__file__).resolve().parents[1]
    src_root_str = str(src_root)
    if src_root_str not in sys.path:
        sys.path.insert(0, src_root_str)

if __name__ == "__main__":
    if "--qt" in sys.argv:
        from karaoke_app.presentation.qt.window import main
        sys.exit(main())
    else:
        from karaoke_app.app import main
        args = sys.argv[2:4] if sys.argv[1:2] == ["--classic"] else []
        main(*args)

