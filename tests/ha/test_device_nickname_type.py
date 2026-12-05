"""Naming a client and setting its type: the two actions and the two client entities.

One network, two clients: a wired one configured as entities (the exclude
filter takes every wired client) and a wireless one that is not (the include
filter lists none), which the actions still reach.
"""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest

from custom_components.eero.api.const import DEVICE_TYPES
from custom_components.eero.const import (
    CONF_BACKUP_NETWORKS,
    CONF_EEROS,
    CONF_FILTER_EXCLUDE,
    CONF_FILTER_INCLUDE,
    CONF_PROFILES,
    CONF_RESOURCES,
    CONF_WIRED_CLIENTS,
    CONF_WIRED_CLIENTS_FILTER,
    CONF_WIRELESS_CLIENTS,
    CONF_WIRELESS_CLIENTS_FILTER,
    DOMAIN,
)
from eero.exceptions import EeroAPIException

from conftest import NETWORK_ID, NETWORK_URL, entry_data, network_envelope

WIRED_MAC = "aa:bb:cc:dd:ee:01"
WIRED_ID = "aabbccddee01"
WIRELESS_MAC = "aa:bb:cc:dd:ee:02"
WIRELESS_IP = "192.0.2.20"

WIRED = {
    "url": f"{NETWORK_URL}/devices/{WIRED_ID}",
    "mac": WIRED_MAC,
    "ip": "192.0.2.10",
    "wireless": False,
    "nickname": "Office printer",
    "device_type": "printer",
}
WIRELESS = {
    "url": f"{NETWORK_URL}/devices/aabbccddee02",
    "mac": WIRELESS_MAC,
    "ip": WIRELESS_IP,
    "wireless": True,
    "hostname": "esp32-proxy",
    "device_type": "generic",
}


def _entry_data() -> dict:
    return entry_data(
        **{
            CONF_RESOURCES: {
                NETWORK_ID: {
                    CONF_BACKUP_NETWORKS: [],
                    CONF_EEROS: [],
                    CONF_PROFILES: [],
                    CONF_WIRED_CLIENTS: [],
                    CONF_WIRED_CLIENTS_FILTER: CONF_FILTER_EXCLUDE,
                    CONF_WIRELESS_CLIENTS: [],
                    CONF_WIRELESS_CLIENTS_FILTER: CONF_FILTER_INCLUDE,
                }
            }
        }
    )


@pytest.fixture
def devices() -> list[dict]:
    return [WIRED, WIRELESS]


@pytest.fixture
async def sdk(hass, sdk_factory, devices):
    """A loaded entry; the two writes are recorded and answered empty."""
    sdk = sdk_factory(
        {
            "networks.get_network": network_envelope(),
            "devices.get_devices": devices,
            "blacklist.get_blacklist": [],
            "devices.set_device_nickname": {},
            "devices.set_device_type": {},
        }
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        minor_version=0,
        data=_entry_data(),
        options={},
        unique_id="someone@example.com",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sdk.calls.clear()
    return sdk


def writes(sdk) -> list[tuple]:
    return [
        (method, args)
        for domain, method, args, _kwargs in sdk.calls
        if domain == "devices" and method.startswith("set_")
    ]


async def call(hass, service: str, **fields) -> None:
    await hass.services.async_call(DOMAIN, service, fields, blocking=True)
    await hass.async_block_till_done()


@pytest.mark.parametrize("mac", [WIRELESS_MAC, "AA-BB-CC-DD-EE-02", "aabbccddee02"])
async def test_nickname_by_mac_in_any_notation(hass, sdk, mac) -> None:
    """A device that has no entities yet is still found, by its MAC."""
    await call(hass, "set_device_nickname", mac=mac, nickname="  Bluetooth proxy ")

    assert writes(sdk) == [
        ("set_device_nickname", (NETWORK_ID, WIRELESS_MAC, "Bluetooth proxy"))
    ]


async def test_type_by_ip(hass, sdk) -> None:
    await call(hass, "set_device_type", ip=WIRELESS_IP, device_type="hub")

    assert writes(sdk) == [("set_device_type", (NETWORK_ID, WIRELESS_MAC, "hub"))]


async def test_by_the_clients_own_device(hass, sdk) -> None:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, WIRED_ID), entry.entry_id
    )
    assert device is not None

    await call(hass, "set_device_nickname", device_id=device.id, nickname="Front desk printer")

    assert writes(sdk) == [
        ("set_device_nickname", (NETWORK_ID, WIRED_MAC, "Front desk printer"))
    ]


