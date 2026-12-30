"""The specs of every installed backend."""

from __future__ import annotations

from .spec import SpecRegistry

_registry: SpecRegistry | None = None


def default_registry() -> SpecRegistry:
    """DIALS, XDS, Mantid and CCP4 specs, plus any a backend has registered since."""
    global _registry
    if _registry is None:
        from .ccp4.specs import register as register_ccp4
        from .dials.specs import register as register_dials
        from .mantid.specs import register as register_mantid
        from .xds.specs import register as register_xds

        _registry = SpecRegistry()
        register_dials(_registry)
        register_xds(_registry)
        register_mantid(_registry)
        register_ccp4(_registry)
    return _registry
