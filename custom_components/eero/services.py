"""Actions (services) of the Eero integration.

Registered once for every entry from ``async_setup``, whether or not anything
is configured; each handler skips entries that are not loaded.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Home Assistant 2026.10 validates with probatio and aliases voluptuous to it
    # at runtime; before that it is voluptuous itself. Only the type checker
    # needs to be told which one the schemas below are.
    import probatio as vol
else:
    import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
)

from .api import EeroAuthenticationException, EeroException
from .api.const import SUPPORTED_APPS
from .api.network import EeroNetwork
from .api.profile import EeroProfile, pause_id
from .const import (
    ATTR_AUTOMATIC,
    ATTR_BLOCKED_APPS,
    ATTR_CLIENT_PORT,
    ATTR_DAYS,
    ATTR_DELETE_FORWARDS,
    ATTR_DESCRIPTION,
    ATTR_ENABLED,
    ATTR_END,
    ATTR_FORWARD,
    ATTR_GATEWAY_PORT,
    ATTR_IP,
    ATTR_IPV4,
    ATTR_IPV6,
    ATTR_MAC,
    ATTR_NAME,
    ATTR_PROFILE,
    ATTR_PROTOCOL,
    ATTR_PUBLIC_STATIC_IP,
    ATTR_RESERVATION,
    ATTR_SCHEDULE,
    ATTR_START,
    ATTR_TARGET_NETWORK,
    ATTR_TARGET_PROFILE,
    CONF_PROFILES,
    DOMAIN,
    SERVICE_CREATE_PORT_FORWARD,
    SERVICE_CREATE_PROFILE,
    SERVICE_CREATE_RESERVATION,
    SERVICE_CREATE_SCHEDULE,
    SERVICE_DELETE_PORT_FORWARD,
    SERVICE_DELETE_PROFILE,
    SERVICE_DELETE_RESERVATION,
    SERVICE_DELETE_SCHEDULE,
    SERVICE_RENAME_PROFILE,
    SERVICE_SET_BLOCKED_APPS,
    SERVICE_SET_CUSTOM_DNS,
    SERVICE_UPDATE_SCHEDULE,
    TIER_DAILY,
    TIER_FAST,
)
from .coordinator import EeroRuntime

# Names or IDs, each kept as a string: the IDs the targets are compared with
# are strings, so an ID given as a number (12345, or "12345" read back as
# one) must not be turned into an int, and a name made of digits keeps its
# leading zeros.
_TARGETS = vol.All(cv.ensure_list, [cv.string])

SET_BLOCKED_APPS_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_BLOCKED_APPS): vol.All(
            cv.ensure_list, [vol.In(SUPPORTED_APPS.keys())]
        ),
        vol.Optional(ATTR_TARGET_PROFILE, default=[]): _TARGETS,
        vol.Optional(ATTR_TARGET_NETWORK, default=[]): _TARGETS,
    }
)

_TARGET_NETWORK_REQUIRED = {vol.Required(ATTR_TARGET_NETWORK): _TARGETS}

CREATE_RESERVATION_SCHEMA = vol.Schema(
    {
        **_TARGET_NETWORK_REQUIRED,
        vol.Required(ATTR_IP): cv.string,
        vol.Required(ATTR_MAC): cv.string,
        vol.Optional(ATTR_DESCRIPTION): cv.string,
        vol.Optional(ATTR_PUBLIC_STATIC_IP): cv.boolean,
    }
)

DELETE_RESERVATION_SCHEMA = vol.Schema(
    {
        **_TARGET_NETWORK_REQUIRED,
        vol.Required(ATTR_RESERVATION): cv.string,
        vol.Optional(ATTR_DELETE_FORWARDS): cv.boolean,
    }
)

CREATE_PORT_FORWARD_SCHEMA = vol.Schema(
    {
        **_TARGET_NETWORK_REQUIRED,
        vol.Required(ATTR_IP): cv.string,
        vol.Required(ATTR_CLIENT_PORT): cv.positive_int,
        vol.Required(ATTR_GATEWAY_PORT): cv.positive_int,
        vol.Required(ATTR_PROTOCOL): cv.string,
        vol.Optional(ATTR_DESCRIPTION): cv.string,
        vol.Optional(ATTR_ENABLED, default=True): cv.boolean,
    }
)

DELETE_PORT_FORWARD_SCHEMA = vol.Schema(
    {
        **_TARGET_NETWORK_REQUIRED,
        vol.Required(ATTR_FORWARD): cv.string,
    }
)

# DNS writes reboot the entire mesh a few minutes later (dns.py, eero-api):
# never retry a failed call in a loop.
SET_CUSTOM_DNS_SCHEMA = vol.Schema(
    {
        **_TARGET_NETWORK_REQUIRED,
        vol.Optional(ATTR_IPV4): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_IPV6): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_AUTOMATIC, default=False): cv.boolean,
    }
)

_NAME = vol.All(cv.string, str.strip, vol.Length(min=1))


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAYS = vol.All(
    cv.ensure_list,
    vol.Length(min=1),
    [vol.All(cv.string, str.strip, str.lower, vol.In(DAYS))],
)

# A profile by name or ID, on any loaded network unless target_network says.
_PROFILE_TARGET = {
    vol.Optional(ATTR_TARGET_NETWORK, default=[]): _TARGETS,
    vol.Required(ATTR_PROFILE): _NAME,
}

CREATE_SCHEDULE_SCHEMA = vol.Schema(
    {
        **_PROFILE_TARGET,
        vol.Required(ATTR_NAME): _NAME,
        vol.Required(ATTR_DAYS): _DAYS,
        vol.Required(ATTR_START): cv.time,
        vol.Required(ATTR_END): cv.time,
        vol.Optional(ATTR_ENABLED, default=True): cv.boolean,
    }
)

UPDATE_SCHEDULE_SCHEMA = vol.All(
    vol.Schema(
        {
            **_PROFILE_TARGET,
            vol.Required(ATTR_SCHEDULE): _NAME,
            vol.Optional(ATTR_NAME): _NAME,
            vol.Optional(ATTR_DAYS): _DAYS,
            vol.Optional(ATTR_START): cv.time,
            vol.Optional(ATTR_END): cv.time,
            vol.Optional(ATTR_ENABLED): cv.boolean,
        }
    ),
    cv.has_at_least_one_key(ATTR_NAME, ATTR_DAYS, ATTR_START, ATTR_END, ATTR_ENABLED),
)

DELETE_SCHEDULE_SCHEMA = vol.Schema(
    {**_PROFILE_TARGET, vol.Required(ATTR_SCHEDULE): _NAME}
)

CREATE_PROFILE_SCHEMA = vol.Schema(
    {**_TARGET_NETWORK_REQUIRED, vol.Required(ATTR_NAME): _NAME}
)
RENAME_PROFILE_SCHEMA = vol.Schema({**_PROFILE_TARGET, vol.Required(ATTR_NAME): _NAME})
DELETE_PROFILE_SCHEMA = vol.Schema(_PROFILE_TARGET)


class _ActionFailures:
    """Collect the failures of an action that targets several networks.

    One network failing must not stop the action on the others, nor skip
    their refresh; the failures are raised together once every target has
    been tried. An expired session starts reauthentication for its entry.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.errors: list[str] = []
        self.auth_failed = False

    async def run(self, entry: ConfigEntry, request: Awaitable[Any]) -> None:
        try:
            await request
        except EeroAuthenticationException:
            entry.async_start_reauth(self.hass)
            self.auth_failed = True
        except (EeroException, TimeoutError) as error:
            self.errors.append(str(error))

    def raise_if_any(self) -> None:
        if self.auth_failed:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="auth_failed"
            )
        if self.errors:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="api_error",
                translation_placeholders={"error": "; ".join(self.errors)},
            )


