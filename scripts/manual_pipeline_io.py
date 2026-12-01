"""Directory durability checkpoints for the translation pipeline."""
from pathlib import Path
import os


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def durable_mkdir(path):
    path = Path(path)
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    # A previous mkdir may have succeeded before its durability barrier failed.
    # Re-establish the existing anchor's entry before relying on it on retry.
    sync_directory(current)
    sync_directory(current.parent)
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        sync_directory(directory)
        sync_directory(directory.parent)


def durable_json(path, value):
    from scripts.docling_manual import atomic_json
    path = Path(path)
    if not path.parent.is_dir():
        raise ValueError('Durable JSON parent does not exist')
    atomic_json(path, value)
    sync_directory(path.parent)


def sync_tree_directories(path):
    def failed(error):
        raise error
    for directory, _, _ in os.walk(path, topdown=False, followlinks=False, onerror=failed):
        sync_directory(directory)
