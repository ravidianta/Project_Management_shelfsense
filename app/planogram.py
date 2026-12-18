"""Turn item detections into a full-shelf result: rows (shelf boards) x sections (planogram slots).
For every slot: which item is there, how many facings, how many fit, and whether it is ok / low / empty / misplaced."""
import statistics

def _rows_from_detections(dets, rows, H):
    """Find shelf rows from where items are. Items on one board overlap vertically; boards are separated by
    horizontal bands with (almost) no items. Falls back to equal horizontal bands."""
    equal = [(H * i / rows, H * (i + 1) / rows) for i in range(rows)]
    if rows <= 1 or len(dets) < rows:
        return equal
    H = int(H)
    cover = [0] * (H + 1)
    for d in dets:   # use the middle 60% of each box so neighbouring boards don't touch
        y, h = d["box"][1], d["box"][3]
        for yy in range(max(0, int(y + .2 * h)), min(H, int(y + .8 * h)) + 1): cover[yy] += 1
    runs, start = [], None
    for y, c in enumerate(cover + [0]):
        if c and start is None: start = y
        if not c and start is not None: runs.append([start, y]); start = None
    runs = [r for r in runs if r[1] - r[0] > 4]
    while len(runs) > rows:   # merge the two runs with the smallest gap between them
        i = min(range(len(runs) - 1), key=lambda i: runs[i + 1][0] - runs[i][1])
        runs[i:i + 2] = [[runs[i][0], runs[i + 1][1]]]
    if len(runs) != rows:
        return equal
    cuts = [0] + [(a[1] + b[0]) / 2 for a, b in zip(runs, runs[1:])] + [H]
    return list(zip(cuts, cuts[1:]))

def build(dets, W, H, rows=1, sections=1, plan=None, facings_per_slot=0, known=()):
    """Returns (zones, summary). zones = one dict per slot, row-major. Items whose label isn't expected and is a known
    catalogue item are 'misplaced'. 'unknown' items (product found, type not recognised) count as stock."""
    rows, sections = max(1, rows), max(1, sections)
    plan = plan or []
    bands = _rows_from_detections(dets, rows, H)
    by_row = [[] for _ in range(rows)]
    for d in dets:
        cy = d["box"][1] + d["box"][3] / 2
        r = min(range(rows), key=lambda i: 0 if bands[i][0] <= cy < bands[i][1] else min(abs(cy - bands[i][0]), abs(cy - bands[i][1])))
        by_row[r].append(d)
    all_w = [d["box"][2] for d in dets]
    zones, wrong, occ, total = [], set(), 0, 0
    sw = W / sections
    for r in range(rows):
        widths = [d["box"][2] for d in by_row[r]] or all_w
        med_w = statistics.median(widths) if widths else sw / 3
        for c in range(sections):
            exp = (plan[r][c] if r < len(plan) and c < len(plan[r]) else "") or None
            here = [d for d in by_row[r] if c * sw <= d["box"][0] + d["box"][2] / 2 < (c + 1) * sw]
            cap = facings_per_slot or max(1, round(sw / max(med_w, 1)))
            labels = [d["label"] for d in here]
            good = [l for l in labels if l == exp or l == "unknown" or not exp]
            bad = sorted({l for l in labels if exp and l not in (exp, "unknown") and l in known})
            count = min(len(good), cap)
            counts = {l: labels.count(l) for l in set(labels)}
            label = max(counts, key=counts.get) if counts else "empty"
            if not here: state = "empty"
            elif bad and sum(l in bad for l in labels) >= len(good): state = "misplaced"
            elif count < 0.5 * cap: state = "low"
            else: state = "ok"
            # one stray box is usually a detection slip (e.g. the apple printed on a chips bag): only report
            # wrong items that fill the slot, or that appear at least twice in it
            bad = bad if state == "misplaced" else [l for l in bad if labels.count(l) >= 2]
            wrong.update(bad)
            for d in here: d["bad"] = d["label"] in bad
            occ += count; total += cap
            conf = round(sum(d["score"] for d in here) / len(here), 3) if here else 0
            zones.append({"zone": len(zones), "row": r, "col": c, "expected": exp, "label": label, "count": count,
                          "capacity": cap, "found": counts, "wrong": bad, "state": state, "occupied": state in ("ok", "low"), "conf": conf})
    return zones, {"occupied": occ, "total": total, "wrong": sorted(wrong), "bands": [list(map(int, b)) for b in bands]}
