"""
The run record written into each processing folder (diffraview.pipeline.run_record):
DiffraView opens DiffraProc's folders from it. No DIALS needed.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace

from diffralib import record as rec
from diffralib.kinds import Stage, StepKind

from diffraview.pipeline.pipeline_runner import chain_step_names
from diffraview.pipeline.run_record import add_cohort_runs, write_record
from diffraview.pipeline.step import StepResult


def _chain(**results):
    fields = (
        "import_result",
        "spotfinder_result",
        "indexer_result",
        "refiner_result",
        "integrator_result",
        "symmetry_result",
        "scaler_result",
        "exporter_result",
    )
    return SimpleNamespace(**{f: results.get(f) for f in fields})


class RunRecordTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _file(self, name, folder=None):
        path = os.path.join(folder or self.folder, name)
        with open(path, "w") as f:
            f.write("")
        return path

    def test_chain_step_names(self):
        self.assertEqual(
            chain_step_names(True, True, True, True, True, True, True),
            [
                "import",
                "spotfinder",
                "indexer",
                "refiner",
                "integrator",
                "symmetry",
                "scaler",
                "exporter",
            ],
        )
        self.assertEqual(
            chain_step_names(True, True, False, True, True, True, True),
            ["import", "spotfinder", "indexer"],
        )

    def test_record_with_failed_step(self):
        imported = self._file("d_imported.expt")
        chain = _chain(
            import_result=StepResult("import", {"imported.expt": imported}),
            spotfinder_result=StepResult(
                "spotfinder",
                {"imported.expt": imported, "strong.refl": self._file("d_strong.refl")},
                {"num_spots": 120, "flag": True},
            ),
            indexer_result=StepResult("indexer", {}, log_text="no lattice"),
        )
        names = ["import", "spotfinder", "indexer", "refiner"]
        params = {"spotfinder": {"spotfinder.threshold.dispersion.gain": "2"}}
        write_record(self.folder, chain, names, params, "d", "/work")

        record = rec.load(self.folder)
        self.assertEqual(
            [n.id for n in record.pipeline.nodes], ["import", "find_spots", "index", "refine"]
        )
        sources = record.pipeline.sources("index", "reflections")
        self.assertEqual([e.source for e in sources], ["find_spots"])
        self.assertEqual(record.origin.app, "diffraproc")
        find_spots = record.run("find_spots")
        self.assertEqual(find_spots.artefacts["reflections"].path, "d_strong.refl")
        self.assertEqual(find_spots.artefacts["experiments"].path, "d_imported.expt")
        self.assertEqual(find_spots.metrics, {"num_spots": 120.0})
        self.assertEqual(find_spots.params, params["spotfinder"])
        self.assertEqual(record.pipeline.node("find_spots").params, params["spotfinder"])
        self.assertFalse(record.run("index").succeeded)
        self.assertIsNone(record.run("refine"))

    def test_no_record_without_import(self):
        chain = _chain(import_result=StepResult("import", {}))
        self.assertIsNone(write_record(self.folder, chain, ["import"]))
        self.assertIsNone(rec.load(self.folder))

    def test_cohort_runs(self):
        imported = self._file("d_imported.expt")
        chain = _chain(
            import_result=StepResult("import", {"imported.expt": imported}),
            integrator_result=StepResult(
                "integrator",
                {
                    "integrated.expt": self._file("d_integrated.expt"),
                    "integrated.refl": self._file("d_integrated.refl"),
                },
            ),
        )
        write_record(self.folder, chain, ["import", "integrator"])
        group = os.path.dirname(self.folder)
        scaled = StepResult(
            "scaler",
            {
                "scaled.expt": self._file("cohort_scaled.expt", group),
                "scaled.refl": self._file("cohort_scaled.refl", group),
            },
            {"cc_half": 0.9},
        )
        try:
            cohort = rec.Cohort("A", ["d", "e"], group)
            add_cohort_runs(self.folder, cohort, {"symmetry": None, "scaler": scaled})
        finally:
            for name in ("cohort_scaled.expt", "cohort_scaled.refl"):
                os.remove(os.path.join(group, name))

        record = rec.load(self.folder)
        self.assertEqual([n.id for n in record.pipeline.nodes], ["import", "integrate", "scale"])
        scale = record.run("scale")
        self.assertEqual(scale.kind, StepKind.SCALE)
        self.assertEqual(scale.cohort.datasets, ["d", "e"])
        self.assertTrue(os.path.isabs(scale.artefacts["experiments"].path))
        self.assertEqual(scale.artefacts["reflections"].type.stage, Stage.SCALED)
        self.assertTrue(record.run("integrate").succeeded)


if __name__ == "__main__":
    unittest.main()