async def test_by_another_integrations_device_listing_the_mac(hass, sdk) -> None:
    """An ESPHome node's own device carries its MAC as a connection."""
    other = MockConfigEntry(domain="esphome")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, WIRELESS_MAC.upper())},
        name="Bluetooth proxy",
    )

    await call(hass, "set_device_type", device_id=device.id, device_type="network_equipment")

    assert writes(sdk) == [
        ("set_device_type", (NETWORK_ID, WIRELESS_MAC, "network_equipment"))
    ]


async def test_by_an_entity_of_the_device(hass, sdk) -> None:
    entity_id = er.async_get(hass).async_get_entity_id(
        "text", DOMAIN, f"{NETWORK_ID}-{WIRED_ID}-nickname"
    )
    assert entity_id is not None

    await call(hass, "set_device_type", entity_id=entity_id, device_type="desktop_computer")

    assert writes(sdk) == [
        ("set_device_type", (NETWORK_ID, WIRED_MAC, "desktop_computer"))
    ]


async def test_every_given_way_must_match(hass, sdk) -> None:
    """A MAC and an IP of two different devices name no device."""
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "set_device_nickname", mac=WIRED_MAC, ip=WIRELESS_IP, nickname="X")

    assert raised.value.translation_key == "device_not_found"
    assert writes(sdk) == []


async def test_target_network_limits_the_search(hass, sdk) -> None:
    with pytest.raises(ServiceValidationError) as raised:
        await call(
            hass, "set_device_nickname", mac=WIRED_MAC, target_network="Elsewhere", nickname="X"
        )

    assert raised.value.translation_key == "device_not_found"


@pytest.mark.parametrize(
    "devices", [[WIRED, {**WIRELESS, "ip": WIRED["ip"], "connected": False}]]
)
async def test_two_matches_write_nothing(hass, sdk) -> None:
    """eero keeps an old IP on an offline device: an IP can name two devices."""
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "set_device_nickname", ip=WIRED["ip"], nickname="X")

    assert raised.value.translation_key == "device_ambiguous"
    assert raised.value.translation_placeholders["count"] == "2"
    assert writes(sdk) == []


async def test_an_unchanged_value_is_not_written(hass, sdk) -> None:
    """Read-compare-skip: the stored nickname and type already match."""
    await call(hass, "set_device_nickname", mac=WIRED_MAC, nickname="Office printer")
    await call(hass, "set_device_type", mac=WIRED_MAC, device_type="printer")

    assert writes(sdk) == []


async def test_an_unknown_device_type_is_refused(hass, sdk) -> None:
    with pytest.raises(Exception, match="device_type"):
        await call(hass, "set_device_type", mac=WIRED_MAC, device_type="spaceship")

    assert writes(sdk) == []


async def test_a_device_must_be_named(hass, sdk) -> None:
    with pytest.raises(Exception, match="at least one of"):
        await call(hass, "set_device_nickname", nickname="X")


async def test_a_blank_nickname_is_refused(hass, sdk) -> None:
    with pytest.raises(Exception, match="nickname"):
        await call(hass, "set_device_nickname", mac=WIRED_MAC, nickname="   ")


async def test_an_api_error_is_reported(hass, sdk) -> None:
    sdk.set_route("devices.set_device_nickname", EeroAPIException(500, "boom"))

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "set_device_nickname", mac=WIRED_MAC, nickname="Lab printer")

    assert raised.value.translation_key == "api_error"


async def test_nickname_text_entity(hass, sdk) -> None:
    """Only configured clients get the entity; the network gets none."""
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("text", DOMAIN, f"{NETWORK_ID}-{WIRED_ID}-nickname")
    assert entity_id is not None
    assert registry.async_get_entity_id("text", DOMAIN, f"{NETWORK_ID}-nickname") is None
    assert (
        registry.async_get_entity_id("text", DOMAIN, f"{NETWORK_ID}-aabbccddee02-nickname")
        is None
    )
    assert hass.states.get(entity_id).state == "Office printer"

    await hass.services.async_call(
        "text", "set_value", {"entity_id": entity_id, "value": "Lab printer"}, blocking=True
    )

    assert writes(sdk) == [("set_device_nickname", (NETWORK_ID, WIRED_MAC, "Lab printer"))]


async def test_device_type_select_entity(hass, sdk) -> None:
    entity_id = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{NETWORK_ID}-{WIRED_ID}-device_type"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state.state == "printer"
    assert state.attributes["options"] == list(DEVICE_TYPES)

    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity_id, "option": "hub"}, blocking=True
    )

    assert writes(sdk) == [("set_device_type", (NETWORK_ID, WIRED_MAC, "hub"))]
