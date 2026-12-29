#!/usr/bin/env python3
"""
core.settings - Application Preferences, Custom Font Import & Typography Configuration
======================================================================================
Manages persistent user settings, including per-part typography (font family
and font size for Terminal, Code Viewer, File Explorer, and General UI),
dynamic font file importing (.ttf, .otf, .woff, .woff2), fontconfig registration,
and favorite font persistence. Persists to .agent_settings.json.
"""

import ctypes
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
SETTINGS_FILE = BASE_DIR / ".agent_settings.json"
USER_FONTS_DIR = Path.home() / ".local/share/fonts"


def get_user_backup_settings_file() -> Path:
    """Returns persistent user-level settings backup path outside the app directory."""
    xdg_cfg = os.getenv("XDG_CONFIG_HOME", "").strip()
    cfg_root = Path(xdg_cfg) if xdg_cfg else (Path.home() / ".config")
    return cfg_root / "madcoder-agent" / "settings.json"

FONT_FAMILIES_MONO: List[str] = [
    "Fira Code",
    "JetBrains Mono",
    "Cascadia Code",
    "Source Code Pro",
    "Adwaita Mono",
    "Hack",
    "Monaspace Neon",
    "Geist Mono",
    "Liberation Mono",
    "Noto Sans Mono",
    "Cantarell Mono",
    "Monospace",
]

FONT_FAMILIES_UI: List[str] = [
    "system-ui",
    "Cantarell",
    "Adwaita Sans",
    "Roboto",
    "Segoe UI",
    "Sans-Serif",
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "typography": {
        "terminal": {
            "font_family": "Fira Code",
            "font_size": 10.0,
        },
        "code_viewer": {
            "font_family": "JetBrains Mono",
            "font_size": 9.0,
        },
        "file_explorer": {
            "font_family": "Fira Code",
            "font_size": 8.5,
        },
        "ui": {
            "font_family": "system-ui",
            "font_size": 9.5,
        },
    },
    "custom_fonts": [],  # List of {"family": str, "path": str, "filename": str}
    "workspace_layout": {
        "section_order": ["explorer", "terminal", "code_viewer"],
        "paned_pos_0": 220,
        "paned_pos_1": 620,
        "paned_ratio_0": 0.24,
        "paned_ratio_1": 0.50,
        "layout_tree": {
            "type": "split",
            "orientation": "h",
            "children": [
                "explorer",
                {
                    "type": "split",
                    "orientation": "h",
                    "children": ["terminal", "code_viewer"],
                },
            ],
        },
    },
}


def register_font_file_fontconfig(font_path: str) -> bool:
    """Registers a font file dynamically with libfontconfig so Pango immediately sees it."""
    if not os.path.exists(font_path):
        return False
    try:
        libfc = ctypes.CDLL("libfontconfig.so.1")
        libfc.FcConfigGetCurrent.restype = ctypes.c_void_p
        libfc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        libfc.FcConfigAppFontAddFile.restype = ctypes.c_int
        cfg = libfc.FcConfigGetCurrent()
        if cfg:
            res = libfc.FcConfigAppFontAddFile(cfg, font_path.encode("utf-8"))
            return res == 1
    except Exception as e:
        print(f"[FONTCONFIG] Error registering {font_path}: {e}")
    return False


def _infer_source_label(font_path: str) -> str:
    """Returns a short human-readable source directory label for a font path."""
    p = str(font_path or "")
    home = str(Path.home())
    if p.startswith(str(USER_FONTS_DIR)):
        return "Local Fonts"
    if p.startswith(os.path.join(home, ".fonts")):
        return "~/.fonts"
    if p.startswith(os.path.join(home, "Downloads")):
        return "Downloads"
    if "Documents" in p:
        return "Documents"
    return "Custom"


