"""eero.set_device_profile, eero.pause_device and eero.block_device on any device.

One network with two profiles ("Kids", configured as entities, and "Adults",
not configured) and two clients: a wired one in Kids, tracked as entities,
and a wireless one in no profile that is not tracked, which the device
actions still reach. Every action reads profiles and pauses fresh, so the
routes below are what eero would answer at the time of the action.
"""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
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
from helpers import ProfileStore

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
def store() -> ProfileStore:
    """eero's profiles: writes change what the next read returns."""
    return ProfileStore(
        profiles(kids_devices=[{"url": WIRED_URL, "mac": WIRED_MAC}], adults_devices=[])
    )


@pytest.fixture
async def sdk(hass, sdk_factory, store):
    sdk = sdk_factory(
        {
            "networks.get_network": network_envelope(
                resources={
                    "settings": f"{NETWORK_URL}/settings",
                    "profiles": f"{NETWORK_URL}/profiles",
                }
            ),
            "devices.get_devices": [WIRED, WIRELESS],
            "profiles.get_profiles": store.get,
            "profiles.set_profile_devices": store.set,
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


# --- set_device_profile ---------------------------------------------------


async def test_move_a_device_from_one_profile_to_another(hass, sdk, store) -> None:
    """Only the gaining profile is written: eero takes the device out of the old one.

    Writing the losing profile first is what eero refused with
    error.form.errors. The move is read back afterwards.
    """
    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="adults")

    assert writes(sdk) == [("set_profile_devices", (NETWORK_ID, "222", [WIRED_URL]), {})]
    reads = [c for c in sdk.calls if c[1] == "get_profiles"]
    assert len(reads) >= 2  # the action's read and the read-back (then a refresh)
    assert store.profiles[0]["devices"] == []


async def test_a_device_eero_leaves_in_its_old_profile_is_an_error(hass, sdk, store) -> None:
    """Not cleaned up: writing the old profile without it is the write eero refuses."""
    store.moves = False

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "set_device_profile", mac=WIRED_MAC, profile="adults")

    assert raised.value.translation_key == "api_error"
    assert writes(sdk) == [("set_profile_devices", (NETWORK_ID, "222", [WIRED_URL]), {})]


async def test_a_move_eero_does_not_keep_is_an_error(hass, sdk, store) -> None:
    store.accepts = False

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "set_device_profile", mac=WIRED_MAC, profile="adults")

    assert raised.value.translation_key == "api_error"
    assert writes(sdk) == [("set_profile_devices", (NETWORK_ID, "222", [WIRED_URL]), {})]
    reads = [c for c in sdk.calls if c[1] == "get_profiles"]
    assert len(reads) >= 1 + eero_network.CONFIRM_READS


async def test_a_profile_named_unassigned_is_a_profile(hass, sdk, store) -> None:
    """A real profile called "Unassigned" is joined, not read as "no profile"."""
    store.profiles.append(
        {"url": f"{NETWORK_URL}/profiles/333", "name": "Unassigned", "devices": []}
    )

    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="unassigned")

    assert writes(sdk) == [("set_profile_devices", (NETWORK_ID, "333", [WIRED_URL]), {})]


async def test_leaving_a_profile_named_unassigned_for_another(hass, sdk, store) -> None:
    """The live case: from a profile named "Unassigned" to one with other devices."""
    store.profiles[0]["devices"] = [{"url": WIRELESS_URL, "mac": WIRELESS_MAC}]
    store.profiles.append(
        {
            "url": f"{NETWORK_URL}/profiles/333",
            "name": "Unassigned",
            "devices": [
                {"url": WIRED_URL, "mac": WIRED_MAC},
                {"url": f"{NETWORK_URL}/devices/aabbccddee03"},
            ],
        }
    )

    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="Kids")

    assert writes(sdk) == [
        ("set_profile_devices", (NETWORK_ID, "111", [WIRELESS_URL, WIRED_URL]), {})
    ]
    assert store.profiles[2]["devices"] == [{"url": f"{NETWORK_URL}/devices/aabbccddee03"}]


async def test_each_device_is_sent_once(hass, sdk, store) -> None:
    store.profiles[1]["devices"] = [
        {"url": WIRELESS_URL},
        {"url": WIRELESS_URL.replace("/2.2/", "/2.3/")},
    ]

    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="Adults")

    assert writes(sdk) == [
        ("set_profile_devices", (NETWORK_ID, "222", [WIRELESS_URL, WIRED_URL]), {})
    ]


async def test_an_untracked_device_joins_a_profile_by_id(hass, sdk) -> None:
    await call(hass, "set_device_profile", ip="192.0.2.20", profile="111")

    assert writes(sdk) == [
        ("set_profile_devices", (NETWORK_ID, "111", [WIRED_URL, WIRELESS_URL]), {})
    ]


