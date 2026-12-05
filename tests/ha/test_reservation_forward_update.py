"""eero.update_reservation, eero.update_port_forward and the full reservation and forward lists.

One network with one DHCP reservation and one port forward. Each update reads
the entry fresh and reads it back after the write, so the routes below are
what eero would answer at the time of the action.
"""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest

import custom_components.eero.api.network as eero_network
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

from conftest import NETWORK_ID, NETWORK_URL, entry_data, network_envelope

WIRED_MAC = "aa:bb:cc:dd:ee:01"
WIRED_URL = f"{NETWORK_URL}/devices/aabbccddee01"
WIRELESS_MAC = "aa:bb:cc:dd:ee:02"
WIRELESS_URL = f"{NETWORK_URL}/devices/aabbccddee02"
KIDS_URL = f"{NETWORK_URL}/profiles/111"
ADULTS_URL = f"{NETWORK_URL}/profiles/222"
PAUSE_URL = f"{KIDS_URL}/schedules/s1"

WIRED = {
    "url": WIRED_URL,
    "mac": WIRED_MAC,
    "ip": "192.0.2.10",
    "wireless": False,
    "nickname": "Office printer",
    "paused": False,
}
WIRELESS = {
    "url": WIRELESS_URL,
    "mac": WIRELESS_MAC,
    "ip": "192.0.2.20",
    "wireless": True,
    "nickname": "Tablet",
    "paused": False,
}


def profiles(kids_devices=None, adults_devices=None) -> list[dict]:
    kids = {"url": KIDS_URL, "name": "Kids", "paused": False}
    adults = {"url": ADULTS_URL, "name": "Adults", "paused": False}
    if kids_devices is not None:
        kids["devices"] = kids_devices
    if adults_devices is not None:
        adults["devices"] = adults_devices
    return [kids, adults]


HOMEWORK = {
    "url": PAUSE_URL,
    "name": "Homework",
    "days": ["Monday", "Tuesday"],
    "start": "16:00",
    "end": "18:00",
    "enabled": True,
}
RESERVATION = {
    "url": f"{NETWORK_URL}/reservations/r1",
    "ip": "192.0.2.10",
    "mac": WIRED_MAC,
    "description": "Office printer",
    "public_static_ip": False,
}
FORWARD = {
    "url": f"{NETWORK_URL}/forwards/f1",
    "ip": "192.0.2.10",
    "client_port": 8080,
    "gateway_port": 8080,
    "protocol": "tcp",
    "description": "Home server",
    "enabled": True,
}


@pytest.fixture(autouse=True)
def no_confirm_delay(monkeypatch) -> None:
    monkeypatch.setattr(eero_network, "CONFIRM_DELAY", 0)


