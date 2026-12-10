"""Keep portable HTML in the same UTF-8 encoding used by the canvas."""
from html.parser import HTMLParser
import re


HTML_ENCODING_SCAN_BYTES = 1024
_UTF8_META = '<meta charset="utf-8">'
_UTF8_LABELS = {
    "utf-8", "utf8", "unicode-1-1-utf-8", "unicode11utf8", "unicode20utf8", "x-unicode20utf8",
}
_ASCII_SPACE = " \t\n\f\r"


class _EncodingPrefix(HTMLParser):
    def __init__(self, prefix: str):
        super().__init__()
        self.head_end = None
        self.in_head = False
        self.utf8 = None
        self.line_starts = [0, *(match.end() for match in re.finditer("\n", prefix))]
        # The encoding prescan reads literal attribute text, before character references are decoded.
        self.feed(prefix.replace("&", "_"))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "head" and self.head_end is None:
            line, column = self.getpos()
            self.head_end = self.line_starts[line - 1] + column + len(self.get_starttag_text())
            self.in_head = True
        elif tag == "body":
            self.in_head = False
        elif tag == "meta" and self.in_head and self.utf8 is None:
            charset = [value for name, value in attrs if name == "charset"]
            if charset:
                self.utf8 = len(charset) == 1 and (charset[0] or "").strip(_ASCII_SPACE).lower() in _UTF8_LABELS

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False


def declares_utf8(prefix: bytes) -> bool:
    if prefix.startswith(b"\xef\xbb\xbf"):
        return True
    decoded = prefix[:HTML_ENCODING_SCAN_BYTES].decode("utf-8", errors="ignore")
    return _EncodingPrefix(decoded).utf8 is True


def ensure_utf8_html(html: str) -> str:
    """Return identical text if standalone readers already see UTF-8."""
    if html.startswith("\ufeff"):
        return html
    prefix = html[:HTML_ENCODING_SCAN_BYTES].encode("utf-8")[:HTML_ENCODING_SCAN_BYTES].decode("utf-8", errors="ignore")
    encoding = _EncodingPrefix(prefix)
    if encoding.utf8:
        return html
    end = encoding.head_end
    if end is not None and len(prefix[:end].encode("utf-8")) + len(_UTF8_META) <= HTML_ENCODING_SCAN_BYTES:
        return html[:end] + _UTF8_META + html[end:]
    return "\ufeff" + html
