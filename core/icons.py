#!/usr/bin/env python3
from __future__ import annotations
"""
core.icons - Kora and FreeDesktop Icon Manager
==============================================
Provides high-performance, cached resolution of vector SVGs and PNG assets:
- MIME-type SVG icons mapped by file extension (.py, .js, .json, .md, etc.)
- Specific filenames (Dockerfile, .gitignore, package.json, requirements.txt)
- Directory icons (src, lib, tests, .git, docs, assets)
- Application logo and official MadCoder branding
- Fallback symbolic GTK4 icons
"""

import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, Tuple

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gio, Gtk
    HAS_GTK = True
except (ImportError, ModuleNotFoundError, ValueError):
    HAS_GTK = False
    Gtk = None
    Gdk = None
    Gio = None

from core.config import BASE_DIR, ASSETS_DIR, LOGO_PATH


class KoraIconManager:
    """Central Icon Theme Manager with LRU caching for blazing-fast rendering."""
    THEME_PATH = next(
        (
            p for p in (
                Path.home() / ".icons" / "kora",
                Path.home() / ".local" / "share" / "icons" / "kora",
                Path("/usr/share/icons/kora"),
            )
            if p.exists()
        ),
        Path.home() / ".icons" / "kora",
    )

    # Extension to mimetype SVG path mapping
    FILE_EXTENSION_MAP = {
        # Python
        ".py": "mimetypes/scalable/text-x-python.svg",
        ".pyw": "mimetypes/scalable/text-x-python.svg",
        ".pyx": "mimetypes/scalable/text-x-python.svg",
        ".ipynb": "mimetypes/scalable/application-x-ipynb+json.svg",

        # JavaScript / TypeScript / Web
        ".js": "mimetypes/scalable/text-x-javascript.svg",
        ".mjs": "mimetypes/scalable/text-x-javascript.svg",
        ".cjs": "mimetypes/scalable/text-x-javascript.svg",
        ".ts": "mimetypes/scalable/text-x-typescript.svg",
        ".mts": "mimetypes/scalable/text-x-typescript.svg",
        ".cts": "mimetypes/scalable/text-x-typescript.svg",
        ".jsx": "mimetypes/scalable/text-x-jsx.svg",
        ".tsx": "mimetypes/scalable/text-x-tsx.svg",
        ".html": "mimetypes/scalable/text-html.svg",
        ".htm": "mimetypes/scalable/text-html.svg",
        ".css": "mimetypes/scalable/text-css.svg",
        ".scss": "mimetypes/scalable/text-x-scss.svg",
        ".sass": "mimetypes/scalable/text-x-sass.svg",
        ".less": "mimetypes/scalable/text-less.svg",

        # Data & Config
        ".json": "mimetypes/scalable/application-json.svg",
        ".json5": "mimetypes/scalable/application-json.svg",
        ".jsonc": "mimetypes/scalable/application-json.svg",
        ".yaml": "mimetypes/scalable/application-yaml.svg",
        ".yml": "mimetypes/scalable/application-yaml.svg",
        ".toml": "mimetypes/scalable/application-toml.svg",
        ".xml": "mimetypes/scalable/text-xml.svg",
        ".sql": "mimetypes/scalable/text-x-sql.svg",
        ".sqlite": "mimetypes/scalable/text-x-sql.svg",
        ".sqlite3": "mimetypes/scalable/text-x-sql.svg",
        ".db": "mimetypes/scalable/application-database.svg",

        # Shell & Scripts
        ".sh": "mimetypes/scalable/text-x-script.svg",
        ".bash": "mimetypes/scalable/text-x-script.svg",
        ".zsh": "mimetypes/scalable/text-x-script.svg",
        ".fish": "mimetypes/scalable/text-x-script.svg",
        ".bat": "mimetypes/scalable/text-x-script.svg",
        ".cmd": "mimetypes/scalable/text-x-script.svg",

        # Systems & Compiled Languages
        ".rs": "mimetypes/scalable/text-x-rust.svg",
        ".go": "mimetypes/scalable/text-x-go.svg",
        ".c": "mimetypes/scalable/text-x-csrc.svg",
        ".h": "mimetypes/scalable/text-x-chdr.svg",
        ".cpp": "mimetypes/scalable/text-x-cpp.svg",
        ".cc": "mimetypes/scalable/text-x-cpp.svg",
        ".cxx": "mimetypes/scalable/text-x-cpp.svg",
        ".hpp": "mimetypes/scalable/text-x-chdr.svg",
        ".java": "mimetypes/scalable/text-x-java-source.svg",
        ".php": "mimetypes/scalable/text-x-php.svg",
        ".rb": "mimetypes/scalable/text-x-ruby.svg",

        # Documentation & Text
        ".md": "mimetypes/scalable/text-markdown.svg",
        ".markdown": "mimetypes/scalable/text-markdown.svg",
        ".rst": "mimetypes/scalable/text-markdown.svg",
        ".txt": "mimetypes/scalable/txt.svg",
        ".pdf": "mimetypes/scalable/application-pdf.svg",
        ".log": "mimetypes/scalable/text-x-log.svg",
        ".diff": "mimetypes/scalable/text-x-diff.svg",
        ".patch": "mimetypes/scalable/text-x-patch.svg",

        # Images & Media
        ".svg": "mimetypes/scalable/image-svg+xml.svg",
        ".png": "mimetypes/scalable/image-x-generic.svg",
        ".jpg": "mimetypes/scalable/image-x-generic.svg",
        ".jpeg": "mimetypes/scalable/image-x-generic.svg",
        ".gif": "mimetypes/scalable/image-x-generic.svg",
        ".webp": "mimetypes/scalable/image-x-generic.svg",
        ".ico": "mimetypes/scalable/image-x-generic.svg",
        ".mp3": "mimetypes/scalable/audio-x-flac.svg",
        ".wav": "mimetypes/scalable/audio-x-flac.svg",
        ".mp4": "mimetypes/scalable/video-x-generic.svg",
        ".mkv": "mimetypes/scalable/video-x-generic.svg",

        # Archives
        ".zip": "mimetypes/scalable/application-archive.svg",
        ".tar": "mimetypes/scalable/application-archive.svg",
        ".gz": "mimetypes/scalable/application-archive.svg",
        ".xz": "mimetypes/scalable/application-archive.svg",
        ".bz2": "mimetypes/scalable/application-archive.svg",
        ".7z": "mimetypes/scalable/application-archive.svg",
    }

    # Special exact filenames
    EXACT_FILE_MAP = {
        "dockerfile": "mimetypes/scalable/text-dockerfile.svg",
        "docker-compose.yml": "mimetypes/scalable/text-dockerfile.svg",
        "docker-compose.yaml": "mimetypes/scalable/text-dockerfile.svg",
        ".gitignore": "places/scalable/folder-git.svg",
        ".gitattributes": "places/scalable/folder-git.svg",
        ".gitmodules": "places/scalable/folder-git.svg",
        "package.json": "mimetypes/scalable/application-json.svg",
        "package-lock.json": "mimetypes/scalable/application-json.svg",
        "requirements.txt": "mimetypes/scalable/text-x-python.svg",
        "pyproject.toml": "mimetypes/scalable/text-x-python.svg",
        "readme.md": "mimetypes/scalable/text-x-readme.svg",
        "readme": "mimetypes/scalable/text-x-readme.svg",
        "license": "mimetypes/scalable/text-x-copying.svg",
        "copying": "mimetypes/scalable/text-x-copying.svg",
    }

    # Special directory names
    FOLDER_MAP = {
        ".git": "places/scalable/folder-git.svg",
        ".github": "places/scalable/folder-github.svg",
        "src": "places/scalable/folder-development.svg",
        "source": "places/scalable/folder-development.svg",
        "lib": "places/scalable/folder-development.svg",
        "core": "places/scalable/folder-development.svg",
        "app": "places/scalable/folder-development.svg",
        "pkg": "places/scalable/folder-development.svg",
        "packages": "places/scalable/folder-development.svg",
        "docs": "places/scalable/folder-documents.svg",
        "doc": "places/scalable/folder-documents.svg",
        "guide": "places/scalable/folder-documents.svg",
        "manual": "places/scalable/folder-documents.svg",
        "test": "places/scalable/folder-script.svg",
        "tests": "places/scalable/folder-script.svg",
        "spec": "places/scalable/folder-script.svg",
        "specs": "places/scalable/folder-script.svg",
        "__tests__": "places/scalable/folder-script.svg",
        "scripts": "places/scalable/folder-script.svg",
        "bin": "places/scalable/folder-script.svg",
        "tools": "places/scalable/folder-script.svg",
        "assets": "places/scalable/folder-image.svg",
        "static": "places/scalable/folder-image.svg",
        "public": "places/scalable/folder-image.svg",
        "images": "places/scalable/folder-image.svg",
        "img": "places/scalable/folder-image.svg",
        "media": "places/scalable/folder-image.svg",
        "dist": "places/scalable/folder-download.svg",
        "build": "places/scalable/folder-download.svg",
        "out": "places/scalable/folder-download.svg",
        "target": "places/scalable/folder-download.svg",
        "data": "places/scalable/folder-system.svg",
        "db": "places/scalable/folder-system.svg",
        "database": "places/scalable/folder-system.svg",
        "migrations": "places/scalable/folder-system.svg",
        "workspace": "places/scalable/folder-development.svg",
    }

    _initialized = False

    @classmethod
    def init_theme(cls):
        """Registers kora icon search paths with GTK display icon theme."""
        if not HAS_GTK or cls._initialized:
            return
        cls._initialized = True
        try:
            display = Gdk.Display.get_default() or Gdk.DisplayManager.get().get_default_display()
            if display:
                theme = Gtk.IconTheme.get_for_display(display)
                if theme:
                    if ASSETS_DIR.is_dir():
                        theme.add_search_path(str(ASSETS_DIR))
                    hicolor_dir = os.path.expanduser("~/.local/share/icons/hicolor")
                    if os.path.isdir(hicolor_dir):
                        theme.add_search_path(hicolor_dir)
                    for sub in [
                        "",
                        "mimetypes/scalable",
                        "places/scalable",
                        "apps/scalable",
                        "actions/16",
                        "actions/symbolic",
                        "status/scalable",
                    ]:
                        p = str(cls.THEME_PATH / sub) if sub else str(cls.THEME_PATH)
                        if os.path.isdir(p):
                            theme.add_search_path(p)
        except Exception as e:
            print(f"[KoraIconManager] Error registering search paths: {e}", file=sys.stderr)

    @classmethod
    @lru_cache(maxsize=512)
    def get_file_icon_path(cls, filename: str) -> str:
        """Returns the absolute SVG path for a given file name or path (cached)."""
        base = os.path.basename(filename).lower()
        ext = os.path.splitext(base)[1].lower()

        if base in cls.EXACT_FILE_MAP:
            p = cls.THEME_PATH / cls.EXACT_FILE_MAP[base]
            if p.exists():
                return str(p)

        if ext in cls.FILE_EXTENSION_MAP:
            p = cls.THEME_PATH / cls.FILE_EXTENSION_MAP[ext]
            if p.exists():
                return str(p)

        fallback = cls.THEME_PATH / "mimetypes/scalable/text-x-generic.svg"
        if fallback.exists():
            return str(fallback)
        return ""

    @classmethod
    @lru_cache(maxsize=256)
    def get_folder_icon_path(cls, folder_name: str, is_open: bool = False) -> str:
        """Returns the absolute SVG path for a given folder name or state (cached)."""
        base = os.path.basename(folder_name).lower()
        if base in cls.FOLDER_MAP:
            p = cls.THEME_PATH / cls.FOLDER_MAP[base]
            if p.exists():
                return str(p)

        rel = "places/scalable/folder-open.svg" if is_open else "places/scalable/folder.svg"
        p = cls.THEME_PATH / rel
        if p.exists():
            return str(p)
        return ""

    @classmethod
    @lru_cache(maxsize=1)
    def get_robot_icon_path(cls) -> str:
        for rel in ["apps/scalable/org.gnome.Robots.svg", "apps/scalable/gnome-robots.svg"]:
            p = cls.THEME_PATH / rel
            if p.exists():
                return str(p)
        return ""

    @classmethod
    @lru_cache(maxsize=1)
    def get_chat_icon_path(cls) -> str:
        p = cls.THEME_PATH / "actions/16/view-conversation-balloon.svg"
        if p.exists():
            return str(p)
        p2 = cls.THEME_PATH / "actions/symbolic/chat-message-new-symbolic.svg"
        if p2.exists():
            return str(p2)
        return ""

    @classmethod
    @lru_cache(maxsize=1)
    def get_history_icon_path(cls) -> str:
        for rel in ["actions/16/view-history.svg", "actions/16/history.svg"]:
            p = cls.THEME_PATH / rel
            if p.exists():
                return str(p)
        return ""

    @classmethod
    @lru_cache(maxsize=1)
    def get_terminal_icon_path(cls) -> str:
        p = cls.THEME_PATH / "apps/scalable/utilities-terminal.svg"
        if p.exists():
            return str(p)
        return ""

    @classmethod
    @lru_cache(maxsize=32)
    def get_action_icon_path(cls, action_name: str) -> str:
        rel = f"actions/16/{action_name}.svg"
        p = cls.THEME_PATH / rel
        if p.exists():
            return str(p)
        return ""

    @classmethod
    @lru_cache(maxsize=1)
    def get_telegram_icon_path(cls) -> str:
        for rel in ["apps/scalable/telegram.svg", "apps/scalable/org.telegram.desktop.svg"]:
            p = cls.THEME_PATH / rel
            if p.exists():
                return str(p)
        return ""

    @classmethod
    @lru_cache(maxsize=1)
    def get_software_logo_path(cls) -> str:
        """Returns the absolute PNG path for the application logo."""
        if LOGO_PATH.exists():
            return str(LOGO_PATH)
        kora_path = cls.THEME_PATH / "apps/scalable/io.github.antigravity.SystemChatAgent.png"
        if kora_path.exists():
            return str(kora_path)
        hicolor_path = Path.home() / ".local/share/icons/hicolor/512x512/apps/io.github.antigravity.SystemChatAgent.png"
        if hicolor_path.exists():
            return str(hicolor_path)
        return ""

    # Gtk.Image Factory Methods
    @classmethod
    def get_software_logo_image(cls, pixel_size: int = 24):
        if not HAS_GTK:
            return None
        path = cls.get_software_logo_path()
        if path and os.path.exists(path):
            img = Gtk.Image.new_from_file(path)
        else:
            img = Gtk.Image.new_from_icon_name("io.github.antigravity.SystemChatAgent")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_file_icon_image(cls, filename: str, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_file_icon_path(filename)
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name("text-x-generic-symbolic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_folder_icon_image(cls, folder_name: str, is_open: bool = False, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_folder_icon_path(folder_name, is_open)
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            fallback = "folder-open-symbolic" if is_open else "folder-symbolic"
            img = Gtk.Image.new_from_icon_name(fallback)
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_telegram_icon_image(cls, pixel_size: int = 15):
        if not HAS_GTK:
            return None
        svg_path = cls.get_telegram_icon_path()
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name("send-to-symbolic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_robot_icon_image(cls, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_robot_icon_path()
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name("system-run-symbolic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_chat_icon_image(cls, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_chat_icon_path()
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name("chat-bubble-symbolic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_history_icon_image(cls, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_history_icon_path()
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name("document-open-recent-symbolic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_terminal_icon_image(cls, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_terminal_icon_path()
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name("utilities-terminal-symbolic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_action_icon_image(cls, action_name: str, pixel_size: int = 16):
        if not HAS_GTK:
            return None
        svg_path = cls.get_action_icon_path(action_name)
        if svg_path and os.path.exists(svg_path):
            img = Gtk.Image.new_from_file(svg_path)
        else:
            img = Gtk.Image.new_from_icon_name(f"{action_name}-symbolic")
        img.set_pixel_size(pixel_size)
        return img


class SystemIconManager:
    """Standard System & FreeDesktop Icon Manager using Gio and GTK standard themes.
    Resolves native theme symbolic icons (`*-symbolic`) so icons automatically tint
    to match the application's dark/light software theme rather than rendering
    full-color raster-style theme illustrations.
    """
    ROBOT_EMOJI = "AI"
    _initialized = False
    _symbolic_cache: Dict[Tuple[Tuple[str, ...], str], str] = {}

    EXACT_FILE_SYMBOLIC_MAP: Dict[str, Tuple[str, ...]] = {
        "dockerfile": ("package-x-generic-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "docker-compose.yml": ("package-x-generic-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "docker-compose.yaml": ("package-x-generic-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".gitignore": ("emblem-system-symbolic", "document-properties-symbolic", "text-x-generic-symbolic"),
        ".gitattributes": ("emblem-system-symbolic", "document-properties-symbolic", "text-x-generic-symbolic"),
        ".gitmodules": ("emblem-system-symbolic", "document-properties-symbolic", "text-x-generic-symbolic"),
        "package.json": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "package-lock.json": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "pyproject.toml": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "requirements.txt": ("document-properties-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        "cargo.toml": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "go.mod": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        "makefile": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        "cmakelists.txt": ("utilities-terminal-symbolic", "document-properties-symbolic", "text-x-generic-symbolic"),
        "readme.md": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        "readme": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        "changelog.md": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        "contributing.md": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        "license": ("application-certificate-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        "copying": ("application-certificate-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
    }

    EXT_SYMBOLIC_MAP: Dict[str, Tuple[str, ...]] = {
        # Shell & scripts
        ".sh": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".bash": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".zsh": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".fish": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".bat": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".cmd": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".ps1": ("utilities-terminal-symbolic", "application-x-executable-symbolic", "text-x-generic-symbolic"),
        # Web / markup
        ".html": ("text-html-symbolic", "text-x-generic-symbolic"),
        ".htm": ("text-html-symbolic", "text-x-generic-symbolic"),
        ".xhtml": ("text-html-symbolic", "text-x-generic-symbolic"),
        ".xml": ("text-html-symbolic", "text-x-generic-symbolic"),
        # Docs & text
        ".md": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".markdown": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".rst": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".txt": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".pdf": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".doc": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".docx": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".odt": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".rtf": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        ".log": ("x-office-document-symbolic", "text-x-generic-symbolic"),
        # Spreadsheets / notebooks / tabular
        ".csv": ("x-office-spreadsheet-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".tsv": ("x-office-spreadsheet-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".xls": ("x-office-spreadsheet-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".xlsx": ("x-office-spreadsheet-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".ods": ("x-office-spreadsheet-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".ipynb": ("x-office-spreadsheet-symbolic", "text-x-generic-symbolic"),
        # Presentations
        ".ppt": ("x-office-presentation-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".pptx": ("x-office-presentation-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        ".odp": ("x-office-presentation-symbolic", "x-office-document-symbolic", "text-x-generic-symbolic"),
        # Config & structured data
        ".json": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".json5": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".jsonc": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".yaml": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".yml": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".toml": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".ini": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".cfg": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".conf": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".env": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".lock": ("document-properties-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        # Databases
        ".sql": ("drive-harddisk-symbolic", "network-server-symbolic", "text-x-generic-symbolic"),
        ".sqlite": ("drive-harddisk-symbolic", "network-server-symbolic", "text-x-generic-symbolic"),
        ".sqlite3": ("drive-harddisk-symbolic", "network-server-symbolic", "text-x-generic-symbolic"),
        ".db": ("drive-harddisk-symbolic", "network-server-symbolic", "text-x-generic-symbolic"),
        # Images & vector graphics
        ".png": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".jpg": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".jpeg": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".gif": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".webp": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".ico": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".bmp": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".tiff": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        ".svg": ("image-x-generic-symbolic", "x-office-drawing-symbolic", "text-x-generic-symbolic"),
        # Audio & video
        ".mp3": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".wav": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".flac": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".ogg": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".m4a": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".aac": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".opus": ("audio-x-generic-symbolic", "text-x-generic-symbolic"),
        ".mp4": ("video-x-generic-symbolic", "text-x-generic-symbolic"),
        ".mkv": ("video-x-generic-symbolic", "text-x-generic-symbolic"),
        ".webm": ("video-x-generic-symbolic", "text-x-generic-symbolic"),
        ".mov": ("video-x-generic-symbolic", "text-x-generic-symbolic"),
        ".avi": ("video-x-generic-symbolic", "text-x-generic-symbolic"),
        # Archives & packages
        ".zip": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".tar": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".gz": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".xz": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".bz2": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".7z": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".whl": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".deb": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        ".rpm": ("package-x-generic-symbolic", "text-x-generic-symbolic"),
        # Fonts
        ".ttf": ("font-x-generic-symbolic", "text-x-generic-symbolic"),
        ".otf": ("font-x-generic-symbolic", "text-x-generic-symbolic"),
        ".woff": ("font-x-generic-symbolic", "text-x-generic-symbolic"),
        ".woff2": ("font-x-generic-symbolic", "text-x-generic-symbolic"),
        # Certificates / keys
        ".pem": ("application-certificate-symbolic", "text-x-generic-symbolic"),
        ".crt": ("application-certificate-symbolic", "text-x-generic-symbolic"),
        ".key": ("application-certificate-symbolic", "text-x-generic-symbolic"),
        ".pub": ("application-certificate-symbolic", "text-x-generic-symbolic"),
        # Executables / system units
        ".exe": ("application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".bin": ("application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".so": ("application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".dll": ("application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".service": ("application-x-executable-symbolic", "emblem-system-symbolic", "text-x-generic-symbolic"),
        ".desktop": ("application-x-executable-symbolic", "text-x-generic-symbolic"),
        ".onnx": ("application-x-executable-symbolic", "text-x-generic-symbolic"),
    }

    FOLDER_SYMBOLIC_MAP: Dict[str, Tuple[str, ...]] = {
        "documents": ("folder-documents-symbolic", "folder-symbolic"),
        "docs": ("folder-documents-symbolic", "folder-symbolic"),
        "doc": ("folder-documents-symbolic", "folder-symbolic"),
        "guide": ("folder-documents-symbolic", "folder-symbolic"),
        "manual": ("folder-documents-symbolic", "folder-symbolic"),
        "download": ("folder-download-symbolic", "folder-symbolic"),
        "downloads": ("folder-download-symbolic", "folder-symbolic"),
        "dist": ("folder-download-symbolic", "folder-symbolic"),
        "build": ("folder-download-symbolic", "folder-symbolic"),
        "out": ("folder-download-symbolic", "folder-symbolic"),
        "target": ("folder-download-symbolic", "folder-symbolic"),
        "pictures": ("folder-pictures-symbolic", "folder-symbolic"),
        "images": ("folder-pictures-symbolic", "folder-symbolic"),
        "img": ("folder-pictures-symbolic", "folder-symbolic"),
        "assets": ("folder-pictures-symbolic", "folder-symbolic"),
        "static": ("folder-pictures-symbolic", "folder-symbolic"),
        "media": ("folder-pictures-symbolic", "folder-symbolic"),
        "music": ("folder-music-symbolic", "folder-symbolic"),
        "audio": ("folder-music-symbolic", "folder-symbolic"),
        "videos": ("folder-videos-symbolic", "folder-symbolic"),
        "video": ("folder-videos-symbolic", "folder-symbolic"),
        "public": ("folder-publicshare-symbolic", "folder-symbolic"),
        "templates": ("folder-templates-symbolic", "folder-symbolic"),
    }

    @classmethod
    def init_theme(cls):
        """Registers system & application icon search paths with GTK display icon theme."""
        if not HAS_GTK or cls._initialized:
            return
        cls._initialized = True
        cls._symbolic_cache.clear()
        try:
            display = Gdk.Display.get_default() or Gdk.DisplayManager.get().get_default_display()
            if display:
                theme = Gtk.IconTheme.get_for_display(display)
                if theme:
                    if ASSETS_DIR.is_dir():
                        theme.add_search_path(str(ASSETS_DIR))
                    hicolor_dir = os.path.expanduser("~/.local/share/icons/hicolor")
                    if os.path.isdir(hicolor_dir):
                        theme.add_search_path(hicolor_dir)
        except Exception as e:
            print(f"[SystemIconManager] Error registering search paths: {e}", file=sys.stderr)

    @classmethod
    def _get_icon_theme(cls):
        if not HAS_GTK or not Gdk or not Gtk:
            return None
        try:
            display = Gdk.Display.get_default()
            if display:
                return Gtk.IconTheme.get_for_display(display)
        except Exception:
            pass
        return None

    @classmethod
    def _resolve_symbolic_icon(cls, candidates: Tuple[str, ...], fallback: str) -> str:
        """Resolves the first available symbolic icon name from the active GTK icon theme."""
        theme = cls._get_icon_theme()
        if not theme:
            return candidates[0] if candidates else fallback
        key = (candidates, fallback)
        cached = cls._symbolic_cache.get(key)
        if cached is not None:
            return cached
        chosen = fallback
        for cand in candidates:
            if theme.has_icon(cand):
                chosen = cand
                break
        cls._symbolic_cache[key] = chosen
        return chosen

    @classmethod
    def get_file_icon_name(cls, filename_or_path: str) -> str:
        """Returns a theme-aware symbolic icon name for the given filename or path."""
        base = os.path.basename(filename_or_path or "").lower()
        ext = os.path.splitext(base)[1].lower()
        if base in cls.EXACT_FILE_SYMBOLIC_MAP:
            return cls._resolve_symbolic_icon(cls.EXACT_FILE_SYMBOLIC_MAP[base], "text-x-generic-symbolic")
        if ext in cls.EXT_SYMBOLIC_MAP:
            return cls._resolve_symbolic_icon(cls.EXT_SYMBOLIC_MAP[ext], "text-x-generic-symbolic")
        return "text-x-generic-symbolic"

    @classmethod
    def get_folder_icon_name(cls, folder_name: str, is_open: bool = False) -> str:
        """Returns a theme-aware symbolic icon name for a folder name and expanded state."""
        if is_open:
            return cls._resolve_symbolic_icon(("folder-open-symbolic", "folder-symbolic"), "folder-symbolic")
        base = os.path.basename(folder_name or "").lower()
        if base in cls.FOLDER_SYMBOLIC_MAP:
            return cls._resolve_symbolic_icon(cls.FOLDER_SYMBOLIC_MAP[base], "folder-symbolic")
        return "folder-symbolic"

    @classmethod
    def get_agent_icon_name(cls) -> str:
        """Returns a theme-aware symbolic icon name for the active agent indicator."""
        return cls._resolve_symbolic_icon(
            ("system-run-symbolic", "cpu-symbolic", "emblem-system-symbolic"),
            "system-run-symbolic",
        )

    @classmethod
    @lru_cache(maxsize=512)
    def get_file_gicon(cls, filename_or_path: str):
        """Returns standard symbolic GIcon for a file path or extension."""
        if not Gio:
            return None
        icon_name = cls.get_file_icon_name(filename_or_path)
        return Gio.ThemedIcon.new(icon_name)

    @classmethod
    def get_file_icon_image(cls, filename_or_path: str, pixel_size: int = 16):
        """Returns Gtk.Image with a theme-aware symbolic icon for a file."""
        if not HAS_GTK or not Gtk:
            return None
        icon_name = cls.get_file_icon_name(filename_or_path)
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_folder_icon_image(cls, folder_name: str, is_open: bool = False, pixel_size: int = 16):
        """Returns Gtk.Image with a theme-aware symbolic folder icon."""
        if not HAS_GTK or not Gtk:
            return None
        icon_name = cls.get_folder_icon_name(folder_name, is_open=is_open)
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_agent_icon_image(cls, pixel_size: int = 16):
        """Returns Gtk.Image with a theme-aware symbolic icon for the agent indicator."""
        if not HAS_GTK or not Gtk:
            return None
        img = Gtk.Image.new_from_icon_name(cls.get_agent_icon_name())
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_action_icon_image(cls, action_name: str, pixel_size: int = 16):
        """Returns Gtk.Image with standard system symbolic action icon."""
        if not HAS_GTK or not Gtk:
            return None
        sym_name = action_name if action_name.endswith("-symbolic") else f"{action_name}-symbolic"
        chosen = cls._resolve_symbolic_icon((sym_name, action_name), sym_name)
        img = Gtk.Image.new_from_icon_name(chosen)
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_robot_emoji_label(cls, extra_css_class: str = ""):
        """Returns Gtk.Label containing the AI text badge."""
        if not HAS_GTK or not Gtk:
            return None
        lbl = Gtk.Label(label=cls.ROBOT_EMOJI)
        if extra_css_class:
            lbl.add_css_class(extra_css_class)
        return lbl

