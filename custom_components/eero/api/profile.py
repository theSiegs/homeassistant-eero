"""Eero API."""

from __future__ import annotations

from datetime import datetime, time
from functools import cached_property
from typing import TYPE_CHECKING, Any, cast

from .client import EeroClient
from .resource import EeroResource

if TYPE_CHECKING:
    from .network import EeroNetwork

#: Scheduled pauses this integration manages are always named "Bedtime";
#: the SDK has no separate "is this a bedtime pause" flag, so a weekday/
#: weekend pause is identified by its day set, not by an ID it keeps.
#: Day names are compared case-insensitively: the API stores and requires
#: capitalised names ("Monday"), which eero-api's WEEKDAYS/WEEKEND use from
#: 8.4.4 on (lowercase before), and older pauses may carry either form.
#: The sets are spelled out here rather than imported: since 8.5.3,
#: eero.api.schedule only imports WEEKDAYS/WEEKEND from its private _days
#: module without re-exporting them. They must match the day sets that
#: set_weekday_bedtime/set_weekend_bedtime create, which a test checks.
_BEDTIME_NAME = "bedtime"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
WEEKEND = ("Saturday", "Sunday")
_WEEKDAYS = frozenset(day.lower() for day in WEEKDAYS)
_WEEKEND = frozenset(day.lower() for day in WEEKEND)
_DEFAULT_BEDTIME_START = "22:00"
_DEFAULT_BEDTIME_END = "07:00"


def _parse_hhmm(value: str | None) -> time | None:
    """Parse an "HH:MM" schedule time into a time object."""
    if not value:
        return None
    try:
        hour, minute = value.split(":", 1)
        return time(int(hour), int(minute))
    except (ValueError, TypeError):
        return None


def _insight_sum(
    network: EeroNetwork, activity: str, profile_id: str | None, insight_type: str
) -> int | None:
    """Return the period total from one profile's insights series."""
    series = network.data.get("activity", {}).get("profiles", {}).get(activity, {})
    if not isinstance(series, dict):
        return None
    for entry in series.get(profile_id) or []:
        if isinstance(entry, dict) and entry.get("insight_type") == insight_type:
            return entry.get("sum")
    return None


def pause_id(entry: dict[str, Any]) -> str | None:
    """A scheduled pause's ID: the last segment of its own URL."""
    url = entry.get("url")
    if not isinstance(url, str):
        return None
    return url.rstrip("/").rsplit("/", 1)[-1] or None


def _pause_details(entry: dict[str, Any]) -> dict[str, Any]:
    """A scheduled pause as its ID, name, days, start, end and enabled state."""
    return {
        "id": pause_id(entry),
        "name": entry.get("name"),
        "days": list(entry.get("days") or []),
        "start": entry.get("start"),
        "end": entry.get("end"),
        "enabled": entry.get("enabled"),
    }


