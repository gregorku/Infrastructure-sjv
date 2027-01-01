"""Validate a created decode container before JSONL is sent."""

from __future__ import annotations

from decode_launcher.errors import (
    CONTAINER_CONFIG_REJECTED,
    IMAGE_IDENTITY_MISMATCH,
    LauncherError,
)
from decode_launcher.identity import is_image_id

EXPECTED_ENTRYPOINT = ["/usr/bin/wmbusmeters"]
EXPECTED_CMD = ["--silent", "--format=json", "stdin:jsonl"]
EXPECTED_CONTAINER_USER = "10003:10003"
ALLOWED_IMAGE_USERS = frozenset(("10003", "10003:10003", "wmbusmeters"))
FORBIDDEN_ENV_PREFIXES = ("MQTT_", "PG_", "SJV_")
FORBIDDEN_ENV_MARKERS = ("KEK", "AES", "PASSWORD", "SECRET")
MODE_LABEL = "sjv.decode-mode"
RUN_LABEL = "sjv.decode-run"
LAUNCHER_LABEL = "sjv.decode-launcher"
ALLOWED_SECURITY_OPT = frozenset(("no-new-privileges:true", "no-new-privileges"))
ALLOWED_IPC = frozenset((None, "", "private"))
ALLOWED_CGROUPNS = frozenset((None, "", "private"))
ALLOWED_RUNTIME = frozenset((None, "", "runc"))
HOSTCONFIG_KEYS = frozenset(
    (
        "Binds",
        "ContainerIDFile",
        "LogConfig",
        "NetworkMode",
        "PortBindings",
        "RestartPolicy",
        "AutoRemove",
        "VolumeDriver",
        "VolumesFrom",
        "ConsoleSize",
        "CapAdd",
        "CapDrop",
        "CgroupnsMode",
        "Dns",
        "DnsOptions",
        "DnsSearch",
        "ExtraHosts",
        "GroupAdd",
        "IpcMode",
        "Cgroup",
        "Links",
        "OomScoreAdj",
        "PidMode",
        "Privileged",
        "PublishAllPorts",
        "ReadonlyRootfs",
        "SecurityOpt",
        "UTSMode",
        "UsernsMode",
        "ShmSize",
        "Sysctls",
        "Runtime",
        "Isolation",
        "CpuShares",
        "Memory",
        "NanoCpus",
        "CgroupParent",
        "BlkioWeight",
        "CpuPeriod",
        "CpuQuota",
        "CpuRealtimePeriod",
        "CpuRealtimeRuntime",
        "CpusetCpus",
        "CpusetMems",
        "Devices",
        "DeviceCgroupRules",
        "DeviceRequests",
        "KernelMemory",
        "KernelMemoryTCP",
        "MemoryReservation",
        "MemorySwap",
        "MemorySwappiness",
        "OomKillDisable",
        "PidsLimit",
        "Ulimits",
        "CpuCount",
        "CpuPercent",
        "IOMaximumIOps",
        "IOMaximumBandwidth",
        "MaskedPaths",
        "ReadonlyPaths",
        "Init",
        "Mounts",
        "Tmpfs",
        "StorageOpt",
    )
)


def container_name(mode, run_id):
    return f"sjv-decode-{mode}-{run_id}"


def image_env_list(image_inspect):
    config = image_inspect.get("Config") if isinstance(image_inspect, dict) else None
    env = config.get("Env") if isinstance(config, dict) else None
    if env is None:
        return []
    if not isinstance(env, list) or any(not isinstance(item, str) for item in env):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    return list(env)


def require_image_inspect(image_inspect, expected_image_id):
    if not isinstance(image_inspect, dict):
        raise LauncherError(IMAGE_IDENTITY_MISMATCH)
    image_id = image_inspect.get("Id")
    if image_id != expected_image_id or not is_image_id(expected_image_id):
        raise LauncherError(IMAGE_IDENTITY_MISMATCH)
    config = image_inspect.get("Config")
    if not isinstance(config, dict):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    user = config.get("User")
    if user not in ALLOWED_IMAGE_USERS:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("Entrypoint") != EXPECTED_ENTRYPOINT:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    return image_env_list(image_inspect)


