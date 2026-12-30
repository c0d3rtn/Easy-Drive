"""Icon access for the UI: always go through the semantic registry in ``icon_manager``."""

from .icon_manager import REGISTRY, available_icons, icon, icon_pixmap

__all__ = ["REGISTRY", "available_icons", "icon", "icon_pixmap"]
