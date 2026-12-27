#!/usr/bin/python3
"""
atspi_bridge.py - Semantic Desktop Control Bridge (AT-SPI2)
===========================================================
Runs under the SYSTEM python (which has pyatspi + PyGObject), not the venv.

Reads one JSON request from stdin and writes one JSON response to stdout.
This lets the voice agent inspect and control any accessibility-enabled
application (Firefox, Files, Terminal, VS Code, LibreOffice, ...) without
needing root, uinput, or X11.

Supported ops
-------------
  apps                     -> running applications
  windows                  -> visible top-level windows
  focused                  -> currently focused accessible
  find     {name, app, role} -> locate a single element
  click    {name, app, role} -> invoke element action (or return coordinates)
  set_text {name, app, text} -> set text / focus field for clipboard paste
  get_text {name, app, role} -> read element text
  activate_app {name}      -> raise/focus an application window
  activate_window {name}   -> raise/focus a matching window title

All responses: {"ok": bool, ...}
"""

import json
import re
import sys

try:
    import pyatspi
except Exception as exc:  # pragma: no cover - environment probe
    print(json.dumps({"ok": False, "error": f"pyatspi unavailable: {exc}"}))
    sys.exit(0)


MAX_NODES = 12000
MAX_DEPTH = 14


def _norm(value):
    if not value:
        return ""
    value = re.sub(r"[_&]", "", str(value))
    return re.sub(r"\s+", " ", value).strip().lower()


def _desktop():
    return pyatspi.Registry.getDesktop(0)


def _is_showing(node):
    try:
        return node.getState().contains(pyatspi.STATE_SHOWING)
    except Exception:
        return True


def _is_sensitive(node):
    try:
        return node.getState().contains(pyatspi.STATE_SENSITIVE)
    except Exception:
        return True


def _role(node):
    try:
        return (node.getRoleName() or "").lower()
    except Exception:
        return ""


def _extents(node):
    try:
        ext = node.queryComponent().getExtents(pyatspi.DESKTOP_COORDS)
        return [int(ext.x), int(ext.y), int(ext.width), int(ext.height)]
    except Exception:
        return [0, 0, 0, 0]


def _walk(app_filter=None, role_filter=None, max_nodes=MAX_NODES, max_depth=MAX_DEPTH):
    """Yields (node, app_name, depth) for visible elements."""
    want_app = _norm(app_filter)
    want_role = _norm(role_filter)
    desktop = _desktop()
    stack = []
    for app in desktop:
        try:
            app_name = app.name or ""
        except Exception:
            app_name = ""
        # App names are reliable at the top level; skip unrelated subtrees
        # instead of walking every running application.
        if want_app and want_app not in _norm(app_name):
            continue
        stack.append((app, app_name, 0))

    seen = 0
    while stack and seen < max_nodes:
        node, app_name, depth = stack.pop()
        seen += 1
        if depth > max_depth:
            continue
        try:
            role = _role(node)
            if not want_role or want_role in role:
                if _is_showing(node):
                    yield node, app_name, depth
        except Exception:
            pass

        if depth >= max_depth:
            continue
        try:
            count = node.childCount
        except Exception:
            count = 0
        if count <= 0:
            continue
        # Push in reverse so traversal stays left-to-right / top-to-bottom.
        for index in range(count - 1, -1, -1):
            try:
                child = node.getChildAtIndex(index)
            except Exception:
                continue
            if child is not None:
                stack.append((child, app_name, depth + 1))


def _match_score(node, query):
    name = _norm(getattr(node, "name", ""))
    description = _norm(getattr(node, "description", ""))
    if not query:
        # No query: a generic focusable element.
        return 1
    if not name and not description:
        return 0
    q = _norm(query)
    if name == q:
        return 100
    if name.startswith(q):
        return 85
    if q in name:
        return 70
    if name and name in q:
        return 55
    if all(token in name for token in q.split() if token):
        return 45
    if q in description:
        return 30
    return 0


def _find_node(name=None, app=None, role=None):
    best = None
    best_score = 0
    container_roles = {"frame", "window", "dialog", "application", "desktop frame"}
    for node, app_name, depth in _walk(app_filter=app, role_filter=role):
        if app and _norm(app) not in _norm(app_name):
            continue
        # Window frames are handled by activate_window/close_app, not by
        # generic element lookup (their names would shadow real controls).
        if not role and _role(node) in container_roles:
            continue
        score = _match_score(node, name)
        if score <= 0:
            continue
        # Prefer sensitive + actionable elements, shallower nodes.
        if _is_sensitive(node):
            score += 3
        score -= depth * 0.05
        if score > best_score:
            best_score = score
            best = (node, app_name)
            if score >= 100:
                break
    return best


