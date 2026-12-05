"""Constants used by the Eero integration."""

from .api.const import (
    ACTIVITY_ADBLOCK_DAY,
    ACTIVITY_ADBLOCK_MONTH,
    ACTIVITY_ADBLOCK_WEEK,
    ACTIVITY_APP_EVENTS,
    ACTIVITY_BLOCKED_DAY,
    ACTIVITY_BLOCKED_MONTH,
    ACTIVITY_BLOCKED_WEEK,
    ACTIVITY_DATA_USAGE_DAY,
    ACTIVITY_DATA_USAGE_MONTH,
    ACTIVITY_DATA_USAGE_WEEK,
    ACTIVITY_EEROS_DATA_USAGE_SUMMARY_DAY,
    ACTIVITY_INSPECTED_DAY,
    ACTIVITY_INSPECTED_MONTH,
    ACTIVITY_INSPECTED_WEEK,
    ACTIVITY_NOTIFICATIONS_UNREAD,
    ACTIVITY_UNPROFILED_DATA_USAGE_DAY,
)

ACTIVITIES_DEFAULT = [
    ACTIVITY_DATA_USAGE_WEEK,
    # Opt-in: selectable, but never pre-selected (the activity step's
    # SelectSelector default is always []), so existing users' request
    # counts do not grow just because this version shipped.
    ACTIVITY_UNPROFILED_DATA_USAGE_DAY,
    ACTIVITY_EEROS_DATA_USAGE_SUMMARY_DAY,
    ACTIVITY_APP_EVENTS,
    ACTIVITY_NOTIFICATIONS_UNREAD,
]
ACTIVITIES_PREMIUM = [
    ACTIVITY_ADBLOCK_DAY,
    ACTIVITY_ADBLOCK_WEEK,
    ACTIVITY_ADBLOCK_MONTH,
    ACTIVITY_DATA_USAGE_DAY,
    ACTIVITY_DATA_USAGE_WEEK,
    ACTIVITY_DATA_USAGE_MONTH,
    ACTIVITY_INSPECTED_DAY,
    ACTIVITY_INSPECTED_WEEK,
    ACTIVITY_INSPECTED_MONTH,
    ACTIVITY_BLOCKED_DAY,
    ACTIVITY_BLOCKED_WEEK,
    ACTIVITY_BLOCKED_MONTH,
    ACTIVITY_UNPROFILED_DATA_USAGE_DAY,
    ACTIVITY_EEROS_DATA_USAGE_SUMMARY_DAY,
    ACTIVITY_APP_EVENTS,
    ACTIVITY_NOTIFICATIONS_UNREAD,
]

ACTIVITIES_DATA_USAGE_DEFAULT = [
    ACTIVITY_DATA_USAGE_WEEK,
]
ACTIVITIES_DATA_USAGE_PREMIUM = [
    ACTIVITY_DATA_USAGE_DAY,
    ACTIVITY_DATA_USAGE_WEEK,
    ACTIVITY_DATA_USAGE_MONTH,
]

ATTR_AUTOMATIC = "automatic"
ATTR_BLOCKED = "blocked"
ATTR_BLOCKED_APPS = "blocked_apps"
ATTR_CLIENT_PORT = "client_port"
ATTR_DAYS = "days"
ATTR_DELETE_FORWARDS = "delete_forwards"
ATTR_DESCRIPTION = "description"
ATTR_DEVICE_TYPE = "device_type"
ATTR_ENABLED = "enabled"
ATTR_END = "end"
ATTR_FORWARD = "forward"
ATTR_GATEWAY_PORT = "gateway_port"
ATTR_IP = "ip"
ATTR_IPV4 = "ipv4"
ATTR_IPV6 = "ipv6"
ATTR_MAC = "mac"
ATTR_NAME = "name"
ATTR_NICKNAME = "nickname"
ATTR_PAUSED = "paused"
ATTR_PROFILE = "profile"
ATTR_PROTOCOL = "protocol"
ATTR_PUBLIC_STATIC_IP = "public_static_ip"
ATTR_RESERVATION = "reservation"
ATTR_SCHEDULE = "schedule"
ATTR_START = "start"
ATTR_TARGET_NETWORK = "target_network"
ATTR_TARGET_PROFILE = "target_profile"

CONF_ACTIVITY = "activity"
CONF_ACTIVITY_CLIENTS = "clients"
CONF_ACTIVITY_EEROS = "eeros"
CONF_ACTIVITY_NETWORK = "network"
CONF_ACTIVITY_PROFILES = "profiles"
CONF_BACKUP_NETWORKS = "backup_networks"
CONF_CLIENTS = "clients"
CONF_CODE = "code"
CONF_CONSIDER_HOME = "consider_home"
CONF_EEROS = "eeros"
CONF_FILTER_EXCLUDE = "exclude"
CONF_FILTER_INCLUDE = "include"
CONF_LOGIN = "login"
CONF_NAME = "name"
CONF_NETWORKS = "networks"
CONF_PROFILES = "profiles"
CONF_USER_TOKEN = "user_token"
CONF_WIRED_CLIENTS = "wired_clients"
CONF_WIRED_CLIENTS_FILTER = "wired_clients_filter"
CONF_WIRELESS_CLIENTS = "wireless_clients"
CONF_WIRELESS_CLIENTS_FILTER = "wireless_clients_filter"

