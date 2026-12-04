"""Step 4's box 'Fix part of the new mesh' and its one operator, forge.fix (design
docs/plan/DESIGN_fix_tools.md, sections 6.6, 6.7, 7 and 11; package F3).

The director selects faces, an edge line or points on the new mesh in Edit Mode, then presses
Auto fix or a tool; Find problems looks over the whole part in the background (the Step runner,
with Stop) and Next / Previous walk its ten worst spots. Follow crease (design 6.3) takes two
selected points (or an area across a crease), finds the crease between them on the original and
shows it as an orange wire line (another one it could be in blue) before anything changes; [Use
it] or [Use the other line] then makes the new mesh follow it. Every fix runs on a copy of the edit
mesh through fixkit's gate (forge_bpy.fixtools), so a refused fix leaves the mesh bit for bit as
it was; every fix can be undone (Undo last fix, Undo all fixes, and Ctrl+Z: the operator pushes
one undo step and never leaves Edit Mode).

The panel draws from what the operator stored (STATE, the Step 4 report, the low's fix log)
and never reads the mesh: fixkit's reads write a temporary Mesh, which a draw callback must not.
"""

from __future__ import annotations

import json

import bpy
from bpy.props import StringProperty

from . import steps as S

FIND_JOB = "looking for problems"          # (the Step runner's label: Stop ends it, leaves nothing)
LOG_PROP = "forge_fix_log"                 # the low's fix log (JSON list), for the approve log
BEFORE = "FORGE_fix_before"                # Show before: the old patch as an orange wire
CREASE = "FORGE_fix_crease"                # Follow crease: the line found, drawn before any change (orange)
CREASE_OTHER = "FORGE_fix_crease_other"    # ... and the other line it could be (blue)
CREASE_COLOURS = {CREASE: (1.0, 0.45, 0.0, 1.0), CREASE_OTHER: (0.15, 0.45, 1.0, 1.0)}
STATE: dict = {}                           # per part: rows, the last Find problems report, where Next is

TIPS = {
    "select": "Put the new mesh in Edit Mode to pick a spot: faces, an edge line or points",
    "find": "Look over the whole new mesh for spots to fix, in the background (press Stop to end it). "
            "Lists the 10 worst, worst first",
    "next": "Select the next spot Find problems listed and look at it",
    "prev": "Select the previous spot Find problems listed and look at it",
    "auto": "Repair the selected spot: dents, bumps, folds, thin triangles, holes. Kept only if it gets "
            "closer to the original and the faces keep a good shape. Select faces, an edge line or points "
            "on the new mesh first",
    "smooth": "Even out the quads of the selected spot, sliding along the original's surface. Select faces, "
              "an edge line or points on the new mesh first",
    "snap": "Put the selected spot back onto the original's surface. Select faces, an edge line or points "
            "on the new mesh first",
    "keep": "Keep the selected faces as they are: Auto fix and Find problems leave them alone. Press again "
            "on kept faces to release them",
    "undo_last": "Undo the last fix (Ctrl+Z works too)",
    "undo_all": "Put the new mesh back exactly as Step 4 left it",
    "show_before": "Show / hide the last fixed spot as it was, as an orange wire",
    "fix_kept": "Fix the kept faces in the selection too",
    "leave_kept": "Leave the kept faces in the selection as they are",
    "crease": "Select the two points where the crease starts and ends (or an area across it). Forge finds "
              "the crease between them on the original and shows it as a line; nothing changes yet",
    "crease_use": "Make an edge line of the new mesh follow the orange line. Kept only if it gets closer to "
                  "the original and the faces keep a good shape",
    "crease_other": "Use the blue line instead: make an edge line of the new mesh follow it",
}
NEEDS_SELECTION = ("auto", "smooth", "snap", "keep", "crease", "crease_use", "crease_other")


def _fk():
    return S._mod("fixkit")


def _ft():
    return S._mod("fixtools")


def _st(context):
    return context.scene.forge_stage


def _rep(st) -> dict:
    try:
        return json.loads(st.retopo_rep or "{}")
    except ValueError:
        return {}


