"""``python __main__.py CASE.json FOLDER``: solve a crystal and write its files."""

import json
import os
import sys
from pathlib import Path

os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
# Not first: the folder above has modules that are not for this package.
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent]
sys.path.append(str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    from bloch import crystal, pictures

    case = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    # Half the machine at most: others work on it too.
    workers = min(8, max(1, (os.cpu_count() or 1) // 2))
    pictures.write(case, crystal.solve(case, workers), Path(sys.argv[2]))
