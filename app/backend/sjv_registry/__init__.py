"""Application meter registry. No HTTP API and no import CLI."""

from sjv_registry.errors import RegistryError
from sjv_registry.ops import install_meter, register_meter, remove_meter, replace_meter

__all__ = (
    "RegistryError",
    "install_meter",
    "register_meter",
    "remove_meter",
    "replace_meter",
)
