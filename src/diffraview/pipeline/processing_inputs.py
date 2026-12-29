"""
xia2's user inputs for pipeline runs (xia2_additions.md item 9), set in the
Pipeline Setup tab's "xia2 Input Parameters" section instead of one-off
`.phil` files per step.

- Space group (xia2 `space_group=`): `dials.index known_symmetry.space_group`;
  cosym/dials.symmetry use its Laue group instead of choosing one; after
  scaling the data are put in it (`dials.reindex space_group=`) instead of
  the systematic-absence check.
- Unit cell (`unit_cell=`, needs a space group as in xia2):
  `dials.index known_symmetry.unit_cell`.
- Anomalous (`atom=` / `anomalous=True`): `dials.scale anomalous=True`;
  anomalous rows in the report's Table 1.
- High/low resolution limit (`d_min=` / `d_max=`): `dials.scale
  cut_data.d_min/d_max`; a given d_min replaces the automatic cutoff, as in
  xia2.
- CC1/2 and Mn(I/sigma) criteria (`resolution.cc_half=` / `.misigma=`):
  `dials.estimate_resolution` for the automatic cutoff.
- Absorption level (dials.scale `absorption_level=`):
  `dials.scale physical.absorption_level`.
- Reference (`scale.reference_reflection_file=`): `dials.cosym reference=`
  (indexing consistent with it) and `dials.scale reference=`.
- Refine final cell (`scale.two_theta_refine=True`): `dials.two_theta_refine`
  after scaling (multi_crystal.py).
- Cluster sweeps (xia2.multiplex): `dials.correlation_matrix` on the cosym
  output, report only (multi_crystal.py).

Precedence: a step's own one-off `.phil` (the node's Load Params) wins over
these, since it is the more specific choice; these win over model
predictions, which only tune processing and know nothing of the crystal.

Torch-free; cctbx is imported lazily (validation only).
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any

ABSORPTION_LEVELS = ("", "low", "medium", "high")

#: xia2's resolution criterion (`xia2.settings.resolution.cc_half`).
DEFAULT_CC_HALF = 0.3


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_unit_cell(text: Any) -> tuple[float, ...] | None:
    """'a b c alpha beta gamma' (commas or spaces) -> 6 floats; None if blank.
    Raises ValueError on anything else."""
    if text is None:
        return None
    if isinstance(text, list | tuple):
        values = [float(v) for v in text]
    else:
        parts = [p for p in re.split(r"[,\s]+", str(text).strip()) if p]
        if not parts:
            return None
        values = [float(p) for p in parts]
    if len(values) != 6:
        raise ValueError(f"a unit cell needs 6 numbers (a b c alpha beta gamma), got {len(values)}")
    return tuple(values)


@dataclass(frozen=True)
class ProcessingInputs:
    """xia2's inputs; defaults are xia2's (nothing known, cutoff at CC1/2 = 0.3,
    two-theta refinement on)."""

    space_group: str = ""
    unit_cell: tuple[float, ...] | None = None
    anomalous: bool = False
    d_min: float | None = None
    d_max: float | None = None
    cc_half: float = DEFAULT_CC_HALF
    misigma: float | None = None
    absorption_level: str = ""
    reference: str = ""
    two_theta_refine: bool = True
    cluster_sweeps: bool = False
    # Filled by validate(): the space group's Laue group, for cosym.
    laue_group: str = field(default="", compare=False)
    # Filled by from_wire(): values that did not parse, reported by validate().
    wire_problems: tuple[str, ...] = field(default=(), compare=False)

    # ---- wire / CLI -------------------------------------------------------

    @classmethod
    def from_wire(cls, msg: dict | None) -> ProcessingInputs:
        """From the `processingInputs` object (camelCase). Unparseable numbers
        become None here; validate() reports the problems."""
        msg = msg or {}
        problems: list[str] = []
        try:
            cell = parse_unit_cell(msg.get("unitCell"))
        except ValueError as exc:
            cell = None
            problems.append(f"Unit cell: {exc}.")
        for key, label in (
            ("dMin", "High resolution limit"),
            ("dMax", "Low resolution limit"),
            ("ccHalf", "CC1/2 criterion"),
            ("misigma", "Mn(I/sigma) criterion"),
        ):
            value = msg.get(key)
            if value not in (None, "") and _float_or_none(value) is None:
                problems.append(f'{label}: "{value}" is not a number.')
        cc_half = _float_or_none(msg.get("ccHalf"))
        return cls(
            space_group=str(msg.get("spaceGroup") or "").strip(),
            unit_cell=cell,
            anomalous=bool(msg.get("anomalous")),
            d_min=_float_or_none(msg.get("dMin")),
            d_max=_float_or_none(msg.get("dMax")),
            cc_half=DEFAULT_CC_HALF if cc_half is None else cc_half,
            misigma=_float_or_none(msg.get("misigma")),
            absorption_level=str(msg.get("absorptionLevel") or "").strip().lower(),
            reference=str(msg.get("reference") or "").strip(),
            two_theta_refine=msg.get("twoThetaRefine") is not False,
            cluster_sweeps=bool(msg.get("clusterSweeps")),
            wire_problems=tuple(problems),
        )

    def to_wire(self) -> dict[str, Any]:
        return {
            "spaceGroup": self.space_group,
            "unitCell": list(self.unit_cell) if self.unit_cell else None,
            "anomalous": self.anomalous,
            "dMin": self.d_min,
            "dMax": self.d_max,
            "ccHalf": self.cc_half,
            "misigma": self.misigma,
            "absorptionLevel": self.absorption_level,
            "reference": self.reference,
            "twoThetaRefine": self.two_theta_refine,
            "clusterSweeps": self.cluster_sweeps,
        }

    @property
    def is_default(self) -> bool:
        return self == ProcessingInputs()

    # ---- validation -------------------------------------------------------

    def validate(self, check_files: bool = True) -> tuple[ProcessingInputs, list[str]]:
        """(a copy with the space group normalised and its Laue group filled
        in, user-facing problems). Nothing runs when there are problems.
        `check_files`: whether the reference file must exist here (not for a
        remote run, where graph_server checks it over ssh)."""
        problems: list[str] = list(self.wire_problems)
        space_group = self.space_group
        laue_group = ""
        try:
            from cctbx import sgtbx
        except ImportError:  # e.g. a server with no cctbx launching remotely
            sgtbx = None
        if space_group and sgtbx is None:
            pass  # checked again where it runs (remote_runner validates too)
        elif space_group:
            try:
                info = sgtbx.space_group_info(symbol=space_group)
                space_group = str(info)
                laue_group = str(info.group().build_derived_laue_group().info())
            except Exception:  # noqa: BLE001
                problems.append(f'"{self.space_group}" is not a space group symbol.')
                info = None
            if info is not None and self.unit_cell:
                from cctbx import uctbx

                try:
                    if not info.group().is_compatible_unit_cell(uctbx.unit_cell(self.unit_cell)):
                        problems.append(
                            f"The unit cell {self._cell_text()} does not fit space group "
                            f"{space_group}."
                        )
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"The unit cell {self._cell_text()} is not valid: {exc}")
        if self.unit_cell and not space_group:
            problems.append("A unit cell needs a space group too (as in xia2).")
        if self.d_min is not None and self.d_min <= 0:
            problems.append("The high resolution limit must be positive.")
        if self.d_max is not None and self.d_max <= 0:
            problems.append("The low resolution limit must be positive.")
        if self.d_min is not None and self.d_max is not None and self.d_min >= self.d_max:
            problems.append(
                "The high resolution limit (d_min) must be smaller than the low one (d_max)."
            )
        if not 0 < self.cc_half <= 1:
            problems.append("The CC1/2 criterion must be between 0 and 1.")
        if self.misigma is not None and self.misigma <= 0:
            problems.append("The Mn(I/sigma) criterion must be positive.")
        if self.absorption_level not in ABSORPTION_LEVELS:
            problems.append(
                f'Absorption level "{self.absorption_level}" must be low, medium or high.'
            )
        if self.reference and check_files and not os.path.isfile(self.reference):
            problems.append(f"The reference file {self.reference} does not exist.")
        normalised = ProcessingInputs(
            **{
                **asdict(self),
                "space_group": space_group,
                "laue_group": laue_group,
                "wire_problems": (),
            }
        )
        return normalised, problems

    def _cell_text(self) -> str:
        return " ".join(f"{v:g}" for v in self.unit_cell or ())

    # ---- what each step gets ---------------------------------------------

    def phil_for(self, step_name: str) -> str:
        """PHIL lines for a step's own scope (merged under its one-off .phil)."""
        lines: list[str] = []
        if step_name == "indexer":
            if self.space_group:
                lines.append(f'indexing.known_symmetry.space_group="{self.space_group}"')
            if self.unit_cell:
                cell = ",".join(f"{v:g}" for v in self.unit_cell)
                lines.append(f"indexing.known_symmetry.unit_cell={cell}")
        elif step_name == "scaler":
            if self.anomalous:
                lines.append("anomalous=True")
            if self.d_min is not None:
                lines.append(f"cut_data.d_min={self.d_min:g}")
            if self.d_max is not None:
                lines.append(f"cut_data.d_max={self.d_max:g}")
            if self.absorption_level:
                lines.append(f"physical.absorption_level={self.absorption_level}")
            if self.reference:
                lines.append(f'scaling_options.reference="{self.reference}"')
        return "\n".join(lines)

    def resolution_args(self) -> list[str]:
        """dials.estimate_resolution criteria (xia2: cc_half, misigma)."""
        args = []
        if self.cc_half != DEFAULT_CC_HALF:
            args.append(f"cc_half={self.cc_half:g}")
        if self.misigma is not None:
            args.append(f"misigma={self.misigma:g}")
        return args

    def resolution_labels(self) -> dict[str, str]:
        """How resolution_step.cutoff_decision names each criterion."""
        labels = {"cc_half": f"CC1/2 = {self.cc_half:g}"}
        if self.misigma is not None:
            labels["Mn(I/sig)"] = f"Mn(I/sigma) = {self.misigma:g}"
        return labels

    def summary_lines(self) -> list[str]:
        """The `[inputs]` note heading the scaler's log, when anything is set."""
        if self.is_default:
            return []
        parts = []
        if self.space_group:
            parts.append(f"space group {self.space_group}")
        if self.unit_cell:
            parts.append(f"cell {self._cell_text()}")
        if self.anomalous:
            parts.append("anomalous")
        if self.d_min is not None or self.d_max is not None:
            lo = f"{self.d_max:g}" if self.d_max is not None else "edge"
            hi = f"{self.d_min:g}" if self.d_min is not None else "auto"
            parts.append(f"resolution {lo}-{hi} A")
        if self.cc_half != DEFAULT_CC_HALF:
            parts.append(f"CC1/2 criterion {self.cc_half:g}")
        if self.misigma is not None:
            parts.append(f"Mn(I/sigma) criterion {self.misigma:g}")
        if self.absorption_level:
            parts.append(f"absorption {self.absorption_level}")
        if self.reference:
            parts.append(f"reference {os.path.basename(self.reference)}")
        if not self.two_theta_refine:
            parts.append("no two-theta refinement")
        if self.cluster_sweeps:
            parts.append("sweep clustering")
        return [f"[inputs] {'; '.join(parts)}"]