def _node_info(node, app_name):
    x, y, w, h = _extents(node)
    actions = []
    try:
        action = node.queryAction()
        actions = [action.getName(i) or "" for i in range(action.nActions)]
    except Exception:
        pass
    try:
        text = node.queryText().getText(0, -1)
    except Exception:
        text = ""
    return {
        "app": app_name,
        "name": getattr(node, "name", "") or "",
        "role": _role(node),
        "description": getattr(node, "description", "") or "",
        "extents": [x, y, w, h],
        "center": [x + w // 2, y + h // 2],
        "actions": [a for a in actions if a],
        "text": (text or "")[:500],
        "enabled": _is_sensitive(node),
    }


def _invoke(node):
    try:
        action = node.queryAction()
        names = [(action.getName(i) or "").lower() for i in range(action.nActions)]
    except Exception:
        names = []
        action = None

    if action and names:
        for preferred in ("click", "activate", "press", "open", "toggle", "select"):
            for index, action_name in enumerate(names):
                if preferred in action_name:
                    try:
                        action.doAction(index)
                        return {"ok": True, "method": f"action:{names[index] or index}"}
                    except Exception:
                        pass
        try:
            action.doAction(0)
            return {"ok": True, "method": "action:default"}
        except Exception:
            pass

    x, y, w, h = _extents(node)
    safe_roles = {
        "button", "toggle button", "push button", "link", "menu item",
        "check box", "check menu item", "radio button", "radio menu item",
        "page tab", "tab", "list item", "tree item", "table cell", "icon",
        "entry", "text", "label",
    }
    if w > 0 and h > 0 and _role(node) in safe_roles:
        return {
            "ok": True,
            "method": "coordinates",
            "fallback_click": [x + w // 2, y + h // 2],
        }
    return {"ok": False, "error": f"'{getattr(node, 'name', '')}' has no click action"}


def _focus(node):
    try:
        node.queryComponent().grabFocus()
        return True
    except Exception:
        pass
    try:
        action = node.queryAction()
        for index in range(action.nActions):
            if "focus" in (action.getName(index) or "").lower():
                action.doAction(index)
                return True
    except Exception:
        pass
    return False


def op_apps(_):
    apps = []
    for app in _desktop():
        try:
            names = []
            for child in app:
                try:
                    role = _role(child)
                    if role in ("frame", "dialog", "window"):
                        names.append(child.name or "")
                except Exception:
                    continue
            apps.append({"name": app.name or "", "windows": names[:8]})
        except Exception:
            continue
    return {"ok": True, "apps": apps}


def op_windows(_):
    windows = []
    focused_name = ""
    try:
        focus = pyatspi.Registry.getFocus()
        if focus is not None:
            focused_name = focus.name or ""
    except Exception:
        focus = None

    for node, app_name, depth in _walk(max_depth=4):
        if depth > 4:
            continue
        role = _role(node)
        if role not in ("frame", "dialog", "window", "alert"):
            continue
        info = _node_info(node, app_name)
        try:
            info["active"] = bool(node.getState().contains(pyatspi.STATE_ACTIVE))
        except Exception:
            info["active"] = False
        if focused_name and info["name"] == focused_name:
            info["focused"] = True
        windows.append(info)
    # De-duplicate by app + name
    unique = []
    seen = set()
    for item in windows:
        key = (item["app"], item["name"])
        if key in seen or (not item["name"] and item["role"] != "dialog"):
            continue
        seen.add(key)
        unique.append(item)
    return {"ok": True, "windows": unique[:40]}


def op_focused(_):
    try:
        focus = pyatspi.Registry.getFocus()
    except Exception:
        focus = None
    if focus is None:
        return {"ok": False, "error": "no focused accessible"}
    app_name = ""
    try:
        app_name = focus.getApplication().name or ""
    except Exception:
        pass
    return {"ok": True, "element": _node_info(focus, app_name)}


def op_find(request):
    found = _find_node(request.get("name"), request.get("app"), request.get("role"))
    if not found:
        return {"ok": False, "error": "element not found"}
    node, app_name = found
    return {"ok": True, "element": _node_info(node, app_name)}


def op_click(request):
    found = _find_node(request.get("name"), request.get("app"), request.get("role"))
    if not found:
        return {"ok": False, "error": "element not found"}
    node, app_name = found
    _focus(node)
    result = _invoke(node)
    result["element"] = _node_info(node, app_name)
    return result


def op_set_text(request):
    text = request.get("text", "")
    found = _find_node(request.get("name"), request.get("app"), request.get("role"))
    if not found:
        # Fall back to the focused element.
        try:
            node = pyatspi.Registry.getFocus()
            app_name = node.getApplication().name or ""
            found = (node, app_name)
        except Exception:
            return {"ok": False, "error": "text field not found"}

    node, app_name = found
    info = _node_info(node, app_name)
    _focus(node)
    try:
        editable = node.queryEditableText()
        editable.setTextContents(text)
        return {"ok": True, "method": "editable_text", "element": info}
    except Exception:
        pass
    # Caller can paste into the focused control via the clipboard.
    return {"ok": True, "method": "paste", "element": info}


def op_get_text(request):
    found = _find_node(request.get("name"), request.get("app"), request.get("role"))
    if not found:
        return {"ok": False, "error": "element not found"}
    node, app_name = found
    return {"ok": True, "element": _node_info(node, app_name)}


def _activate(node):
    try:
        action = node.queryAction()
        for index in range(action.nActions):
            if "activate" in (action.getName(index) or "").lower():
                action.doAction(index)
                return True
    except Exception:
        pass
    return _focus(node)


def op_activate_app(request):
    name = request.get("name", "")
    candidates = []
    for node, app_name, depth in _walk(app_filter=name):
        if _norm(name) not in _norm(app_name):
            continue
        if depth <= 4 and _role(node) in ("frame", "dialog", "window", "application"):
            candidates.append(node)
    for node in candidates:
        if _activate(node):
            return {"ok": True, "activated": getattr(node, "name", "")}
    return {"ok": False, "error": f"could not activate app '{name}'"}


def op_activate_window(request):
    name = request.get("name", "")
    query = _norm(name)
    candidates = []
    for node, app_name, depth in _walk(app_filter=request.get("app")):
        if depth > 4 or _role(node) not in ("frame", "dialog", "window"):
            continue
        if query and query not in _norm(node.name) and query not in _norm(app_name):
            continue
        candidates.append(node)
    for node in candidates:
        if _activate(node):
            return {"ok": True, "activated": getattr(node, "name", "")}
    return {"ok": False, "error": f"could not activate window '{name}'"}


def op_close_window(request):
    name = request.get("name", "")
    query = _norm(name)
    app_filter = request.get("app")
    for node, app_name, depth in _walk(app_filter=app_filter):
        if depth > 4 or _role(node) not in ("frame", "dialog", "window"):
            continue
        if query and query not in _norm(node.name) and query not in _norm(app_name):
            continue
        try:
            action = node.queryAction()
            for index in range(action.nActions):
                action_name = (action.getName(index) or "").lower()
                if "close" in action_name:
                    action.doAction(index)
                    return {"ok": True, "closed": getattr(node, "name", ""), "method": action_name}
        except Exception:
            continue
    return {"ok": False, "error": f"could not close window '{name}'"}


OPS = {
    "apps": op_apps,
    "windows": op_windows,
    "focused": op_focused,
    "find": op_find,
    "click": op_click,
    "set_text": op_set_text,
    "get_text": op_get_text,
    "activate_app": op_activate_app,
    "activate_window": op_activate_window,
    "close_window": op_close_window,
}


def _handle(raw):
    try:
        request = json.loads(raw or "{}")
        op = request.get("op", "apps")
        handler = OPS.get(op)
        if not handler:
            return json.dumps({"ok": False, "error": f"unknown op '{op}'"}, ensure_ascii=False, default=str)
        result = handler(request)
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as exc:
        return json.dumps({"ok": False, "error": f"atspi bridge error: {exc}"}, ensure_ascii=False, default=str)


def main():
    # Persistent mode: one JSON request per line, keeps pyatspi warm so
    # element lookups take milliseconds instead of restarting Python each time.
    if "--server" in sys.argv[1:]:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            if line in ("quit", "exit"):
                break
            print(_handle(line), flush=True)
        return
    print(_handle(sys.stdin.read().strip() or "{}"))


if __name__ == "__main__":
    main()
