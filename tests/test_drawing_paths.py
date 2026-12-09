"""Drawing code finds its bundled font at the repository root (0007 drawing move)."""

from pathlib import Path

from tgsolver.modules.drawing.infrastructure import handwrite

ROOT = Path(__file__).resolve().parent.parent


def test_bundled_font_is_the_repository_asset() -> None:
    expected = (ROOT / "assets" / "fonts" / "PatrickHand-Regular.ttf").resolve()
    if Path(handwrite.BUNDLED).resolve() != expected or not expected.is_file():
        raise AssertionError(f"bundled font is {handwrite.BUNDLED}, expected {expected}")
