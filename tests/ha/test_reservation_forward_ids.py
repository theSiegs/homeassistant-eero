"""Reservation and port-forward IDs are found on the count sensors (#53).

The delete actions need eero's own ID for the entry. It is listed, with
the entry's description, in an attribute of the Reservations and Port
forwards sensors; IPs, MACs and the network ID are not. A second attribute
lists each entry in full (IP, MAC, ports), still without the network ID.
"""

from __future__ import annotations

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eero.const import DOMAIN, TIER_DAILY

from conftest import NETWORK_ID, NETWORK_URL, entry_data

IP = "192.0.2.77"
MAC = "02:00:00:00:77:77"


class FakeEeroLists:
    """The network's reservation and forward lists, changed by the writes."""

    def __init__(self) -> None:
        self.reservations: list[dict] = []
        self.forwards: list[dict] = []

    def create_reservation(self, args, _kwargs) -> dict:
        self.reservations.append(
            {"url": f"{NETWORK_URL}/reservations/8800551", **args[1]}
        )
        return {}

    def create_forward(self, args, _kwargs) -> dict:
        self.forwards.append({"url": f"{NETWORK_URL}/forwards/9900661", **args[1]})
        return {}

    def delete_reservation(self, args, _kwargs) -> dict:
        self.reservations = [
            r for r in self.reservations if not r["url"].endswith(f"/{args[1]}")
        ]
        return {}

    def delete_forward(self, args, _kwargs) -> dict:
        self.forwards = [
            f for f in self.forwards if not f["url"].endswith(f"/{args[1]}")
        ]
        return {}


async def test_ids_on_sensors_round_trip_through_the_delete_actions(
    hass, sdk_factory
) -> None:
    """Create both, read each ID off its sensor, delete both by that ID."""
    lists = FakeEeroLists()
    sdk = sdk_factory(
        {
            "reservations.get_reservations": lambda *_: list(lists.reservations),
            "forwards.get_forwards": lambda *_: list(lists.forwards),
            "reservations.create_reservation": lists.create_reservation,
            "forwards.create_forward": lists.create_forward,
            "reservations.delete_reservation": lists.delete_reservation,
            "forwards.delete_forward": lists.delete_forward,
        }
    )
    entry = MockConfigEntry(
        domain=DOMAIN, version=3, minor_version=0, data=entry_data(),
        options={}, unique_id="someone@example.com",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    daily = entry.runtime_data.coordinator(TIER_DAILY)

    registry = er.async_get(hass)
    reservations_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{NETWORK_ID}-reservation_count"
    )
    forwards_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{NETWORK_ID}-forward_count"
    )
    assert reservations_id and forwards_id
    assert hass.states.get(reservations_id).attributes["reservations"] == {}
    assert hass.states.get(forwards_id).attributes["forwards"] == {}

    await hass.services.async_call(
        DOMAIN, "create_reservation",
        {"target_network": NETWORK_ID, "ip": IP, "mac": MAC,
         "description": "Office printer"},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "create_port_forward",
        {"target_network": NETWORK_ID, "ip": IP, "client_port": 8080,
         "gateway_port": 8080, "protocol": "tcp", "description": "Home server"},
        blocking=True,
    )
    await daily.async_refresh()
    await hass.async_block_till_done()

    reservations = hass.states.get(reservations_id)
    forwards = hass.states.get(forwards_id)
    assert reservations.state == "1"
    assert forwards.state == "1"
    assert reservations.attributes["reservations"] == {"8800551": "Office printer"}
    assert forwards.attributes["forwards"] == {"9900661": "Home server"}
    # The ID attributes carry no IP, MAC or network ID. The full lists carry
    # the IP and MAC, by design, but never the entry URL with the network ID.
    for state, key in ((reservations, "reservations"), (forwards, "forwards")):
        for private_value in (IP, MAC, NETWORK_ID):
            assert private_value not in str(state.attributes[key])
        assert NETWORK_ID not in str(state.attributes)
    assert reservations.attributes["reservation_list"][0]["ip"] == IP
    assert forwards.attributes["forward_list"][0]["gateway_port"] == 8080

    (reservation,) = reservations.attributes["reservations"]
    (forward,) = forwards.attributes["forwards"]
    sdk.calls.clear()
    await hass.services.async_call(
        DOMAIN, "delete_reservation",
        {"target_network": NETWORK_ID, "reservation": reservation}, blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "delete_port_forward",
        {"target_network": NETWORK_ID, "forward": forward}, blocking=True,
    )
    deletes = [
        (f"{domain}.{method}", args[1])
        for domain, method, args, _ in sdk.calls
        if method.startswith("delete_")
    ]
    assert deletes == [
        ("reservations.delete_reservation", "8800551"),
        ("forwards.delete_forward", "9900661"),
    ]

    await daily.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(reservations_id).attributes["reservations"] == {}
    assert hass.states.get(forwards_id).attributes["forwards"] == {}
