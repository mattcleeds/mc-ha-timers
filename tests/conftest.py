"""Lightweight Home Assistant test harness for local Windows & CI pytest runs."""

from __future__ import annotations

import asyncio
import functools
import sys
import types
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol

LONDON_TZ = ZoneInfo("Europe/London")


def _install_homeassistant_stubs() -> None:
    """Install lightweight homeassistant stubs if full homeassistant is not installed."""
    if "homeassistant" in sys.modules:
        return

    def _make_module(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        sys.modules[name] = mod
        parts = name.split(".")
        if len(parts) > 1:
            parent = sys.modules[".".join(parts[:-1])]
            setattr(parent, parts[-1], mod)
        return mod

    for mod_name in [
        "homeassistant",
        "homeassistant.const",
        "homeassistant.core",
        "homeassistant.exceptions",
        "homeassistant.config_entries",
        "homeassistant.util",
        "homeassistant.util.dt",
        "homeassistant.helpers",
        "homeassistant.helpers.typing",
        "homeassistant.helpers.storage",
        "homeassistant.helpers.dispatcher",
        "homeassistant.helpers.event",
        "homeassistant.helpers.device_registry",
        "homeassistant.helpers.entity_registry",
        "homeassistant.helpers.entity_platform",
        "homeassistant.helpers.config_validation",
        "homeassistant.helpers.selector",
        "homeassistant.components",
        "homeassistant.components.http",
        "homeassistant.components.frontend",
        "homeassistant.components.panel_custom",
        "homeassistant.components.sensor",
        "homeassistant.components.binary_sensor",
        "homeassistant.components.switch",
        "homeassistant.components.button",
        "homeassistant.components.websocket_api",
    ]:
        _make_module(mod_name)

    # homeassistant.const
    class Platform(StrEnum):
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"
        SWITCH = "switch"
        BUTTON = "button"

    sys.modules["homeassistant.const"].Platform = Platform

    # homeassistant.exceptions
    class HomeAssistantError(Exception):
        pass

    sys.modules["homeassistant.exceptions"].HomeAssistantError = HomeAssistantError

    # homeassistant.core
    def callback(func: Callable[..., Any]) -> Callable[..., Any]:
        return func

    @dataclass
    class Event:
        event_type: str
        data: dict[str, Any] = field(default_factory=dict)

    @dataclass
    class ServiceCall:
        domain: str
        service: str
        data: dict[str, Any] = field(default_factory=dict)
        target: dict[str, Any] | None = None

    core_mod = sys.modules["homeassistant.core"]
    core_mod.CALLBACK_TYPE = Callable[[], None]
    core_mod.Event = Event
    core_mod.HomeAssistant = Any
    core_mod.ServiceCall = ServiceCall
    core_mod.callback = callback

    # homeassistant.helpers.typing
    sys.modules["homeassistant.helpers.typing"].ConfigType = dict[str, Any]

    # homeassistant.util.dt
    dt_mod = sys.modules["homeassistant.util.dt"]
    dt_mod._now_override = None

    def utcnow() -> datetime:
        if dt_mod._now_override is not None:
            return dt_mod._now_override.astimezone(UTC)
        return datetime.now(UTC)

    def now() -> datetime:
        if dt_mod._now_override is not None:
            return dt_mod._now_override.astimezone(LONDON_TZ)
        return datetime.now(LONDON_TZ)

    def as_local(dt_val: datetime) -> datetime:
        return dt_val.astimezone(LONDON_TZ)

    def as_utc(dt_val: datetime) -> datetime:
        return dt_val.astimezone(UTC)

    def parse_datetime(value: str) -> datetime | None:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=UTC)
            return parsed
        except (TypeError, ValueError):
            return None

    dt_mod.utcnow = utcnow
    dt_mod.now = now
    dt_mod.as_local = as_local
    dt_mod.as_utc = as_utc
    dt_mod.parse_datetime = parse_datetime

    # homeassistant.helpers.storage
    class Store:
        _backing: dict[str, Any] = {}

        def __init__(self, hass: Any, version: int, key: str) -> None:
            self.hass = hass
            self.version = version
            self.key = key
            self._store_map = getattr(hass, "_storage_backing", Store._backing)

        async def async_load(self) -> Any:
            return self._store_map.get(self.key)

        async def async_save(self, data: Any) -> None:
            self._store_map[self.key] = data

    sys.modules["homeassistant.helpers.storage"].Store = Store

    # homeassistant.helpers.dispatcher
    disp_mod = sys.modules["homeassistant.helpers.dispatcher"]

    def async_dispatcher_connect(
        hass: Any, signal: str, target: Callable[..., Any]
    ) -> Callable[[], None]:
        listeners = hass._dispatcher_listeners.setdefault(signal, [])
        listeners.append(target)

        def _unsub() -> None:
            if target in listeners:
                listeners.remove(target)

        return _unsub

    def async_dispatcher_send(hass: Any, signal: str, *args: Any) -> None:
        for cb in list(hass._dispatcher_listeners.get(signal, [])):
            cb(*args)

    disp_mod.async_dispatcher_connect = async_dispatcher_connect
    disp_mod.async_dispatcher_send = async_dispatcher_send

    # homeassistant.helpers.event
    ev_mod = sys.modules["homeassistant.helpers.event"]

    def async_track_time_change(
        hass: Any, action: Callable[..., Any], **kwargs: Any
    ) -> Callable[[], None]:
        entry = (action, kwargs)
        hass._time_change_listeners.append(entry)

        def _unsub() -> None:
            if entry in hass._time_change_listeners:
                hass._time_change_listeners.remove(entry)

        return _unsub

    def async_track_point_in_utc_time(
        hass: Any, action: Callable[..., Any], point_in_time: datetime
    ) -> Callable[[], None]:
        entry = (action, point_in_time)
        hass._point_in_time_listeners.append(entry)

        def _unsub() -> None:
            if entry in hass._point_in_time_listeners:
                hass._point_in_time_listeners.remove(entry)

        return _unsub

    ev_mod.async_track_time_change = async_track_time_change
    ev_mod.async_track_point_in_utc_time = async_track_point_in_utc_time

    # homeassistant.helpers.device_registry & entity_registry & entity_platform
    @dataclass
    class DeviceInfo:
        identifiers: set[tuple[str, str]]
        name: str = ""
        manufacturer: str = ""
        model: str = ""

    sys.modules["homeassistant.helpers.device_registry"].DeviceInfo = DeviceInfo

    class FakeEntityRegistry:
        def __init__(self) -> None:
            self.entities: dict[str, Any] = {}

        def async_get(self, entity_id: str) -> Any:
            return self.entities.get(entity_id)

        def async_remove(self, entity_id: str) -> None:
            self.entities.pop(entity_id, None)

    er_mod = sys.modules["homeassistant.helpers.entity_registry"]
    er_mod.async_get = lambda hass: hass._entity_registry
    sys.modules["homeassistant.helpers.entity_platform"].AddEntitiesCallback = Any

    # homeassistant.helpers.config_validation
    cv_mod = sys.modules["homeassistant.helpers.config_validation"]
    cv_mod.string = str
    cv_mod.boolean = bool
    cv_mod.config_entry_only_config_schema = lambda domain: lambda config: config

    # homeassistant.helpers.selector
    sel_mod = sys.modules["homeassistant.helpers.selector"]
    for cls_name in [
        "TextSelector",
        "IconSelector",
        "BooleanSelector",
        "NumberSelector",
        "NumberSelectorConfig",
        "SelectSelector",
        "SelectSelectorConfig",
        "SelectOptionDict",
    ]:
        setattr(sel_mod, cls_name, type(cls_name, (), {"__init__": lambda self, *a, **kw: None}))

    class _Mode(StrEnum):
        BOX = "box"
        DROPDOWN = "dropdown"

    sel_mod.NumberSelectorMode = _Mode
    sel_mod.SelectSelectorMode = _Mode

    # homeassistant.config_entries
    ce_mod = sys.modules["homeassistant.config_entries"]

    class ConfigEntry:
        def __init__(self, entry_id: str = "entry_1", data: dict[str, Any] | None = None) -> None:
            self.entry_id = entry_id
            self.data = data or {}
            self.options: dict[str, Any] = {}
            self.runtime_data: Any = None
            self._unloads: list[Callable[[], None]] = []

        def async_on_unload(self, cb: Callable[[], None]) -> None:
            self._unloads.append(cb)

        def add_update_listener(self, cb: Callable[..., Any]) -> Callable[[], None]:
            return lambda: None

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__()

    class OptionsFlow:
        config_entry: ConfigEntry

    ce_mod.ConfigEntry = ConfigEntry
    ce_mod.ConfigFlow = ConfigFlow
    ce_mod.ConfigFlowResult = dict[str, Any]
    ce_mod.OptionsFlow = OptionsFlow

    # homeassistant.components.*
    @dataclass
    class StaticPathConfig:
        url_path: str
        path: str
        cache_headers: bool = True

    sys.modules["homeassistant.components.http"].StaticPathConfig = StaticPathConfig
    sys.modules["homeassistant.components.frontend"].async_remove_panel = lambda hass, p: None

    async def _reg_panel(*args: Any, **kwargs: Any) -> None:
        return None

    sys.modules["homeassistant.components.panel_custom"].async_register_panel = _reg_panel

    # Entity base classes
    class BaseEntity:
        hass: Any = None
        entity_id: str | None = None
        _attr_unique_id: str | None = None
        _attr_name: str | None = None
        _attr_icon: str | None = None
        _attr_device_info: Any = None

        def __init__(self) -> None:
            self._on_remove: list[Callable[[], None]] = []

        def async_on_remove(self, cb: Callable[[], None]) -> None:
            self._on_remove.append(cb)

        def async_write_ha_state(self) -> None:
            pass

        async def async_remove(self, force_remove: bool = False) -> None:
            for cb in self._on_remove:
                cb()

    class SensorEntity(BaseEntity):
        pass

    class SensorStateClass(StrEnum):
        MEASUREMENT = "measurement"

    class BinarySensorEntity(BaseEntity):
        pass

    class BinarySensorDeviceClass(StrEnum):
        SOUND = "sound"

    class SwitchEntity(BaseEntity):
        pass

    class ButtonEntity(BaseEntity):
        pass

    sys.modules["homeassistant.components.sensor"].SensorEntity = SensorEntity
    sys.modules["homeassistant.components.sensor"].SensorStateClass = SensorStateClass
    sys.modules["homeassistant.components.binary_sensor"].BinarySensorEntity = BinarySensorEntity
    sys.modules["homeassistant.components.binary_sensor"].BinarySensorDeviceClass = (
        BinarySensorDeviceClass
    )
    sys.modules["homeassistant.components.switch"].SwitchEntity = SwitchEntity
    sys.modules["homeassistant.components.button"].ButtonEntity = ButtonEntity

    # websocket_api
    ws_mod = sys.modules["homeassistant.components.websocket_api"]
    ws_mod.ActiveConnection = Any

    def websocket_command(schema: dict[Any, Any]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        compiled = vol.Schema(schema, extra=vol.ALLOW_EXTRA)

        def _dec(func: Callable[..., Any]) -> Callable[..., Any]:
            func._ws_schema = compiled  # type: ignore[attr-defined]
            func._ws_decorators = [  # type: ignore[attr-defined]
                *getattr(func, "_ws_decorators", []),
                "websocket_command",
            ]
            return func

        return _dec

    def require_admin(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def _wrapper(hass: Any, connection: Any, msg: dict[str, Any]) -> Any:
            user = getattr(connection, "user", None)
            if user is None or not getattr(user, "is_admin", False):
                connection.send_error(msg["id"], "unauthorized", "Unauthorized")
                return None
            return func(hass, connection, msg)

        _wrapper._ws_require_admin = True  # type: ignore[attr-defined]
        _wrapper._ws_decorators = [  # type: ignore[attr-defined]
            *getattr(func, "_ws_decorators", []),
            "require_admin",
        ]
        return _wrapper

    def async_response(func: Callable[..., Any]) -> Callable[..., Any]:
        func._ws_decorators = [  # type: ignore[attr-defined]
            *getattr(func, "_ws_decorators", []),
            "async_response",
        ]
        return func

    def async_register_command(hass: Any, command: Callable[..., Any]) -> None:
        hass._ws_commands.append(command)

    def event_message(msg_id: int, event: Any) -> dict[str, Any]:
        return {"id": msg_id, "type": "event", "event": event}

    ws_mod.websocket_command = websocket_command
    ws_mod.require_admin = require_admin
    ws_mod.async_response = async_response
    ws_mod.async_register_command = async_register_command
    ws_mod.event_message = event_message


_install_homeassistant_stubs()


@dataclass
class FakeState:
    entity_id: str
    state: str
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def object_id(self) -> str:
        return self.entity_id.split(".", 1)[1]


class FakeStates:
    def __init__(self) -> None:
        self._states: dict[str, FakeState] = {}

    def async_set(
        self, entity_id: str, state: str, attributes: dict[str, Any] | None = None
    ) -> None:
        self._states[entity_id] = FakeState(entity_id, state, dict(attributes or {}))

    def get(self, entity_id: str) -> FakeState | None:
        return self._states.get(entity_id)

    def async_all(self, domain: str | None = None) -> list[FakeState]:
        if domain is None:
            return list(self._states.values())
        prefix = f"{domain}."
        return [s for eid, s in self._states.items() if eid.startswith(prefix)]


class FakeServices:
    def __init__(self) -> None:
        self._registered: dict[str, dict[str, tuple[Callable[..., Any], Any]]] = {}
        self.calls: list[dict[str, Any]] = []

    def async_register(
        self, domain: str, service: str, handler: Callable[..., Any], schema: Any = None
    ) -> None:
        self._registered.setdefault(domain, {})[service] = (handler, schema)

    def async_remove(self, domain: str, service: str) -> None:
        if domain in self._registered:
            self._registered[domain].pop(service, None)

    def has_service(self, domain: str, service: str) -> bool:
        return service in self._registered.get(domain, {})

    def async_services(self) -> dict[str, dict[str, Any]]:
        return {d: dict(srvs) for d, srvs in self._registered.items()}

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        target: dict[str, Any] | None = None,
        blocking: bool = False,
    ) -> None:
        self.calls.append(
            {
                "domain": domain,
                "service": service,
                "data": dict(service_data or {}),
                "target": dict(target) if target else None,
            }
        )
        reg = self._registered.get(domain, {}).get(service)
        if reg is not None:
            handler, schema = reg
            payload = schema(dict(service_data or {})) if schema else dict(service_data or {})
            call_obj = sys.modules["homeassistant.core"].ServiceCall(
                domain=domain, service=service, data=payload, target=target
            )
            res = handler(call_obj)
            if asyncio.iscoroutine(res):
                await res


class FakeBus:
    def __init__(self) -> None:
        self._listeners: dict[str, list[Callable[..., Any]]] = {}
        self.fired: list[tuple[str, dict[str, Any]]] = []

    def async_listen(
        self, event_type: str, listener: Callable[..., Any]
    ) -> Callable[[], None]:
        self._listeners.setdefault(event_type, []).append(listener)

        def _unsub() -> None:
            if listener in self._listeners.get(event_type, []):
                self._listeners[event_type].remove(listener)

        return _unsub

    def async_fire(self, event_type: str, event_data: dict[str, Any] | None = None) -> None:
        data = dict(event_data or {})
        self.fired.append((event_type, data))
        ev = sys.modules["homeassistant.core"].Event(event_type=event_type, data=data)
        for listener in list(self._listeners.get(event_type, [])):
            res = listener(ev)
            if asyncio.iscoroutine(res):
                asyncio.get_running_loop().create_task(res)


class FakeHomeAssistant:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.states = FakeStates()
        self.services = FakeServices()
        self.bus = FakeBus()
        self._storage_backing: dict[str, Any] = {}
        self._dispatcher_listeners: dict[str, list[Callable[..., Any]]] = {}
        self._time_change_listeners: list[tuple[Callable[..., Any], dict[str, Any]]] = []
        self._point_in_time_listeners: list[tuple[Callable[..., Any], datetime]] = []
        self._ws_commands: list[Callable[..., Any]] = []
        self._entity_registry = types.SimpleNamespace(
            entities={},
            async_get=lambda eid: None,
            async_remove=lambda eid: None,
        )

    def async_create_task(self, coro: Any) -> asyncio.Task[Any]:
        return asyncio.get_running_loop().create_task(coro)


@pytest.fixture
def fake_hass() -> FakeHomeAssistant:
    """Return a fresh isolated FakeHomeAssistant instance."""
    dt_mod = sys.modules["homeassistant.util.dt"]
    dt_mod._now_override = None
    return FakeHomeAssistant()
