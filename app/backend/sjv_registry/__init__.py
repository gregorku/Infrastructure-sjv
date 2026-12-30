"""Application meter registry. No HTTP API and no import CLI."""

from sjv_registry.aes_keys import document_meter_aes_validity, rotate_meter_aes_key
from sjv_registry.errors import RegistryError
from sjv_registry.ops import install_meter, register_meter, remove_meter, replace_meter

__all__ = (
    "RegistryError",
    "document_meter_aes_validity",
    "install_meter",
    "register_meter",
    "remove_meter",
    "replace_meter",
    "rotate_meter_aes_key",
)
