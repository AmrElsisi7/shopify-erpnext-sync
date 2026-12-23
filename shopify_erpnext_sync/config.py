"""Configuration: environment variables plus an optional JSON file.

Environment variables are the normal way to configure the tool. ``--config``
takes a JSON file whose keys are the same names in lower case (or the
environment variable names), and values from that file win over the
environment so a local file can override a shell profile.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

DEFAULT_API_VERSION = "2024-10"
DEFAULT_STATE_FILE = "sync-state.json"
DEFAULT_ITEM_GROUP = "Products"
DEFAULT_CUSTOMER_GROUP = "All Customer Groups"
DEFAULT_TERRITORY = "All Territories"
DEFAULT_TIMEOUT = 30

#: config field -> environment variable
ENV_VARS: Dict[str, str] = {
    "shopify_shop": "SHOPIFY_SHOP",
    "shopify_token": "SHOPIFY_TOKEN",
    "shopify_api_version": "SHOPIFY_API_VERSION",
    "erpnext_url": "ERPNEXT_URL",
    "erpnext_token": "ERPNEXT_TOKEN",
    "erpnext_api_key": "ERPNEXT_API_KEY",
    "erpnext_api_secret": "ERPNEXT_API_SECRET",
    "erpnext_company": "ERPNEXT_COMPANY",
    "erpnext_item_group": "ERPNEXT_ITEM_GROUP",
    "erpnext_shipping_item": "ERPNEXT_SHIPPING_ITEM",
    "erpnext_customer_group": "ERPNEXT_CUSTOMER_GROUP",
    "erpnext_territory": "ERPNEXT_TERRITORY",
    "erpnext_set_brand": "ERPNEXT_SET_BRAND",
    "erpnext_use_product_type": "ERPNEXT_USE_PRODUCT_TYPE",
    "state_file": "SYNC_STATE_FILE",
    "request_timeout": "SYNC_TIMEOUT",
    "dry_run": "SYNC_DRY_RUN",
}

_FIELD_BY_ENV = {env.upper(): name for name, env in ENV_VARS.items()}
_BOOL_FIELDS = {"dry_run", "erpnext_set_brand", "erpnext_use_product_type"}
_INT_FIELDS = {"request_timeout"}
_SECRET_FIELDS = ("shopify_token", "erpnext_token", "erpnext_api_secret")


class ConfigError(Exception):
    """Missing or malformed configuration."""


def normalize_shop_domain(value: str) -> str:
    """Accept ``shop``, ``shop.myshopify.com`` or a full URL."""
    value = (value or "").strip()
    if not value:
        return ""
    lowered = value.lower()
    for prefix in ("https://", "http://"):
        if lowered.startswith(prefix):
            value = value[len(prefix):]
            lowered = value.lower()
    value = value.split("/", 1)[0].strip()
    if value and "." not in value:
        value = value + ".myshopify.com"
    return value


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _field_name(key: str) -> str:
    """Map a JSON key to a config field name (``SHOPIFY_SHOP`` or ``shopify_shop``)."""
    raw = str(key).strip()
    if raw.upper() in _FIELD_BY_ENV:
        return _FIELD_BY_ENV[raw.upper()]
    return raw.lower()


def load_config_file(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise ConfigError("config file not found: %s" % path)
    except ValueError as exc:
        raise ConfigError("config file is not valid JSON (%s): %s" % (path, exc))
    if not isinstance(data, dict):
        raise ConfigError("config file must contain a JSON object: %s" % path)
    return data


@dataclass
class Config:
    shopify_shop: str = ""
    shopify_token: str = ""
    shopify_api_version: str = DEFAULT_API_VERSION
    erpnext_url: str = ""
    erpnext_token: str = ""
    erpnext_api_key: str = ""
    erpnext_api_secret: str = ""
    erpnext_company: str = ""
    erpnext_item_group: str = DEFAULT_ITEM_GROUP
    erpnext_shipping_item: str = ""
    erpnext_customer_group: str = DEFAULT_CUSTOMER_GROUP
    erpnext_territory: str = DEFAULT_TERRITORY
    erpnext_set_brand: bool = False
    erpnext_use_product_type: bool = False
    state_file: str = DEFAULT_STATE_FILE
    request_timeout: int = DEFAULT_TIMEOUT
    dry_run: bool = False
    #: where each value came from, e.g. ``env:SHOPIFY_SHOP`` (never a secret)
    sources: Dict[str, str] = field(default_factory=dict, repr=False)

    @classmethod
    def from_sources(
        cls,
        config_path: Optional[str] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> "Config":
        environ = os.environ if environ is None else environ
        raw: Dict[str, Any] = {}
        sources: Dict[str, str] = {}

        for name, env_name in ENV_VARS.items():
            value = environ.get(env_name)
            if value is not None and str(value).strip() != "":
                raw[name] = value
                sources[name] = "env:%s" % env_name

        if config_path:
            for key, value in load_config_file(config_path).items():
                name = _field_name(key)
                if name not in ENV_VARS:
                    continue
                if value is None or (isinstance(value, str) and value.strip() == ""):
                    continue
                raw[name] = value
                sources[name] = "file:%s" % config_path

        values: Dict[str, Any] = {}
        for name, value in raw.items():
            if name in _BOOL_FIELDS:
                values[name] = _as_bool(value)
            elif name in _INT_FIELDS:
                values[name] = _as_int(value, DEFAULT_TIMEOUT)
            else:
                values[name] = str(value).strip()

        config = cls(**values)
        config.sources = sources
        config.shopify_shop = normalize_shop_domain(config.shopify_shop)
        config.erpnext_url = config.erpnext_url.rstrip("/")
        if config.erpnext_item_group.strip() == "":
            config.erpnext_item_group = DEFAULT_ITEM_GROUP
        if config.erpnext_customer_group.strip() == "":
            config.erpnext_customer_group = DEFAULT_CUSTOMER_GROUP
        if config.erpnext_territory.strip() == "":
            config.erpnext_territory = DEFAULT_TERRITORY
        if not config.shopify_api_version:
            config.shopify_api_version = DEFAULT_API_VERSION
        return config

    # -- validation -----------------------------------------------------
    def missing(self, need_erpnext: bool = True) -> Dict[str, str]:
        """Return ``{field: environment variable}`` for everything required but absent."""
        missing: Dict[str, str] = {}
        if not self.shopify_shop:
            missing["shopify_shop"] = ENV_VARS["shopify_shop"]
        if not self.shopify_token:
            missing["shopify_token"] = ENV_VARS["shopify_token"]
        if need_erpnext:
            if not self.erpnext_url:
                missing["erpnext_url"] = ENV_VARS["erpnext_url"]
            has_token = bool(self.erpnext_token)
            has_pair = bool(self.erpnext_api_key and self.erpnext_api_secret)
            if not (has_token or has_pair):
                missing["erpnext_token"] = "%s (or %s + %s)" % (
                    ENV_VARS["erpnext_token"],
                    ENV_VARS["erpnext_api_key"],
                    ENV_VARS["erpnext_api_secret"],
                )
        return missing

    def validate(self, need_erpnext: bool = True) -> None:
        missing = self.missing(need_erpnext=need_erpnext)
        if missing:
            lines = ["missing configuration:"]
            for field_name, label in missing.items():
                lines.append("  - %s" % label)
            lines.append("set the environment variables or pass --config FILE")
            raise ConfigError("\n".join(lines))

    # -- reporting ------------------------------------------------------
    def redacted(self) -> Dict[str, Any]:
        data = self.as_dict()
        for name in _SECRET_FIELDS:
            data[name] = "***" if data.get(name) else ""
        return data

    def as_dict(self) -> Dict[str, Any]:
        return {
            "shopify_shop": self.shopify_shop,
            "shopify_token": self.shopify_token,
            "shopify_api_version": self.shopify_api_version,
            "erpnext_url": self.erpnext_url,
            "erpnext_token": self.erpnext_token,
            "erpnext_api_key": self.erpnext_api_key,
            "erpnext_api_secret": self.erpnext_api_secret,
            "erpnext_company": self.erpnext_company,
            "erpnext_item_group": self.erpnext_item_group,
            "erpnext_shipping_item": self.erpnext_shipping_item,
            "erpnext_customer_group": self.erpnext_customer_group,
            "erpnext_territory": self.erpnext_territory,
            "erpnext_set_brand": self.erpnext_set_brand,
            "erpnext_use_product_type": self.erpnext_use_product_type,
            "state_file": self.state_file,
            "request_timeout": self.request_timeout,
            "dry_run": self.dry_run,
        }
