"""Install the built wheel in a clean environment and run a consumer smoke test."""

import pathlib
import subprocess
import sys
import tempfile
import venv


root = pathlib.Path(__file__).resolve().parents[1]
wheels = list((pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else root / "dist").glob("adscrawl-*.whl"))
if len(wheels) != 1:
    raise SystemExit(f"Expected one wheel, found {len(wheels)}")

with tempfile.TemporaryDirectory(prefix="adscrawl-wheel-") as directory:
    venv.EnvBuilder(with_pip=True).create(directory)
    python = pathlib.Path(directory) / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", "--no-deps", str(wheels[0])], check=True)
    subprocess.run(
        [
            str(python),
            "-c",
            "from adscrawl import AdsCrawl, AsyncAdsCrawl, __version__; "
            "assert __version__ == '0.2.0'; "
            "assert AdsCrawl.__name__ == 'AdsCrawl'; "
            "assert AsyncAdsCrawl.__name__ == 'AsyncAdsCrawl'",
        ],
        check=True,
    )
