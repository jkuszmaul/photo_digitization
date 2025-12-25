#!/usr/bin/env python3
import os
import sys
from pathlib import Path
import shutil

output = Path(sys.argv[1])

for current_dir_str, _, files in os.walk("."):
    current_dir = Path(current_dir_str)
    images = sorted(Path(current_dir / f) for f in files if f.endswith(".jpg"))
    for image_file in images:
      shutil.copyfile(image_file, output / str(image_file).replace("/", "-"))
