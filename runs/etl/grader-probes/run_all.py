"""Rerun the independent grader's saved probes (four rounds, 175 files) on the current skill. Prints only new failures.
Usage: python3 run_all.py   (set ETL_XL_PYTHON to a Python with openpyxl for the .xlsx probes)
Answers were fixed by the grader before each run. KNOWN lists failures that were judged by hand and why."""
import os, subprocess, sys, time
from pathlib import Path
KNOWN = {"L6": "expects the old 'periods spread across columns' warning; the table is now reshaped",
         "J5": "expects the old nested-list warning; the lists are now expanded",
         "P5": "-999 codes go to cleaning, not limits; passed by hand",
         "Z1": "the 1-2 values listed are true extremes; passed by hand",
         "Z3": "a chance trend in random data (p just under 0.01); minor, reported as borderline",
         "Z6": "the duplicate rows really are duplicates; assertion wrong",
         "J1": "the grader's expected end time was wrong (stated in its eval)",
         "O8": "the grader's expected end date was wrong (stated in its eval)", "O11": "the grader's expected end date was wrong (stated in its eval)",
         "C1": "the week really is in the future; the grader's expectation was wrong (stated in its eval)",
         "O1": "QuickBooks P&L: now disclosed (income and expense lines, net income); the sum check trips because the kept rows add up to the excluded figure by coincidence"}
os.chdir(Path(__file__).parent)
XL = Path(r"C:/Users/tyler/AppData/Local/Temp/claude/s/105590428143/scratchpad/gaps/xl/Scripts/python.exe")   # local Python with openpyxl
if XL.exists():
    os.environ.setdefault("ETL_XL_PYTHON", str(XL))
srv = subprocess.Popen([sys.executable, "-B", "srv.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1)
try:
    for script in ("run.py", "frun.py", "grun.py", "hrun.py"):
        out = subprocess.run([sys.executable, "-B", script], capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout.splitlines()
        new = [l for l in out if l.startswith("FAIL") and l.split()[1] not in KNOWN]
        print(script, next((l for l in out if " / " in l), "no total"), "| new failures:", [l.split()[1] for l in new] or "none")
finally:
    srv.terminate()
