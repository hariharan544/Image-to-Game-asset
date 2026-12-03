"""Hard-surface test bodies (forge_bpy.hardsurf): dense, AI-like meshes of machined shapes.

crate: a bevelled box with a recessed panel on its front, voxel-remeshed like a generated mesh
(the critique's hs_slivers body, kept small enough for a fast test). Its dense surface has flat
faces, rounded bevel strips, rounded corners and the recess's creases, which voxel remeshing
softens over about one voxel.
"""

import bmesh
import bpy


def _object(name: str, me):
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def crate(voxel: float = 0.012, size: float = 0.6, bevel: float = 0.05, recess: float = 0.04):
    """A box `size` across with every edge bevelled (3 rows, `bevel` x size wide) and a panel
    recessed into its front (-Y) face by `recess` x size, voxel-remeshed at `voxel` x size."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel * size, segments=3, affect="EDGES", profile=0.5)
    front = min(bm.faces, key=lambda f: (f.normal.y, -f.calc_area()))
    bmesh.ops.inset_region(bm, faces=[front], thickness=0.2 * size, depth=0.0)
    # the panel goes straight in: walls square to the face
    ext = bmesh.ops.extrude_face_region(bm, geom=[front])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=moved, vec=(0.0, recess * size, 0.0))
    bmesh.ops.delete(bm, geom=[front], context="FACES")
    me = bpy.data.meshes.new("crate_src")
    bm.to_mesh(me)
    bm.free()
    ob = _object("Crate", me)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode = "VOXEL"
    mod.voxel_size = voxel * size
    dg = bpy.context.evaluated_depsgraph_get()
    dense = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    ob.data = dense
    bpy.data.meshes.remove(me)
    dense.name = "crate"
    return ob