def part_of(o) -> str:
    return str(o.get(S.C().PART_PROP) or o.name)


def the_low(context):
    """The new mesh being fixed: the one in Edit Mode, else the active new mesh, else the body's,
    else (a model whose parts were never marked body or prop, as a Tripo multi-part model can be)
    the new mesh with the most faces, ties by name. The box is never hidden while Step 4 has a
    new mesh to fix."""
    ob = context.edit_object or context.active_object
    if ob is not None and ob.type == "MESH" and ob.get(S.C().ROLE_PROP) == "low":
        return ob
    body = S.body_low()
    if body is not None:
        return body
    lows = [o for o in S.lows() if o.type == "MESH"]
    return max(lows, key=lambda o: (len(o.data.polygons), o.name)) if lows else None


def high_of(low):
    part = low.get("forge_high_part") or low.get(S.C().PART_PROP)
    return next((o for o in S.C().objects_with_role("high") if o.get(S.C().PART_PROP) == part), None)


def state(part: str) -> dict:
    return STATE.setdefault(part, {"rows": [], "report": None, "index": -1, "question": None,
                                   "kept_rows": [], "block": [], "crease": None, "advice": []})


def _mirrored(st, low) -> bool:
    ft = (_rep(st).get("parts", {}).get(part_of(low)) or {}).get("fit_target") or {}
    return str(ft.get("mirror") or "") in ("left", "right")


def _target(st, low):
    high = high_of(low)
    if high is None:
        raise RuntimeError("The original of this part is missing: run Step 4 again")
    ft = (_rep(st).get("parts", {}).get(part_of(low)) or {}).get("fit_target") or None
    return _fk().Target.for_low(low, high, ft)


def _words(st, low, target):
    r = _rep(st).get("parts", {}).get(part_of(low)) or {}
    names = {}
    for j in r.get("joints") or []:
        if j.get("name"):
            names[int(j.get("part", 0))] = S.part_words(str(j["name"]))
    x0 = None
    if target.mirrored:
        import numpy as np
        x0 = float(target.to_low(np.array([[target.src.x0, 0.0, 0.0]]))[0][0])
    return _ft().Words(low, part_names=names, x0=x0, body=S.G.kind(low) == "body")


def _log(low, entry: dict) -> None:
    try:
        log = json.loads(low.get(LOG_PROP) or "[]")
    except ValueError:
        log = []
    entry = dict(entry, id=len(log) + 1)
    log.append(entry)
    low[LOG_PROP] = json.dumps(log, default=str)


def _log_pop(low, all_: bool = False) -> None:
    try:
        log = json.loads(low.get(LOG_PROP) or "[]")
    except ValueError:
        log = []
    log = [] if all_ else log[:-1]
    low[LOG_PROP] = json.dumps(log)


def fix_count(low) -> int:
    try:
        return len(json.loads(low.get(LOG_PROP) or "[]"))
    except ValueError:
        return 0


def clear_before() -> None:
    o = bpy.data.objects.get(BEFORE)
    if o is not None:
        me = o.data
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


def clear_lines() -> None:
    """Remove Follow crease's wire lines."""
    for name in (CREASE, CREASE_OTHER):
        o = bpy.data.objects.get(name)
        if o is not None:
            cu = o.data
            bpy.data.objects.remove(o)
            if cu is not None and cu.users == 0:
                bpy.data.curves.remove(cu)


def show_line(low, pieces, name: str):
    """A traced crease as a wire line in front of the new mesh (low space points; one piece per
    crease run - a stretch where the crease fades out between them is not drawn), not
    selectable: Follow crease shows it before anything changes."""
    o = bpy.data.objects.get(name)
    if o is not None:
        cu = o.data
        bpy.data.objects.remove(o)
        if cu is not None and cu.users == 0:
            bpy.data.curves.remove(cu)
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    for pts in pieces:
        sp = cu.splines.new("POLY")
        sp.points.add(max(0, len(pts) - 1))
        for q, p in zip(sp.points, pts):
            q.co = (float(p[0]), float(p[1]), float(p[2]), 1.0)
    o = bpy.data.objects.new(name, cu)
    o.matrix_world = low.matrix_world.copy()
    o.show_in_front = True
    o.hide_select = True
    o.color = CREASE_COLOURS.get(name, (1.0, 0.45, 0.0, 1.0))
    bpy.context.scene.collection.objects.link(o)
    return o


