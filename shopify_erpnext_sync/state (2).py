"""A small local state file so a second run does not duplicate records.

The state file is the tool's memory of what it has already written: SKU ->
ERPNext Item name, and Shopify order name -> ERPNext Sales Order name.  It is
plain JSON, written atomically, and safe to delete (the next run rebuilds it
from ERPNext lookups, it just costs one API call per record).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from typing import Any, Dict, Optional

STATE_VERSION = 1


class StateError(Exception):
    """The state file exists but cannot be used."""


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


class State:
    """SKU and order-name bookkeeping for one sync target."""

    def __init__(self, path: str, data: Optional[Dict[str, Any]] = None) -> None:
        self.path = path
        self.data: Dict[str, Any] = data or {
            "version": STATE_VERSION,
            "items": {},
            "sales_orders": {},
            "variants": {},
        }
        self.data.setdefault("items", {})
        self.data.setdefault("sales_orders", {})
        self.data.setdefault("variants", {})
        self.dirty = False

    # -- loading / saving -----------------------------------------------
    @classmethod
    def load(cls, path: str) -> "State":
        if not path:
            return cls(path="")
        if not os.path.exists(path):
            return cls(path=path)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except ValueError as exc:
            raise StateError(
                "state file %s is not valid JSON (%s). Fix it or delete it and run again."
                % (path, exc)
            )
        if not isinstance(data, dict):
            raise StateError("state file %s must contain a JSON object" % path)
        version = data.get("version")
        if version not in (None, STATE_VERSION):
            raise StateError(
                "state file %s has version %r, this tool understands %r"
                % (path, version, STATE_VERSION)
            )
        data.setdefault("version", STATE_VERSION)
        return cls(path=path, data=data)

    def save(self, force: bool = False) -> bool:
        """Write the state file if something changed. Returns True when written."""
        if not self.path:
            return False
        if not self.dirty and not force:
            return False
        directory = os.path.dirname(os.path.abspath(self.path))
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.path)
        self.dirty = False
        return True

    # -- items ----------------------------------------------------------
    def item_name(self, sku: str) -> Optional[str]:
        entry = self.data["items"].get(sku)
        if isinstance(entry, dict):
            return entry.get("erpnext_name") or None
        return None

    def set_item(self, sku: str, erpnext_name: str, **extra: Any) -> None:
        entry = {"erpnext_name": erpnext_name, "updated_at": _now()}
        entry.update({k: v for k, v in extra.items() if v is not None})
        self.data["items"][sku] = entry
        self.dirty = True

    # -- variant ids ----------------------------------------------------
    def variant_item(self, variant_id: Any) -> Optional[str]:
        """The ERPNext item code created for a Shopify variant id."""
        entry = self.data["variants"].get(str(variant_id))
        if isinstance(entry, dict):
            return entry.get("item_code") or None
        return None

    def set_variant(self, variant_id: Any, item_code: str, **extra: Any) -> None:
        entry = {"item_code": item_code, "updated_at": _now()}
        entry.update({k: v for k, v in extra.items() if v is not None})
        self.data["variants"][str(variant_id)] = entry
        self.dirty = True

    def variant_item_codes(self) -> Dict[str, str]:
        """``{variant id: item code}`` for the order mapping's SKU fallback."""
        codes: Dict[str, str] = {}
        for variant_id, entry in self.data["variants"].items():
            if isinstance(entry, dict) and entry.get("item_code"):
                codes[str(variant_id)] = str(entry["item_code"])
        return codes

    # -- sales orders ---------------------------------------------------
    def order_name(self, key: str) -> Optional[str]:
        entry = self.data["sales_orders"].get(key)
        if isinstance(entry, dict):
            return entry.get("erpnext_name") or None
        return None

    def set_order(self, key: str, erpnext_name: str, **extra: Any) -> None:
        entry = {"erpnext_name": erpnext_name, "updated_at": _now()}
        entry.update({k: v for k, v in extra.items() if v is not None})
        self.data["sales_orders"][key] = entry
        self.dirty = True

    # -- introspection ---------------------------------------------------
    def counts(self) -> Dict[str, int]:
        return {
            "items": len(self.data["items"]),
            "sales_orders": len(self.data["sales_orders"]),
            "variants": len(self.data["variants"]),
        }

    def to_json(self) -> str:
        return json.dumps(self.data, indent=2, sort_keys=True)
