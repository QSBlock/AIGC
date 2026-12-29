"""Blender-side 3D previz renderer (headless).

Usage:
    blender -b --factory-startup -P previz_render.py -- <shot.json> <out_dir>

Renders:
  out_dir/frames/whitebox_####.png   (Workbench clay render)
  out_dir/frames/depth_####.png      (exact View-Z depth, near white -> far black)
and writes meta.json + camera.json inside out_dir.
Post-processing (mp4/contact sheet) lives in previz_post.py.
"""

import json
import math
import sys
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector


def log(*args):
    print("[PREVIZ]", *args, flush=True)


def parse_args():
    argv = sys.argv
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(args) < 2:
        raise SystemExit(
            "usage: blender -b --factory-startup -P previz_render.py -- <shot.json> <out_dir>"
        )
    return Path(args[0]).resolve(), Path(args[1]).resolve()


def make_mat(name, rgb, roughness=0.8):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
    mat.diffuse_color = (rgb[0], rgb[1], rgb[2], 1.0)
    return mat


def shade_smooth(obj):
    for poly in obj.data.polygons:
        poly.use_smooth = True


def link_part(obj, root):
    obj.parent = root
    return obj


def add_ellipsoid(name, loc, radii, mat, root=None):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=24, ring_count=12, radius=1.0, location=loc
    )
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = radii
    obj.data.materials.append(mat)
    shade_smooth(obj)
    if root is not None:
        link_part(obj, root)
    return obj


def add_taper(name, loc, r_bottom, r_top, depth, mat, root=None, squash_y=1.0):
    bpy.ops.mesh.primitive_cone_add(
        vertices=24,
        radius1=r_bottom,
        radius2=r_top,
        depth=depth,
        location=loc,
    )
    obj = bpy.context.active_object
    obj.name = name
    if squash_y != 1.0:
        obj.scale = (1.0, squash_y, 1.0)
    obj.data.materials.append(mat)
    shade_smooth(obj)
    if root is not None:
        link_part(obj, root)
    return obj


def add_cylinder(name, loc, radius, height, mat, root=None):
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=24, radius=radius, depth=height, location=loc
    )
    obj = bpy.context.active_object
    obj.name = name
    obj.data.materials.append(mat)
    shade_smooth(obj)
    if root is not None:
        link_part(obj, root)
    return obj


