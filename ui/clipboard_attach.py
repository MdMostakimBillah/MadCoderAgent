#!/usr/bin/env python3
"""
ui.clipboard_attach - Unified Clipboard Paste & Drop Support for Prompt Inputs
============================================================================
Enables pasting screenshots/images (Gdk.Texture / image/*), copied storage
files & documents (Gdk.FileList, text/uri-list, x-special/gnome-copied-files,
or valid file path text), and drag-and-drop onto any prompt input area.
"""

import os
import tempfile
import time
import urllib.parse
import uuid
from typing import Callable, List, Optional

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("GObject", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".svg", ".ico"}
DOC_EXTENSIONS = {".pdf", ".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx", ".odp"}

IMAGE_MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
    "image/svg+xml": ".svg",
}


def get_pasted_attachments_dir() -> str:
    """Returns a persistent temporary directory for pasted clipboard images/screenshots."""
    d = os.path.join(tempfile.gettempdir(), "madcoder_pasted")
    os.makedirs(d, exist_ok=True)
    return d


def icon_name_for_path(file_path: str) -> str:
    """Returns an appropriate symbolic icon name for an attached file or folder."""
    if os.path.isdir(file_path):
        return "folder-symbolic"
    ext = os.path.splitext(file_path)[1].lower()
    if ext in IMAGE_EXTENSIONS:
        return "image-x-generic-symbolic"
    if ext in DOC_EXTENSIONS:
        return "x-office-document-symbolic"
    return "text-x-generic-symbolic"


def save_clipboard_texture(texture: Gdk.Texture, prefix: str = "screenshot") -> Optional[str]:
    """Saves a Gdk.Texture (e.g. screenshot) to a PNG file and returns its path."""
    if texture is None:
        return None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    uid = uuid.uuid4().hex[:6]
    dest = os.path.join(get_pasted_attachments_dir(), f"{prefix}_{stamp}_{uid}.png")
    try:
        ok = texture.save_to_png(dest)
        if ok and os.path.exists(dest) and os.path.getsize(dest) > 0:
            return dest
    except Exception:
        pass
    return None


def save_clipboard_image_bytes(data: bytes, mime_type: str = "image/png", prefix: str = "pasted_image") -> Optional[str]:
    """Saves raw clipboard image bytes to a file with the matching extension."""
    if not data:
        return None
    ext = IMAGE_MIME_TO_EXT.get((mime_type or "").lower().split(";")[0].strip(), ".png")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    uid = uuid.uuid4().hex[:6]
    dest = os.path.join(get_pasted_attachments_dir(), f"{prefix}_{stamp}_{uid}{ext}")
    try:
        with open(dest, "wb") as f:
            f.write(data)
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            return dest
    except Exception:
        pass
    return None


def parse_clipboard_file_paths(raw: str) -> List[str]:
    """
    Parses copied file paths from text/uri-list, x-special/gnome-copied-files,
    or plain text paths. Returns paths ONLY if all meaningful lines resolve
    to existing files/folders on disk (so normal text is never hijacked).
    """
    if not raw:
        return []
    paths: List[str] = []
    saw_meaningful = False
    for idx, line in enumerate(raw.splitlines()):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if idx == 0 and s.lower() in ("copy", "cut"):
            continue
        saw_meaningful = True
        resolved: Optional[str] = None
        if s.startswith("file://"):
            parsed = urllib.parse.urlparse(s)
            candidate = urllib.parse.unquote(parsed.path)
            if candidate and os.path.exists(candidate):
                resolved = os.path.abspath(candidate)
        elif s.startswith("/") or s.startswith("~/"):
            candidate = os.path.expanduser(s)
            if os.path.exists(candidate):
                resolved = os.path.abspath(candidate)
        if not resolved:
            return []
        paths.append(resolved)
    return paths if (saw_meaningful and paths) else []


def _insert_text_at_entry_cursor(entry: Gtk.Entry, text: str) -> None:
    """Inserts plain text into a Gtk.Entry at cursor, replacing any active selection."""
    if not text:
        return
    clean = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    try:
        bounds = entry.get_selection_bounds()
        if isinstance(bounds, tuple) and len(bounds) == 2:
            has_sel, start, end = True, int(bounds[0]), int(bounds[1])
        elif isinstance(bounds, tuple) and len(bounds) == 3:
            has_sel, start, end = bool(bounds[0]), int(bounds[1]), int(bounds[2])
        else:
            has_sel, start, end = False, 0, 0

        if has_sel and start != end:
            lo, hi = min(start, end), max(start, end)
            entry.delete_text(lo, hi)
            pos = lo
        else:
            pos = int(entry.get_position())
        buf = entry.get_buffer()
        buf.insert_text(pos, clean, -1)
        entry.set_position(pos + len(clean))
    except Exception:
        pass


