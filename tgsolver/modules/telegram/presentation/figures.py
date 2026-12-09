"""How pictures and figures are written into a reply (moved from service.py, 0007 L3 PR A)."""

from typing import Any


def slideshow(first: Any, count: Any) -> Any:
    """Pictures first, first+1, ... as a swipeable block; a single picture needs no carousel."""
    pictures = "\n".join(f"![](tg://photo?id=f{first + i})" for i in range(count))
    return pictures if count == 1 else f"<tg-slideshow>\n{pictures}\n</tg-slideshow>"


def figures_text(photos: Any = None, photo: Any = None) -> Any:
    """{1: path, 2: path} as stored with a posted message: '1=path;2=path'."""
    photos = dict(photos or {})
    if photo:
        photos.setdefault(1, photo)
    return ";".join(f"{n}={p}" for n, p in sorted(photos.items())) or None


def figures_of(text: Any) -> Any:
    """The inverse of figures_text; also reads the single path stored before there were several."""
    out = {}
    for item in (text or "").split(";"):
        n, sep, path = item.partition("=")
        if sep and n.isdigit():
            out[int(n)] = path
        elif item:
            out[1] = item
    return out
