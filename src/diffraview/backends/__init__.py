"""Processing backends. Each converts its output to DIALS .expt/.refl files."""

from ..app_types import SoftwareBackend
from ..processing.backend import Backend


def available_backends() -> list[SoftwareBackend]:
    """Backends DiffraView can run: DIALS, and XDS if installed (Mantid not yet)."""
    from diffralib.xds.driver import xds_program

    return [SoftwareBackend.DIALS] + ([SoftwareBackend.XDS] if xds_program() else [])


def get_backend(software_backend: SoftwareBackend) -> Backend:
    match software_backend:
        case SoftwareBackend.DIALS:
            from diffralib.dials.backend import DIALSBackend

            from .dials.phil import tab_phil_keys

            return Backend(
                SoftwareBackend.DIALS,
                DIALSBackend(),
                lambda step_id, experiment_type: tab_phil_keys(step_id.value, experiment_type),
            )
        case SoftwareBackend.XDS:
            from diffralib.xds.backend import XDSBackend

            return Backend(SoftwareBackend.XDS, XDSBackend())
    raise NotImplementedError(f"{software_backend.value} backend")
