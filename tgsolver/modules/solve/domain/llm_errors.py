"""Pure rules of llm (no database, files, network or subprocess; 0007 L3 PR H)."""

MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def media_type(data: bytes, suffix: str) -> str:
    """By content first: a PNG sent as a document is saved under a .jpg name."""
    if data[:4] == bytes([0x89]) + b"PNG":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == bytes([0xFF, 0xD8]):
        return "image/jpeg"
    return MEDIA_TYPES.get(suffix.lower(), "image/jpeg")


EFFORTS = ("low", "medium", "high", "xhigh", "max")  # `claude --help` of 2.1.318


class LLMError(RuntimeError):
    pass


MAX_BYTES = 7_000_000  # the API takes 10 MB an image, counted in base64 (4 characters for 3 bytes)
MAX_SIDE = 4000  # the API rejects images over 8000 px a side; 4000 keeps handwriting readable
