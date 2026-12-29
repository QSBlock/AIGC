import bpy
from mathutils import Vector

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
bpy.context.scene.frame_set(1)
pb = arm.pose.bones

for root in ("joint_042", "joint_078"):
    print("HAND", root, "head", tuple(round(v, 4) for v in pb[root].head),
          "tail", tuple(round(v, 4) for v in pb[root].tail))
    roots = [b.name for b in arm.data.bones[root].children]
    print("  fingers", roots)
    for fr in roots:
        chain = [fr]
        cur = fr
        while arm.data.bones[cur].children:
            cur = arm.data.bones[cur].children[0].name
            chain.append(cur)
        print("   chain", chain)
        for j in chain:
            kids = [k.name for k in arm.data.bones[j].children]
            h = pb[j].head
            t = pb[j].tail
            print("     ", j, "children", kids,
                  "head", tuple(round(v, 4) for v in h),
                  "tail", tuple(round(v, 4) for v in t),
                  "len", round((t - h).length, 4))