DOMAIN = "eero"

MANUFACTURER = "eero"

MODEL_BACKUP_NETWORK = "Backup Network"
MODEL_CLIENT_LEGACY = "Client"
MODEL_CLIENT_WIRED = "Client (Wired)"
MODEL_CLIENT_WIRELESS = "Client (Wireless)"
MODEL_EERO = "eero"
MODEL_NETWORK = "Network"
MODEL_PROFILE = "Profile"

RELEASE_URL = (
    "https://support.eero.com/hc/en-us/articles/209636523-eero-Software-Release-Notes"
)

SERVICE_BLOCK_DEVICE = "block_device"
SERVICE_CREATE_PORT_FORWARD = "create_port_forward"
SERVICE_CREATE_PROFILE = "create_profile"
SERVICE_CREATE_RESERVATION = "create_reservation"
SERVICE_CREATE_SCHEDULE = "create_schedule"
SERVICE_DELETE_PORT_FORWARD = "delete_port_forward"
SERVICE_DELETE_PROFILE = "delete_profile"
SERVICE_DELETE_RESERVATION = "delete_reservation"
SERVICE_DELETE_SCHEDULE = "delete_schedule"
SERVICE_PAUSE_DEVICE = "pause_device"
SERVICE_RENAME_PROFILE = "rename_profile"
SERVICE_SET_BLOCKED_APPS = "set_blocked_apps"
SERVICE_SET_CUSTOM_DNS = "set_custom_dns"
SERVICE_SET_DEVICE_NICKNAME = "set_device_nickname"
SERVICE_SET_DEVICE_PROFILE = "set_device_profile"
SERVICE_SET_DEVICE_TYPE = "set_device_type"
SERVICE_UPDATE_PORT_FORWARD = "update_port_forward"
SERVICE_UPDATE_RESERVATION = "update_reservation"
SERVICE_UPDATE_SCHEDULE = "update_schedule"

CONF_MISCELLANEOUS = "miscellaneous"
CONF_PREFIX_NETWORK_NAME = "prefix_network_name"
CONF_RESOURCES = "resources"
CONF_SAVE_RESPONSES = "save_responses"
CONF_SUFFIX_CONNECTION_TYPE = "suffix_connection_type"
CONF_TIMEOUT = "timeout"

VALUES_CLIENTS_FILTER = [CONF_FILTER_EXCLUDE, CONF_FILTER_INCLUDE]

MIN_CONSIDER_HOME: int = 0
MAX_CONSIDER_HOME: int = 30
STEP_CONSIDER_HOME: int = 1

MIN_SCAN_INTERVAL: int = 60
MAX_SCAN_INTERVAL: int = 600
STEP_SCAN_INTERVAL: int = 30

MIN_TIMEOUT: int = 10
# eero-api gives every request ClientTimeout(total=30, sock_read=10) and does
# not let a caller raise it, so a longer timeout could never take effect.
MAX_TIMEOUT: int = 30
STEP_TIMEOUT: int = 5

DEFAULT_CONSIDER_HOME: int = 0
DEFAULT_PREFIX_NETWORK_NAME: bool = True
DEFAULT_SAVE_DIRECTORY: str = f"{DOMAIN}_responses"
DEFAULT_SAVE_RESPONSES: bool = False
DEFAULT_SCAN_INTERVAL: int = 300
DEFAULT_SUFFIX_CONNECTION_TYPE: bool = True
DEFAULT_TIMEOUT: int = 30
DEFAULT_WIRED_CLIENTS_FILTER: str = CONF_FILTER_INCLUDE
DEFAULT_WIRELESS_CLIENTS_FILTER: str = CONF_FILTER_INCLUDE

TIER_FAST = "fast"
TIER_HOURLY = "hourly"
TIER_DAILY = "daily"
# Not a polling tier: the live-usage burst coordinator, which only runs while
# a WAN throughput sensor is enabled. Named like one so its repair issues
# share EeroRuntime.report_unavailable's bookkeeping.
TIER_BURST = "burst"

# Live WAN throughput: one burst per network per minute at most, the device
# list read about 12 s after the POST (the refreshed values have largely
# decayed again by 30 s), and a reading that is older than 90 s is stale.
BURST_INTERVAL_SECONDS: int = 60
BURST_SETTLE_SECONDS: float = 12.0
BURST_TTL_SECONDS: int = 90
FEATURE_WAN_THROUGHPUT = "wan_throughput"
