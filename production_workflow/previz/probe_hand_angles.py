import bpy
import math
from mathutils import Vector

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
scene = bpy.context.scene
pb = arm.pose.bones

for frame in (1, 31, 61, 121, 181, 241, 301, 361, 421):
    scene.frame_set(frame)
    print("FRAME", frame)
    for side, hand_name in (("R", "joint_042"), ("L", "joint_078")):
        roots = [b.name for b in arm.data.bones[hand_name].children]
        for fi, root in enumerate(roots):
            chain = [root]
            cur = root
            while arm.data.bones[cur].children:
                cur = arm.data.bones[cur].children[0].name
                chain.append(cur)
            segs = []
            for a, b in zip(chain[:-1], chain[1:]):
                segs.append((pb[b].head - pb[a].head).normalized())
            bends = []
            for a, b in zip(segs[:-1], segs[1:]):
                bends.append(round(math.degrees(a.angle(b)), 1))
            # angle of chain root->tip to the hand-root->wrist direction
            palm = (pb[hand_name].head - (pb["joint_041"] if side == "R" else pb["joint_077"]).head)
            tip_dir = (pb[chain[-1]].head - pb[root].head)
            if palm.length > 1e-6 and tip_dir.length > 1e-6:
                spread = round(math.degrees(palm.angle(tip_dir)), 1)
            else:
                spread = -1.0
            print(f"  {side}{fi}", chain, "bends", bends, "palm-tip", spread)