def attach_from_clipboard(
    clipboard: Optional[Gdk.Clipboard],
    on_attach: Callable[[str], None],
    fallback_text_cb: Optional[Callable[[str], None]] = None,
) -> bool:
    """
    Inspects Gdk.Clipboard formats and asynchronously attaches any copied files,
    documents, or screenshot/image textures. Returns True if clipboard handling
    was initiated, False if nothing attachable was found.
    """
    if clipboard is None:
        return False

    try:
        fmts = clipboard.get_formats()
    except Exception:
        return False

    if fmts is None:
        return False

    # 1. Native GTK4 Gdk.FileList (Nautilus, Dolphin, Thunar, Explorer)
    if hasattr(Gdk, "FileList") and fmts.contain_gtype(Gdk.FileList):
        def _on_files(cb, res):
            attached = False
            try:
                val = cb.read_value_finish(res)
                files = val.get_files() if val else []
                for gf in files:
                    p = gf.get_path() if gf else None
                    if p and os.path.exists(p):
                        on_attach(os.path.abspath(p))
                        attached = True
            except Exception:
                pass
            if not attached:
                # Fallback to URI list or texture if FileList returned empty
                _read_uri_or_image_or_text(cb, fmts, on_attach, fallback_text_cb)

        clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, _on_files)
        return True

    return _read_uri_or_image_or_text(clipboard, fmts, on_attach, fallback_text_cb)


def _matching_texture_gtype(fmts: Gdk.ContentFormats):
    """Returns Gdk.Texture or any Gdk.Texture subclass GType present in ContentFormats."""
    if not hasattr(Gdk, "Texture"):
        return None
    if fmts.contain_gtype(Gdk.Texture):
        return Gdk.Texture
    try:
        for gt in fmts.get_gtypes() or []:
            if GObject.type_is_a(gt, Gdk.Texture.__gtype__):
                return gt
    except Exception:
        pass
    return None


def _read_uri_or_image_or_text(
    clipboard: Gdk.Clipboard,
    fmts: Gdk.ContentFormats,
    on_attach: Callable[[str], None],
    fallback_text_cb: Optional[Callable[[str], None]],
) -> bool:
    # 2. URI list / GNOME copied files
    uri_mimes = [m for m in ("x-special/gnome-copied-files", "text/uri-list") if fmts.contain_mime_type(m)]
    if uri_mimes:
        def _on_uri_stream(cb, res):
            try:
                stream, _mime = cb.read_finish(res)
                if stream:
                    raw = stream.read_bytes(1024 * 1024, None).get_data().decode("utf-8", errors="replace")
                    stream.close(None)
                    paths = parse_clipboard_file_paths(raw)
                    for p in paths:
                        on_attach(p)
                    if paths:
                        return
            except Exception:
                pass
            if fallback_text_cb:
                _try_read_text(cb, on_attach, fallback_text_cb)

        clipboard.read_async(uri_mimes, GLib.PRIORITY_DEFAULT, None, _on_uri_stream)
        return True

    # 3. Screenshot / Image texture via Gdk.Texture (or subclass like Gdk.MemoryTexture)
    tex_gtype = _matching_texture_gtype(fmts)
    if tex_gtype is not None:
        def _on_texture(cb, res):
            try:
                tex = cb.read_texture_finish(res)
                saved = save_clipboard_texture(tex)
                if saved:
                    on_attach(saved)
                    return
            except Exception:
                pass
            if tex_gtype != Gdk.Texture:
                def _on_tex_val(cb2, res2):
                    try:
                        val = cb2.read_value_finish(res2)
                        saved = save_clipboard_texture(val)
                        if saved:
                            on_attach(saved)
                    except Exception:
                        pass
                cb.read_value_async(tex_gtype, GLib.PRIORITY_DEFAULT, None, _on_tex_val)

        if tex_gtype == Gdk.Texture:
            clipboard.read_texture_async(None, _on_texture)
        else:
            def _on_tex_val_direct(cb, res):
                try:
                    val = cb.read_value_finish(res)
                    saved = save_clipboard_texture(val)
                    if saved:
                        on_attach(saved)
                except Exception:
                    pass
            clipboard.read_value_async(tex_gtype, GLib.PRIORITY_DEFAULT, None, _on_tex_val_direct)
        return True

    # 4. Raw image MIME types (Wayland/X11 screenshot tools or browsers)
    img_mimes = [m for m in IMAGE_MIME_TO_EXT if fmts.contain_mime_type(m)]
    if img_mimes:
        def _on_img_stream(cb, res):
            try:
                stream, mime = cb.read_finish(res)
                if stream:
                    chunks = []
                    while True:
                        chunk = stream.read_bytes(256 * 1024, None).get_data()
                        if not chunk:
                            break
                        chunks.append(chunk)
                    stream.close(None)
                    saved = save_clipboard_image_bytes(b"".join(chunks), mime_type=mime)
                    if saved:
                        on_attach(saved)
            except Exception:
                pass

        clipboard.read_async(img_mimes, GLib.PRIORITY_DEFAULT, None, _on_img_stream)
        return True

    # 5. Plain text: check if copied text is pure local file path(s), else paste text normally
    mime_list = [m.lower() for m in (fmts.get_mime_types() or ())]
    has_text = (
        fmts.contain_gtype(GObject.TYPE_STRING)
        or fmts.contain_mime_type("text/plain")
        or fmts.contain_mime_type("text/plain;charset=utf-8")
        or any(m.startswith("text/plain") or m in ("utf8_string", "string", "text") for m in mime_list)
    )
    if has_text and fallback_text_cb:
        _try_read_text(clipboard, on_attach, fallback_text_cb)
        return True

    return False


