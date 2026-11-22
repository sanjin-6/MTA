import logging
from io import StringIO

from logging.handlers import RotatingFileHandler

from backend import main


def test_logging_falls_back_to_console_when_file_is_unavailable(
    monkeypatch, tmp_path
) -> None:
    root = logging.getLogger()
    original_handlers = root.handlers[:]
    original_level = root.level
    original_file_handler = getattr(root, "_mta_file_handler", None)
    output = StringIO()
    capture_handler = logging.StreamHandler(output)

    class UnavailableFileHandler(RotatingFileHandler):
        def __init__(self, *args, **kwargs) -> None:
            raise OSError("read-only file system")

    root.handlers[:] = [capture_handler]
    if original_file_handler is not None:
        delattr(root, "_mta_file_handler")
    monkeypatch.setattr(main, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(main, "LOG_FILE", tmp_path / "logs" / "backend.log")
    monkeypatch.setattr(main, "RotatingFileHandler", UnavailableFileHandler)

    try:
        main._configure_logging()
    finally:
        root.handlers[:] = original_handlers
        root.setLevel(original_level)
        if original_file_handler is None:
            if hasattr(root, "_mta_file_handler"):
                delattr(root, "_mta_file_handler")
        else:
            setattr(root, "_mta_file_handler", original_file_handler)
        capture_handler.close()

    assert "File logging unavailable" in output.getvalue()
    assert "read-only file system" in output.getvalue()