class EeroProfile(EeroResource):
    """EeroProfile."""

    network: EeroNetwork

    @property
    def ad_block(self) -> bool:
        """Ad block."""
        return bool(
            self.network.ad_block_enabled
            and self.url in (self.network.ad_block_profiles or [])
        )

    async def async_set_ad_block(self, value: bool) -> None:
        """Add this profile to, or remove it from, the network's ad blocking."""
        profiles = list(self.network.ad_block_profiles or [])
        if value:
            if self.url not in profiles:
                profiles.append(self.url)
        elif self.url in profiles:
            profiles.remove(self.url)
        await self.api.call(
            self.api.sdk.dns_policies.set_network_ad_block(
                self.network.known_id,
                bool(value or profiles),
                profiles=[profile for profile in profiles if profile],
                parent=self.network.data,
            ),
            name=f"{self.network.url_dns_policies}/adblock",
        )

    @property
    def adblock_day(self) -> int | None:
        """Adblock day."""
        return _insight_sum(self.network, "adblock_day", self.id, "adblock")

    @property
    def adblock_month(self) -> int | None:
        """Adblock month."""
        return _insight_sum(self.network, "adblock_month", self.id, "adblock")

    @property
    def adblock_week(self) -> int | None:
        """Adblock week."""
        return _insight_sum(self.network, "adblock_week", self.id, "adblock")

    def _bedtime_entries(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Return (weekday, weekend) bedtime schedule entries, if any exist."""
        schedules = self.network.data.get("schedules")
        weekday: dict[str, Any] | None = None
        weekend: dict[str, Any] | None = None
        if not isinstance(schedules, dict):
            return (weekday, weekend)
        for entry in schedules.get(self.id) or []:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("name", "")).strip().lower() != _BEDTIME_NAME:
                continue
            days = frozenset(
                day.strip().lower() for day in entry.get("days") or [] if isinstance(day, str)
            )
            if days == _WEEKDAYS:
                weekday = entry
            elif days == _WEEKEND:
                weekend = entry
        return (weekday, weekend)

    @property
    def bedtime_enabled(self) -> bool | None:
        """Whether a weekday or weekend bedtime schedule is active.

        None until the daily tier has fetched this profile's schedules.
        """
        schedules = self.network.data.get("schedules")
        if not isinstance(schedules, dict) or self.id not in schedules:
            return None
        weekday, weekend = self._bedtime_entries()
        return bool((weekday or {}).get("enabled") or (weekend or {}).get("enabled"))

    async def async_set_bedtime_enabled(self, value: bool) -> None:
        """Turn the bedtime schedule(s) on or off.

        Turning on creates a schedule (default 22:00-07:00) for whichever of
        weekday/weekend has none yet, and re-enables the other(s). Turning
        off disables rather than deletes, so times already set survive being
        turned off and back on.
        """
        weekday, weekend = self._bedtime_entries()
        for entry, setter in (
            (weekday, self.api.sdk.schedule.set_weekday_bedtime),
            (weekend, self.api.sdk.schedule.set_weekend_bedtime),
        ):
            if value:
                if entry is None:
                    await self.api.call(
                        setter(
                            self.network.known_id,
                            self.known_id,
                            _DEFAULT_BEDTIME_START,
                            _DEFAULT_BEDTIME_END,
                        ),
                        name=f"{self.url}/schedules",
                    )
                elif not entry.get("enabled"):
                    await self.api.call(
                        self.api.sdk.schedule.update_schedule(entry, enabled=True),
                        name=f"{self.url}/schedules",
                    )
            elif entry is not None and entry.get("enabled"):
                await self.api.call(
                    self.api.sdk.schedule.update_schedule(entry, enabled=False),
                    name=f"{self.url}/schedules",
                )

    async def _async_set_bedtime_time(self, weekday: bool, field: str, value: time) -> None:
        """Set one start/end field of the weekday or weekend bedtime schedule."""
        entry = self._bedtime_entries()[0 if weekday else 1]
        hhmm = value.strftime("%H:%M")
        if entry is not None:
            fields: dict[str, Any] = {field: hhmm}
            await self.api.call(
                self.api.sdk.schedule.update_schedule(entry, **fields),
                name=f"{self.url}/schedules",
            )
            return
        start = hhmm if field == "start" else _DEFAULT_BEDTIME_START
        end = hhmm if field == "end" else _DEFAULT_BEDTIME_END
        setter = (
            self.api.sdk.schedule.set_weekday_bedtime
            if weekday
            else self.api.sdk.schedule.set_weekend_bedtime
        )
        await self.api.call(
            setter(self.network.known_id, self.known_id, start, end),
            name=f"{self.url}/schedules",
        )

    @property
    def bedtime_weekday_start(self) -> time | None:
        """Weekday bedtime start."""
        return _parse_hhmm((self._bedtime_entries()[0] or {}).get("start"))

    async def async_set_bedtime_weekday_start(self, value: time) -> None:
        """Set weekday bedtime start."""
        await self._async_set_bedtime_time(True, "start", value)

    @property
    def bedtime_weekday_end(self) -> time | None:
        """Weekday bedtime end."""
        return _parse_hhmm((self._bedtime_entries()[0] or {}).get("end"))

    async def async_set_bedtime_weekday_end(self, value: time) -> None:
        """Set weekday bedtime end."""
        await self._async_set_bedtime_time(True, "end", value)

    @property
    def bedtime_weekend_start(self) -> time | None:
        """Weekend bedtime start."""
        return _parse_hhmm((self._bedtime_entries()[1] or {}).get("start"))

    async def async_set_bedtime_weekend_start(self, value: time) -> None:
        """Set weekend bedtime start."""
        await self._async_set_bedtime_time(False, "start", value)

    @property
    def bedtime_weekend_end(self) -> time | None:
        """Weekend bedtime end."""
        return _parse_hhmm((self._bedtime_entries()[1] or {}).get("end"))

    async def async_set_bedtime_weekend_end(self, value: time) -> None:
        """Set weekend bedtime end."""
        await self._async_set_bedtime_time(False, "end", value)

    @property
    def block_apps_enabled(self) -> bool:
        """Block apps enabled."""
        return bool(self.blocked_applications)

    def _content_filters(self) -> dict[str, Any]:
        """Return the profile's content-category flags.

        From the daily tier's get_profile_dns_policies read
        (``unified_content_filters.dns_policies``) when there is one, which
        is the read-back eero-api documents for the setter; otherwise from
        the same block on the profile envelope of the fast tier.
        """
        policies = (self.network.data.get("profile_dns_policies") or {}).get(self.id)
        for source in (policies, self.data):
            if not isinstance(source, dict):
                continue
            unified = source.get("unified_content_filters")
            flags = unified.get("dns_policies") if isinstance(unified, dict) else None
            if isinstance(flags, dict):
                return flags
        return {}

    def _content_filter(self, flag: str) -> bool | None:
        """Return one content-category flag, or None when not reported."""
        return cast("bool | None", self._content_filters().get(flag))

    async def _async_set_content_filter(self, flag: str, value: bool) -> None:
        """Set one content-category flag through eero-api's setter.

        set_profile_content_filters (eero-api 8.5.0) validates the flag
        against PROFILE_CONTENT_FILTER_FLAGS and POSTs only that flag. It is
        an uncharacterised write: the SDK logs a warning for it, a 200 does
        not prove it applied (the entity re-reads the daily tier afterwards),
        and it only applies while premium_dns.dns_policies_enabled is on.
        """
        await self.api.call(
            self.api.sdk.dns_policies.set_profile_content_filters(
                self.network.known_id, self.known_id, {flag: bool(value)}
            ),
            name=cast("str", self.url_dns_policies),
        )

    @property
    def block_gaming_content(self) -> bool | None:
        """Block gaming content."""
        return self._content_filter("block_gaming_content")

    async def async_set_block_gaming_content(self, value: bool) -> None:
        """Set block gaming content."""
        await self._async_set_content_filter("block_gaming_content", value)

    @property
    def block_illegal_content(self) -> bool | None:
        """Block illegal content."""
        return self._content_filter("block_illegal_content")

    async def async_set_block_illegal_content(self, value: bool) -> None:
        """Set block illegal content."""
        await self._async_set_content_filter("block_illegal_content", value)

    @property
    def block_messaging_content(self) -> bool | None:
        """Block messaging content."""
        return self._content_filter("block_messaging_content")

    async def async_set_block_messaging_content(self, value: bool) -> None:
        """Set block messaging content."""
        await self._async_set_content_filter("block_messaging_content", value)

    @property
    def block_pornographic_content(self) -> bool | None:
        """Block pornographic content."""
        return self._content_filter("block_pornographic_content")

    async def async_set_block_pornographic_content(self, value: bool) -> None:
        """Set block pornographic content."""
        await self._async_set_content_filter("block_pornographic_content", value)

    @property
    def block_shopping_content(self) -> bool | None:
        """Block shopping content."""
        return self._content_filter("block_shopping_content")

    async def async_set_block_shopping_content(self, value: bool) -> None:
        """Set block shopping content."""
        await self._async_set_content_filter("block_shopping_content", value)

    @property
    def block_social_content(self) -> bool | None:
        """Block social content."""
        return self._content_filter("block_social_content")

    async def async_set_block_social_content(self, value: bool) -> None:
        """Set block social content."""
        await self._async_set_content_filter("block_social_content", value)

    @property
    def block_streaming_content(self) -> bool | None:
        """Block streaming content."""
        return self._content_filter("block_streaming_content")

    async def async_set_block_streaming_content(self, value: bool) -> None:
        """Set block streaming content."""
        await self._async_set_content_filter("block_streaming_content", value)

    @property
    def block_violent_content(self) -> bool | None:
        """Block violent content."""
        return self._content_filter("block_violent_content")

    async def async_set_block_violent_content(self, value: bool) -> None:
        """Set block violent content."""
        await self._async_set_content_filter("block_violent_content", value)

    @property
    def blocked_applications(self) -> list[str]:
        """Blocked applications."""
        return cast("list[str]", self.data.get("premium_dns", {}).get("blocked_applications", []))

    @property
    def blocked_applications_count(self) -> int:
        """Blocked applications count."""
        return len(self.blocked_applications)

    async def async_set_blocked_applications(self, blocked_applications: list[str]) -> None:
        """Set blocked applications."""
        await self.api.call(
            self.api.sdk.dns_policies.set_profile_blocked_applications(
                self.network.known_id, self.known_id, list(blocked_applications)
            ),
            name=f"{self.url_dns_policies}/applications/blocked",
        )

    @property
    def blocked_day(self) -> int | None:
        """Blocked day."""
        return _insight_sum(self.network, "blocked_day", self.id, "blocked")

    @property
    def blocked_month(self) -> int | None:
        """Blocked month."""
        return _insight_sum(self.network, "blocked_month", self.id, "blocked")

    @property
    def blocked_week(self) -> int | None:
        """Blocked week."""
        return _insight_sum(self.network, "blocked_week", self.id, "blocked")

    @property
    def connected(self) -> bool:
        """Connected."""
        return bool(self.connected_clients_count != 0)

    @property
    def connected_clients_count(self) -> int:
        """Connected clients count."""
        return len(self.connected_clients_names)

    @property
    def connected_clients_names(self) -> list[str]:
        """Connected clients names."""
        return cast(
            "list[str]", [client.name for client in self.clients if client.connected]
        )

    @property
    def data_usage_day(self) -> tuple[int | None, int | None]:
        """Data usage day."""
        down, up = None, None
        for series in (
            self.network.data.get("activity", {})
            .get("profiles", {})
            .get("data_usage_day", {})
            .get(self.id, [])
        ):
            if series["type"] == "download":
                down = series["sum"]
            elif series["type"] == "upload":
                up = series["sum"]
        return (down, up)

    @property
    def data_usage_month(self) -> tuple[int | None, int | None]:
        """Data usage month."""
        down, up = None, None
        for series in (
            self.network.data.get("activity", {})
            .get("profiles", {})
            .get("data_usage_month", {})
            .get(self.id, [])
        ):
            if series["type"] == "download":
                down = series["sum"]
            elif series["type"] == "upload":
                up = series["sum"]
        return (down, up)

    @property
    def data_usage_week(self) -> tuple[int | None, int | None]:
        """Data usage week."""
        down, up = None, None
        for series in (
            self.network.data.get("activity", {})
            .get("profiles", {})
            .get("data_usage_week", {})
            .get(self.id, [])
        ):
            if series["type"] == "download":
                down = series["sum"]
            elif series["type"] == "upload":
                up = series["sum"]
        return (down, up)

    @property
    def inspected_day(self) -> int | None:
        """Inspected day."""
        return _insight_sum(self.network, "inspected_day", self.id, "inspected")

    @property
    def inspected_month(self) -> int | None:
        """Inspected month."""
        return _insight_sum(self.network, "inspected_month", self.id, "inspected")

    @property
    def inspected_week(self) -> int | None:
        """Inspected week."""
        return _insight_sum(self.network, "inspected_week", self.id, "inspected")

    @property
    def last_active(self) -> datetime | None:
        """Last active."""
        if last_active := [
            client.last_active
            for client in self.clients
            if client.last_active is not None
        ]:
            return max(last_active)
        return None

    @property
    def name(self) -> str | None:
        """Name."""
        return self.data.get("name")

    @property
    def name_long(self) -> str:
        """Name long."""
        return f"{self.name} Profile"

    @property
    def scheduled_pauses(self) -> list[dict[str, Any]] | None:
        """Every scheduled pause of this profile, Bedtime included.

        Each as its ID (the last segment of its URL), name, days, start,
        end and enabled state. None until the daily tier has read this
        profile's schedules.
        """
        schedules = self.network.data.get("schedules")
        if not isinstance(schedules, dict) or self.id not in schedules:
            return None
        return [_pause_details(entry) for entry in schedules.get(self.id) or [] if isinstance(entry, dict)]

    @property
    def scheduled_pause_count(self) -> int | None:
        """How many scheduled pauses the profile has."""
        pauses = self.scheduled_pauses
        return None if pauses is None else len(pauses)

    async def async_read_schedules(self) -> list[dict[str, Any]]:
        """Read this profile's scheduled pauses now, each its raw element."""
        entries = await self.api.call(
            self.api.sdk.schedule.get_schedules(self.network.known_id, self.known_id),
            name=f"{self.url}/schedule",
        )
        return [entry for entry in (entries if isinstance(entries, list) else []) if isinstance(entry, dict)]

    async def async_create_schedule(
        self, name: str, days: list[str], start: time, end: time, enabled: bool
    ) -> None:
        """Create a scheduled pause, unless an identical one exists.

        Identical: the same name, days (in any order and case) and times.
        """
        wanted_days = {day.lower() for day in days}
        hhmm_start, hhmm_end = start.strftime("%H:%M"), end.strftime("%H:%M")
        for entry in await self.async_read_schedules():
            if (
                str(entry.get("name") or "").strip().lower() == name.strip().lower()
                and {str(day).lower() for day in entry.get("days") or []} == wanted_days
                and entry.get("start") == hhmm_start
                and entry.get("end") == hhmm_end
            ):
                return
        await self.api.call(
            self.api.sdk.schedule.create_schedule(
                self.network.known_id,
                self.known_id,
                name=name,
                days=days,
                start=hhmm_start,
                end=hhmm_end,
                enabled=enabled,
            ),
            name=f"{self.url}/schedules",
        )

    async def async_update_schedule(self, entry: dict[str, Any], changes: dict[str, Any]) -> None:
        """Change fields of one scheduled pause, as read by async_read_schedules.

        changes may hold name, days, start and end (as times) and enabled.
        eero-api reads the pause again and sends all five fields, so a field
        not given keeps its value; that read-merge-write is not atomic, so a
        change made elsewhere at the same moment is overwritten. Nothing is
        sent when nothing changes.
        """
        fields: dict[str, Any] = {
            key: value.strftime("%H:%M") if isinstance(value, time) else value
            for key, value in changes.items()
        }
        current = _pause_details(entry)
        if all(
            {str(day).lower() for day in current["days"]} == {day.lower() for day in value}
            if key == "days"
            else current.get(key) == value
            for key, value in fields.items()
        ):
            return
        await self.api.call(
            self.api.sdk.schedule.update_schedule(entry, **fields),
            name=f"{self.url}/schedules",
        )

    async def async_delete_schedule(self, entry: dict[str, Any]) -> None:
        """Delete one scheduled pause, as read by async_read_schedules."""
        await self.api.call(
            self.api.sdk.schedule.delete_schedule(entry),
            name=f"{self.url}/schedules",
        )

    async def async_rename(self, name: str) -> None:
        """Rename the profile."""
        await self.api.call(
            self.api.sdk.profiles.rename_profile(self.network.known_id, self.known_id, name),
            name=self.known_url,
        )

    async def async_delete(self) -> None:
        """Delete the profile; eero unassigns its devices."""
        await self.api.call(
            self.api.sdk.profiles.delete_profile(self.network.known_id, self.known_id),
            name=self.known_url,
        )

    @property
    def paused(self) -> bool | None:
        """Paused."""
        return self.data.get("paused")

    async def async_set_paused(self, value: bool) -> None:
        """Pause or resume the profile."""
        await self.api.call(
            self.api.sdk.profiles.pause_profile(self.network.known_id, self.known_id, value),
            name=self.known_url,
        )

    @property
    def safe_search_enabled(self) -> bool | None:
        """Safe search enabled."""
        return self._content_filter("safe_search_enabled")

    async def async_set_safe_search_enabled(self, value: bool) -> None:
        """Set safe search enabled."""
        await self._async_set_content_filter("safe_search_enabled", value)

    @property
    def url_dns_policies(self) -> str | None:
        """URL DNS policies."""
        return f"{self.network.url}/dns_policies/profiles/{self.id}"

    @property
    def url_insights(self) -> str | None:
        """URL insights."""
        return f"{self.network.url_insights}/profiles/{self.id}"

    @property
    def youtube_restricted(self) -> bool | None:
        """YouTube restricted."""
        return self._content_filter("youtube_restricted")

    async def async_set_youtube_restricted(self, value: bool) -> None:
        """Set youtube restricted."""
        await self._async_set_content_filter("youtube_restricted", value)

    @cached_property
    def clients(self) -> list[EeroClient]:
        """Clients assigned to this profile."""
        return [
            EeroClient(self.api, self.network, client)
            for client in self.data.get("devices", [])
        ]
