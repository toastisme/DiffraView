"""
Where pipeline steps run (execution/): a run started and followed over SSH
(a fake `ssh` that runs the command here, or `ssh localhost` if it works),
and steps submitted to Slurm (fake `sbatch`/`scancel` that run jobs here).
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from diffraview.execution import runs, slurm
from diffraview.execution.hosts import SSHHost
from diffraview.execution.steps import ENV_VAR, run_argv
from diffraview.pipeline.remote.remote_config import RemoteHost
from diffraview.pipeline.run_record import build_pipeline
from diffraview.pipeline.run_spec import RunSpec, run_dir, status_path

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs bash")
needs_dials = pytest.mark.skipif(not shutil.which("dials.import"), reason="needs DIALS")

FAKE_SSH = """
import subprocess, sys
args = sys.argv[1:]
while args[0].startswith("-"):
    args = args[2:] if args[0] in ("-o", "-i", "-p") else args[1:]
sys.exit(subprocess.run(["bash", "-c", " ".join(args[1:])]).returncode)
"""

FAKE_SBATCH = """
import json, os, signal, subprocess, sys
log = os.environ["FAKE_SLURM_LOG"]
opts, args = {}, sys.argv[1:]
while args:
    arg = args.pop(0)
    if arg == "--wrap":
        opts["wrap"] = args.pop(0)
    elif arg.startswith("--"):
        key, _, value = arg[2:].partition("=")
        opts[key] = value
job = str(sum(1 for _ in open(log)) + 1 if os.path.exists(log) else 1)
with open(log, "a") as f:
    f.write(json.dumps({"sbatch": job, **opts}) + "\\n")
print(job, flush=True)
with open(opts["output"], "w") as out, open(opts["error"], "w") as err:
    process = subprocess.Popen(["bash", "-c", opts["wrap"]], cwd=opts["chdir"], stdout=out,
                               stderr=err, start_new_session=True)
    with open(log + "." + job, "w") as f:
        f.write(str(process.pid))
    sys.exit(process.wait())
"""

FAKE_SCANCEL = """
import json, os, signal, sys
log = os.environ["FAKE_SLURM_LOG"]
with open(log, "a") as f:
    f.write(json.dumps({"scancel": sys.argv[1:]}) + "\\n")
for job in sys.argv[1:]:
    try:
        os.killpg(int(open(log + "." + job).read()), signal.SIGTERM)
    except (OSError, ValueError):
        pass
"""


def write_program(folder: Path, name: str, source: str) -> None:
    path = folder / name
    path.write_text(f"#!{sys.executable}\n" + textwrap.dedent(source))
    path.chmod(0o755)


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    write_program(folder, "ssh", FAKE_SSH)
    write_program(folder, "sbatch", FAKE_SBATCH)
    write_program(folder, "scancel", FAKE_SCANCEL)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SLURM_LOG", str(tmp_path / "slurm.log"))
    return folder


def slurm_log(tmp_path) -> list[dict]:
    path = tmp_path / "slurm.log"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def ssh_localhost_works() -> bool:
    if not shutil.which("ssh"):
        return False
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "localhost", "true"],
        capture_output=True,
    )
    return result.returncode == 0


@pytest.fixture
def image_folder(centroid_images, tmp_path):
    folder = tmp_path / "images"
    folder.mkdir()
    for image in centroid_images[:3]:
        shutil.copy(image, folder)
    return folder


def spot_finding_spec(image_folder, work_dir, **fields) -> RunSpec:
    pipeline = build_pipeline(["import", "spotfinder"])
    return RunSpec(
        run_id=runs.new_run_id(),
        work_dir=str(work_dir),
        image_dirs=[str(image_folder)],
        pipeline=pipeline.to_json(),
        **fields,
    )


async def follow(host, entry) -> dict:
    sent = {}

    async def send(params):
        sent.update(params)

    await asyncio.wait_for(runs.RunWatcher(host, entry, send).watch(), 600)
    return sent


@needs_dials
@pytest.mark.parametrize("ssh", ["fake", "localhost"])
def test_run_over_ssh(ssh, request, image_folder, tmp_path):
    if ssh == "fake":
        request.getfixturevalue("fake_bin")
    elif not ssh_localhost_works():
        pytest.skip("ssh localhost needs passwordless login")
    if not shutil.which("setsid"):
        pytest.skip("needs setsid")
    host = SSHHost(RemoteHost(name="h", hostname="localhost", remote_python=sys.executable))
    entry = runs.launch(host, spot_finding_spec(image_folder, tmp_path / "work"))
    state = asyncio.run(follow(host, entry))
    assert state["run"]["state"] == "finished", state.get("error")
    (result,) = [r for r in state["stepResults"] if r["node"] == "find_spots"]
    assert result["output_metrics"]["num_spots"] > 10
    assert "<b>find_spots</b>" in state["log"]
    assert runs.load_runs()[entry["runId"]]["state"] == "finished"


def test_slurm_step(fake_bin, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, json.dumps({"type": "slurm", "partition": "short", "mem": "2G"}))
    code, stdout, stderr = run_argv([sys.executable, "-c", "print('hi')"], str(tmp_path))
    assert (code, stdout.strip(), stderr) == (0, "hi", "")
    (job,) = slurm_log(tmp_path)
    assert (job["partition"], job["mem"], job["chdir"]) == ("short", "2G", str(tmp_path))
    assert not list(tmp_path.glob(".slurm_*"))


def test_slurm_job_cancelled(fake_bin, tmp_path):
    async def run_and_cancel():
        task = asyncio.create_task(
            slurm.run_async(["sleep", "30"], str(tmp_path), slurm.SlurmOptions())
        )
        while not slurm_log(tmp_path):
            await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run_and_cancel())
    submitted, cancelled = slurm_log(tmp_path)
    assert cancelled == {"scancel": [submitted["sbatch"]]}


@needs_dials
def test_pipeline_steps_on_slurm(fake_bin, image_folder, tmp_path):
    work_dir = tmp_path / "work"
    spec = spot_finding_spec(
        image_folder, work_dir, step_executor={"type": "slurm", "partition": "short"}
    )
    work_dir.mkdir()
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(spec.to_json()))
    subprocess.run(
        [sys.executable, "-m", "diffraview.pipeline.run", "--spec", str(spec_file)],
        check=True,
        timeout=600,
    )
    status = json.loads(Path(status_path(run_dir(str(work_dir), spec.run_id))).read_text())
    assert status["status"] == "finished", status["error"]
    (spots,) = [r for r in status["steps"].values() if r["step"] == "spotfinder"]
    assert spots["output_metrics"]["num_spots"] > 10
    programs = [os.path.basename(job["wrap"].split()[0]) for job in slurm_log(tmp_path)]
    # dials_gpu.find_spots where dials_gpu is installed
    assert programs[0] == "dials.import" and programs[1].endswith(".find_spots")