def require_container_inspect(inspect, expected_image_id, run_id, image_env, mode):
    if not isinstance(inspect, dict):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if inspect.get("Image") != expected_image_id:
        raise LauncherError(IMAGE_IDENTITY_MISMATCH)
    config = inspect.get("Config")
    host = inspect.get("HostConfig")
    if not isinstance(config, dict) or not isinstance(host, dict):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    unknown = set(host) - HOSTCONFIG_KEYS
    if unknown:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("User") != EXPECTED_CONTAINER_USER:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("Entrypoint") != EXPECTED_ENTRYPOINT:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("Cmd") != EXPECTED_CMD:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("OpenStdin") is not True:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("Tty") not in (None, False):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("Volumes") not in (None, {}):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if config.get("ExposedPorts") not in (None, {}):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    labels = config.get("Labels") or {}
    if not isinstance(labels, dict):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if (
        labels.get(LAUNCHER_LABEL) != "1"
        or labels.get(RUN_LABEL) != run_id
        or labels.get(MODE_LABEL) != mode
    ):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    expected_name = container_name(mode, run_id)
    name = inspect.get("Name")
    if name not in (expected_name, f"/{expected_name}"):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("NetworkMode") != "none":
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("ReadonlyRootfs") is not True:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    cap_drop = host.get("CapDrop") or []
    if not isinstance(cap_drop, list) or "ALL" not in cap_drop:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("CapAdd") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    security = host.get("SecurityOpt") or []
    if not isinstance(security, list) or not security:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if any(item not in ALLOWED_SECURITY_OPT for item in security):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if not any(item in ALLOWED_SECURITY_OPT for item in security):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Privileged") is not False:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("PublishAllPorts") not in (None, False):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("PortBindings") not in (None, {}):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Binds") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("VolumesFrom") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Mounts") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Devices") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("DeviceRequests") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("DeviceCgroupRules") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Tmpfs") not in (None, {}):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("PidMode") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("IpcMode") not in ALLOWED_IPC:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("UTSMode") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("UsernsMode") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("CgroupnsMode") not in ALLOWED_CGROUPNS:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Cgroup") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("CgroupParent") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("ExtraHosts") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Links") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Dns") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Sysctls") not in (None, {}):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("GroupAdd") not in (None, []):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("VolumeDriver") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Runtime") not in ALLOWED_RUNTIME:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Isolation") not in (None, ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("OomKillDisable") not in (None, False):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if host.get("Init") not in (None, False):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    restart = host.get("RestartPolicy") or {}
    if not isinstance(restart, dict) or restart.get("Name") not in ("no", ""):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    mounts = inspect.get("Mounts") or []
    if mounts:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    _refuse_host_resources(inspect)
    _require_env(config.get("Env"), image_env)
    ports = ((inspect.get("NetworkSettings") or {}).get("Ports")) or {}
    if ports:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)


def labels_match_mode(inspect, mode, run_id=None):
    config = inspect.get("Config") if isinstance(inspect, dict) else None
    labels = config.get("Labels") if isinstance(config, dict) else None
    if not isinstance(labels, dict):
        return False
    if labels.get(LAUNCHER_LABEL) != "1" or labels.get(MODE_LABEL) != mode:
        return False
    if run_id is not None and labels.get(RUN_LABEL) != run_id:
        return False
    return True


def _refuse_host_resources(inspect):
    blobs = [
        inspect.get("Mounts"),
        (inspect.get("HostConfig") or {}).get("Binds"),
        (inspect.get("HostConfig") or {}).get("Mounts"),
        (inspect.get("HostConfig") or {}).get("Devices"),
        inspect.get("HostConfig"),
    ]
    text = str(blobs).lower()
    if "docker.sock" in text or "/dev/" in text:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)


def _require_env(container_env, image_env):
    if container_env is None:
        container_env = []
    if not isinstance(container_env, list) or any(
        not isinstance(item, str) for item in container_env
    ):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if sorted(container_env) != sorted(image_env):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    for item in container_env:
        key = item.split("=", 1)[0]
        if key.startswith(FORBIDDEN_ENV_PREFIXES):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        upper = key.upper()
        if any(marker in upper for marker in FORBIDDEN_ENV_MARKERS):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        if "KEY" in upper and key not in ("PATH",):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
