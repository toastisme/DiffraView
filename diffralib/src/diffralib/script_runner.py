"""
Runs one analysis script (diffralib.scripts) in this process:

python -m diffralib.script_runner SCRIPT REQUEST_JSON RESULT_JSON

REQUEST_JSON holds {inputs, params}; the script's run(inputs, params,
work_dir) result is written to RESULT_JSON. Its output is the step's log.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys


def main(argv: list[str] | None = None) -> int:
    script, request_path, result_path = (argv or sys.argv[1:])[:3]
    with open(request_path) as f:
        request = json.load(f)
    module_spec = importlib.util.spec_from_file_location("diffralib_script", script)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    result = module.run(request["inputs"], request["params"], os.getcwd())
    if result is None:
        result = {}
    if not isinstance(result, dict):
        print("run() must return a dict", file=sys.stderr)
        return 1
    with open(result_path, "w") as f:
        json.dump(result, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
