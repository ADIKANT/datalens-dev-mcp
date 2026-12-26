"""Translate a complete tab of local Markdown links into one responsive menu."""
from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlsplit

from datalens_dev_mcp.api.errors import InputContractError

_LINK = re.compile(r"\[([^\[\]\n]+)\]\(\?tab=([A-Za-z0-9_-]+)\)")
_PARAM = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _reject():
    raise InputContractError("tab_navigation requires a complete text menu of local tab links")


def _link(text):
    match = _LINK.fullmatch(text.strip())
    if not match:
        _reject()
    return {"label": match[1].strip(), "tab": match[2]}


def _content(tab):
    if not isinstance(tab, dict) or not tab.get("id") or tab.get("connections") or tab.get("globalItems"):
        _reject()
    items = tab.get("items") or []
    layout = tab.get("layout") or []
    if not items or len(items) != len(layout) or any(row.get("type") != "text" for row in items):
        _reject()
    boxes = {box["i"]: box for box in layout}
    if len(boxes) != len(items) or {row.get("id") for row in items} != set(boxes):
        _reject()
    content = []
    for row in items:
        box = boxes[row["id"]]
        text = row.get("data", {}).get("text")
        if not isinstance(text, str) or not text.strip():
            _reject()
        content.append((box["y"], box["x"], text.strip()))
    return sorted(content)


def menu(tab):
    """Accept all links or reject the menu. Never silently drop unsupported content."""
    model = {"tiles": [], "groups": [], "sections": []}
    heads = {}
    for y, x, text in _content(tab):
        if text.startswith("### "):
            link = _link(text[4:])
            heads[x] = (y, link)
            model["tiles"].append(link)
        elif text.startswith("# ") and "title" not in model and "[" not in text:
            title, _, intro = text[2:].partition("\n")
            model.update(title=title.strip(), intro=intro.strip())
        elif (crumb := _LINK.match(text)) and text[crumb.end():].strip().startswith("/"):
            if "parent" in model or "[" in text[crumb.end():]:
                _reject()
            model["parent"] = _link(crumb[0])
            model["current"] = text[crumb.end():].strip()[1:].strip()
        elif (current := re.fullmatch(r"\*\*([^*\n]+)\*\*", text)):
            model["sections"].append({"label": current[1]})
        else:
            links = [_link(line) for line in text.splitlines() if line.strip()]
            if x in heads and heads[x][0] < y and "title" not in model:
                _, head = heads.pop(x)
                model["tiles"].remove(head)
                model["groups"].append({"heading": head, "links": links})
            else:
                model["sections"].extend(links)
    if model.get("current") and model["current"] != model.get("title"):
        _reject()
    if not (model["tiles"] or model["groups"]):
        _reject()
    return model


def _fingerprint(model):
    return hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()


def navigation(bindings):
    origin = bindings["origin"]
    target = urlsplit(origin)
    if (target.scheme not in ("http", "https") or not target.hostname or target.username is not None
            or target.path not in ("", "/") or target.query or target.fragment
            or not re.fullmatch(r"https?://[A-Za-z0-9._:\[\]-]+/?", origin)):
        raise InputContractError("tab_navigation needs the HTTP(S) origin of the dashboard without credentials")
    parameter = bindings["parameter_name"]
    if not _PARAM.fullmatch(parameter):
        raise InputContractError("tab_navigation requires a valid dashboard ID parameter")
    tab = bindings["prepared_data"].get("tab")
    model = menu(tab)
    placement = {"tab_id": tab["id"], "parameter_name": parameter, "content_sha256": _fingerprint(model)}
    return {**model, "origin": origin.rstrip("/"), "parameter": parameter}, placement


def install_menu(data, key, placement):
    """Only replace the exact text menu used to compile the navigation chart."""
    spec = placement.get("navigation", {})
    tab = next((t for t in data["tabs"] if t["id"] == spec.get("tab_id")), None)
    model = menu(tab)
    if spec.get("content_sha256") != _fingerprint(model):
        raise InputContractError("adaptive_layout navigation differs from the source menu")
    targets = [model.get("parent", {}), *model["tiles"], *model["sections"]]
    for group in model["groups"]:
        targets.extend([group["heading"], *group["links"]])
    ids = {t["id"] for t in data["tabs"]}
    if any(link["tab"] not in ids for link in targets if "tab" in link):
        raise InputContractError("adaptive_layout navigation refers to a missing tab")
    param = spec.get("parameter_name")
    if not isinstance(param, str) or not _PARAM.fullmatch(param):
        raise InputContractError("adaptive_layout requires the dashboard ID parameter")
    data["settings"].setdefault("globalParams", {}).setdefault(param, [])
    depth = max((len(group["links"]) for group in model["groups"]), default=0)
    # Full-width menu at the desktop breakpoint. Reserve actual blocks and gutters.
    pixels = 44 + 90 * ((len(model["tiles"]) + 2) // 3)
    pixels += (85 + 43 * depth) * ((len(model["groups"]) + 3) // 4)
    pixels += (78 if model.get("title") else 0) + (38 if model.get("parent") else 0)
    pixels += 72 * ((len(model["sections"]) + 3) // 4)
    height = (pixels + 25) // 26
    item_id = tab["items"][0]["id"]
    view = {"id": "nav_" + item_id, "chartId": key, "title": tab["title"],
            "isDefault": True, "autoHeight": False, "params": {}}
    tab["layout"] = [{"i": item_id, "x": 0, "y": 0, "w": 36, "h": height}]
    tab["items"] = [{"id": item_id, "type": "widget", "namespace": "default",
                     "data": {"hideTitle": True, "tabs": [view]}}]