async def _async_set_blocked_apps(service: ServiceCall) -> None:
    hass = service.hass
    blocked_apps = service.data[ATTR_BLOCKED_APPS]
    target_profile = service.data[ATTR_TARGET_PROFILE]
    target_network = service.data[ATTR_TARGET_NETWORK]
    failures = _ActionFailures(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        runtime: EeroRuntime = entry.runtime_data
        for network in runtime.account.networks:
            if target_network and not (
                network.id in target_network or network.name in target_network
            ):
                continue
            for profile in network.profiles:
                if profile.id not in runtime.resources[network.known_id][CONF_PROFILES]:
                    continue
                if target_profile and not (
                    profile.id in target_profile or profile.name in target_profile
                ):
                    continue
                await failures.run(
                    entry, profile.async_set_blocked_applications(blocked_apps)
                )
        await runtime.coordinator(TIER_FAST).async_request_refresh()
    failures.raise_if_any()


async def _async_network_action(
    hass: HomeAssistant,
    target_network: list[Any],
    action: Callable[[EeroNetwork], Awaitable[Any]],
) -> None:
    """Run action(network) for every loaded network matching target_network.

    Shared by every reservation/forward/DNS service: all five act on a
    network directly (not a profile), and all five refresh the daily
    tier afterward, since that is where reservations, forwards and DNS
    mode are read from. A failure on one network does not stop the
    others; the failures are reported together at the end.
    """
    failures = _ActionFailures(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        runtime: EeroRuntime = entry.runtime_data
        for network in runtime.account.networks:
            if target_network and not (
                network.id in target_network or network.name in target_network
            ):
                continue
            await failures.run(entry, action(network))
        await runtime.coordinator(TIER_DAILY).async_request_refresh()
    failures.raise_if_any()


async def _async_create_reservation(service: ServiceCall) -> None:
    data = {ATTR_IP: service.data[ATTR_IP], ATTR_MAC: service.data[ATTR_MAC]}
    if ATTR_DESCRIPTION in service.data:
        data[ATTR_DESCRIPTION] = service.data[ATTR_DESCRIPTION]
    if ATTR_PUBLIC_STATIC_IP in service.data:
        data[ATTR_PUBLIC_STATIC_IP] = service.data[ATTR_PUBLIC_STATIC_IP]
    await _async_network_action(
        service.hass,
        service.data[ATTR_TARGET_NETWORK],
        lambda network: network.async_create_reservation(data),
    )


async def _async_delete_reservation(service: ServiceCall) -> None:
    await _async_network_action(
        service.hass,
        service.data[ATTR_TARGET_NETWORK],
        lambda network: network.async_delete_reservation(
            service.data[ATTR_RESERVATION],
            service.data.get(ATTR_DELETE_FORWARDS),
        ),
    )


async def _async_create_port_forward(service: ServiceCall) -> None:
    data = {
        ATTR_IP: service.data[ATTR_IP],
        ATTR_CLIENT_PORT: service.data[ATTR_CLIENT_PORT],
        ATTR_GATEWAY_PORT: service.data[ATTR_GATEWAY_PORT],
        ATTR_PROTOCOL: service.data[ATTR_PROTOCOL],
        ATTR_ENABLED: service.data[ATTR_ENABLED],
    }
    if ATTR_DESCRIPTION in service.data:
        data[ATTR_DESCRIPTION] = service.data[ATTR_DESCRIPTION]
    await _async_network_action(
        service.hass,
        service.data[ATTR_TARGET_NETWORK],
        lambda network: network.async_create_port_forward(data),
    )


async def _async_delete_port_forward(service: ServiceCall) -> None:
    await _async_network_action(
        service.hass,
        service.data[ATTR_TARGET_NETWORK],
        lambda network: network.async_delete_port_forward(service.data[ATTR_FORWARD]),
    )


async def _async_set_custom_dns(service: ServiceCall) -> None:
    await _async_network_action(
        service.hass,
        service.data[ATTR_TARGET_NETWORK],
        lambda network: network.async_set_custom_dns(
            ipv4=service.data.get(ATTR_IPV4),
            ipv6=service.data.get(ATTR_IPV6),
            automatic=service.data[ATTR_AUTOMATIC],
        ),
    )


def _match_one[T](
    items: list[T],
    reference: str,
    id_of: Callable[[T], str | None],
    name_of: Callable[[T], str | None],
    kind: str,
    placeholders: dict[str, str],
) -> T:
    """The one item whose ID is reference, else whose name is (in any case).

    Raises <kind>_not_found or <kind>_ambiguous: two profiles, or two
    pauses, may share a name, and an action must never guess.
    """
    found = [item for item in items if id_of(item) == reference]
    if not found:
        wanted = reference.strip().lower()
        found = [item for item in items if (name_of(item) or "").strip().lower() == wanted]
    if not found:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=f"{kind}_not_found",
            translation_placeholders=placeholders,
        )
    if len(found) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=f"{kind}_ambiguous",
            translation_placeholders={**placeholders, "count": str(len(found))},
        )
    return found[0]


