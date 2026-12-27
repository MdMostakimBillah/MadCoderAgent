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
    Bypasses custom themes like Kora in favor of native system symbolic & themed icons.
    """
    ROBOT_EMOJI = "AI"
    _initialized = False

    @classmethod
    def init_theme(cls):
        """Registers system & application icon search paths with GTK display icon theme."""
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
        except Exception as e:
            print(f"[SystemIconManager] Error registering search paths: {e}", file=sys.stderr)

    @classmethod
    @lru_cache(maxsize=512)
    def get_file_gicon(cls, filename_or_path: str):
        """Returns standard system GIcon for a file path or extension."""
        if not Gio:
            return None
        gicon = None
        if os.path.exists(filename_or_path):
            try:
                gfile = Gio.File.new_for_path(os.path.abspath(filename_or_path))
                info = gfile.query_info("standard::icon", Gio.FileQueryInfoFlags.NONE, None)
                gicon = info.get_icon()
            except Exception:
                gicon = None

        if not gicon:
            try:
                content_type, _ = Gio.content_type_guess(filename_or_path, None)
                if content_type:
                    gicon = Gio.content_type_get_icon(content_type)
            except Exception:
                gicon = None

        if not gicon:
            gicon = Gio.ThemedIcon.new("text-x-generic")

        return gicon

    @classmethod
    def get_file_icon_image(cls, filename_or_path: str, pixel_size: int = 16):
        """Returns Gtk.Image with the system icon for a file."""
        if not HAS_GTK or not Gtk:
            return None
        gicon = cls.get_file_gicon(filename_or_path)
        if gicon:
            img = Gtk.Image.new_from_gicon(gicon)
        else:
            img = Gtk.Image.new_from_icon_name("text-x-generic")
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_folder_icon_image(cls, folder_name: str, is_open: bool = False, pixel_size: int = 16):
        """Returns Gtk.Image with the system folder icon."""
        if not HAS_GTK or not Gtk:
            return None
        base = os.path.basename(folder_name).lower()
        special_folders = {
            "documents": "folder-documents",
            "docs": "folder-documents",
            "doc": "folder-documents",
            "guide": "folder-documents",
            "download": "folder-download",
            "downloads": "folder-download",
            "dist": "folder-download",
            "build": "folder-download",
            "pictures": "folder-pictures",
            "images": "folder-pictures",
            "img": "folder-pictures",
            "assets": "folder-pictures",
            "music": "folder-music",
            "audio": "folder-music",
            "videos": "folder-videos",
            "video": "folder-videos",
            "development": "folder-development",
            "src": "folder-development",
            "source": "folder-development",
            "pkg": "folder-development",
            "packages": "folder-development",
            "git": "folder-git",
            ".git": "folder-git",
            "public": "folder-publicshare",
            "templates": "folder-templates",
        }
        if is_open:
            candidates = ["folder-open", "folder-open-symbolic", "folder", "folder-symbolic"]
        else:
            candidates = []
            if base in special_folders:
                candidates.extend([special_folders[base], f"{special_folders[base]}-symbolic"])
            candidates.extend(["folder", "folder-symbolic"])

        display = Gdk.Display.get_default() if Gdk else None
        theme = Gtk.IconTheme.get_for_display(display) if display else None

        icon_name = "folder"
        if theme:
            for cand in candidates:
                if theme.has_icon(cand):
                    icon_name = cand
                    break
        else:
            icon_name = candidates[0]

        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(pixel_size)
        return img

    @classmethod
    def get_action_icon_image(cls, action_name: str, pixel_size: int = 16):
        """Returns Gtk.Image with standard system action icon."""
        if not HAS_GTK or not Gtk:
            return None
        display = Gdk.Display.get_default() if Gdk else None
        theme = Gtk.IconTheme.get_for_display(display) if display else None
        candidates = [action_name, f"{action_name}-symbolic"]
        chosen = action_name
        if theme:
            for cand in candidates:
                if theme.has_icon(cand):
                    chosen = cand
                    break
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