def _try_read_text(
    clipboard: Gdk.Clipboard,
    on_attach: Callable[[str], None],
    fallback_text_cb: Callable[[str], None],
) -> None:
    def _on_text(cb, res):
        try:
            txt = cb.read_text_finish(res) or ""
        except Exception:
            txt = ""
        if not txt:
            return
        paths = parse_clipboard_file_paths(txt)
        if paths:
            for p in paths:
                on_attach(p)
        else:
            fallback_text_cb(txt)

    clipboard.read_text_async(None, _on_text)


def install_entry_paste_support(
    entry: Gtk.Entry,
    on_attach: Callable[[str], None],
    on_key_extra: Optional[Callable] = None,
) -> None:
    """
    Installs Ctrl+V / Shift+Insert and right-click Paste clipboard attachment
    support onto a Gtk.Entry (for screenshots, images, copied files/documents,
    and plain file paths), preserving normal text paste.
    """
    def _handle_clipboard_paste() -> bool:
        try:
            disp = Gdk.Display.get_default()
            cb = disp.get_clipboard() if disp else None
        except Exception:
            cb = None
        if cb is None:
            return False
        return attach_from_clipboard(
            cb,
            on_attach=on_attach,
            fallback_text_cb=lambda txt: _insert_text_at_entry_cursor(entry, txt),
        )

    # 1. CAPTURE-phase key controller intercepts Ctrl+V / Shift+Insert before Gtk.Text consumes it
    key_ctrl = Gtk.EventControllerKey.new()
    key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

    def _on_key(ctrl, keyval, keycode, state) -> bool:
        is_ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        is_shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if (is_ctrl and keyval in (Gdk.KEY_v, Gdk.KEY_V)) or (is_shift and keyval == Gdk.KEY_Insert):
            if _handle_clipboard_paste():
                return True
        if on_key_extra:
            return bool(on_key_extra(ctrl, keyval, keycode, state))
        return False

    key_ctrl.connect("key-pressed", _on_key)
    entry.add_controller(key_ctrl)

    # 2. Context-menu "Paste" on internal Gtk.Text delegate
    try:
        delegate = entry.get_delegate()
        if delegate is not None:
            def _on_delegate_paste(txt_widget):
                if _handle_clipboard_paste():
                    GObject.signal_stop_emission_by_name(txt_widget, "paste-clipboard")

            delegate.connect("paste-clipboard", _on_delegate_paste)
    except Exception:
        pass


def install_drop_target(widget: Gtk.Widget, on_attach: Callable[[str], None]) -> None:
    """Allows dropping files, documents, or images directly onto a prompt widget."""
    types = []
    if hasattr(Gdk, "FileList"):
        types.append(Gdk.FileList)
    if hasattr(Gdk, "Texture"):
        types.append(Gdk.Texture)
    types.append(GObject.TYPE_STRING)

    drop = Gtk.DropTarget.new(types[0], Gdk.DragAction.COPY)
    drop.set_gtypes(types)

    def _on_drop(_target, value, _x, _y) -> bool:
        if hasattr(Gdk, "FileList") and isinstance(value, Gdk.FileList):
            added = False
            for gf in value.get_files():
                p = gf.get_path() if gf else None
                if p and os.path.exists(p):
                    on_attach(os.path.abspath(p))
                    added = True
            return added
        if hasattr(Gdk, "Texture") and isinstance(value, Gdk.Texture):
            saved = save_clipboard_texture(value, prefix="dropped")
            if saved:
                on_attach(saved)
                return True
            return False
        if isinstance(value, str):
            paths = parse_clipboard_file_paths(value)
            for p in paths:
                on_attach(p)
            return bool(paths)
        return False

    drop.connect("drop", _on_drop)
    widget.add_controller(drop)


def build_attachment_pill(
    file_path: str,
    on_remove: Callable[[str], None],
    compact: bool = False,
) -> Gtk.Box:
    """Builds a clean attachment chip widget with file-type icon, name, and remove button."""
    pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    pill.add_css_class("file-pill")
    if compact:
        pill.add_css_class("file-pill-compact")
    pill.set_tooltip_text(file_path)

    ico = Gtk.Image.new_from_icon_name(icon_name_for_path(file_path))
    ico.set_pixel_size(12 if compact else 13)
    ico.add_css_class("file-pill-icon")
    pill.append(ico)

    lbl = Gtk.Label(label=os.path.basename(file_path))
    lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    lbl.set_max_width_chars(18 if compact else 28)
    pill.append(lbl)

    rm_btn = Gtk.Button()
    rm_btn.add_css_class("flat")
    rm_btn.set_icon_name("window-close-symbolic")
    rm_btn.set_tooltip_text("Remove attachment")
    rm_btn.connect("clicked", lambda _, path=file_path: on_remove(path))
    pill.append(rm_btn)

    return pill
