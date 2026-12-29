"""What a pipeline run processes: image folders and files as datasets, and
each run's own processing folder (no DIALS)."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from diffraview.pipeline.pipeline_runner import plan_datasets
from diffraview.processing.folders import default_root, new_processing_dir


class PlanDatasetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.a, self.b = root / "a", root / "b"
        for folder in (self.a, self.b):
            folder.mkdir()
            for i in range(3):
                (folder / f"img_{i}.cbf").write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def test_folder(self):
        (plan,) = plan_datasets([str(self.a)], "/out")
        self.assertEqual(plan.image_paths, [os.path.join(str(self.a), "*")])
        self.assertEqual(plan.output_dir, "/out")

    def test_files_grouped_by_folder(self):
        files = [str(self.a / "img_0.cbf"), str(self.b / "img_1.cbf"), str(self.a / "img_2.cbf")]
        plans = plan_datasets(files, "/out")
        self.assertEqual([p.data_location for p in plans], [str(self.a), str(self.b)])
        self.assertEqual(plans[0].image_paths, [files[0], files[2]])
        self.assertEqual(plans[1].image_paths, [files[1]])
        self.assertEqual({p.output_dir for p in plans}, {"/out/a", "/out/b"})

    def test_whole_folder_wins_over_its_files(self):
        (plan,) = plan_datasets([str(self.a), str(self.a / "img_0.cbf")], "/out")
        self.assertEqual(plan.image_paths, [os.path.join(str(self.a), "*")])


class ProcessingFolderTest(unittest.TestCase):
    def test_default_root_beside_images(self):
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "img.cbf"
            image.write_text("")
            self.assertEqual(default_root([str(image)]), tmp)
            self.assertEqual(default_root([tmp]), tmp)

    def test_new_folder_each_time(self):
        with TemporaryDirectory() as tmp:
            first = new_processing_dir(tmp)
            os.mkdir(first)
            second = new_processing_dir(tmp)
            self.assertNotEqual(first, second)
            self.assertTrue(Path(second).name.startswith("dv_"))


if __name__ == "__main__":
    unittest.main()