def _loaded_networks(
    hass: HomeAssistant, target_network: list[str]
) -> list[tuple[ConfigEntry, EeroRuntime, EeroNetwork]]:
    """Every network of a loaded entry that target_network names (all if empty)."""
    found: list[tuple[ConfigEntry, EeroRuntime, EeroNetwork]] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        runtime: EeroRuntime = entry.runtime_data
        for network in runtime.account.networks:
            if target_network and not (
                network.id in target_network or network.name in target_network
            ):
                continue
            found.append((entry, runtime, network))
    return found


async def _async_mapped[T](hass: HomeAssistant, entry: ConfigEntry, request: Awaitable[T]) -> T:
    """Await a read or write, as an action error on failure."""
    failures = _ActionFailures(hass)
    result: list[T] = []

    async def keep() -> None:
        result.append(await request)

    await failures.run(entry, keep())
    failures.raise_if_any()
    return result[0]


async def _async_find_profile(
    hass: HomeAssistant, data: dict[str, Any]
) -> tuple[ConfigEntry, EeroRuntime, EeroProfile]:
    """Read the profiles of every targeted network now; return the one named.

    Every profile is searched, not only those configured as entities. A
    network whose profiles cannot be read does not stop the search on the
    others; its failure is raised only when no profile matched.
    """
    reference = data[ATTR_PROFILE]
    candidates: list[tuple[ConfigEntry, EeroRuntime, EeroProfile]] = []
    failures = _ActionFailures(hass)
    for entry, runtime, network in _loaded_networks(hass, data[ATTR_TARGET_NETWORK]):

        async def read(
            entry: ConfigEntry = entry, runtime: EeroRuntime = runtime, network: EeroNetwork = network
        ) -> None:
            for profile in await network.async_read_profiles():
                candidates.append((entry, runtime, profile))

        await failures.run(entry, read())
    try:
        return _match_one(
            candidates,
            reference,
            lambda item: item[2].id,
            lambda item: item[2].name,
            "profile",
            {"profile": reference},
        )
    except ServiceValidationError as error:
        if error.translation_key == "profile_not_found":
            failures.raise_if_any()
        raise


