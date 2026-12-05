"""Support for Eero sensor entities."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from operator import attrgetter
from typing import Any, cast
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api.backup_network import EeroBackupNetwork
from .api.const import (
    DEVICE_CATEGORY_COMPUTERS_PERSONAL,
    DEVICE_CATEGORY_ENTERTAINMENT,
    DEVICE_CATEGORY_HOME,
    DEVICE_CATEGORY_OTHER,
    PERIOD_DAY,
    STATE_AUTOMATIC,
    STATE_CUSTOM,
    STATE_DISABLED,
    STATE_FAILURE,
    STATE_NETWORK,
    STATE_PROFILE,
)
from .api.eero import EeroDevice
from .api.network import EeroNetwork
from .api.profile import EeroProfile
from .api.throughput import WanTotal
from .api.util import sum_data_usage
from .const import DOMAIN, TIER_DAILY, TIER_HOURLY
from .coordinator import EeroBurstCoordinator, EeroConfigEntry, EeroRuntime, WanReading
from .entity import (
    KIND_BACKUP_NETWORKS,
    KIND_CLIENTS,
    KIND_EEROS,
    KIND_NETWORK,
    KIND_PROFILES,
    EeroEntity,
    EeroEntityDescription,
    EeroPortEntity,
    async_setup_platform_entities,
    async_setup_port_entities,
    resource_device_info,
)
from .util import resource_supports

#: PhyRate enum (eero app's observed API schema) -> Mbit/s. Not documented
#: or live-verified by eero-api itself, which has no reader for a port's
#: speed at all.
_PHY_RATE_MBPS: dict[str | None, int] = {
    "P10": 10,
    "P100": 100,
    "P1000": 1000,
    "P2500": 2500,
    "P5000": 5000,
    "P10000": 10000,
    "P25000": 25000,
}


def _port_negotiated_speed(port: dict[str, Any]) -> int | None:
    """Return a port's negotiated speed in Mbit/s, or None if unrecognised."""
    return _PHY_RATE_MBPS.get(port.get("negotiated_speed"))


def _port_connection_status(port: dict[str, Any]) -> str | None:
    """Read the undocumented status defensively because Eero sends several shapes."""
    status = port.get("connection_status")
    if isinstance(status, str):
        return status or None
    if isinstance(status, dict):
        # Current Eero responses use an enum in type, alongside metadata.
        # Older responses can supply a status or value instead.
        for key in ("status", "value", "type"):
            candidate = status.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
    return None


@dataclass(frozen=True, kw_only=True)
class EeroPortSensorEntityDescription(SensorEntityDescription):
    """Class to describe one per-port sensor field."""

    value_fn: Callable[[dict[str, Any]], Any]
    translation_key: str | None = None
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC


PORT_SENSOR_DESCRIPTIONS: tuple[EeroPortSensorEntityDescription, ...] = (
    EeroPortSensorEntityDescription(
        key="connection_status",
        translation_key="port_connection_status",
        value_fn=_port_connection_status,
    ),
    EeroPortSensorEntityDescription(
        key="negotiated_speed",
        translation_key="port_negotiated_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_port_negotiated_speed,
    ),
)

@dataclass(frozen=True, kw_only=True)
class EeroWanSensorEntityDescription(SensorEntityDescription):
    """Class to describe one live WAN throughput sensor."""

    value_fn: Callable[[WanTotal], float | None]
    translation_key: str | None = None
    device_class: SensorDeviceClass | None = SensorDeviceClass.DATA_RATE
    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    native_unit_of_measurement: str | None = UnitOfDataRate.MEGABITS_PER_SECOND
    suggested_display_precision: int | None = 2
    # Two extra requests per minute per network while enabled.
    entity_registry_enabled_default: bool = False


WAN_SENSOR_DESCRIPTIONS: tuple[EeroWanSensorEntityDescription, ...] = (
    EeroWanSensorEntityDescription(
        key="wan_download",
        translation_key="wan_download",
        value_fn=lambda total: total.down,
    ),
    EeroWanSensorEntityDescription(
        key="wan_upload",
        translation_key="wan_upload",
        value_fn=lambda total: total.up,
    ),
)

DEVICE_CATEGORIES = [
    DEVICE_CATEGORY_COMPUTERS_PERSONAL,
    DEVICE_CATEGORY_ENTERTAINMENT,
    DEVICE_CATEGORY_HOME,
    DEVICE_CATEGORY_OTHER,
]

SIGNAL_STRENGTH_UNIT_MAP = {
    "dBm": SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
}

SPEED_UNIT_MAP = {
    "Kbps": UnitOfDataRate.KILOBITS_PER_SECOND,
    "Mbps": UnitOfDataRate.MEGABITS_PER_SECOND,
    "Gbps": UnitOfDataRate.GIGABITS_PER_SECOND,
}


