"""Receives one uploaded file from a multipart request, streaming it into document storage.

The body is parsed as it arrives (python-multipart), so the file never lands in the OS temp
folder and an oversized upload is stopped as soon as it passes the limit. The request must
contain exactly one file part named `file`; small extra fields are ignored.
"""

import re
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING

from python_multipart.multipart import MultipartParser, parse_options_header

from localmind.core.errors import AppError
from localmind.modules.documents.formats import FORMATS_BY_EXTENSION, FormatInfo
from localmind.modules.documents.storage import DocumentStorage, FileTooLargeError, IncomingFile

if TYPE_CHECKING:
    # Only defined for type checkers.
    from python_multipart.multipart import MultipartCallbacks

FILENAME_MAX = 255
# Multipart framing around the file: boundaries and part headers.
_FORM_OVERHEAD_BYTES = 64 * 1024
_FIELD_MAX_BYTES = 1024
_UNSAFE_FILENAME_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')


@dataclass
class ReceivedFile:
    filename: str
    format: FormatInfo
    incoming: IncomingFile


def sanitize_filename(raw: str) -> str:
    """A display name from a client-supplied file name; never used to build a path.

    Keeps only the last path component (either separator), drops control and reserved
    characters, and limits the length while keeping the extension.
    """
    name = unicodedata.normalize("NFC", raw).replace("\\", "/").split("/")[-1]
    name = _UNSAFE_FILENAME_CHARS.sub("", name).strip().strip(".").strip()
    if len(name) > FILENAME_MAX:
        suffix = PurePath(name).suffix[:16]
        name = name[: FILENAME_MAX - len(suffix)] + suffix
    return name


def file_format(filename: str) -> FormatInfo | None:
    return FORMATS_BY_EXTENSION.get(PurePath(filename).suffix.lower())


def unsupported_file_type() -> AppError:
    return AppError(
        "unsupported_file_type",
        "This file type is not supported. Upload a PDF, Markdown (.md) or text (.txt) file.",
        status_code=415,
    )


def file_too_large(max_bytes: int) -> AppError:
    return AppError(
        "file_too_large",
        f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.",
        status_code=413,
        details={"max_bytes": max_bytes},
    )


async def receive_file(
    content_type: str,
    content_length: int | None,
    body: AsyncIterator[bytes],
    storage: DocumentStorage,
    max_bytes: int,
) -> ReceivedFile:
    """Stream the file part into storage's incoming folder. The caller owns the result's
    `incoming` file and must store or discard it."""
    media_type, options = parse_options_header(content_type.encode("latin-1", "replace"))
    boundary = options.get(b"boundary")
    if media_type != b"multipart/form-data" or not boundary:
        raise AppError("invalid_upload", "Send the file as multipart/form-data.", status_code=415)
    if content_length is not None and content_length > max_bytes + _FORM_OVERHEAD_BYTES:
        raise file_too_large(max_bytes)

    receiver = _Receiver(storage, max_bytes)
    parser = MultipartParser(boundary, receiver.callbacks())
    try:
        async for data in body:
            parser.write(data)
        parser.finalize()
    except FileTooLargeError:
        receiver.discard()
        raise file_too_large(max_bytes) from None
    except AppError:
        receiver.discard()
        raise
    except Exception as exc:
        receiver.discard()
        raise AppError("invalid_upload", "The upload is malformed.", status_code=400) from exc
    if receiver.received is None or not receiver.completed:
        receiver.discard()
        raise AppError("no_file", "The request contains no file.", status_code=400)
    return receiver.received


class _Receiver:
    def __init__(self, storage: DocumentStorage, max_bytes: int) -> None:
        self.storage = storage
        self.max_bytes = max_bytes
        self.received: ReceivedFile | None = None
        self.completed = False
        self._header_name = b""
        self._header_value = b""
        self._disposition = b""
        self._current: IncomingFile | None = None
        self._field_bytes = 0

    def callbacks(self) -> "MultipartCallbacks":
        return {
            "on_part_begin": self._part_begin,
            "on_header_field": self._header_field,
            "on_header_value": self._header_value_data,
            "on_header_end": self._header_end,
            "on_headers_finished": self._headers_finished,
            "on_part_data": self._part_data,
            "on_part_end": self._part_end,
        }

    def discard(self) -> None:
        if self.received is not None:
            self.received.incoming.discard()

    def _part_begin(self) -> None:
        self._disposition = b""
        self._current = None
        self._field_bytes = 0

    def _header_field(self, data: bytes, start: int, end: int) -> None:
        self._header_name += data[start:end]

    def _header_value_data(self, data: bytes, start: int, end: int) -> None:
        self._header_value += data[start:end]

    def _header_end(self) -> None:
        if self._header_name.lower() == b"content-disposition":
            self._disposition = self._header_value
        self._header_name = b""
        self._header_value = b""

    def _headers_finished(self) -> None:
        _, options = parse_options_header(self._disposition)
        if b"filename" not in options:
            return  # an ordinary form field
        if options.get(b"name") != b"file":
            raise AppError("invalid_upload", "Send the file in the form field 'file'.")
        if self.received is not None:
            raise AppError("too_many_files", "Upload one file per request.")
        filename = sanitize_filename(_decode(options[b"filename"]))
        if not filename:
            raise AppError("invalid_filename", "The file has no usable name.")
        info = file_format(filename)
        if info is None:
            raise unsupported_file_type()
        self._current = self.storage.incoming(self.max_bytes)
        self.received = ReceivedFile(filename, info, self._current)

    def _part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current is not None:
            self._current.write(data[start:end])
            return
        self._field_bytes += end - start
        if self._field_bytes > _FIELD_MAX_BYTES:
            raise AppError("invalid_upload", "Form fields are too large.")

    def _part_end(self) -> None:
        if self._current is not None:
            self._current.close()
            self.completed = True
            self._current = None


def _decode(value: bytes) -> str:
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return value.decode("latin-1")
