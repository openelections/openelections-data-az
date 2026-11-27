"""Read the precinct banner of each Gila primary precinct's first page (crop + tesseract --psm 7), cached."""
import json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(__file__))
from gila_primary_parser import CACHE, lines_of
PDF = os.path.expanduser("~/code/openelections-sources-az/2026/primary/2026_Primary_Canvass_Gila.pdf")


def banner(pg):
    ls = lines_of(f"{CACHE}/g-{pg:03d}.tsv")
    y = ls[3][0][1] - 12
    base = f"{CACHE}/ban_{pg}"
    subprocess.run(["pdftoppm", "-r", "200", "-gray", "-f", str(pg), "-l", str(pg), "-x", "70", "-y", str(y), "-W", "900", "-H", "58", "-png", PDF, base], check=True)
    img = [f for f in os.listdir(CACHE) if f.startswith(f"ban_{pg}") and f.endswith(".png")][0]
    out = subprocess.run(["tesseract", f"{CACHE}/{img}", "-", "--psm", "7"], capture_output=True, text=True).stdout.strip()
    return out


if __name__ == "__main__":
    raw = json.load(open(f"{CACHE}/raw.json"))
    res = {}
    for u in raw:
        res[u["page"]] = banner(u["page"])
        print(u["page"], res[u["page"]])
    json.dump(res, open(f"{CACHE}/names.json", "w"))