@dataclass(frozen=True, kw_only=True)
class EeroSensorEntityDescription(EeroEntityDescription, SensorEntityDescription):
    """Class to describe an Eero sensor entity."""

    native_value: Callable[[Any, str], Any] = lambda resource, key: getattr(resource, key)
    # For a sensor whose unit comes from its value (the API reports it next
    # to the number): called with the resource and the description key. When
    # set, it takes the place of native_unit_of_measurement.
    native_unit_fn: Callable[[Any, str], str | None] | None = None
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    # Only set for a SensorStateClass.TOTAL sensor: the period its value
    # resets at the start of, in the network's own timezone. A resource
    # with a known, well-defined start (the current day) can use TOTAL
    # instead of TOTAL_INCREASING, which has no reset point at all.
    last_reset_period: str | None = None


SENSOR_DESCRIPTIONS: list[EeroSensorEntityDescription] = [
    EeroSensorEntityDescription(
        key="ad_block_status",
        translation_key="ad_block_status",
        device_class=SensorDeviceClass.ENUM,
        options=[STATE_DISABLED, STATE_NETWORK, STATE_PROFILE],
        premium_type=True,
    ),
    EeroSensorEntityDescription(
        key="adblock_day",
        translation_key="adblock_day",
        native_unit_of_measurement="ads",
        state_class=SensorStateClass.TOTAL_INCREASING,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="adblock_week",
        translation_key="adblock_week",
        native_unit_of_measurement="ads",
        state_class=SensorStateClass.TOTAL_INCREASING,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="adblock_month",
        translation_key="adblock_month",
        native_unit_of_measurement="ads",
        state_class=SensorStateClass.TOTAL_INCREASING,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="blocked_day",
        translation_key="blocked_day",
        native_unit_of_measurement="threats",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_value=lambda resource, key: getattr(resource, key)["blocked"]
        if resource.is_network
        else getattr(resource, key),
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="blocked_week",
        translation_key="blocked_week",
        native_unit_of_measurement="threats",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_value=lambda resource, key: getattr(resource, key)["blocked"]
        if resource.is_network
        else getattr(resource, key),
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="blocked_month",
        translation_key="blocked_month",
        native_unit_of_measurement="threats",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_value=lambda resource, key: getattr(resource, key)["blocked"]
        if resource.is_network
        else getattr(resource, key),
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="connected_clients_count",
        translation_key="connected_clients_count",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="clients",
    ),
    EeroSensorEntityDescription(
        key="connected_guest_clients_count",
        translation_key="connected_guest_clients_count",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="clients",
    ),
    EeroSensorEntityDescription(
        key="data_usage_day",
        translation_key="data_usage_day",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_value=sum_data_usage,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="data_usage_week",
        translation_key="data_usage_week",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_value=sum_data_usage,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="unprofiled_data_usage_day",
        translation_key="unprofiled_data_usage_day",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL,
        last_reset_period=PERIOD_DAY,
        native_value=sum_data_usage,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="eeros_data_usage_summary_day",
        translation_key="eeros_data_usage_summary_day",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL,
        last_reset_period=PERIOD_DAY,
        native_value=sum_data_usage,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="data_usage_month",
        translation_key="data_usage_month",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_value=sum_data_usage,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="dns_mode",
        translation_key="dns_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[STATE_CUSTOM, STATE_AUTOMATIC],
    ),
    EeroSensorEntityDescription(
        key="forward_count",
        translation_key="forward_count",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="forwards",
        tier=TIER_DAILY,
        extra_attrs={
            "forwards": attrgetter("forward_ids"),
            "forward_list": attrgetter("forward_details"),
        },
    ),
    EeroSensorEntityDescription(
        key="gateway_ip",
        translation_key="gateway_ip",
        extra_attrs={
            "mac_address": lambda resource: resource.gateway_mac_address,
            "name": lambda resource: resource.gateway_name,
        },
    ),
    EeroSensorEntityDescription(
        key="inspected_day",
        translation_key="inspected_day",
        native_unit_of_measurement="scans",
        state_class=SensorStateClass.TOTAL_INCREASING,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="inspected_week",
        translation_key="inspected_week",
        native_unit_of_measurement="scans",
        state_class=SensorStateClass.TOTAL_INCREASING,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="inspected_month",
        translation_key="inspected_month",
        native_unit_of_measurement="scans",
        state_class=SensorStateClass.TOTAL_INCREASING,
        activity_type=True,
        tier=TIER_HOURLY,
    ),
    EeroSensorEntityDescription(
        key="ip",
        translation_key="ip",
    ),
    EeroSensorEntityDescription(
        key="last_active",
        translation_key="last_active",
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    EeroSensorEntityDescription(
        key="public_ip",
        translation_key="public_ip",
    ),
    EeroSensorEntityDescription(
        key="reservation_count",
        translation_key="reservation_count",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="reservations",
        tier=TIER_DAILY,
        extra_attrs={
            "reservations": attrgetter("reservation_ids"),
            "reservation_list": attrgetter("reservation_details"),
        },
    ),
    EeroSensorEntityDescription(
        key="scheduled_pause_count",
        translation_key="scheduled_pause_count",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="pauses",
        tier=TIER_DAILY,
        extra_attrs={"schedules": attrgetter("scheduled_pauses")},
    ),
    EeroSensorEntityDescription(
        key="signal",
        translation_key="signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_value=lambda resource, key: getattr(resource, key)[0],
        native_unit_fn=lambda resource, key: SIGNAL_STRENGTH_UNIT_MAP.get(
            getattr(resource, key)[1], getattr(resource, key)[1]
        ),
        wireless_only=True,
    ),
    EeroSensorEntityDescription(
        key="speed_down",
        translation_key="speed_down",
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_value=lambda resource, key: getattr(resource, key)[0],
        native_unit_fn=lambda resource, key: SPEED_UNIT_MAP.get(
            getattr(resource, key)[1], getattr(resource, key)[1]
        ),
        extra_attrs={
            "last_updated": lambda resource: resource.speed_date,
        },
    ),
    EeroSensorEntityDescription(
        key="speed_up",
        translation_key="speed_up",
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_value=lambda resource, key: getattr(resource, key)[0],
        native_unit_fn=lambda resource, key: SPEED_UNIT_MAP.get(
            getattr(resource, key)[1], getattr(resource, key)[1]
        ),
        extra_attrs={
            "last_updated": lambda resource: resource.speed_date,
        },
    ),
    EeroSensorEntityDescription(
        key="status",
        translation_key="status",
    ),
    EeroSensorEntityDescription(
        key="usage_down",
        translation_key="usage_down",
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
    ),
    EeroSensorEntityDescription(
        key="usage_up",
        translation_key="usage_up",
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
    ),
    EeroSensorEntityDescription(
        key="wan_router_ip",
        translation_key="wan_router_ip",
        extra_attrs={
            "subnet_mask": lambda resource: resource.wan_subnet_mask,
        },
    ),
]


PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EeroConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up an Eero sensor entity based on a config entry."""
    async_setup_platform_entities(
        config_entry,
        SENSOR_DESCRIPTIONS,
        EeroSensorEntity,
        (KIND_NETWORK, KIND_BACKUP_NETWORKS, KIND_EEROS, KIND_PROFILES, KIND_CLIENTS),
        async_add_entities,
    )
    async_setup_port_entities(
        config_entry,
        lambda runtime, network_id, eero_id, port: [
            EeroPortSensorEntity(
                runtime, network_id, eero_id, port["interface_number"], description
            )
            for description in PORT_SENSOR_DESCRIPTIONS
        ],
        async_add_entities,
    )
    runtime = config_entry.runtime_data
    async_add_entities(
        EeroWanThroughputSensor(runtime, network.known_id, description)
        for network in runtime.account.networks
        if network.id in runtime.networks and network.wan_throughput_supported
        for description in WAN_SENSOR_DESCRIPTIONS
    )


class EeroWanThroughputSensor(CoordinatorEntity[EeroBurstCoordinator], SensorEntity):
    """Live WAN download or upload of one network, summed from a usage burst.

    Reads the burst coordinator, not a tier. Unavailable, never 0, when the
    reading is missing or older than its TTL, and when the network refused
    the burst; unknown when a connected device had no usable usage pair.
    """

    _attr_has_entity_name = True
    entity_description: EeroWanSensorEntityDescription

    def __init__(
        self,
        runtime: EeroRuntime,
        network_id: str,
        description: EeroWanSensorEntityDescription,
    ) -> None:
        """Initialize."""
        # The network ID is the listener context: the coordinator only
        # bursts networks that have an enabled sensor.
        super().__init__(runtime.burst, context=network_id)
        self.runtime = runtime
        self.network_id = network_id
        self.entity_description = description
        self._attr_unique_id = f"{network_id}-{description.key}"

    async def async_added_to_hass(self) -> None:
        """Ask for a first reading now rather than a minute from now.

        In the background: the burst waits 12 s before its read, and the
        platform's setup must not.
        """
        await super().async_added_to_hass()
        self.runtime.entry.async_create_background_task(
            self.hass,
            self.coordinator.async_request_refresh(),
            f"{DOMAIN} first burst for {self.network_id}",
        )

    @property
    def network(self) -> EeroNetwork | None:
        """Return the network, or None if the fast tier no longer reports it."""
        return self.runtime.account.network_by_id.get(self.network_id)

    @property
    def reading(self) -> WanReading | None:
        """Return the network's last reading, fresh or not."""
        return self.coordinator.reading(self.network_id)

    @property
    def available(self) -> bool:
        """Return True while there is a fresh reading from a network that answers."""
        return bool(
            self.network is not None
            and self.network_id not in self.coordinator.refused
            and (reading := self.reading) is not None
            and reading.is_fresh(dt_util.utcnow())
        )

    @property
    def native_value(self) -> float | None:
        """Return the summed rate in Mbit/s, or None when the total is unknown."""
        if (reading := self.reading) is None:
            return None
        return self.entity_description.value_fn(reading.total)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return when the API allows the next burst and how many devices were summed."""
        if (reading := self.reading) is None:
            return None
        return {"next_burst": reading.next_burst, "devices": reading.total.devices}

    @property
    def device_info(self) -> dr.DeviceInfo | None:
        """Return the network's own device, complete."""
        if (network := self.network) is None:
            return dr.DeviceInfo(identifiers={(DOMAIN, self.network_id)})
        return resource_device_info(
            self.hass or self.coordinator.hass, self.runtime, network, network
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state; also called by the coordinator's expiry timer."""
        self.async_write_ha_state()


class EeroSensorEntity(EeroEntity[EeroSensorEntityDescription], SensorEntity):
    """Representation of an Eero sensor entity."""

    # The full lists hold IPs and MACs and change rarely: kept in the state,
    # not written to the recorder's history on every change.
    _unrecorded_attributes = frozenset({"reservation_list", "forward_list", "schedules"})

    entity_description: EeroSensorEntityDescription

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value reported by the sensor."""
        return cast("StateType | datetime", self.entity_description.native_value(
            self.resource, self.entity_description.key
        ))

    @property
    def last_reset(self) -> datetime | None:
        """Return when this TOTAL sensor's value last reset.

        Only meaningful for a description that names its reset period: the
        start of that period (today, midnight) in the network's own
        timezone, the same window EeroHub.define_period(PERIOD_DAY) fetches
        the value over.
        """
        if not self.entity_description.last_reset_period or self.resource is None:
            return None
        timezone = (self.resource.data.get("timezone") or {}).get("value") or "UTC"
        now = datetime.now(tz=ZoneInfo(timezone))
        return now.replace(hour=0, minute=0, second=0, microsecond=0)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement of the sensor, if any.

        Home Assistant reads this even while the entity is unavailable, so it
        has to cope with a resource that is no longer reported.
        """
        if (unit_fn := self.entity_description.native_unit_fn) is not None:
            if self.resource is None:
                return None
            return unit_fn(self.resource, self.entity_description.key)
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return entity specific state attributes.

        Implemented by platform classes. Convention for attribute names
        is lowercase snake_case.
        """
        attrs: dict[str, Any] = {}
        if (resource := self.resource) is None:
            return attrs
        if self.entity_description.extra_attrs:
            for key, func in self.entity_description.extra_attrs.items():
                attrs[key] = func(resource)
        if (
            self.entity_description.key.startswith("blocked")
            and resource.is_network
        ):
            data = getattr(resource, self.entity_description.key)
            if isinstance(data, dict):
                attrs = {key: value for key, value in data.items() if key != "blocked"}
        if self.entity_description.key.startswith("data_usage"):
            attrs["download"], attrs["upload"] = getattr(
                resource, self.entity_description.key
            )
        if self.entity_description.key.endswith("clients_count"):
            if isinstance(resource, EeroDevice | EeroProfile):
                attrs["clients"] = sorted(resource.connected_clients_names)
            for category in DEVICE_CATEGORIES:
                attr = f"{self.entity_description.key}_{category}"
                if resource_supports(resource, attr):
                    attrs[category] = getattr(resource, attr)
        if self.entity_description.key == "status" and isinstance(
            resource, EeroBackupNetwork
        ):
            attrs["checked"] = resource.checked
            failure_reason = resource.failure_reason
            if self.state == STATE_FAILURE and failure_reason:
                attrs["failure_reason"] = failure_reason.lower()
        return attrs


class EeroPortSensorEntity(EeroPortEntity, SensorEntity):
    """Representation of one field of one eero's port."""

    entity_description: EeroPortSensorEntityDescription

    def __init__(
        self,
        runtime: EeroRuntime,
        network_id: str,
        eero_id: str,
        interface_number: int,
        description: EeroPortSensorEntityDescription,
    ) -> None:
        """Initialize."""
        super().__init__(runtime, network_id, eero_id, interface_number)
        self.entity_description = description

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return (
            f"{self.network_id}-{self.eero_id}-port_{self.interface_number}"
            f"_{self.entity_description.key}"
        )

    @property
    def native_value(self) -> StateType:
        """Return the value reported by the sensor."""
        if (port := self.port) is None:
            return None
        return cast("StateType", self.entity_description.value_fn(port))