def extract_font_family_name(font_path: str) -> str:
    """Extracts font family name using fontTools, fc-query, or clean filename stem."""
    try:
        from fontTools.ttLib import TTFont
        tt = TTFont(font_path)
        name_record = None
        for record in tt["name"].names:
            if record.nameID == 16:  # Typographic Family name
                try:
                    name_record = record.toUnicode().strip()
                    if name_record:
                        break
                except Exception:
                    pass
            elif record.nameID == 1 and not name_record:  # Font Family name
                try:
                    name_record = record.toUnicode().strip()
                except Exception:
                    pass
        if name_record:
            return name_record
    except ImportError:
        pass
    except Exception:
        pass

    # Fallback 1: fontconfig's fc-query (fast, handles TTF/OTF/WOFF without fontTools)
    fc_query = shutil.which("fc-query")
    if fc_query and os.path.exists(font_path):
        try:
            proc = subprocess.run(
                [fc_query, "--format=%{family}\n", font_path],
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                first_line = proc.stdout.strip().splitlines()[0]
                fam = first_line.split(",")[0].strip()
                if fam:
                    return fam
        except Exception:
            pass

    # Fallback 2: cleaned file stem (e.g. FiraCode-Regular -> Fira Code)
    stem = Path(font_path).stem
    stem = re.sub(
        r"[-_](?:Regular|BoldItalic|Bold|Italic|Medium|Light|SemiBold|ExtraBold|Black|Thin|Book)$",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    stem = stem.replace("_", " ").strip()
    if " " not in stem and re.search(r"[a-z][A-Z]", stem):
        stem = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", stem)
    return stem.strip()


class SettingsManager:
    """Singleton manager for application settings, typography, and custom fonts."""

    def __init__(
        self,
        file_path: Path = SETTINGS_FILE,
        backup_file_path: Optional[Path] = None,
    ):
        self.file_path = Path(file_path)
        if backup_file_path is not None:
            self.backup_file_path: Optional[Path] = Path(backup_file_path)
        elif self.file_path == SETTINGS_FILE:
            self.backup_file_path = get_user_backup_settings_file()
        else:
            self.backup_file_path = None
        self._lock = threading.RLock()
        self._settings: Dict[str, Any] = {}
        USER_FONTS_DIR.mkdir(parents=True, exist_ok=True)
        self.load()

    @staticmethod
    def _read_settings_json(path: Optional[Path]) -> Optional[Dict[str, Any]]:
        if not path or not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as e:
            print(f"[SETTINGS] Error reading {path}: {e}")
        return None

    def _merge_loaded_dict(self, data: Dict[str, Any]) -> None:
        if "typography" in data and isinstance(data["typography"], dict):
            for part, vals in data["typography"].items():
                if part in self._settings["typography"] and isinstance(vals, dict):
                    if "font_family" in vals and str(vals["font_family"]).strip():
                        self._settings["typography"][part]["font_family"] = str(vals["font_family"])
                    if "font_size" in vals:
                        try:
                            self._settings["typography"][part]["font_size"] = float(vals["font_size"])
                        except (ValueError, TypeError):
                            pass
        if "custom_fonts" in data and isinstance(data["custom_fonts"], list):
            self._settings["custom_fonts"] = data["custom_fonts"]
        if "workspace_layout" in data and isinstance(data["workspace_layout"], dict):
            self._settings.setdefault("workspace_layout", {}).update(data["workspace_layout"])

    def load(self) -> Dict[str, Any]:
        """Loads settings from JSON file (recovering from user backup if missing/corrupt)."""
        with self._lock:
            self._settings = json.loads(json.dumps(DEFAULT_SETTINGS))
            primary_data = self._read_settings_json(self.file_path)
            backup_data = self._read_settings_json(self.backup_file_path)

            if primary_data is not None:
                self._merge_loaded_dict(primary_data)
                if self.backup_file_path and not self.backup_file_path.exists():
                    self._write_json_atomic(self.backup_file_path, self._settings)
            elif backup_data is not None:
                # Restores saved font/layout settings if app dir was replaced or freshly updated
                self._merge_loaded_dict(backup_data)
                self._write_json_atomic(self.file_path, self._settings)

            # Register all known custom font files with fontconfig
            self._register_all_custom_fonts()
            return self._settings

    def _register_all_custom_fonts(self) -> None:
        """Registers saved custom fonts immediately; runs initial discovery only if none saved."""
        saved = self._settings.get("custom_fonts", [])
        if not saved:
            self.fetch_downloaded_fonts(auto_save=True)
            return
        for cf in saved:
            if isinstance(cf, dict) and cf.get("path") and os.path.exists(cf["path"]):
                register_font_file_fontconfig(cf["path"])
                cf.setdefault("source", _infer_source_label(cf["path"]))

    def fetch_downloaded_fonts(self, auto_save: bool = True) -> List[Dict[str, str]]:
        """
        Scans downloaded font directories on disk:
        ~/.local/share/fonts, ~/.fonts, ~/Documents/Fonts, and ~/Downloads.
        Dynamically registers every font with fontconfig and updates custom_fonts.
        """
        search_dirs = [
            USER_FONTS_DIR,
            Path.home() / ".fonts",
            Path.home() / "Documents/Fonts",
            Path.home() / "Downloads",
        ]

        valid_exts = ("*.ttf", "*.otf", "*.woff", "*.woff2")
        discovered: Dict[str, Dict[str, str]] = {}

        # Preserve existing entries whose files still exist on disk
        for cf in self._settings.get("custom_fonts", []):
            if isinstance(cf, dict) and cf.get("family"):
                fpath = cf.get("path", "")
                if fpath and not os.path.exists(fpath):
                    continue
                key = cf["family"].strip().lower()
                entry = dict(cf)
                entry.setdefault("source", _infer_source_label(fpath))
                discovered[key] = entry

        for d in search_dirs:
            if not d.exists():
                continue
            for ext in valid_exts:
                try:
                    for fp in d.rglob(ext):
                        if not fp.is_file():
                            continue
                        str_path = str(fp)
                        register_font_file_fontconfig(str_path)

                        fam = extract_font_family_name(str_path) or fp.stem
                        key = fam.strip().lower()
                        is_regular = any(k in fp.name.lower() for k in ("regular", "normal", "medium"))
                        is_local = str_path.startswith(str(USER_FONTS_DIR)) or str_path.startswith(str(Path.home() / ".fonts"))
                        existing = discovered.get(key)
                        should_replace = (
                            existing is None
                            or (is_regular and "regular" not in existing.get("filename", "").lower())
                            or (is_local and not str(existing.get("path", "")).startswith(str(USER_FONTS_DIR)))
                        )
                        if should_replace:
                            discovered[key] = {
                                "family": fam,
                                "path": str_path,
                                "filename": fp.name,
                                "source": _infer_source_label(str_path),
                            }
                except Exception as e:
                    print(f"[FONT FETCHER] Error scanning {d}: {e}")

        # Update custom_fonts sorted by family name
        new_list = sorted(list(discovered.values()), key=lambda x: x["family"].lower())
        with self._lock:
            self._settings["custom_fonts"] = new_list
            if auto_save:
                self.save()

        return new_list

    @staticmethod
    def _write_json_atomic(target: Path, payload: Dict[str, Any]) -> bool:
        tmp_path = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
                encoding="utf-8",
            ) as tmp:
                tmp_path = Path(tmp.name)
                json.dump(payload, tmp, indent=2)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, target)
            return True
        except Exception as e:
            print(f"[SETTINGS] Error saving {target}: {e}")
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass
            return False

    def save(self) -> bool:
        """Thread-safely and atomically saves settings to primary JSON and user-config backup."""
        with self._lock:
            snapshot = json.loads(json.dumps(self._settings))
            ok = self._write_json_atomic(self.file_path, snapshot)
            if ok and self.backup_file_path:
                self._write_json_atomic(self.backup_file_path, snapshot)
            return ok

    def get_workspace_layout(self) -> Dict[str, Any]:
        """Returns the workspace layout tree, section ordering, and paned positions."""
        with self._lock:
            default_layout = json.loads(json.dumps(DEFAULT_SETTINGS["workspace_layout"]))
            res = dict(default_layout)
            cur = self._settings.get("workspace_layout", {})
            if isinstance(cur, dict):
                res.update(cur)
            return res

    def save_workspace_layout(
        self,
        section_order: List[str],
        pos_0: Optional[int] = None,
        pos_1: Optional[int] = None,
        layout_tree: Optional[Dict[str, Any]] = None,
        ratio_0: Optional[float] = None,
        ratio_1: Optional[float] = None,
    ) -> bool:
        """Persists the workspace section order, layout tree, and divider positions."""
        with self._lock:
            layout = self._settings.setdefault("workspace_layout", {})
            if section_order:
                layout["section_order"] = list(section_order)
            if pos_0 is not None and pos_0 > 0:
                layout["paned_pos_0"] = int(pos_0)
            if pos_1 is not None and pos_1 > 0:
                layout["paned_pos_1"] = int(pos_1)
            if layout_tree is not None and isinstance(layout_tree, dict):
                layout["layout_tree"] = layout_tree
            if ratio_0 is not None and 0.05 <= float(ratio_0) <= 0.95:
                layout["paned_ratio_0"] = round(float(ratio_0), 4)
            if ratio_1 is not None and 0.05 <= float(ratio_1) <= 0.95:
                layout["paned_ratio_1"] = round(float(ratio_1), 4)
            return self.save()

    def get_all(self) -> Dict[str, Any]:
        with self._lock:
            return self._settings

    def get_typography(self, part: str) -> Dict[str, Any]:
        """Returns typography dictionary for specified part (terminal, code_viewer, file_explorer, ui)."""
        with self._lock:
            typo = self._settings.get("typography", {})
            if part in typo:
                return typo[part].copy()
            default_typo = DEFAULT_SETTINGS.get("typography", {}).get(part, {})
            return default_typo.copy()

    def set_typography(self, part: str, font_family: str, font_size: float, save: bool = False) -> None:
        """Updates typography for a specific UI section and optionally saves immediately."""
        with self._lock:
            if "typography" not in self._settings:
                self._settings["typography"] = {}
            if part not in self._settings["typography"]:
                self._settings["typography"][part] = {}
            self._settings["typography"][part]["font_family"] = str(font_family)
            self._settings["typography"][part]["font_size"] = round(float(font_size), 1)
            if save:
                self.save()

    # -----------------------------------------------------------------
    # Custom Font Management & Import
    # -----------------------------------------------------------------
    def import_font_file(
        self,
        file_path: str,
        set_as_terminal_font: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """
        Imports and links a custom downloaded font file (.ttf, .otf, .woff, .woff2):
        1. Expands user paths (~), environment variables, and relative paths.
        2. Validates font file existence and supported formats.
        3. Reads font family name from metadata via fontTools (or fallback).
        4. Copies/installs to user fonts directory (~/.local/share/fonts/).
        5. Registers font dynamically with libfontconfig.
        6. Persists font entry in custom_fonts settings.
        7. If set_as_terminal_font is True, immediately activates it for the Terminal.
        8. Applies dynamic CSS to running windows.
        Returns font entry dict or None on error.
        """
        raw_path = str(file_path or "").strip().strip("'\"")
        if not raw_path:
            return None

        clean_path = os.path.expanduser(os.path.expandvars(raw_path))
        src = Path(clean_path).resolve()

        # If it's a directory (font set)
        if src.exists() and src.is_dir():
            font_files = []
            for ext in ("*.ttf", "*.otf", "*.woff", "*.woff2"):
                font_files.extend(list(src.rglob(ext)))
            if not font_files:
                print(f"[FONT IMPORT] No font files found in directory: {file_path}")
                return None
            chosen_file = font_files[0]
            chosen_family = ""
            for ff in font_files:
                register_font_file_fontconfig(str(ff))
                fam = extract_font_family_name(str(ff))
                if not chosen_family:
                    chosen_family = fam
                    chosen_file = ff
                elif any(w in ff.name.lower() for w in ("regular", "normal", "medium")):
                    chosen_family = fam
                    chosen_file = ff
            font_entry = {
                "family": chosen_family or src.name,
                "path": str(chosen_file),
                "filename": chosen_file.name,
                "source": _infer_source_label(str(chosen_file)),
            }
            custom_fonts = self._settings.setdefault("custom_fonts", [])
            existing = next((f for f in custom_fonts if f.get("family") == font_entry["family"]), None)
            if existing:
                existing.update(font_entry)
            else:
                custom_fonts.append(font_entry)
            if set_as_terminal_font:
                current_sz = self.get_typography("terminal").get("font_size", 10.0)
                self.set_typography("terminal", font_entry["family"], current_sz)
            self.save()
            if set_as_terminal_font:
                try:
                    from ui.css import apply_typography_settings
                    apply_typography_settings(self.get_all())
                except Exception:
                    pass
            print(f"[FONT IMPORT] Successfully imported font set '{font_entry['family']}' from {src}")
            return font_entry

        # If not directly found, check common download locations
        if not src.exists() or not src.is_file():
            candidates = [
                Path.home() / "Downloads" / Path(clean_path).name,
                Path.home() / ".fonts" / Path(clean_path).name,
                USER_FONTS_DIR / Path(clean_path).name,
                Path.home() / "Documents/Fonts" / Path(clean_path).name,
            ]
            for cand in candidates:
                if cand.exists() and cand.is_file():
                    src = cand
                    break
                elif cand.exists() and cand.is_dir():
                    # Found candidate directory
                    return self.import_font_file(str(cand), set_as_terminal_font=set_as_terminal_font)

        # Check if user passed a known custom font family name directly
        for cf in self._settings.get("custom_fonts", []):
            if cf.get("family", "").lower() == clean_path.lower():
                if set_as_terminal_font:
                    current_sz = self.get_typography("terminal").get("font_size", 10.0)
                    self.set_typography("terminal", cf["family"], current_sz)
                    self.save()
                    try:
                        from ui.css import apply_typography_settings
                        apply_typography_settings(self.get_all())
                    except Exception:
                        pass
                return cf

        if not src.exists() or not src.is_file():
            print(f"[FONT IMPORT] File does not exist: {file_path}")
            return None

        # Verify extension
        valid_exts = {".ttf", ".otf", ".woff", ".woff2"}
        if src.suffix.lower() not in valid_exts:
            print(f"[FONT IMPORT] Unsupported font extension: {src.suffix}")
            return None

        USER_FONTS_DIR.mkdir(parents=True, exist_ok=True)
        dest = USER_FONTS_DIR / src.name

        try:
            if src != dest:
                shutil.copy2(src, dest)
        except Exception as e:
            print(f"[FONT IMPORT] Copy error: {e}")
            dest = src  # Fall back to using source path directly

        # Extract family name
        family_name = extract_font_family_name(str(dest))
        if not family_name:
            family_name = src.stem

        # Register both dest and src with fontconfig
        register_font_file_fontconfig(str(dest))
        if src != dest:
            register_font_file_fontconfig(str(src))

        # Update custom_fonts list
        custom_fonts = self._settings.setdefault("custom_fonts", [])
        existing = next((f for f in custom_fonts if f.get("family") == family_name), None)
        font_entry = {
            "family": family_name,
            "path": str(dest),
            "filename": dest.name,
            "source": _infer_source_label(str(dest)),
        }
        if existing:
            existing.update(font_entry)
        else:
            custom_fonts.append(font_entry)

        if set_as_terminal_font:
            current_sz = self.get_typography("terminal").get("font_size", 10.0)
            self.set_typography("terminal", family_name, current_sz)

        self.save()

        if set_as_terminal_font:
            try:
                from ui.css import apply_typography_settings
                apply_typography_settings(self.get_all())
            except Exception:
                pass

        print(f"[FONT IMPORT] Successfully imported & linked '{family_name}' from {src.name}")
        return font_entry

    def remove_custom_font(self, family: str) -> bool:
        """Removes a custom font entry from settings."""
        custom_fonts = self._settings.get("custom_fonts", [])
        before_len = len(custom_fonts)
        self._settings["custom_fonts"] = [f for f in custom_fonts if f.get("family") != family]
        if len(self._settings["custom_fonts"]) != before_len:
            self.save()
            return True
        return False

    def get_custom_fonts(self) -> List[Dict[str, str]]:
        """Returns list of imported custom font dictionaries."""
        return self._settings.get("custom_fonts", []).copy()

    def get_all_system_fonts(self) -> List[str]:
        """Returns sorted list of all font families installed on the system."""
        families = set()
        try:
            import gi
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import PangoCairo
            fm = PangoCairo.font_map_get_default()
            if fm:
                for f in fm.list_families():
                    name = f.get_name()
                    if name:
                        families.add(name)
        except Exception as e:
            print(f"[PANGO] Could not list font families: {e}")

        # Also add custom fonts
        for cf in self.get_custom_fonts():
            if cf.get("family"):
                families.add(cf["family"])

        # Also add defaults
        families.update(FONT_FAMILIES_MONO)
        families.update(FONT_FAMILIES_UI)
        return sorted(list(families))

    def search_fonts(
        self,
        query: str = "",
        include_system: bool = False,
    ) -> List[Dict[str, str]]:
        """
        Searches downloaded custom fonts (and optionally all system Pango fonts)
        by multi-token case-insensitive match on family, filename, path, or source.
        """
        tokens = [t.strip().lower() for t in (query or "").split() if t.strip()]
        results: List[Dict[str, str]] = []
        seen_families = set()

        for cf in self.get_custom_fonts():
            fam = cf.get("family", "")
            if not fam:
                continue
            haystack = " ".join([
                fam,
                cf.get("filename", ""),
                cf.get("path", ""),
                cf.get("source", _infer_source_label(cf.get("path", ""))),
            ]).lower()
            if all(tok in haystack for tok in tokens):
                entry = dict(cf)
                entry.setdefault("source", _infer_source_label(cf.get("path", "")))
                results.append(entry)
                seen_families.add(fam.lower())

        if include_system:
            for fam in self.get_all_system_fonts():
                if fam.lower() in seen_families:
                    continue
                if all(tok in fam.lower() for tok in tokens):
                    results.append({
                        "family": fam,
                        "path": "",
                        "filename": "",
                        "source": "System",
                    })
                    seen_families.add(fam.lower())

        return results

    def get_font_choices(self, is_mono: bool = True) -> List[str]:
        """
        Returns font families list for selection dropdowns:
        Active configured fonts and curated favorites appear first, followed by custom fonts.
        """
        choices: List[str] = []
        typo = self._settings.get("typography", {})
        parts = ("terminal", "code_viewer", "file_explorer") if is_mono else ("ui",)
        for p in parts:
            fam = (typo.get(p) or {}).get("font_family")
            if fam and fam not in choices:
                choices.append(fam)

        curated = FONT_FAMILIES_MONO if is_mono else FONT_FAMILIES_UI
        for f in curated:
            if f not in choices:
                choices.append(f)

        for cf in self.get_custom_fonts():
            fam = cf.get("family")
            if fam and fam not in choices:
                choices.append(fam)

        return choices

    def reset_to_defaults(self) -> Dict[str, Any]:
        """Resets typography settings back to defaults and saves."""
        self._settings["typography"] = json.loads(json.dumps(DEFAULT_SETTINGS["typography"]))
        self.save()
        return self._settings


# Global settings singleton
settings_manager = SettingsManager()