async def _async_refresh(runtime: EeroRuntime, *tiers: str) -> None:
    await runtime.async_refresh_tiers(tiers)


async def _async_find_schedule(
    hass: HomeAssistant, entry: ConfigEntry, profile: EeroProfile, reference: str
) -> dict[str, Any]:
    """Read the profile's pauses now; return the one with this ID or name."""
    return _match_one(
        await _async_mapped(hass, entry, profile.async_read_schedules()),
        reference,
        pause_id,
        lambda pause: pause.get("name"),
        "schedule",
        {"schedule": reference, "profile": profile.name or str(profile.id)},
    )


async def _async_create_schedule(service: ServiceCall) -> None:
    hass = service.hass
    entry, runtime, profile = await _async_find_profile(hass, dict(service.data))
    failures = _ActionFailures(hass)
    await failures.run(
        entry,
        profile.async_create_schedule(
            service.data[ATTR_NAME],
            [day.capitalize() for day in service.data[ATTR_DAYS]],
            service.data[ATTR_START],
            service.data[ATTR_END],
            service.data[ATTR_ENABLED],
        ),
    )
    await _async_refresh(runtime, TIER_DAILY)
    failures.raise_if_any()


async def _async_update_schedule(service: ServiceCall) -> None:
    hass = service.hass
    entry, runtime, profile = await _async_find_profile(hass, dict(service.data))
    pause = await _async_find_schedule(hass, entry, profile, service.data[ATTR_SCHEDULE])
    changes: dict[str, Any] = {
        key: service.data[key]
        for key in (ATTR_NAME, ATTR_START, ATTR_END, ATTR_ENABLED)
        if key in service.data
    }
    if ATTR_DAYS in service.data:
        changes[ATTR_DAYS] = [day.capitalize() for day in service.data[ATTR_DAYS]]
    failures = _ActionFailures(hass)
    await failures.run(entry, profile.async_update_schedule(pause, changes))
    await _async_refresh(runtime, TIER_DAILY)
    failures.raise_if_any()