def add_box(name, loc, size, mat, root=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    obj.data.materials.append(mat)
    if root is not None:
        link_part(obj, root)
    return obj


def build_mannequin(name, height_m, pos, facing_deg):
    """Primitive articulated-looking mannequin, 1.62 m at scale 1.

    Local forward = -Y. Feet rest on z=0.
    """
    s = height_m / 1.62
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 0.2
    bpy.context.scene.collection.objects.link(root)
    root.location = (pos[0], pos[1], pos[2])
    root.rotation_euler = (0.0, 0.0, math.radians(facing_deg))

    body = make_mat("mat_mannequin_body", (0.78, 0.80, 0.83))
    light = make_mat("mat_mannequin_light", (0.86, 0.88, 0.90))
    joint = make_mat("mat_mannequin_joint", (0.62, 0.65, 0.69))
    feet = make_mat("mat_mannequin_feet", (0.20, 0.22, 0.25))

    # torso
    add_taper(
        f"{name}_torso",
        (0.0, 0.0, 1.20 * s),
        0.125 * s,
        0.155 * s,
        0.36 * s,
        body,
        root,
        squash_y=0.62,
    )
    # pelvis / hips
    add_ellipsoid(
        f"{name}_hips", (0.0, 0.0, 0.94 * s), (0.16 * s, 0.11 * s, 0.10 * s), body, root
    )
    # neck + head
    add_cylinder(f"{name}_neck", (0.0, 0.0, 1.44 * s), 0.05 * s, 0.09 * s, body, root)
    add_ellipsoid(
        f"{name}_head", (0.0, 0.0, 1.51 * s), (0.085 * s, 0.095 * s, 0.11 * s), light, root
    )

    for side, sx in (("L", -1.0), ("R", 1.0)):
        x_leg = 0.085 * sx * s
        x_arm = 0.205 * sx * s
        # feet (front = -Y)
        add_ellipsoid(
            f"{name}_foot_{side}",
            (x_leg, -0.035 * s, 0.05 * s),
            (0.058 * s, 0.13 * s, 0.05 * s),
            feet,
            root,
        )
        # legs
        add_taper(
            f"{name}_shin_{side}",
            (x_leg, 0.0, 0.30 * s),
            0.050 * s,
            0.065 * s,
            0.40 * s,
            body,
            root,
        )
        add_taper(
            f"{name}_thigh_{side}",
            (x_leg, 0.0, 0.70 * s),
            0.065 * s,
            0.085 * s,
            0.40 * s,
            body,
            root,
        )
        add_ellipsoid(
            f"{name}_knee_{side}",
            (x_leg, 0.0, 0.50 * s),
            (0.062 * s, 0.062 * s, 0.062 * s),
            joint,
            root,
        )
        # arms
        add_ellipsoid(
            f"{name}_shoulder_{side}",
            (0.165 * sx * s, 0.0, 1.36 * s),
            (0.06 * s, 0.06 * s, 0.06 * s),
            joint,
            root,
        )
        add_cylinder(
            f"{name}_upperarm_{side}",
            (x_arm, 0.0, 1.21 * s),
            0.048 * s,
            0.30 * s,
            body,
            root,
        )
        add_ellipsoid(
            f"{name}_elbow_{side}",
            (x_arm, 0.0, 1.06 * s),
            (0.047 * s, 0.047 * s, 0.047 * s),
            joint,
            root,
        )
        add_cylinder(
            f"{name}_forearm_{side}",
            (x_arm, 0.0, 0.93 * s),
            0.040 * s,
            0.26 * s,
            body,
            root,
        )
        add_ellipsoid(
            f"{name}_hand_{side}",
            (x_arm, 0.0, 0.765 * s),
            (0.045 * s, 0.04 * s, 0.06 * s),
            light,
            root,
        )

    return root


def _uv_sphere_arrays(segments=24, rings=12):
    """Unit sphere as verts/faces (poles are single vertices)."""
    verts = [(0.0, 0.0, 1.0)]
    for r in range(1, rings):
        phi = math.pi * r / rings
        z = math.cos(phi)
        rad = math.sin(phi)
        for s in range(segments):
            th = 2.0 * math.pi * s / segments
            verts.append((rad * math.cos(th), rad * math.sin(th), z))
    verts.append((0.0, 0.0, -1.0))
    faces = []
    top_ring = 1
    for s in range(segments):
        a = top_ring + s
        b = top_ring + (s + 1) % segments
        faces.append((0, b, a))
    for r in range(rings - 2):
        r0 = 1 + r * segments
        r1 = r0 + segments
        for s in range(segments):
            a = r0 + s
            b = r0 + (s + 1) % segments
            c = r1 + s
            d = r1 + (s + 1) % segments
            faces.append((a, c, d, b))
    bottom = len(verts) - 1
    last_ring = 1 + (rings - 2) * segments
    for s in range(segments):
        a = last_ring + s
        b = last_ring + (s + 1) % segments
        faces.append((bottom, a, b))
    return verts, faces


def _new_rigged_mesh(name, verts, faces, mat, arm, bone_name, smooth=False):
    """Create a mesh whose vertices are in armature space and rigidly bound to one bone."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    if smooth:
        for poly in mesh.polygons:
            poly.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    mesh.materials.append(mat)
    group = obj.vertex_groups.new(name=bone_name)
    group.add(list(range(len(verts))), 1.0, "REPLACE")
    obj.parent = arm
    obj.parent_type = "OBJECT"
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.matrix_basis.identity()
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    mod.use_vertex_groups = True
    return obj


def _mocap_leaf_positions(arm, root_name):
    out = []
    stack = [root_name]
    while stack:
        name = stack.pop()
        kids = list(arm.data.bones[name].children)
        if not kids:
            out.append(arm.pose.bones[name].head.copy())
        else:
            stack.extend(k.name for k in kids)
    return out


def build_mocap_actor(name, bvh_path, pos, facing_deg, scale=1.0, hand_pose=None):
    """BVH actor (MHR/SAM3D rig): import motion, then skin rigid primitive segments.

    No weights, no automatic rigging: every limb segment is a box bound 1.0 to one
    bone; joints are spheres. Segment shapes are laid out in the frame-1 pose and
    inverse-deformed into the BVH rest space, so their cross-sections follow the
    anatomy while the bones drive all motion.

    Local forward = -Y, Z up (same as the procedural mannequin).
    """
    scene = bpy.context.scene
    bpy.ops.import_anim.bvh(
        filepath=str(bvh_path),
        target="ARMATURE",
        global_scale=float(scale),
        use_fps_scale=False,
        update_scene_fps=False,
        update_scene_duration=False,
        rotate_mode="NATIVE",
        axis_forward="-Z",
        axis_up="Y",
    )
    arm = bpy.context.active_object
    if arm is None or arm.type != "ARMATURE":
        raise RuntimeError("BVH import did not produce an armature")
    arm.name = f"{name}_armature"
    arm.data.name = f"{name}_data"
    arm.rotation_mode = "XYZ"
    arm.rotation_euler = (0.0, 0.0, math.radians(float(facing_deg)))
    arm.location = Vector(pos)

    scene.frame_set(1)
    pb = arm.pose.bones
    bone_names = {b.name for b in arm.data.bones}

    SEGMENTS = [
        # label, bone, joint_a, joint_b, width, depth, material key
        ("pelvis", "Hips", "Hips", "joint_035", 0.27, 0.18, "body"),
        ("neck", "joint_110", "joint_110", "joint_113", 0.085, 0.085, "body"),
        ("upperarm_R", "joint_039", "joint_039", "joint_040", 0.088, 0.088, "body"),
        ("forearm_R", "joint_040", "joint_040", "joint_041", 0.076, 0.076, "body"),
        ("upperarm_L", "joint_075", "joint_075", "joint_076", 0.088, 0.088, "body"),
        ("forearm_L", "joint_076", "joint_076", "joint_077", 0.076, 0.076, "body"),
        ("thigh_R", "joint_002", "joint_002", "joint_003", 0.15, 0.16, "body"),
        ("shin_R", "joint_003", "joint_003", "joint_004", 0.12, 0.13, "body"),
        ("foot_R", "joint_006", "joint_004", "joint_008", 0.095, 0.055, "feet"),
        ("thigh_L", "joint_018", "joint_018", "joint_019", 0.15, 0.16, "body"),
        ("shin_L", "joint_019", "joint_019", "joint_020", 0.12, 0.13, "body"),
        ("foot_L", "joint_022", "joint_020", "joint_024", 0.095, 0.055, "feet"),
    ]
    required = {"Hips"}
    for _, bone, ja, jb, _, _, _ in SEGMENTS:
        required.add(bone)
        if not ja.startswith("__"):
            required.add(ja)
        if not jb.startswith("__"):
            required.add(jb)
    missing = sorted(required - bone_names)
    if missing:
        raise ValueError(f"BVH rig is missing expected MHR joints: {missing}")

    def P(joint):
        return pb[joint].head.copy()

    deform = {}
    for b in arm.data.bones:
        deform[b.name] = pb[b.name].matrix @ b.matrix_local.inverted()

    body = make_mat(f"mat_{name}_body", (0.78, 0.80, 0.83))
    light = make_mat(f"mat_{name}_light", (0.88, 0.90, 0.92))
    joint_mat = make_mat(f"mat_{name}_joint", (0.55, 0.58, 0.62))
    feet = make_mat(f"mat_{name}_feet", (0.20, 0.22, 0.25))
    mats = {"body": body, "light": light, "feet": feet}

    tips = {
        "__HANDTIP_R__": sum(_mocap_leaf_positions(arm, "joint_042"), Vector()) / max(1, len(_mocap_leaf_positions(arm, "joint_042"))),
        "__HANDTIP_L__": sum(_mocap_leaf_positions(arm, "joint_078"), Vector()) / max(1, len(_mocap_leaf_positions(arm, "joint_078"))),
    }

    # torso: waist -> shoulder centre (instead of the short chest bone tail)
    shoulder_ctr = (P("joint_039") + P("joint_075")) * 0.5
    torso_p0 = P("joint_035")

    sphere_verts, sphere_faces = _uv_sphere_arrays()

    def add_box(label, bone, p0, p1, width, depth, mat, ax_hint=None):
        d = p1 - p0
        length = d.length
        if length < 1e-6:
            log("warn zero-length segment:", label)
            return None
        ay = d.normalized()
        if ax_hint is not None:
            hint = Vector(ax_hint)
            ax = hint - ay * hint.dot(ay)
            if ax.length < 1e-5:
                ax = None
            else:
                ax = ax.normalized()
        else:
            ax = None
        if ax is None:
            ref = Vector((1.0, 0.0, 0.0))
            if abs(ref.dot(ay)) > 0.95:
                ref = Vector((0.0, 0.0, 1.0))
            ax = (ref - ay * ref.dot(ay)).normalized()
        az = ax.cross(ay).normalized()
        center = (p0 + p1) * 0.5
        hx, hy, hz = width * 0.5, length * 0.5, depth * 0.5
        signs = [
            (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
            (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
        ]
        faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                 (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        inv = deform[bone].inverted()
        verts = []
        for sx, sy, sz in signs:
            p_pose = center + ax * (hx * sx) + ay * (hy * sy) + az * (hz * sz)
            verts.append(inv @ p_pose)
        return _new_rigged_mesh(f"{name}_{label}", verts, faces, mat, arm, bone)

    def add_ellipsoid(label, bone, center, radii, mat, ax=None, ay=None, az=None):
        if ax is None:
            ax = Vector((1.0, 0.0, 0.0))
        if ay is None:
            ay = Vector((0.0, 0.0, 1.0))
        if az is None:
            az = ax.cross(ay).normalized()
        inv = deform[bone].inverted()
        verts = []
        for c in sphere_verts:
            p_pose = center + ax * (c[0] * radii[0]) + ay * (c[1] * radii[1]) + az * (c[2] * radii[2])
            verts.append(inv @ p_pose)
        return _new_rigged_mesh(f"{name}_{label}", verts, sphere_faces, mat, arm, bone, smooth=True)

    def add_joint(label, bone, center, radius):
        return add_ellipsoid(label, bone, center, (radius, radius, radius), joint_mat)

    count = 0
    for label, bone, ja, jb, width, depth, mat_key in SEGMENTS:
        p0 = tips[ja] if ja.startswith("__") else P(ja)
        p1 = tips[jb] if jb.startswith("__") else P(jb)
        if add_box(label, bone, p0, p1, width, depth, mats[mat_key]) is not None:
            count += 1

    # torso box: waist -> shoulder centre, attached to mid-spine bone
    if add_box("torso", "joint_036", torso_p0, shoulder_ctr, 0.31, 0.20, body) is not None:
        count += 1

    # head: ellipsoid along the head bone
    head_a, head_b = P("joint_113"), P("joint_126")
    head_up = (head_b - head_a).normalized()
    head_x = Vector((1.0, 0.0, 0.0))
    head_x = (head_x - head_up * head_x.dot(head_up)).normalized()
    head_z = head_x.cross(head_up).normalized()
    add_ellipsoid("head", "joint_113", (head_a + head_b) * 0.5, (0.085, 0.105, 0.09), light, head_x, head_up, head_z)
    count += 1

    joints = [
        ("hip_R", "joint_002", P("joint_002"), 0.075),
        ("hip_L", "joint_018", P("joint_018"), 0.075),
        ("knee_R", "joint_003", P("joint_003"), 0.062),
        ("knee_L", "joint_019", P("joint_019"), 0.062),
        ("ankle_R", "joint_004", P("joint_004"), 0.05),
        ("ankle_L", "joint_020", P("joint_020"), 0.05),
        ("shoulder_R", "joint_039", P("joint_039"), 0.072),
        ("shoulder_L", "joint_075", P("joint_075"), 0.072),
        ("elbow_R", "joint_040", P("joint_040"), 0.052),
        ("elbow_L", "joint_076", P("joint_076"), 0.052),
        ("wrist_R", "joint_041", P("joint_041"), 0.038),
        ("wrist_L", "joint_077", P("joint_077"), 0.038),
        ("neckbase", "joint_110", P("joint_110"), 0.05),
    ]
    for label, bone, center, radius in joints:
        add_joint(label, bone, center, radius)
        count += 1

    # ---- hands: palm + per-finger phalanges driven by the MHR finger joints ----
    # MHR gives five finger chains per hand (thumb has one extra joint). Before this,
    # the whole hand was one large box, which hid the fingers and made Seedance
    # replace pointing gestures with an open palm.
    hand_report = []
    hand_data = {}
    for side, wrist_name, hand_name in (
        ("R", "joint_041", "joint_042"),
        ("L", "joint_077", "joint_078"),
    ):
        finger_roots = [b.name for b in arm.data.bones[hand_name].children]
        # Keep only roots that have at least one descendant finger joint.
        finger_roots = [n for n in finger_roots if arm.data.bones[n].children]
        if len(finger_roots) < 4:
            # Unknown rig: preserve the old single-block hand as a fallback.
            p0, p1 = P(wrist_name), sum(_mocap_leaf_positions(arm, hand_name), Vector()) / max(1, len(_mocap_leaf_positions(arm, hand_name)))
            if add_box(f"hand_{side}", hand_name, p0, p1, 0.072, 0.034, light) is not None:
                count += 1
            hand_report.append(f"{side}:fallback(no fingers)")
            continue

        wrist = P(wrist_name)
        root_pos = [P(n) for n in finger_roots]
        palm_top = sum(root_pos, Vector()) / len(root_pos)
        # Use the widest root pair as the cross-palm axis so the palm box is
        # broad across the knuckles rather than across the wrist.
        spread = Vector((1.0, 0.0, 0.0))
        best = -1.0
        for a in root_pos:
            for b in root_pos:
                dist = (a - b).length
                if dist > best:
                    best = dist
                    spread = a - b
        if add_box(f"palm_{side}", hand_name, wrist, palm_top, 0.070, 0.025, light, ax_hint=spread) is not None:
            count += 1

        finger_count = 0
        chains = []
        chain_objs_all = []
        for fi, root_name in enumerate(finger_roots):
            chain = [root_name]
            seen = {root_name}
            cur = root_name
            while True:
                kids = list(arm.data.bones[cur].children)
                if not kids:
                    break
                nxt = max(kids, key=lambda b: (b.head_local - arm.data.bones[cur].head_local).length).name
                if nxt in seen:
                    break
                seen.add(nxt)
                chain.append(nxt)
                cur = nxt
            chains.append(chain)
            chain_objs = []

            # One box per phalanx (parent joint -> child joint), bound to parent.
            for idx in range(len(chain) - 1):
                parent, child = chain[idx], chain[idx + 1]
                t = idx / max(1, len(chain) - 2)
                width = 0.019 - 0.006 * t
                obj = add_box(
                    f"finger_{side}_{fi}_{idx}",
                    parent,
                    P(parent),
                    P(child),
                    width,
                    width * 1.08,
                    light,
                )
                if obj is not None:
                    count += 1
                    finger_count += 1
                    chain_objs.append(obj)
                if idx > 0:
                    obj = add_joint(
                        f"finger_{side}_{fi}_j{idx}",
                        parent,
                        P(parent),
                        0.0095 - 0.002 * t,
                    )
                    count += 1
                    chain_objs.append(obj)

            leaf = chain[-1]
            tip = pb[leaf].tail.copy()
            obj = add_ellipsoid(
                f"finger_{side}_{fi}_tip",
                leaf,
                tip,
                (0.0105, 0.0105, 0.0105),
                light,
            )
            count += 1
            chain_objs.append(obj)
            chain_objs_all.append(chain_objs)
        hand_data[side] = {
            "hand_bone": hand_name,
            "wrist": wrist.copy(),
            "palm_top": palm_top.copy(),
            "spread": spread.copy(),
            "chains": chains,
            "chain_objs": chain_objs_all,
        }
        hand_report.append(f"{side}:{len(finger_roots)}f/{finger_count}seg")

    # ---- optional hand gesture override ----
    # SAM3D hand refinement is unreliable on small anime gloves: at the opening
    # beat it predicts several extended fingers even though the source clearly
    # points with a single index finger. For this shot we therefore blend the
    # tracked finger rotations toward a rigid "index point, other fingers curled"
    # pose, leaving short time windows open where the source opens the palm.
    if hand_pose and hand_data:
        scene.frame_set(1)
        index_chain = int(hand_pose.get("index_chain", 1))
        blend_s = max(0.02, float(hand_pose.get("blend_s", 0.18)))
        open_intervals = hand_pose.get("open_intervals", {}) or {}
        curl_angles = hand_pose.get("curl_angles_deg", [62, 88, 60, 42])
        thumb_angles = hand_pose.get("thumb_curl_angles_deg", [38, 58, 48, 28])
        target_bones = []
        targets = {}
        bone_side = {}
        open_windows = {}

        def _point_weight(t_s, intervals):
            w = 1.0
            for a, b in intervals:
                a, b = float(a), float(b)
                if a - blend_s < t_s < a:
                    w = min(w, (t_s - (a - blend_s)) / blend_s)
                elif a <= t_s <= b:
                    w = 0.0
                elif b < t_s < b + blend_s:
                    w = min(w, (t_s - b) / blend_s)
            return max(0.0, min(1.0, w))

        for side, info in hand_data.items():
            chains = info["chains"]
            if len(chains) <= index_chain:
                continue
            wrist = info["wrist"]
            palm_top = info["palm_top"]
            hand_axis = (palm_top - wrist).normalized()
            across = info["spread"]
            across = (across - hand_axis * across.dot(hand_axis)).normalized()
            normal = across.cross(hand_axis).normalized()
            # Thumb is chain 0 in MHR's root order; its root position tells us
            # which side of the knuckle plane is palmar.
            thumb_root = P(chains[0][0])
            palmar_side = 1.0 if (thumb_root - palm_top).dot(normal) >= 0 else -1.0
            bend_dir = across.cross(hand_axis)
            bend_sign = 1.0 if bend_dir.dot(normal) * palmar_side >= 0 else -1.0

            for fi, chain in enumerate(chains):
                for idx, bone_name in enumerate(chain):
                    target_bones.append(bone_name)
                    bone_side[bone_name] = side
                    if fi == index_chain:
                        targets[bone_name] = Quaternion((1.0, 0.0, 0.0, 0.0))
                    else:
                        angles = thumb_angles if fi == 0 else curl_angles
                        ang = math.radians(float(angles[min(idx, len(angles) - 1)])) * bend_sign
                        rest_q = arm.data.bones[bone_name].matrix_local.to_quaternion()
                        axis_local = rest_q.inverted() @ across
                        targets[bone_name] = Quaternion(axis_local, ang)
            open_windows[side] = open_intervals.get(side, [])

        n_frames = scene.frame_end
        raw = {}
        for f in range(1, n_frames + 1):
            scene.frame_set(f)
            raw[f] = {b: pb[b].matrix_basis.to_quaternion() for b in target_bones}
        for b in target_bones:
            pb[b].rotation_mode = "QUATERNION"
        prev_q = {}
        for f in range(1, n_frames + 1):
            t_s = (f - 1) / float(scene.render.fps)
            for bone_name in target_bones:
                side = bone_side[bone_name]
                w = _point_weight(t_s, open_windows.get(side, []))
                q = raw[f][bone_name].slerp(targets[bone_name], w)
                if bone_name in prev_q and prev_q[bone_name].dot(q) < 0.0:
                    q.negate()
                prev_q[bone_name] = q.copy()
                pb[bone_name].rotation_quaternion = q
                pb[bone_name].keyframe_insert(data_path="rotation_quaternion", frame=f)

        # In point mode the curled fingers still create a spiky second prong in
        # the silhouette; hide them so the hand reads unmistakably as one
        # extended index finger (they come back during open-palm windows).
        old_interp = bpy.context.preferences.edit.keyframe_new_interpolation_type
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "CONSTANT"
        for side, info in hand_data.items():
            hide_objs = []
            for fi, objs in enumerate(info.get("chain_objs", [])):
                if fi != index_chain:
                    hide_objs.extend(objs)
            if not hide_objs:
                continue
            intervals = open_windows.get(side, [])
            states = [
                _point_weight((f - 1) / float(scene.render.fps), intervals) > 0.5
                for f in range(1, n_frames + 1)
            ]
            for obj in hide_objs:
                prev = None
                for f, hidden in enumerate(states, start=1):
                    if prev is None or hidden != prev:
                        obj.hide_render = bool(hidden)
                        obj.keyframe_insert(data_path="hide_render", frame=f)
                        prev = hidden
        bpy.context.preferences.edit.keyframe_new_interpolation_type = old_interp
        log(
            "hand point override:",
            "windows=", open_windows,
            "index_chain=", index_chain,
            "target_bones=", len(target_bones),
        )

    log(
        f"mocap actor '{name}': {len(arm.data.bones)} bones, {count} rigid primitives, "
        f"hands={','.join(hand_report)}, bvh={bvh_path.name}"
    )
    return arm


def build_set(scene, spec, shot_dir=None):
    mocap_actors = []
    ground = spec.get("ground") or {}
    if ground:
        bpy.ops.mesh.primitive_plane_add(
            size=ground.get("size_m", 30.0), location=(0.0, 0.0, 0.0)
        )
        obj = bpy.context.active_object
        obj.name = "ground"
        obj.data.materials.append(
            make_mat("mat_ground", ground.get("color", [0.24, 0.26, 0.29]))
        )

    for item in spec.get("props", []):
        mat = make_mat(f"mat_{item['name']}", item.get("color", [0.35, 0.36, 0.38]))
        kind = item.get("type", "box")
        pos = item.get("pos", [0.0, 0.0, 0.0])
        if kind == "box":
            add_box(item["name"], pos, item.get("size", [1.0, 1.0, 1.0]), mat)
        elif kind == "cylinder":
            add_cylinder(
                item["name"],
                pos,
                item.get("radius", 0.5),
                item.get("height", 1.0),
                mat,
            )
        elif kind == "sphere":
            add_ellipsoid(
                item["name"],
                pos,
                item.get("radii", [0.5, 0.5, 0.5]),
                mat,
            )
        else:
            raise ValueError(f"unsupported prop type: {kind}")

    for actor in spec.get("actors", []):
        actor_type = actor.get("type", "mannequin")
        if actor_type == "mannequin":
            build_mannequin(
                actor.get("name", "actor"),
                float(actor.get("height_m", 1.62)),
                actor.get("pos", [0.0, 0.0, 0.0]),
                float(actor.get("facing_deg", 0.0)),
            )
        elif actor_type == "mocap":
            bvh = Path(actor["bvh"])
            if not bvh.is_absolute():
                bvh = (shot_dir or Path.cwd()) / bvh
            mocap_actors.append(
                build_mocap_actor(
                    actor.get("name", "actor"),
                    bvh.resolve(),
                    actor.get("pos", [0.0, 0.0, 0.0]),
                    float(actor.get("facing_deg", 0.0)),
                    float(actor.get("scale", 1.0)),
                    actor.get("hand_pose"),
                )
            )
        else:
            raise ValueError(f"unsupported actor type: {actor_type}")
    return mocap_actors


def ease_value(u, mode):
    if mode == "smoothstep":
        return u * u * (3.0 - 2.0 * u)
    return u


def camera_pose_at(spec_camera, u):
    orbit = spec_camera.get("orbit")
    if orbit is None:
        raise ValueError("camera.orbit is required in this version")
    e = ease_value(u, orbit.get("easing", "linear"))
    start = math.radians(float(orbit["start_deg"]))
    end = math.radians(float(orbit["end_deg"]))
    ang = start + (end - start) * e
    center = Vector(orbit["center"])
    radius = float(orbit["radius_m"])
    height = float(orbit["height_m"])
    pos = Vector(
        (
            center.x + radius * math.cos(ang),
            center.y + radius * math.sin(ang),
            height,
        )
    )
    target = Vector(spec_camera.get("target", center))
    return pos, target


def _sample_camera_motion(motion_keys, t):
    """Linear sample of [[t_s, dx_px, zoom], ...]."""
    if not motion_keys:
        return 0.0, 1.0
    if t <= float(motion_keys[0][0]):
        return float(motion_keys[0][1]), float(motion_keys[0][2])
    for k0, k1 in zip(motion_keys, motion_keys[1:]):
        if t <= float(k1[0]):
            span = max(1e-9, float(k1[0]) - float(k0[0]))
            f = (t - float(k0[0])) / span
            return (
                float(k0[1]) + (float(k1[1]) - float(k0[1])) * f,
                float(k0[2]) + (float(k1[2]) - float(k0[2])) * f,
            )
    return float(motion_keys[-1][1]), float(motion_keys[-1][2])


def setup_camera(scene, spec_camera, n_frames):
    cam_data = bpy.data.cameras.new("previz_camera")
    cam = bpy.data.objects.new("previz_camera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    base_lens = float(spec_camera.get("focal_mm", 35.0))
    cam_data.lens = base_lens
    cam_data.sensor_width = float(spec_camera.get("sensor_mm", 36.0))
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.clip_start = 0.05
    cam_data.clip_end = 200.0
    cam.rotation_mode = "QUATERNION"

    hfov = 2.0 * math.degrees(
        math.atan((cam_data.sensor_width * 0.5) / base_lens)
    )
    f_px = (scene.render.resolution_x * 0.5) / math.tan(math.radians(hfov * 0.5))
    motion_keys = spec_camera.get("camera_motion_keys") or []
    motion_ref_width = float(spec_camera.get("camera_motion_reference_width", scene.render.resolution_x))
    dx_scale = scene.render.resolution_x / max(1.0, motion_ref_width)

    keys = []
    positions = []
    base_quats = []
    yaws = []
    zooms = []
    prev_q = None
    for i in range(n_frames):
        u = i / (n_frames - 1) if n_frames > 1 else 0.0
        t_s = i / float(scene.render.fps)
        pos, target = camera_pose_at(spec_camera, u)
        direction = target - pos
        q_base = direction.to_track_quat("-Z", "Y")
        dx_px, zoom = _sample_camera_motion(motion_keys, t_s)
        dx_px *= dx_scale
        # positive dx_px = scene content moves right in frame -> camera yaws left (+Z)
        yaw = math.atan2(dx_px, f_px * zoom)
        q = Matrix.Rotation(yaw, 4, "Z").to_quaternion() @ q_base
        if prev_q is not None and prev_q.dot(q) < 0.0:
            q.negate()
        prev_q = q.copy()
        cam.location = pos
        cam.rotation_quaternion = q
        cam_data.lens = base_lens * zoom
        frame = i + 1
        cam.keyframe_insert(data_path="location", frame=frame)
        cam.keyframe_insert(data_path="rotation_quaternion", frame=frame)
        cam_data.keyframe_insert(data_path="lens", frame=frame)
        positions.append(pos.copy())
        base_quats.append(q_base.copy())
        yaws.append(yaw)
        zooms.append(zoom)
        keys.append(
            {
                "frame": frame,
                "t_s": t_s,
                "pos": [round(v, 5) for v in pos],
                "target": [round(v, 5) for v in target],
                "quat": [round(v, 6) for v in q],
                "lens_mm": round(cam_data.lens, 4),
                "yaw_deg": round(math.degrees(yaw), 4),
                "dx_px": round(dx_px, 2),
                "zoom": round(zoom, 4),
            }
        )

    cam_meta = {
        "camera_positions": positions,
        "base_quats": base_quats,
        "yaws": yaws,
        "zooms": zooms,
    }
    return cam, keys, hfov, cam_meta


def apply_camera_motion_compensation(mocap_actors, cam_meta, n_frames):
    """Move/rotate mocap actors with the camera so their image stays identical
    to the fixed-camera baseline, while the static stage/background shows the
    extracted camera pan/zoom.
    """
    if not mocap_actors or cam_meta is None:
        return
    yaws = cam_meta["yaws"]
    zooms = cam_meta["zooms"]
    if not any(abs(y) > 1e-7 or abs(z - 1.0) > 1e-7 for y, z in zip(yaws, zooms)):
        return

    scene = bpy.context.scene
    for arm in mocap_actors:
        base_world = arm.matrix_world.copy()
        base_rot = arm.rotation_euler.to_matrix().to_4x4()
        # Hips (armature-space) per frame; used as the reference point for zoom comp.
        p_locals = []
        for i in range(n_frames):
            scene.frame_set(i + 1)
            p_locals.append(arm.pose.bones["Hips"].head.copy())
        arm.rotation_mode = "QUATERNION"
        for i in range(n_frames):
            C = cam_meta["camera_positions"][i]
            R0 = cam_meta["base_quats"][i].to_matrix().to_4x4()
            Rcam = Matrix.Rotation(yaws[i], 4, "Z")
            D = Matrix.Diagonal((1.0, 1.0, zooms[i], 1.0))
            p_local = p_locals[i]
            p_base_world = base_world @ p_local
            rel = p_base_world - C
            p_target = C + (Rcam @ R0 @ D @ R0.inverted()) @ rel
            R_new = Rcam @ base_rot
            arm.location = p_target - R_new @ p_local
            arm.rotation_quaternion = R_new.to_quaternion()
            arm.keyframe_insert(data_path="location", frame=i + 1)
            arm.keyframe_insert(data_path="rotation_quaternion", frame=i + 1)
    scene.frame_set(1)


def configure_scene(scene, spec):
    res = spec.get("resolution", [1280, 720])
    scene.render.resolution_x = int(res[0])
    scene.render.resolution_y = int(res[1])
    scene.render.resolution_percentage = 100
    scene.render.fps = int(spec.get("fps", 24))
    scene.render.fps_base = 1.0
    n_frames = int(round(float(spec.get("duration_s", 3.0)) * scene.render.fps))
    scene.frame_start = 1
    scene.frame_end = n_frames
    scene.frame_current = 1
    scene.render.use_file_extension = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 50
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.film_transparent = False
    return n_frames


def configure_workbench(scene, spec):
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "MATERIAL"
    sh.background_type = "VIEWPORT"
    bg = spec.get("background", [0.055, 0.065, 0.09])
    sh.background_color = (bg[0], bg[1], bg[2])
    sh.show_shadows = True
    try:
        sh.shadow_intensity = 0.35
    except Exception as exc:
        log("warn shadow_intensity:", exc)
    sh.show_cavity = True
    try:
        sh.cavity_type = "BOTH"
    except Exception as exc:
        log("warn cavity_type:", exc)
    sh.show_specular_highlight = False
    sh.show_object_outline = False
    try:
        scene.display.render_aa = "8"
    except Exception as exc:
        log("warn render_aa:", exc)
    log(
        "workbench:",
        "light=", sh.light,
        "color_type=", sh.color_type,
        "background_type=", sh.background_type,
        "render_aa=", getattr(scene.display, "render_aa", "?"),
    )


def make_depth_material(near, far):
    mat = bpy.data.materials.new("previz_depth_override")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    cam_data = nt.nodes.new("ShaderNodeCameraData")
    remap = nt.nodes.new("ShaderNodeMapRange")
    remap.clamp = True
    remap.inputs["From Min"].default_value = float(near)
    remap.inputs["From Max"].default_value = float(far)
    remap.inputs["To Min"].default_value = 1.0
    remap.inputs["To Max"].default_value = 0.0
    em = nt.nodes.new("ShaderNodeEmission")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(cam_data.outputs["View Z Depth"], remap.inputs["Value"])
    nt.links.new(remap.outputs["Result"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def ensure_world(scene):
    world = bpy.data.worlds.new("previz_world")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        bg.inputs["Strength"].default_value = 0.0
    scene.world = world
    return world


def main():
    shot_path, out_dir = parse_args()
    spec = json.loads(shot_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(exist_ok=True)

    t_all0 = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    n_frames = configure_scene(scene, spec)
    ensure_world(scene)
    mocap_actors = build_set(scene, spec, shot_path.parent)
    cam, cam_keys, hfov, cam_meta = setup_camera(scene, spec["camera"], n_frames)
    apply_camera_motion_compensation(mocap_actors, cam_meta, n_frames)

    meta = {
        "shot": spec.get("name", shot_path.stem),
        "shot_json": str(shot_path),
        "blender_version": bpy.app.version_string,
        "fps": scene.render.fps,
        "frames": n_frames,
        "resolution": [scene.render.resolution_x, scene.render.resolution_y],
        "duration_s": n_frames / float(scene.render.fps),
        "camera": {
            "focal_mm": cam.data.lens,
            "sensor_mm": cam.data.sensor_width,
            "hfov_deg": round(hfov, 4),
        },
        "timings_s": {},
    }

    passes = spec.get("passes", {})

    # ---- whitebox pass (Workbench) ----
    if passes.get("whitebox", True):
        configure_workbench(scene, spec)
        scene.render.image_settings.color_mode = "RGB"
        scene.render.image_settings.color_depth = "8"
        scene.render.filepath = str(frames_dir / "whitebox_")
        t0 = time.perf_counter()
        bpy.ops.render.render(animation=True)
        meta["timings_s"]["whitebox"] = round(time.perf_counter() - t0, 2)
        log("whitebox frames done:", meta["timings_s"]["whitebox"], "s")

    # ---- depth pass (Cycles, 1 sample, emission override) ----
    depth_cfg = passes.get("depth") or {}
    if depth_cfg.get("enabled", False):
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = 1
        scene.cycles.use_denoising = False
        try:
            scene.cycles.max_bounces = 0
            scene.cycles.diffuse_bounces = 0
            scene.cycles.glossy_bounces = 0
            scene.cycles.transmission_bounces = 0
        except Exception as exc:
            log("warn cycles bounces:", exc)
        near = float(depth_cfg.get("near_m", 0.5))
        far = float(depth_cfg.get("far_m", 40.0))
        depth_mat = make_depth_material(near, far)
        layer = bpy.context.view_layer
        layer.material_override = depth_mat
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
        scene.render.image_settings.color_mode = "BW"
        scene.render.image_settings.color_depth = "8"
        scene.render.filepath = str(frames_dir / "depth_")
        t0 = time.perf_counter()
        bpy.ops.render.render(animation=True)
        layer.material_override = None
        meta["timings_s"]["depth"] = round(time.perf_counter() - t0, 2)
        meta["depth"] = {"near_m": near, "far_m": far, "near": "white", "far": "black"}
        log("depth frames done:", meta["timings_s"]["depth"], "s")

    # restore sensible state before saving
    configure_workbench(scene, spec)
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.frame_set(1)

    meta["timings_s"]["total"] = round(time.perf_counter() - t_all0, 2)
    (out_dir / "camera.json").write_text(
        json.dumps({"camera": meta["camera"], "keys": cam_keys}, indent=2),
        encoding="utf-8",
    )
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    if spec.get("save_blend", False):
        try:
            bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "scene.blend"))
            log("saved scene.blend")
        except Exception as exc:
            log("warn save_as_mainfile:", exc)

    log("DONE", json.dumps(meta["timings_s"]), "frames:", n_frames)


if __name__ == "__main__":
    main()