def clear(part: str | None = None) -> None:
    """Forget the panel's state (a new Step 4 run, Undo retopology, a file load)."""
    clear_before()
    clear_lines()
    if part is None:
        STATE.clear()
    else:
        STATE.pop(part, None)


def _frame(context) -> None:
    """Frame the selection in the 3D view (as Show the problem edges does); nothing headless."""
    for area in (context.screen.areas if context.screen else []):
        if area.type == "VIEW_3D":
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            try:
                with context.temp_override(area=area, region=region):
                    bpy.ops.view3d.view_selected()
            except RuntimeError:
                pass
            break


def _select_faces(low, faces) -> None:
    import bmesh
    bm = bmesh.from_edit_mesh(low.data)
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        f.select_set(False)
    bm.select_mode = {"FACE"}
    n = len(bm.faces)
    for i in faces:
        if 0 <= int(i) < n:
            bm.faces[int(i)].select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(low.data)


def _edit(context, low) -> None:
    if low.mode != "EDIT":
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        S.C().select_only(low)
        bpy.ops.object.mode_set(mode="EDIT")


def _find_job(low, target, words, part):
    """Find problems as the Step runner's job: its progress in the status row, the report kept."""
    gen = _ft().find_problems(low, target, words)
    try:
        while True:
            p = next(gen)
            S.STATUS["text"] = f"Looking for problems: {int(round(100 * float(p)))}%"
            yield 0.01
    except StopIteration as stop:
        S.STATUS["text"] = ""
        return {"part": part, "report": stop.value}


