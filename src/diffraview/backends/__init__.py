"""Processing backends. Each converts its output to DIALS .expt/.refl files."""

from ..app_types import SoftwareBackend
from ..processing.backend import Backend


def available_backends() -> list[SoftwareBackend]:
    """Backends DiffraView can run: DIALS, and XDS and Mantid if installed."""
    from diffralib.mantid.driver import mantid_python
    from diffralib.xds.driver import xds_program

    backends = [SoftwareBackend.DIALS]
    if xds_program():
        backends.append(SoftwareBackend.XDS)
    if mantid_python():
        backends.append(SoftwareBackend.MANTID)
    return backends


def get_backend(software_backend: SoftwareBackend) -> Backend:
    if software_backend not in available_backends():
        raise ValueError(f"{software_backend.value} is not installed")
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
        case SoftwareBackend.MANTID:
            from diffralib.mantid.backend import MantidBackend

            return Backend(SoftwareBackend.MANTID, MantidBackend())
    raise NotImplementedError(f"{software_backend.value} backend")
