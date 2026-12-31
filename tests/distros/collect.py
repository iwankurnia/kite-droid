#!/usr/bin/env python3
"""Copies the libraries that hostlibs.py finds in this system to a folder: collect.py FOLDER"""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid import hostlibs

found = hostlibs.find()
if problem := hostlibs.problem(found):
    sys.exit(problem)
for place, path in found.files.items():
    target = Path(sys.argv[1], place)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