class FORGE_OT_fix(bpy.types.Operator):
    """Fix part of the new mesh (Step 4). One operator, the tool named by a hidden property:
    UNDO only (no Adjust Last Operation panel: it would run the tool again with other settings
    and repeat what undo does not track - the undo copies, the log)."""

    bl_idname = "forge.fix"
    bl_label = "Fix part of the new mesh"
    bl_options = {"UNDO"}
    tool: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    kept: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        return TIPS.get(props.tool, "")

    @classmethod
    def poll(cls, context):
        from .stages_late import job_running
        return not job_running()

    def execute(self, context):
        st = _st(context)
        low = the_low(context)
        if low is None:
            self.report({"ERROR"}, "Run Step 4 first: there is no new mesh to fix")
            return {"CANCELLED"}
        tool = self.tool
        if tool in NEEDS_SELECTION and low.mode != "EDIT":
            self.report({"ERROR"}, "Select faces, an edge line or points on the new mesh first")
            return {"CANCELLED"}
        try:
            getattr(self, "do_" + tool)(context, st, low)
        except Exception as exc:                                   # noqa: BLE001 - shown in the panel
            import traceback
            traceback.print_exc()
            st.error = f"{type(exc).__name__}: {exc}"
            self.report({"ERROR"}, st.error)
            return {"CANCELLED"}
        return {"FINISHED"}

    # -- the area
    def do_select(self, context, st, low):
        for p in S.parts():
            p.hide_set(True)
        low.hide_set(False)
        _edit(context, low)
        bpy.ops.mesh.select_mode(type="FACE")
        for area in (context.screen.areas if context.screen else []):
            if area.type == "VIEW_3D":
                area.spaces.active.overlay.show_wireframes = True
        state(part_of(low))["rows"] = ["Click faces, an edge line or points."]

    def do_find(self, context, st, low):
        from . import stages_late as L
        target = _target(st, low)
        words = _words(st, low, target)
        part = part_of(low)

        def done(st, res):
            s = state(res["part"])
            s["report"] = res["report"]
            s["index"] = -1
            s["rows"] = []
            ob = next((o for o in S.lows() if part_of(o) == res["part"]), None)
            if ob is not None and ob.mode == "EDIT" and res["report"].spots:
                _walk(bpy.context, ob, s, +1)
        L.run(st, FIND_JOB, lambda: _find_job(low, target, words, part), done)

    def do_next(self, context, st, low):
        self._walk(context, low, +1)

    def do_prev(self, context, st, low):
        self._walk(context, low, -1)

    def _walk(self, context, low, step):
        s = state(part_of(low))
        if not s.get("report") or not s["report"].spots:
            self.report({"INFO"}, "Press Find problems first")
            return
        _edit(context, low)
        bm_hash = _fk().bm_hash(_fk().edit_bmesh(low))
        if bm_hash != s["report"].fingerprint:
            s["rows"] = _fk().wrap("The mesh changed since Find problems: press it again.")
            return
        _walk(context, low, s, step)

    # -- the tools
    def do_auto(self, context, st, low):
        self._fix(context, st, low, "auto")

    def do_smooth(self, context, st, low):
        self._fix(context, st, low, "smooth")

    def do_snap(self, context, st, low):
        self._fix(context, st, low, "snap")

    def do_crease(self, context, st, low):
        """Follow crease, first press: the crease between the two selected points (or across the
        selected area) found on the original and shown as a wire line; nothing changes yet."""
        s = state(part_of(low))
        s["question"], s["advice"] = None, []
        clear_lines()
        target = _target(st, low)
        line, other, rows = S._mod("fixcrease").trace_selection(low, target)
        s["crease"] = {"line": line, "other": other, "rows": rows} if line is not None else None
        s["rows"] = [] if line is not None else rows
        if line is not None:
            show_line(low, line.pieces(), CREASE)
            if other is not None:
                show_line(low, other.pieces(), CREASE_OTHER)

    def do_crease_use(self, context, st, low):
        self._follow(context, st, low, "line")

    def do_crease_other(self, context, st, low):
        self._follow(context, st, low, "other")

    def _follow(self, context, st, low, which):
        fk = _fk()
        s = state(part_of(low))
        found = s.get("crease") or {}
        line = found.get(which)
        if line is None:
            s["rows"] = fk.wrap("Press Follow crease first.")
            return
        target = _target(st, low)
        words = _words(st, low, target)
        h0 = fk.bm_hash(fk.edit_bmesh(low))
        fk.make_base(low)
        both = bool(st.fix_both_sides) and target.mirrored
        res = S._mod("fixcrease").follow_fix(low, target, line, words=words, both_sides=both)
        s["crease"] = None
        clear_lines()
        self._rows(s, res, both, [])
        if any(r.ok for r in res):
            clear_before()
            _log(low, {"tool": "crease", "sides": [r.side for r in res], "where": [r.where for r in res],
                       "ok": [r.ok for r in res], "rows": s["rows"], "islands": [r.log for r in res],
                       "fp_before": h0, "fp_after": fk.bm_hash(fk.edit_bmesh(low)),
                       "before_faces": _changed_faces(res)})
            s["report"] = None
            s["index"] = -1

    @staticmethod
    def _rows(s, res, both, extra) -> None:
        """The result rows of a fix (per side with Both sides), and the painted-red advice once
        when a spot had thin triangles where full-red paint ends (design 7.4)."""
        fk = _fk()
        rows = []
        sides = [r for r in res if r.side]
        for r in res:
            head = f"{r.side.capitalize()}: " if both and len(sides) > 1 and r.side else ""
            rows += fk.wrap(head + r.rows[0]) + r.rows[1:] if r.rows else []
        s["rows"] = (rows + list(extra))[:6]
        s["advice"] = list(fk.RED_ADVICE) if any(getattr(r, "red", False) for r in res) else []

    def do_fix_kept(self, context, st, low):
        q = state(part_of(low)).get("question") or {}
        self._fix(context, st, low, q.get("tool", "auto"), kept="fix")

    def do_leave_kept(self, context, st, low):
        q = state(part_of(low)).get("question") or {}
        self._fix(context, st, low, q.get("tool", "auto"), kept="leave")

    def _fix(self, context, st, low, tool, kept=None):
        fk, ft = _fk(), _ft()
        s = state(part_of(low))
        s["question"] = None
        kept = kept or self.kept
        geo = fk.Geo(fk.edit_bmesh(low))
        ps = fk.patches(geo)
        if len(ps) == 1 and ps[0].refused == "nothing selected":
            s["rows"] = list(ps[0].rows)
            return
        n_kept = sum(p.left_out.get("kept", 0) for p in ps[:1])
        if tool != "auto" and n_kept and not kept:
            # (the manual tools ask once; Auto fix leaves kept faces alone and says so)
            s["question"] = {"tool": tool, "rows": fk.wrap(f"{n_kept} face{'s' if n_kept != 1 else ''} here "
                                                           f"{'are' if n_kept != 1 else 'is'} kept as "
                                                           f"{'they are' if n_kept != 1 else 'it is'}.")}
            return
        target = _target(st, low)
        words = _words(st, low, target)
        h0 = fk.bm_hash(fk.edit_bmesh(low))
        fk.make_base(low)
        both = bool(st.fix_both_sides) and target.mirrored
        s["crease"] = None
        clear_lines()
        res = ft.tool_fix(low, tool, target, words=words, both_sides=both, include_kept=kept == "fix")
        extra = []
        if tool == "auto" and n_kept and kept != "fix" and not all(r.rows == list(ps[0].rows) for r in res):
            extra = fk.wrap(f"{n_kept} kept face{'s' if n_kept != 1 else ''} left alone")
        self._rows(s, res, both, extra)
        rows = s["rows"]
        if any(r.ok for r in res):
            clear_before()
            h1 = fk.bm_hash(fk.edit_bmesh(low))
            _log(low, {"tool": tool, "sides": [r.side for r in res], "where": [r.where for r in res],
                       "ok": [r.ok for r in res], "rows": rows[:6], "islands": [r.log for r in res],
                       "fp_before": h0, "fp_after": h1, "before_faces": _changed_faces(res)})
            s["report"] = None                      # (Find problems' spots are of the mesh before)
            s["index"] = -1

    # -- keep, undo, show before
    def do_keep(self, context, st, low):
        import bmesh
        fk = _fk()
        bm = bmesh.from_edit_mesh(low.data)
        geo = fk.Geo(bm)
        sel, _pts = fk._selection_faces(geo)
        s = state(part_of(low))
        if not sel:
            s["rows"] = fk.wrap("Select an area first, or press Find problems.")
            return
        h0 = fk.bm_hash(bm)
        fk.make_base(low)
        fk.push_undo(low)                       # (before the record is added: undo puts it back as it was)
        bm = bmesh.from_edit_mesh(low.data)
        if bm.faces.layers.int.get(fk.KEEP_ATTR) is None:
            bm.faces.layers.int.new(fk.KEEP_ATTR)
            bmesh.update_edit_mesh(low.data)
            bm = bmesh.from_edit_mesh(low.data)
        bm.faces.ensure_lookup_table()
        lay = bm.faces.layers.int.get(fk.KEEP_ATTR)
        release = all(bm.faces[f][lay] for f in sel)
        for f in sel:
            bm.faces[f][lay] = 0 if release else 1
        bmesh.update_edit_mesh(low.data)
        geo = fk.Geo(bmesh.from_edit_mesh(low.data))
        kept = [f for f in range(len(geo.faces)) if geo.keep[f]]
        islands = fk._islands(geo, kept) if kept else []
        target = _target(st, low)
        words = _words(st, low, target)
        where = sorted({words.place(geo, isl) for isl in islands})
        s["kept_rows"] = fk.wrap(f"Kept by you: {len(islands)} area{'s' if len(islands) != 1 else ''}"
                                 + (f" ({', '.join(where[:2])})" if where else "")) if islands else []
        s["rows"] = fk.wrap(("Released" if release else "Kept as is") + f": {len(sel)} faces")
        _log(low, {"tool": "keep", "release": release, "faces": len(sel), "fp_before": h0,
                   "fp_after": fk.bm_hash(bmesh.from_edit_mesh(low.data))})

    def do_undo_last(self, context, st, low):
        fk = _fk()
        if low.mode != "EDIT":
            _edit(context, low)
        clear_before()
        s = state(part_of(low))
        if fk.undo_last(low):
            _log_pop(low)
            s["rows"] = ["The last fix is undone."]
        else:
            s["rows"] = ["There is no fix to undo."]
        s["report"], s["index"] = None, -1
        _recheck_after_undo(st)

    def do_undo_all(self, context, st, low):
        fk = _fk()
        if low.mode != "EDIT":
            _edit(context, low)
        clear_before()
        s = state(part_of(low))
        if fk.undo_all(low):
            _log_pop(low, all_=True)
            s["rows"] = ["Every fix is undone: as Step 4 left it."]
            s["kept_rows"] = []
        else:
            s["rows"] = ["There is no fix to undo."]
        s["report"], s["index"] = None, -1
        _recheck_after_undo(st)

    def do_show_before(self, context, st, low):
        if bpy.data.objects.get(BEFORE) is not None:
            clear_before()
            return
        s = state(part_of(low))
        fk = _fk()
        copies = fk._undo_meshes(fk.part_of(low))
        try:
            log = json.loads(low.get(LOG_PROP) or "[]")
        except ValueError:
            log = []
        if not copies or not log or not log[-1].get("before_faces"):
            s["rows"] = ["No fix to show yet."]
            return
        show_before(low, copies[-1], log[-1]["before_faces"])