@pytest.fixture
async def sdk(hass, sdk_factory):
    sdk = sdk_factory(
        {
            "networks.get_network": network_envelope(
                resources={
                    "settings": f"{NETWORK_URL}/settings",
                    "profiles": f"{NETWORK_URL}/profiles",
                }
            ),
            "devices.get_devices": [WIRED, WIRELESS],
            "profiles.get_profiles": profiles(
                kids_devices=[{"url": WIRED_URL, "mac": WIRED_MAC}], adults_devices=[]
            ),
            "schedule.get_schedules": [HOMEWORK],
            "blacklist.get_blacklist": [],
            "reservations.get_reservations": [RESERVATION],
            "forwards.get_forwards": [FORWARD],
            "dns.get_dns_settings": {
                "dns": {"mode": "automatic"},
                "ipv6": {"name_servers": {"mode": "automatic"}},
            },
            **{
                write: {}
                for write in (
                    "profiles.create_profile",
                    "profiles.rename_profile",
                    "profiles.delete_profile",
                    "devices.pause_device",
                    "blacklist.add_to_blacklist",
                    "blacklist.remove_from_blacklist",
                    "reservations.update_reservation",
                    "forwards.update_forward",
                    "schedule.create_schedule",
                    "schedule.update_schedule",
                    "schedule.delete_schedule",
                )
            },
        }
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        minor_version=0,
        data=entry_data(
            **{
                CONF_RESOURCES: {
                    NETWORK_ID: {
                        CONF_BACKUP_NETWORKS: [],
                        CONF_EEROS: [],
                        CONF_PROFILES: ["111"],
                        CONF_WIRED_CLIENTS: [],
                        CONF_WIRED_CLIENTS_FILTER: CONF_FILTER_EXCLUDE,
                        CONF_WIRELESS_CLIENTS: [],
                        CONF_WIRELESS_CLIENTS_FILTER: CONF_FILTER_INCLUDE,
                    }
                }
            }
        ),
        options={},
        unique_id="someone@example.com",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sdk.calls.clear()
    return sdk


WRITE_METHODS = {
    "set_profile_devices",
    "create_profile",
    "rename_profile",
    "delete_profile",
    "pause_device",
    "add_to_blacklist",
    "remove_from_blacklist",
    "update_reservation",
    "update_forward",
    "create_schedule",
    "update_schedule",
    "delete_schedule",
}


def writes(sdk) -> list[tuple]:
    return [
        (method, args, kwargs)
        for _domain, method, args, kwargs in sdk.calls
        if method in WRITE_METHODS
    ]


async def call(hass, service: str, **fields) -> None:
    await hass.services.async_call(DOMAIN, service, fields, blocking=True)
    await hass.async_block_till_done()


def _sensor_attributes(hass, key: str) -> dict:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{NETWORK_ID}-{key}")
    assert entity_id is not None, key
    return dict(hass.states.get(entity_id).attributes)


async def test_the_count_sensors_list_every_entry(hass, sdk) -> None:
    reservations = _sensor_attributes(hass, "reservation_count")
    assert reservations["reservations"] == {"r1": "Office printer"}
    assert reservations["reservation_list"] == [
        {
            "id": "r1",
            "description": "Office printer",
            "ip": "192.0.2.10",
            "mac": WIRED_MAC,
            "public_static_ip": False,
        }
    ]
    forwards = _sensor_attributes(hass, "forward_count")
    assert forwards["forward_list"] == [
        {
            "id": "f1",
            "client_port": 8080,
            "description": "Home server",
            "enabled": True,
            "gateway_port": 8080,
            "ip": "192.0.2.10",
            "protocol": "tcp",
        }
    ]


async def test_update_reservation_sends_every_field_and_confirms(hass, sdk) -> None:
    moved = {**RESERVATION, "ip": "192.0.2.11"}
    sdk.set_route("reservations.get_reservations", ([RESERVATION], [moved]))

    await call(
        hass, "update_reservation", target_network=NETWORK_ID, reservation="r1", ip="192.0.2.11"
    )

    assert writes(sdk) == [
        (
            "update_reservation",
            (
                RESERVATION["url"],
                {
                    "description": "Office printer",
                    "ip": "192.0.2.11",
                    "mac": WIRED_MAC,
                    "public_static_ip": False,
                },
            ),
            {},
        )
    ]


async def test_an_update_that_does_not_read_back_is_reported(hass, sdk) -> None:
    """eero can answer 200 to a write it drops."""
    with pytest.raises(HomeAssistantError, match="still reports the old values"):
        await call(
            hass,
            "update_reservation",
            target_network=NETWORK_ID,
            reservation="r1",
            description="Lab printer",
        )

    assert len(writes(sdk)) == 1
    reads = [m for _d, m, _a, _k in sdk.calls if m == "get_reservations"]
    # The read before the write, the confirming reads, then the daily refresh.
    assert len(reads) >= 1 + eero_network.CONFIRM_READS


async def test_an_unchanged_reservation_is_not_written(hass, sdk) -> None:
    await call(
        hass,
        "update_reservation",
        target_network=NETWORK_ID,
        reservation="r1",
        description="Office printer",
    )

    assert writes(sdk) == []


async def test_an_unknown_reservation_is_reported(hass, sdk) -> None:
    with pytest.raises(HomeAssistantError, match="No reservation with ID r9"):
        await call(
            hass, "update_reservation", target_network=NETWORK_ID, reservation="r9", ip="192.0.2.12"
        )


async def test_update_port_forward(hass, sdk) -> None:
    disabled = {**FORWARD, "enabled": False}
    sdk.set_route("forwards.get_forwards", ([FORWARD], [disabled]))

    await call(
        hass, "update_port_forward", target_network=NETWORK_ID, forward="f1", enabled=False
    )

    body = {key: value for key, value in disabled.items() if key != "url"}
    assert writes(sdk) == [("update_forward", (FORWARD["url"], body), {})]


async def test_mac_ip_and_protocol_in_another_spelling_still_confirm(hass, sdk) -> None:
    """eero stores lowercase, colon-separated MACs: an uppercase one is not a mismatch."""
    moved = {**RESERVATION, "mac": "aa:bb:cc:dd:ee:09"}
    sdk.set_route("reservations.get_reservations", ([RESERVATION], [moved]))

    await call(
        hass,
        "update_reservation",
        target_network=NETWORK_ID,
        reservation="r1",
        mac="AA-BB-CC-DD-EE-09",
    )

    ((_method, (_url, body), _kwargs),) = writes(sdk)
    assert body["mac"] == "aa:bb:cc:dd:ee:09"


async def test_an_unchanged_value_in_another_spelling_is_not_written(hass, sdk) -> None:
    await call(
        hass,
        "update_reservation",
        target_network=NETWORK_ID,
        reservation="r1",
        mac=WIRED_MAC.upper(),
    )
    await call(
        hass, "update_port_forward", target_network=NETWORK_ID, forward="f1", protocol="TCP"
    )

    assert writes(sdk) == []


async def test_a_stored_value_in_another_spelling_still_confirms(hass, sdk) -> None:
    """The read-back compares canonical forms on both sides."""
    stored_upper = {**FORWARD, "protocol": "UDP"}
    sdk.set_route("forwards.get_forwards", ([FORWARD], [stored_upper]))

    await call(
        hass, "update_port_forward", target_network=NETWORK_ID, forward="f1", protocol="udp"
    )

    assert len(writes(sdk)) == 1


