"""Builds small PDFs for tests, so no binary fixtures or fonts are committed.

Text uses the standard Helvetica font with a ToUnicode map, so any characters (including
Cyrillic) extract correctly even though Helvetica cannot draw them. Supports bookmarks,
image-only (scanned-looking) pages and RC4 password protection.
"""

import hashlib
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

# Standard security handler padding (PDF 1.7, 7.6.3.3).
_PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


@dataclass
class Bookmark:
    title: str
    page_index: int
    children: list["Bookmark"] = field(default_factory=list)


def build_pdf(
    pages: Sequence[Sequence[str] | None],
    *,
    bookmarks: Sequence[Bookmark] = (),
    user_password: str | None = None,
) -> bytes:
    """One entry per page: a list of text lines, or None for an image-only page."""
    chars = sorted({c for page in pages if page for line in page for c in line})
    if len(chars) > 254:
        raise ValueError("Too many distinct characters for a simple font")
    codes = {c: i + 1 for i, c in enumerate(chars)}

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    def ref(num: int) -> bytes:
        return f"{num} 0 R".encode()

    catalog = add(b"")
    pages_obj = add(b"")
    cmap = add(_stream(_to_unicode_cmap(codes)))
    font = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode " + ref(cmap) + b" >>"
    )
    image = add(
        b"<< /Type /XObject /Subtype /Image /Width 8 /Height 8 /ColorSpace /DeviceGray "
        b"/BitsPerComponent 8 /Filter /FlateDecode /Length "
        + str(len(zlib.compress(bytes(range(0, 256, 4))))).encode()
        + b" >>\nstream\n"
        + zlib.compress(bytes(range(0, 256, 4)))
        + b"\nendstream"
    )
    page_nums: list[int] = []
    for page in pages:
        if page is None:
            content = b"q 500 0 0 700 50 50 cm /Im1 Do Q"
        else:
            lines = [b"BT /F1 12 Tf 14 TL 50 800 Td"]
            for line in page:
                hex_text = "".join(f"{codes[c]:02X}" for c in line)
                lines.append(f"<{hex_text}> Tj T*".encode())
            lines.append(b"ET")
            content = b"\n".join(lines)
        content_obj = add(_stream(content))
        page_nums.append(
            add(
                b"<< /Type /Page /Parent " + ref(pages_obj) + b" /MediaBox [0 0 595 842] "
                b"/Resources << /Font << /F1 "
                + ref(font)
                + b" >> /XObject << /Im1 "
                + ref(image)
                + b" >> >> /Contents "
                + ref(content_obj)
                + b" >>"
            )
        )
    kids = b" ".join(ref(n) for n in page_nums)
    objects[pages_obj - 1] = (
        b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_nums)).encode() + b" >>"
    )

    outlines = b""
    if bookmarks:
        root = add(b"")
        first, last, count = _add_outline_level(bookmarks, root, page_nums, add, objects)
        objects[root - 1] = (
            b"<< /Type /Outlines /First "
            + ref(first)
            + b" /Last "
            + ref(last)
            + b" /Count "
            + str(count).encode()
            + b" >>"
        )
        outlines = b" /Outlines " + ref(root)
    objects[catalog - 1] = b"<< /Type /Catalog /Pages " + ref(pages_obj) + outlines + b" >>"

    file_id = hashlib.md5(b"localmind-test", usedforsecurity=False).digest()
    encrypt = b""
    if user_password is not None:
        key, o_value, u_value, permissions = _rc4_keys(user_password, file_id)
        objects = [_encrypt_streams(body, num, key) for num, body in enumerate(objects, 1)]
        enc = add(
            b"<< /Filter /Standard /V 1 /R 2 /O <"
            + o_value.hex().encode()
            + b"> /U <"
            + u_value.hex().encode()
            + b"> /P "
            + str(permissions).encode()
            + b" >>"
        )
        encrypt = b" /Encrypt " + ref(enc)

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for num, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size "
        + str(len(objects) + 1).encode()
        + b" /Root "
        + ref(catalog)
        + encrypt
        + b" /ID [<"
        + file_id.hex().encode()
        + b"> <"
        + file_id.hex().encode()
        + b">] >>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )
    return bytes(out)


def _stream(data: bytes) -> bytes:
    return b"<< /Length " + str(len(data)).encode() + b" >>\nstream\n" + data + b"\nendstream"


def _to_unicode_cmap(codes: dict[str, int]) -> bytes:
    entries = "\n".join(f"<{code:02X}> <{ord(c):04X}>" for c, code in codes.items())
    return (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /LocalMindTest def /CMapType 2 def\n"
        "1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(codes)} beginbfchar\n{entries}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end"
    ).encode()


def _pdf_text(value: str) -> bytes:
    """A PDF text string in UTF-16BE, as hex."""
    return b"<FEFF" + value.encode("utf-16-be").hex().upper().encode() + b">"


def _add_outline_level(
    items: Sequence[Bookmark],
    parent: int,
    page_nums: list[int],
    add: Callable[[bytes], int],
    objects: list[bytes],
) -> tuple[int, int, int]:
    nums = [add(b"") for _ in items]
    total = len(items)
    for i, (num, item) in enumerate(zip(nums, items, strict=True)):
        body = (
            b"<< /Title "
            + _pdf_text(item.title)
            + b" /Parent "
            + f"{parent} 0 R".encode()
            + b" /Dest ["
            + f"{page_nums[item.page_index]} 0 R".encode()
            + b" /Fit]"
        )
        if i > 0:
            body += b" /Prev " + f"{nums[i - 1]} 0 R".encode()
        if i < len(nums) - 1:
            body += b" /Next " + f"{nums[i + 1]} 0 R".encode()
        if item.children:
            first, last, count = _add_outline_level(item.children, num, page_nums, add, objects)
            body += (
                b" /First "
                + f"{first} 0 R".encode()
                + b" /Last "
                + f"{last} 0 R".encode()
                + b" /Count "
                + str(count).encode()
            )
            total += count
        objects[num - 1] = body + b" >>"
    return nums[0], nums[-1], total


def _rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) % 256
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + s[i]) % 256
        s[i], s[j] = s[j], s[i]
        out.append(byte ^ s[(s[i] + s[j]) % 256])
    return bytes(out)


def _rc4_keys(user_password: str, file_id: bytes) -> tuple[bytes, bytes, bytes, int]:
    """Revision 2 (40-bit RC4) keys; the owner password equals the user password."""
    padded = (user_password.encode("latin-1") + _PAD)[:32]
    o_value = _rc4(hashlib.md5(padded, usedforsecurity=False).digest()[:5], padded)
    permissions = -4
    key = hashlib.md5(
        padded + o_value + permissions.to_bytes(4, "little", signed=True) + file_id,
        usedforsecurity=False,
    ).digest()[:5]
    return key, o_value, _rc4(key, _PAD), permissions


def _encrypt_streams(body: bytes, num: int, key: bytes) -> bytes:
    start = body.find(b"stream\n")
    if start < 0:
        return body
    end = body.rfind(b"\nendstream")
    object_key = hashlib.md5(
        key + num.to_bytes(3, "little") + (0).to_bytes(2, "little"), usedforsecurity=False
    ).digest()[:10]
    data = body[start + 7 : end]
    return body[: start + 7] + _rc4(object_key, data) + body[end:]