def _changed_faces(res) -> list:
    out = []
    for r in res:
        out += list(r.log.get("patch_faces", []))
    return sorted(set(out))


def show_before(low, undo_me, faces) -> None:
    """The old patch faces (indices of the undo copy) as an object of their own: an orange wire,
    in front, not selectable."""
    clear_before()
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(undo_me)
    bm.faces.ensure_lookup_table()
    keep = set(int(f) for f in faces if 0 <= int(f) < len(bm.faces))
    drop = [f for f in bm.faces if f.index not in keep]
    if drop:
        bmesh.ops.delete(bm, geom=drop, context="FACES")
    me = bpy.data.meshes.new(BEFORE)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(BEFORE, me)
    o.matrix_world = low.matrix_world.copy()
    o.display_type = "WIRE"
    o.show_in_front = True
    o.hide_select = True
    o.color = (1.0, 0.45, 0.0, 1.0)
    bpy.context.scene.collection.objects.link(o)


def _walk(context, low, s, step) -> None:
    rep = s["report"]
    spots = rep.spots[:_ft().TOP]
    if not spots:
        return
    s["index"] = (s["index"] + step) % len(spots) if s["index"] >= 0 else (0 if step > 0 else len(spots) - 1)
    sp = spots[s["index"]]
    _select_faces(low, sp.faces)
    _frame(context)
    s["rows"] = _ft().spot_rows(sp, s["index"], len(spots))


