"""Actions on any device, profile and scheduled pause, and the full reservation lists.

One network with two profiles ("Kids", configured as entities, and "Adults",
not configured) and two clients: a wired one in Kids, tracked as entities,
and a wireless one in no profile that is not tracked, which the device
actions still reach. Every action reads profiles and pauses fresh, so the
routes below are what eero would answer at the time of the action.
"""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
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

from custom_components.eero.const import CONF_MISCELLANEOUS, CONF_NETWORKS
from eero.exceptions import EeroAPIException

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


# --- reservations and port forwards ----------------------------------------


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


# --- scheduled pauses --------------------------------------------------------


async def test_the_profile_lists_its_scheduled_pauses(hass, sdk) -> None:
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{NETWORK_ID}-111-scheduled_pause_count"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state.state == "1"
    assert state.attributes["schedules"] == [
        {
            "id": "s1",
            "name": "Homework",
            "days": ["Monday", "Tuesday"],
            "start": "16:00",
            "end": "18:00",
            "enabled": True,
        }
    ]


async def test_create_schedule(hass, sdk) -> None:
    await call(
        hass,
        "create_schedule",
        profile="Kids",
        name="School night",
        days=["Sunday", "monday"],
        start="21:00",
        end="06:30",
    )

    assert writes(sdk) == [
        (
            "create_schedule",
            (NETWORK_ID, "111"),
            {
                "name": "School night",
                "days": ["Sunday", "Monday"],
                "start": "21:00",
                "end": "06:30",
                "enabled": True,
            },
        )
    ]


async def test_an_identical_schedule_is_not_created_again(hass, sdk) -> None:
    await call(
        hass,
        "create_schedule",
        profile="Kids",
        name="homework",
        days=["tuesday", "monday"],
        start="16:00",
        end="18:00",
    )

    assert writes(sdk) == []


async def test_an_unknown_day_is_refused(hass, sdk) -> None:
    with pytest.raises(Exception, match="days"):
        await call(
            hass,
            "create_schedule",
            profile="Kids",
            name="X",
            days=["Funday"],
            start="16:00",
            end="18:00",
        )


async def test_update_schedule_by_name(hass, sdk) -> None:
    await call(hass, "update_schedule", profile="Kids", schedule="Homework", end="18:30")

    assert writes(sdk) == [("update_schedule", (HOMEWORK,), {"end": "18:30"})]


async def test_update_schedule_by_id_with_nothing_changed(hass, sdk) -> None:
    await call(
        hass,
        "update_schedule",
        profile="111",
        schedule="s1",
        days=["tuesday", "Monday"],
        enabled=True,
    )

    assert writes(sdk) == []


async def test_delete_schedule(hass, sdk) -> None:
    await call(hass, "delete_schedule", profile="Kids", schedule="s1")

    assert writes(sdk) == [("delete_schedule", (HOMEWORK,), {})]


async def test_an_unknown_schedule_is_refused(hass, sdk) -> None:
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "delete_schedule", profile="Kids", schedule="Chores")

    assert raised.value.translation_key == "schedule_not_found"


async def test_two_schedules_of_one_name_are_refused(hass, sdk) -> None:
    sdk.set_route(
        "schedule.get_schedules",
        [HOMEWORK, {**HOMEWORK, "url": f"{KIDS_URL}/schedules/s2", "days": ["Friday"]}],
    )

    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "delete_schedule", profile="Kids", schedule="Homework")

    assert raised.value.translation_key == "schedule_ambiguous"
    assert writes(sdk) == []


# --- profiles ---------------------------------------------------------------


async def test_create_profile(hass, sdk) -> None:
    await call(hass, "create_profile", target_network="TestNetwork", name="Guests")
    await call(hass, "create_profile", target_network="TestNetwork", name="kids")

    assert writes(sdk) == [("create_profile", (NETWORK_ID, "Guests"), {})]


async def test_rename_profile(hass, sdk) -> None:
    await call(hass, "rename_profile", profile="Adults", name="Grown-ups")
    await call(hass, "rename_profile", profile="Kids", name="Kids")

    assert writes(sdk) == [("rename_profile", (NETWORK_ID, "222", "Grown-ups"), {})]


async def test_delete_profile(hass, sdk) -> None:
    await call(hass, "delete_profile", profile="222")

    assert writes(sdk) == [("delete_profile", (NETWORK_ID, "222"), {})]


async def test_target_network_limits_the_profile_search(hass, sdk) -> None:
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "delete_profile", profile="Kids", target_network="Elsewhere")

    assert raised.value.translation_key == "profile_not_found"
    assert writes(sdk) == []


# --- review follow-ups -------------------------------------------------------


async def test_a_profile_named_none_is_a_profile(hass, sdk, store) -> None:
    store.profiles.append({"url": f"{NETWORK_URL}/profiles/333", "name": "None", "devices": []})

    await call(hass, "set_device_profile", mac=WIRED_MAC, profile="none")

    assert writes(sdk) == [("set_profile_devices", (NETWORK_ID, "333", [WIRED_URL]), {})]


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


async def test_a_configured_profile_is_not_deleted(hass, sdk) -> None:
    """Kids is selected in the options: its entities and polls still use it."""
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, "delete_profile", profile="Kids")

    assert raised.value.translation_key == "profile_configured"
    assert writes(sdk) == []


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


SECOND_ID = "7654321"


async def _two_networks(hass, sdk_factory, profiles_route):
    """One entry with two networks; profiles answered by profiles_route."""
    def network_route(args, _kwargs) -> dict:
        url = f"/2.2/networks/{args[0]}"
        return network_envelope(
            url=url,
            name={NETWORK_ID: "TestNetwork", SECOND_ID: "Second"}[args[0]],
            resources={"settings": f"{url}/settings", "profiles": f"{url}/profiles"},
        )

    sdk = sdk_factory(
        {
            "networks.get_network": network_route,
            "profiles.get_profiles": profiles_route,
            "profiles.rename_profile": {},
        }
    )
    data = entry_data(**{CONF_NETWORKS: [NETWORK_ID, SECOND_ID]})
    data[CONF_RESOURCES][SECOND_ID] = data[CONF_RESOURCES][NETWORK_ID]
    data[CONF_MISCELLANEOUS][SECOND_ID] = data[CONF_MISCELLANEOUS][NETWORK_ID]
    entry = MockConfigEntry(
        domain=DOMAIN, version=3, minor_version=0, data=data,
        options={}, unique_id="someone@example.com",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sdk.calls.clear()
    return sdk


def _second_only(args, _kwargs) -> list:
    if args[0] == NETWORK_ID:
        raise EeroAPIException(500, "profiles unreadable")
    return [{"url": f"/2.2/networks/{SECOND_ID}/profiles/333", "name": "Teens", "devices": []}]


async def test_an_unreadable_network_does_not_stop_the_profile_search(
    hass, sdk_factory
) -> None:
    sdk = await _two_networks(hass, sdk_factory, _second_only)

    await call(hass, "rename_profile", profile="Teens", name="Teenagers")

    assert writes(sdk) == [("rename_profile", (SECOND_ID, "333", "Teenagers"), {})]


async def test_with_no_match_the_unreadable_network_is_reported(hass, sdk_factory) -> None:
    sdk = await _two_networks(hass, sdk_factory, _second_only)

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "rename_profile", profile="Kids", name="Children")

    assert raised.value.translation_key == "api_error"
    assert "profiles unreadable" in str(raised.value.translation_placeholders)
    assert writes(sdk) == []
