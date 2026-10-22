# ========================================================================
#   About This File
# ========================================================================

"""
Compares two screenshot sets pixel for pixel.

Takes both folders and an output folder for the diffs. Reports every
image whose size or pixels differ, writes a red-highlight image for
each, and exits 1 when anything differs. Needs Pillow, which the app's
venv lacks, so run.sh calls it with a Python that has it.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import shutil
import sys
from pathlib import Path

# Third party
from PIL import Image, ImageChops



# ========================================================================
#   Comparing Screenshots
# ========================================================================

def prepare_output(out: Path) -> None:
    """
    Empties the diff folder, creating it when missing

    Args:
        out (Path): The folder for the highlight images

    Returns:
        None
    """

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)


def compare_images(a: Path, b: Path, out: Path) -> tuple:
    """
    Compares every screenshot pixel for pixel, saving a highlight for each difference

    Args:
        a (Path): The first screenshot folder
        b (Path): The second screenshot folder
        out (Path): The folder for the highlight images

    Returns:
        tuple: The image names compared, and each differing name with why
    """

    names = sorted({p.name for p in a.glob("*.png")} | {p.name for p in b.glob("*.png")})
    bad   = []
    for n in names:
        pa, pb = a / n, b / n
        if not pa.exists() or not pb.exists():
            bad.append((n, "missing on one side"))
            continue
        ia, ib = Image.open(pa).convert("RGB"), Image.open(pb).convert("RGB")
        if ia.size != ib.size:
            bad.append((n, f"size {ia.size} vs {ib.size}"))
            continue
        d   = ImageChops.difference(ia, ib)
        box = d.getbbox()
        if box:
            mask  = d.convert("L").point(lambda v: 255 if v else 0)
            count = mask.histogram()[255]
            bad.append((n, f"{count} px differ in box {box}"))
            hl = ia.copy()
            hl.paste((255, 0, 0), mask=mask)
            hl.save(out / n)
    return names, bad


def compare_notes(a: Path, b: Path) -> tuple:
    """
    Compares the capture notes, the status reading beside each image

    Args:
        a (Path): The first screenshot folder
        b (Path): The second screenshot folder

    Returns:
        tuple: Both sides' notes, the keys whose status differs, and the capture errors
    """

    na         = json.loads((a / "_notes.json").read_text()) if (a / "_notes.json").exists() else {}
    nb         = json.loads((b / "_notes.json").read_text()) if (b / "_notes.json").exists() else {}
    note_diffs = [k for k in set(na) | set(nb)
                  if na.get(k, "").split(" ")[0] != nb.get(k, "").split(" ")[0]]
    errors     = [k for k, v in {**na, **nb}.items() if v.startswith("ERROR")]
    return na, nb, note_diffs, errors


def main() -> None:
    """
    Compares two screenshot sets and exits 1 when anything differs

    Args:
        None

    Returns:
        None
    """

    a, b, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    prepare_output(out)
    names, bad = compare_images(a, b, out)
    na, nb, note_diffs, errors = compare_notes(a, b)

    print(f"{len(names)} images compared, {len(bad)} differ")
    for n, why in bad:
        print("  DIFF", n, why)
    for k in note_diffs:
        print("  STATUS", k, na.get(k), "|", nb.get(k))
    for k in sorted(set(errors)):
        print("  CAPTURE-PROBLEM", k, na.get(k) or nb.get(k))
    sys.exit(1 if bad or note_diffs or errors else 0)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()