# ----------------------------------------------------------------------------- Approve re-checks the mesh

DEFECT_KEYS = ("open_edges", "bad_edges", "loose", "stacked")


def shown(r: dict) -> dict:
    """A part's Step 4 report as its rows show it: the counts measured again since the director's
    edits (under 'now') over the run's own. The run's counts are never overwritten - they are
    what Approve measures every later edit against."""
    now = r.get("now")
    return dict(r, **now) if isinstance(now, dict) else r


def recheck(st) -> list:
    """Design 4.8: each new mesh with a fix logged, or whose fingerprint is not the one Step 4
    reported, is checked again (open and broken edges, loose points, faces lying on each other
    and doubled points, triangles). The counts go under the part's 'now', which the Step 4 rows
    show; Step 4's own counts stay as the run left them, so every press of Approve compares with
    the run, not with the last check. A mesh as Step 4 left it again (no fix, the run's
    fingerprint) drops 'now'. Returns the rows that block Approve (a count above the run's) - []
    when it may go on. Edit Mode is read through fixkit.sync."""
    dens, rescue = S._mod("density"), S._mod("rescue")
    rep = _rep(st)
    parts = rep.get("parts", {})
    rows = []
    changed = False
    for o in S.lows():
        part = part_of(o)
        r = parts.get(part)
        if r is None:
            continue
        if o.mode == "EDIT":
            _fk().sync(o)
        if not (fix_count(o) or (r.get("low_fp") and dens.low_fp(o.data) != r.get("low_fp"))):
            changed |= r.pop("now", None) is not None
            continue
        d = rescue.mesh_defects(o.data)
        stacked = int(rescue.stacked_faces(o.data).sum()) + int(rescue.doubled_points(o.data).sum())
        now = {"open_edges": int(d[0]), "bad_edges": int(d[1]), "loose": int(d[2]), "stacked": stacked,
               "tris_after": int(S.C().tri_count(o))}
        if r.get("now") != now:
            r["now"] = now
            changed = True
        grew = {k: now[k] - int(r.get(k, 0) or 0) for k in DEFECT_KEYS if now[k] > int(r.get(k, 0) or 0)}
        words = {"open_edges": "open edge", "bad_edges": "broken edge", "loose": "loose point",
                 "stacked": "doubled face or point"}
        for k, n in grew.items():
            rows += _fk().wrap(f"{part}: {n} {words[k]}{'s' if n != 1 else ''} since your edits.")
    if changed:
        st.retopo_rep = json.dumps(rep, default=str)
    return rows


