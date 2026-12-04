"""Vehicle Step 4 (forge_bpy.vehicle, HS2): the same result for the crumpled toy car at x0.01, x1
and x100 (points within 1e-6 of the model's size once scaled back, the same triangles, the same
wheels and rows) and under two PYTHONHASHSEED values (the same digest).

The car is run at PX pixels across and a small budget to keep the test fast; the property does
not depend on either.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (HERE, ROOT / "blender_scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

PX = 192
BUDGET = 3000
MARK = "VEHICLE-SAME "


def _run(scale: float = 1.0):
    import bpy
    import bodies_hs
    from forge_bpy import hardsurf as H
    from forge_bpy import vehicle as VH
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.crumpled_car()
    co, tris = H.read_arrays(ob.data)
    return VH.rebuild_car([(co * scale, tris, None)], BUDGET, pixels=PX)


def _digest(C) -> str:
    h = hashlib.sha1()
    for p in C.pieces:
        h.update(p.name.encode())
        for a in (p.result.V, p.result.tris, p.result.sharp):
            a = np.ascontiguousarray(a)
            h.update(str(a.shape).encode())
            h.update(a.tobytes())
    h.update(json.dumps(C.rows()).encode())
    return h.hexdigest()


if __name__ == "__main__":
    C = _run()
    print(MARK + json.dumps({"digest": _digest(C), "seed": os.environ.get("PYTHONHASHSEED")}), flush=True)
    sys.exit(0)

bpy = pytest.importorskip("bpy")


def test_same_at_every_scale_and_hash_seed():
    base = _run()
    assert base.refused is None, base.rows()
    for scale in (0.01, 100.0):
        C = _run(scale)
        assert C.refused is None, (scale, C.rows())
        assert C.rows() == base.rows(), scale
        assert [p.name for p in C.pieces] == [p.name for p in base.pieces]
        for p, q in zip(C.pieces, base.pieces):
            assert np.array_equal(p.result.tris, q.result.tris), (scale, p.name)
            assert np.abs(p.result.V / scale - q.result.V).max() <= 1e-6 * base.frame.s, (scale, p.name)
            if q.pivot is not None:
                assert np.abs(p.pivot / scale - q.pivot).max() <= 1e-6 * base.frame.s
                assert np.array_equal(p.axis, q.axis)
    # another hash seed, in a fresh process
    seed = "1" if os.environ.get("PYTHONHASHSEED") != "1" else "2"
    env = {**os.environ, "PYTHONHASHSEED": seed}
    out = subprocess.run([sys.executable, str(Path(__file__).resolve())], env=env, capture_output=True,
                         text=True, timeout=600, cwd=str(ROOT))
    line = next((x for x in out.stdout.splitlines() if x.startswith(MARK)), None)
    assert line is not None, out.stdout[-2000:] + out.stderr[-2000:]
    assert json.loads(line[len(MARK):])["digest"] == _digest(base)