@pytest.mark.parametrize("profile", ["", None, "none", "None", "UNASSIGNED"])
async def test_no_profile_is_refused_with_the_reason(hass, sdk, profile) -> None:
    """eero refuses the write that drops a device from a profile's list.

    No other way to clear a device's profile has been seen working live, so
    the action says so instead of sending a write eero answers with
    error.form.errors, and reads nothing either.
    """
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "set_device_profile", mac=WIRED_MAC, profile=profile)

    assert raised.value.translation_key == "no_profile_unsupported"
    assert writes(sdk) == []


async def test_already_in_the_profile_writes_nothing(hass, sdk) -> None:
    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="Kids")

    assert writes(sdk) == []


async def test_a_profile_list_that_cannot_be_read_is_not_rewritten(hass, sdk) -> None:
    """A profile without its device list would lose its other devices."""
    sdk.set_route("profiles.get_profiles", profiles(adults_devices=[]))

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "set_device_profile", mac=WIRELESS_MAC, profile="Kids")

    assert raised.value.translation_key == "api_error"
    assert writes(sdk) == []


async def test_the_profile_field_is_required(hass, sdk) -> None:
    with pytest.raises(Exception, match="profile"):
        await call(hass, "set_device_profile", mac=WIRED_MAC)


async def test_an_unknown_profile_is_refused(hass, sdk) -> None:
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "set_device_profile", mac=WIRED_MAC, profile="Teens")

    assert raised.value.translation_key == "profile_not_found"
    assert writes(sdk) == []


async def test_two_profiles_of_one_name_are_refused(hass, sdk) -> None:
    sdk.set_route(
        "profiles.get_profiles",
        [
            {"url": KIDS_URL, "name": "Kids", "devices": []},
            {"url": ADULTS_URL, "name": "kids", "devices": []},
        ],
    )

    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "set_device_profile", mac=WIRED_MAC, profile="Kids")

    assert raised.value.translation_key == "profile_ambiguous"
    assert writes(sdk) == []


# --- pause_device / block_device -------------------------------------------


async def test_pause_and_resume_any_device(hass, sdk) -> None:
    await call(hass, "pause_device", mac=WIRELESS_MAC, paused=True)
    await call(hass, "pause_device", mac=WIRELESS_MAC, paused=False)

    assert writes(sdk) == [("pause_device", (NETWORK_ID, WIRELESS_MAC, True), {})]


async def test_block_and_unblock_any_device(hass, sdk) -> None:
    await call(hass, "block_device", ip="192.0.2.20", blocked=False)
    await call(hass, "block_device", ip="192.0.2.20", blocked=True)

    assert writes(sdk) == [("add_to_blacklist", (NETWORK_ID, WIRELESS_MAC), {})]

    sdk.calls.clear()
    sdk.set_route("blacklist.get_blacklist", [{"mac": WIRELESS_MAC}])
    await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()
    sdk.calls.clear()

    await call(hass, "block_device", ip="192.0.2.20", blocked=False)

    assert writes(sdk) == [("remove_from_blacklist", (NETWORK_ID, WIRELESS_MAC), {})]


async def test_a_profile_named_none_is_a_profile(hass, sdk, store) -> None:
    store.profiles.append({"url": f"{NETWORK_URL}/profiles/333", "name": "None", "devices": []})

    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="none")

    assert writes(sdk) == [("set_profile_devices", (NETWORK_ID, "333", [WIRED_URL]), {})]


async def test_block_device_reads_the_block_list_when_the_daily_tier_has_not(
    hass, sdk_factory
) -> None:
    """No tracked client: the daily tier does not read the block list."""
    sdk = sdk_factory(
        {
            "devices.get_devices": [WIRELESS],
            "blacklist.get_blacklist": [],
            "blacklist.add_to_blacklist": {},
            "blacklist.remove_from_blacklist": {},
        }
    )
    entry = MockConfigEntry(
        domain=DOMAIN, version=3, minor_version=0, data=entry_data(),
        options={}, unique_id="someone@example.com",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not any(m == "get_blacklist" for _d, m, _a, _k in sdk.calls)
    sdk.calls.clear()

    await call(hass, "block_device", mac=WIRELESS_MAC, blocked=False)
    assert writes(sdk) == []
    assert [m for _d, m, _a, _k in sdk.calls if m == "get_blacklist"] == ["get_blacklist"]

    sdk.set_route("blacklist.get_blacklist", [{"mac": WIRELESS_MAC}])
    await call(hass, "block_device", mac=WIRELESS_MAC, blocked=True)
    assert writes(sdk) == []

    await call(hass, "block_device", mac=WIRELESS_MAC, blocked=False)
    assert writes(sdk) == [("remove_from_blacklist", (NETWORK_ID, WIRELESS_MAC), {})]