def _recheck_after_undo(st) -> None:
    """After Undo last / Undo all: the counts are measured again, and a block shown since a
    refused Approve is redrawn from them (gone, with its error, once the mesh is clean)."""
    body = the_low(bpy.context)
    s = state(part_of(body)) if body is not None else {}
    old = " ".join(s.get("block") or [])
    rows = recheck(st)
    if old:
        s["block"] = rows
        if st.error == old:
            st.error = " ".join(rows)


# ----------------------------------------------------------------------------- the panel

def _btn(layout, tool, text, icon, enabled=True, kept=""):
    row = layout.row(align=True)
    row.enabled = enabled
    op = row.operator("forge.fix", text=text, icon=icon)
    op.tool = tool
    if kept:
        op.kept = kept
    return row


def draw(col, st, context) -> None:
    """The Step 4 box's 'Fix part of the new mesh' (design 11). Reads only what the operator and
    the report stored: no mesh is read here."""
    low = the_low(context)
    if low is None:
        return
    box = col.box()
    c = box.column(align=True)
    c.label(text="Fix part of the new mesh", icon="MODIFIER")
    in_edit = context.mode == "EDIT_MESH" and context.edit_object is low
    part = part_of(low)
    s = STATE.get(part) or {}
    r = c.row(align=True)
    r.operator("forge.fix", text="Select the area", icon="RESTRICT_SELECT_OFF").tool = "select"
    r.operator("forge.fix", text="Find problems", icon="VIEWZOOM").tool = "find"
    rep = s.get("report")
    if rep is not None:
        for line in rep.rows:                   # (at most 4, and the painted-red advice when it applies)
            c.label(text=line, icon="BLANK1")   # (indent by an empty icon: the row keeps its 44 characters)
        if rep.spots:
            r = c.row(align=True)
            r.enabled = in_edit
            r.operator("forge.fix", text="Previous", icon="TRIA_LEFT").tool = "prev"
            n = min(len(rep.spots), _ft().TOP)
            r.label(text=f"{s.get('index', -1) + 1} of {n}" if s.get("index", -1) >= 0 else f"{n} spots")
            r.operator("forge.fix", text="Next", icon="TRIA_RIGHT").tool = "next"
    if _mirrored(st, low):
        c.prop(st, "fix_both_sides", text="Both sides (this body is mirrored)")
    big = c.row(align=True)
    big.scale_y = 1.3
    big.enabled = in_edit
    big.operator("forge.fix", text="Auto fix selected", icon="SHADERFX").tool = "auto"
    c.label(text="Tools for the selected area:")
    r = c.row(align=True)
    r.enabled = in_edit
    r.operator("forge.fix", text="Smooth on surface", icon="MOD_SMOOTH").tool = "smooth"
    r.operator("forge.fix", text="Snap to original", icon="SNAP_ON").tool = "snap"
    r = c.row(align=True)
    r.enabled = in_edit
    r.operator("forge.fix", text="Follow crease", icon="IPO_EASE_IN_OUT").tool = "crease"
    found = s.get("crease")
    if found:
        for line in found.get("rows") or []:
            c.label(text=line, icon="BLANK1")   # (indent by an empty icon: the row keeps its 44 characters)
        r = c.row(align=True)
        r.enabled = in_edit
        r.operator("forge.fix", text="Use it", icon="CHECKMARK").tool = "crease_use"
        if found.get("other") is not None:
            r.operator("forge.fix", text="Use the other line", icon="FORWARD").tool = "crease_other"
    r = c.row(align=True)
    sub = r.row(align=True)
    sub.enabled = in_edit
    sub.operator("forge.fix", text="Keep as is", icon="LOCKED").tool = "keep"
    r.operator("forge.fix", text="Undo last fix", icon="LOOP_BACK").tool = "undo_last"
    q = s.get("question")
    if q:
        for line in q["rows"]:
            c.label(text=line, icon="QUESTION")
        r = c.row(align=True)
        _btn(r, "fix_kept", "Fix them too", "CHECKMARK")
        _btn(r, "leave_kept", "Leave them", "X")
    for line in s.get("rows") or []:
        c.label(text=line, icon="BLANK1")   # (indent by an empty icon: the row keeps its 44 characters)
    for line in s.get("advice") or []:
        c.label(text=line, icon="BLANK1")
    for line in s.get("block") or []:
        c.label(text=line, icon="ERROR")
    if s.get("block"):
        r = c.row(align=True)
        r.operator("forge.step", text="Show", icon="ZOOM_SELECTED").action = "retopo_show_defects"
        r.operator("forge.fix", text="Undo last fix", icon="LOOP_BACK").tool = "undo_last"
    n = fix_count(low)
    if n:
        r = c.row(align=True)
        r.operator("forge.fix", text="Show before", icon="HIDE_OFF", depress=bpy.data.objects.get(BEFORE) is not None
                   ).tool = "show_before"
        r.operator("forge.step", text="Compare with original", icon="MOD_MIRROR").action = "retopo_compare"
        r = c.row(align=True)
        r.label(text=f"Fixes: {n}")
        r.operator("forge.fix", text="Undo all fixes", icon="CANCEL").tool = "undo_all"
    for line in s.get("kept_rows") or []:
        c.label(text=line, icon="BLANK1")   # (indent by an empty icon: the row keeps its 44 characters)


def rows_for_test(st, context) -> list:
    """Every text row draw() shows (for the 44-character test), without a layout."""
    low = the_low(context)
    if low is None:
        return []
    s = STATE.get(part_of(low)) or {}
    out = ["Fix part of the new mesh", "Select the area", "Find problems", "Auto fix selected",
           "Tools for the selected area:", "Smooth on surface", "Snap to original", "Keep as is",
           "Undo last fix", "Show before", "Compare with original", "Undo all fixes",
           "Both sides (this body is mirrored)", "Fix them too", "Leave them", "Follow crease", "Use it",
           "Use the other line"]
    rep = s.get("report")
    if rep is not None:
        out += list(rep.rows)
    q = s.get("question")
    if q:
        out += q["rows"]
    found = s.get("crease")
    if found:
        out += list(found.get("rows") or [])
    out += list(s.get("rows") or [])
    out += list(s.get("advice") or [])
    out += list(s.get("block") or [])
    out += list(s.get("kept_rows") or [])
    return out


CLASSES = (FORGE_OT_fix,)
