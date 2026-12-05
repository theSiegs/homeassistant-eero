"""Eero API."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from eero.exceptions import EeroException

from .const import DEVICE_CATEGORY_TYPE_MAP, DEVICE_TYPES
from .resource import EeroResource

if TYPE_CHECKING:
    from .network import EeroNetwork
    from .profile import EeroProfile

_LOGGER = logging.getLogger(__name__)

#: The select option meaning "not assigned to any profile". Chosen so it
#: cannot collide with a real eero profile name in practice; a profile
#: actually named this would be indistinguishable from unassigned.
UNASSIGNED_PROFILE = "Unassigned"


def _same_client(a: EeroClient, b: EeroClient) -> bool:
    """Whether two EeroClient views (network-level, profile-level) are the same device."""
    if a.url and b.url and a.url == b.url:
        return True
    return bool(a.mac and b.mac and a.mac == b.mac)


class EeroClient(EeroResource):
    """EeroClient."""

    network: EeroNetwork

    @property
    def adblock_day(self) -> int | None:
        """Adblock day."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("adblock_day", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def adblock_month(self) -> int | None:
        """Adblock month."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("adblock_month", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def adblock_week(self) -> int | None:
        """Adblock week."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("adblock_week", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def blocked_day(self) -> int | None:
        """Blocked day."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("blocked_day", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def blocked_month(self) -> int | None:
        """Blocked month."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("blocked_month", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def blocked_week(self) -> int | None:
        """Blocked week."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("blocked_week", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def blocked(self) -> bool | None:
        """Whether this client is on the network's block list.

        Read from the daily-tier blacklist, matched by MAC: a blocked device
        is removed from the network entirely, so the device envelope itself
        carries no reliable flag for this (unlike paused). None until the
        daily tier has been fetched at least once.
        """
        if (network := self.network) is None or "blacklist" not in network.data:
            return None
        return self._listed(network.data["blacklist"].get("data", []))

    def _listed(self, entries: Any) -> bool:
        """Whether this client's MAC is among the block list's entries."""
        mac = (self.mac or "").replace(":", "").lower()
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            entry_mac = str(entry.get("mac") or entry.get("device_id") or "")
            if entry_mac.replace(":", "").lower() == mac:
                return True
        return False

    async def async_read_blocked(self) -> bool:
        """Read the network's block list now; whether this client is on it.

        For an action deciding whether to write, when the daily tier has not
        read the block list (or does not read it at all).
        """
        entries = await self.api.call(
            self.api.sdk.blacklist.get_blacklist(self.network.known_id),
            name=f"/2.2/networks/{self.network.id}/blacklist",
        )
        return self._listed(entries)

    async def async_set_blocked(self, value: bool) -> None:
        """Add or remove this client from the network's block list."""
        if value:
            await self.api.call(
                self.api.sdk.blacklist.add_to_blacklist(self.network.known_id, cast("str", self.mac)),
                name=f"/2.2/networks/{self.network.id}/blacklist",
            )
        else:
            await self.api.call(
                self.api.sdk.blacklist.remove_from_blacklist(self.network.known_id, cast("str", self.mac)),
                name=f"/2.2/networks/{self.network.id}/blacklist",
            )

    @property
    def channel(self) -> int | None:
        """Channel."""
        return self.data.get("channel")

    @property
    def channel_width_rx(self) -> str | None:
        """Channel width RX."""
        return (
            cast("str | None", self.data.get("connectivity", {})
            .get("rx_rate_info", {})
            .get("channel_width"))
        )

    @property
    def channel_width_tx(self) -> str | None:
        """Channel width TX."""
        return (
            cast("str | None", self.data.get("connectivity", {})
            .get("tx_rate_info", {})
            .get("channel_width"))
        )

    @property
    def connected(self) -> bool | None:
        """Connected."""
        return self.data.get("connected")

    @property
    def connection_type(self) -> str | None:
        """Connection type."""
        return self.data.get("connection_type")

    @property
    def data_usage_day(self) -> tuple[int | None, int | None]:
        """Data usage day."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("data_usage_day", [])
        ):
            if device["url"] == self.url:
                return (device["download"], device["upload"])
        return (None, None)

    @property
    def data_usage_month(self) -> tuple[int | None, int | None]:
        """Data usage month."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("data_usage_month", [])
        ):
            if device["url"] == self.url:
                return (device["download"], device["upload"])
        return (None, None)

    @property
    def data_usage_week(self) -> tuple[int | None, int | None]:
        """Data usage week."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("data_usage_week", [])
        ):
            if device["url"] == self.url:
                return (device["download"], device["upload"])
        return (None, None)

    @property
    def device_category(self) -> str | None:
        """Device category."""
        return DEVICE_CATEGORY_TYPE_MAP.get(self.device_type)

    @property
    def device_type(self) -> str | None:
        """Device type."""
        return self.data.get("device_type")

    @property
    def device_type_options(self) -> list[str]:
        """Every device type eero is known to accept, plus the current one.

        The current type is kept even when it is not one of the known types,
        so a select never reports a state outside its own options.
        """
        current = self.device_type
        if current and current not in DEVICE_TYPES:
            return [*DEVICE_TYPES, current]
        return list(DEVICE_TYPES)

    async def async_set_device_type(self, value: str) -> None:
        """Set the device type (the category and icon the eero app shows).

        eero-api's set_device_type is live-verified on the default 2.2
        device endpoint. The caller compares first and skips a write that
        changes nothing.
        """
        await self.api.call(
            self.api.sdk.devices.set_device_type(
                self.network.known_id, cast("str", self.mac), value
            ),
            name=f"/2.2/networks/{self.network.id}/devices/{self.mac}",
        )

    @property
    def hostname(self) -> str | None:
        """Hostname."""
        return self.data.get("hostname")

    @property
    def inspected_day(self) -> int | None:
        """Inspected day."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("inspected_day", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def inspected_month(self) -> int | None:
        """Inspected month."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("inspected_month", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def inspected_week(self) -> int | None:
        """Inspected week."""
        for device in (
            self.network.data.get("activity", {})
            .get("devices", {})
            .get("inspected_week", [])
        ):
            if device["insights_url"] == self.url_insights:
                return cast("int | None", device["sum"])
        return None

    @property
    def interface_frequency(self) -> tuple[str | None, str | None]:
        """Interface frequency."""
        return (
            self.data.get("interface", {}).get("frequency"),
            self.data.get("interface", {}).get("frequency_unit"),
        )

    @property
    def ip(self) -> str | None:
        """IP."""
        return self.data.get("ip")

    @property
    def is_guest(self) -> bool | None:
        """Is guest."""
        return self.data.get("is_guest")

    @property
    def is_private(self) -> bool | None:
        """Is private."""
        return self.data.get("is_private")

    @property
    def last_active(self) -> datetime | None:
        """Last active."""
        if last_active := self.data.get("last_active"):
            return datetime.fromisoformat(last_active)
        return None

    @property
    def mac(self) -> str | None:
        """MAC."""
        return self.data.get("mac")

    @property
    def manufacturer(self) -> str | None:
        """Manufacturer."""
        return self.data.get("manufacturer")

    @property
    def name(self) -> str | None:
        """Name."""
        if self.nickname:
            return self.nickname
        if self.hostname:
            return self.hostname
        return self.mac

    @property
    def name_connection_type(self) -> str | None:
        """Name connection type."""
        if self.connection_type:
            return f"{self.name} ({self.connection_type.title()})"
        return f"{self.name} (Unknown)"

    @property
    def name_mac(self) -> str | None:
        """Name MAC."""
        return f"{self.name} ({self.mac})"

    @property
    def nickname(self) -> str | None:
        """Nickname."""
        return self.data.get("nickname")

    async def async_set_nickname(self, value: str) -> None:
        """Set the nickname (the name the eero app shows).

        eero-api sends it to the 2.3 device endpoint: the same PUT on 2.2
        answers 200 and is silently dropped.
        """
        await self.api.call(
            self.api.sdk.devices.set_device_nickname(
                self.network.known_id, cast("str", self.mac), value
            ),
            name=f"/2.3/networks/{self.network.id}/devices",
        )

    @property
    def paused(self) -> bool | None:
        """Paused."""
        return self.data.get("paused")

    async def async_set_paused(self, value: bool) -> None:
        """Pause or resume the client."""
        await self.api.call(
            self.api.sdk.devices.pause_device(
                self.network.known_id, cast("str", self.mac), value
            ),
            name=f"/2.3/networks/{self.network.id}/devices",
        )

    @property
    def profile_assignment(self) -> str | None:
        """Name of the profile this client is currently assigned to.

        Resolved by scanning the network's profiles for one whose device
        list includes this client: the device envelope itself carries no
        reliable profile reference. UNASSIGNED_PROFILE when none does, or
        None if the network's profiles were never fetched (no profile
        configured on this network -- the entity is not created in that
        case, but the property stays honest if ever called anyway).
        """
        if "profiles" not in self.network.data:
            return None
        for profile in self.network.profiles:
            if any(_same_client(self, assigned) for assigned in profile.clients):
                return profile.name or UNASSIGNED_PROFILE
        return UNASSIGNED_PROFILE

    @property
    def profile_assignment_options(self) -> list[str]:
        """Every selectable profile name, plus the unassigned sentinel."""
        if "profiles" not in self.network.data:
            return []
        return [
            UNASSIGNED_PROFILE,
            *[profile.name for profile in self.network.profiles if profile.name],
        ]

    async def async_set_profile_assignment(self, value: str) -> None:
        """Move this client to a different profile (or unassign it).

        Works on the fast tier's profiles, which carry each one's devices.
        """
        target = next(
            (
                profile
                for profile in self.network.profiles
                if value != UNASSIGNED_PROFILE and profile.name == value
            ),
            None,
        )
        await self.async_move_to_profile(self.network.profiles, target)

    async def async_move_to_profile(
        self, profiles: list[EeroProfile], target: EeroProfile | None
    ) -> None:
        """Make target this client's only profile, or None to unassign it.

        profiles is every profile of the network, with its current device
        list. profiles.set_profile_devices replaces a profile's whole device
        list, so this rewrites the losing and the gaining profile exactly
        once each, from those lists, and refuses before writing anything
        when either list is unknown. Nothing is written when the client is
        already where it should be.
        """
        current: EeroProfile | None = None
        for profile in profiles:
            if any(_same_client(self, assigned) for assigned in profile.clients):
                current = profile
        if target is not None:
            # The caller's profile object may be a different view of the same
            # profile: compare by URL, and take the list from profiles.
            target = next(
                (profile for profile in profiles if profile.url == target.url), target
            )
        if current is not None and target is not None and current.url == target.url:
            return
        for pending in (current, target):
            if pending is not None and not isinstance(pending.data.get("devices"), list):
                # set_profile_devices replaces the whole list: without the
                # profile's current list, writing would drop its other clients.
                raise EeroException(
                    "The profile's current device list is unknown; not changing it"
                )
        if current is not None:
            urls = [
                assigned.url
                for assigned in current.clients
                if not _same_client(self, assigned) and assigned.url
            ]
            await self.api.call(
                self.api.sdk.profiles.set_profile_devices(self.network.known_id, current.known_id, urls),
                name=current.known_url,
            )
        if target is not None:
            urls = [
                assigned.url for assigned in target.clients if assigned.url
            ] + ([self.url] if self.url else [])
            await self.api.call(
                self.api.sdk.profiles.set_profile_devices(self.network.known_id, target.known_id, urls),
                name=target.known_url,
            )

    @property
    def secondary_wan_allow_access(self) -> bool | None:
        """Whether this client may use the internet backup connection."""
        return not self.data.get("secondary_wan_deny_access")

    async def async_set_secondary_wan_allow_access(self, value: bool) -> None:
        """Allow or deny this client the internet backup connection."""
        await self.api.call(
            self.api.sdk.wan.set_device_secondary_wan_access(
                self.network.known_id, cast("str", self.mac), deny=not value
            ),
            name=f"/2.3/networks/{self.network.id}/devices/{self.mac}",
        )

    @property
    def signal(self) -> tuple[int | None, str | None]:
        """Signal."""
        if signal := self.data.get("connectivity", {}).get("signal"):
            parts = signal.split()
            try:
                return (int(parts[0]), parts[1])
            except (IndexError, ValueError):
                _LOGGER.debug("Unexpected signal format: %s", signal)
        return (None, None)

    @property
    def source_location(self) -> str | None:
        """Source location."""
        return cast("str | None", self.data.get("source", {}).get("location"))

    @property
    def url_insights(self) -> str | None:
        """URL insights."""
        return f"{self.network.url_insights}/devices/{self.id}"

    @property
    def usage_down(self) -> float:
        """Usage down."""
        if usage := self.data.get("usage"):
            return cast("float", usage.get("down_mbps", 0))
        return 0

    @property
    def usage_up(self) -> float:
        """Usage up."""
        if usage := self.data.get("usage"):
            return cast("float", usage.get("up_mbps", 0))
        return 0

    @property
    def wireless(self) -> bool | None:
        """Wireless."""
        return self.data.get("wireless")