async def _async_delete_schedule(service: ServiceCall) -> None:
    hass = service.hass
    entry, runtime, profile = await _async_find_profile(hass, dict(service.data))
    pause = await _async_find_schedule(hass, entry, profile, service.data[ATTR_SCHEDULE])
    failures = _ActionFailures(hass)
    await failures.run(entry, profile.async_delete_schedule(pause))
    await _async_refresh(runtime, TIER_DAILY)
    failures.raise_if_any()


async def _async_create_profile(service: ServiceCall) -> None:
    """Create a profile on each targeted network that has none of that name."""
    hass = service.hass
    name = service.data[ATTR_NAME]
    failures = _ActionFailures(hass)
    for entry, runtime, network in _loaded_networks(hass, service.data[ATTR_TARGET_NETWORK]):

        async def create(network: EeroNetwork = network) -> None:
            profiles = await network.async_read_profiles()
            if any((profile.name or "").strip().lower() == name.lower() for profile in profiles):
                return
            await network.async_create_profile(name)

        await failures.run(entry, create())
        await _async_refresh(runtime, TIER_FAST)
    failures.raise_if_any()


async def _async_rename_profile(service: ServiceCall) -> None:
    hass = service.hass
    entry, runtime, profile = await _async_find_profile(hass, dict(service.data))
    if profile.name == service.data[ATTR_NAME]:
        return
    failures = _ActionFailures(hass)
    await failures.run(entry, profile.async_rename(service.data[ATTR_NAME]))
    await _async_refresh(runtime, TIER_FAST)
    failures.raise_if_any()


async def _async_delete_profile(service: ServiceCall) -> None:
    """Delete a profile that is not configured as entities.

    A configured profile is refused: its entities, and the per-profile reads
    of every poll, would point at a profile that no longer exists. Removing
    it from the integration's options first takes both away.
    """
    hass = service.hass
    entry, runtime, profile = await _async_find_profile(hass, dict(service.data))
    if profile.id in runtime.resources.get(profile.network.known_id, {}).get(CONF_PROFILES, []):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="profile_configured",
            translation_placeholders={"profile": profile.name or str(profile.id)},
        )
    failures = _ActionFailures(hass)
    await failures.run(entry, profile.async_delete())
    await _async_refresh(runtime, TIER_FAST)
    failures.raise_if_any()


_ACTIONS: tuple[tuple[str, Callable[[ServiceCall], Coroutine[Any, Any, None]], Any], ...] = (
    (SERVICE_CREATE_SCHEDULE, _async_create_schedule, CREATE_SCHEDULE_SCHEMA),
    (SERVICE_UPDATE_SCHEDULE, _async_update_schedule, UPDATE_SCHEDULE_SCHEMA),
    (SERVICE_DELETE_SCHEDULE, _async_delete_schedule, DELETE_SCHEDULE_SCHEMA),
    (SERVICE_CREATE_PROFILE, _async_create_profile, CREATE_PROFILE_SCHEMA),
    (SERVICE_RENAME_PROFILE, _async_rename_profile, RENAME_PROFILE_SCHEMA),
    (SERVICE_DELETE_PROFILE, _async_delete_profile, DELETE_PROFILE_SCHEMA),
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_BLOCKED_APPS,
        _async_set_blocked_apps,
        schema=SET_BLOCKED_APPS_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_RESERVATION,
        _async_create_reservation,
        schema=CREATE_RESERVATION_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_RESERVATION,
        _async_delete_reservation,
        schema=DELETE_RESERVATION_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_PORT_FORWARD,
        _async_create_port_forward,
        schema=CREATE_PORT_FORWARD_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_PORT_FORWARD,
        _async_delete_port_forward,
        schema=DELETE_PORT_FORWARD_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CUSTOM_DNS,
        _async_set_custom_dns,
        schema=SET_CUSTOM_DNS_SCHEMA,
    )
    for service, handler, schema in _ACTIONS:
        hass.services.async_register(DOMAIN, service, handler, schema=schema)
