"""One rule for every file a tool writes: its folder is made.

Import:  from output_path import output_path
         ap.add_argument("--json", type=output_path)
argparse calls it on the value, so the folder is there before the work starts and a long measurement is never lost to a
missing qa/. scripts/validate.py fails a tool whose output option does without it.
"""
import os


def output_path(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path
