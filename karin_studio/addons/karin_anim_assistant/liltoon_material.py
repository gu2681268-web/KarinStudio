# -*- coding: utf-8 -*-
"""lilToon-style Blender materials built from the pack's definition.json.

* The definition's lilToon parameters are the single source of truth.
* Toon shading is evaluated in an unlit node group (emission) so EEVEE cannot
  repaint it with scene lights / HDRI; colours are converted sRGB -> linear.
* Alpha modes are classified from the texture's alpha histogram.
* Outlines use inverted-hull Solidify shells with per-material colours.
"""
import math
import os

import bpy
from mathutils import Vector

GROUP_NAME = "KL_LilToon"
OUTLINE_PREFIX = "KL_Outline__"

_ALPHA_CACHE = {}


def srgb_to_linear(c):
    c = float(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lin4(col, default=(1.0, 1.0, 1.0, 1.0)):
    if not col:
        col = default
    vals = [float(v) for v in col]
    while len(vals) < 3:
        vals.append(1.0)
    return (srgb_to_linear(vals[0]), srgb_to_linear(vals[1]), srgb_to_linear(vals[2]),
            float(vals[3]) if len(vals) > 3 else 1.0)


def _setc(sock, col):
    sock.default_value = lin4(col)


def _setf(sock, val, default=0.0):
    try:
        sock.default_value = float(val)
    except (TypeError, ValueError):
        sock.default_value = float(default)


# --------------------------------------------------------------------------- alpha
def image_alpha_stats(img):
    """Return (mid_fraction, below_half_fraction) from an image's alpha buffer."""
    if img is None or img.size[0] == 0 or img.size[1] == 0:
        return None
    key = img.name + "|" + (img.filepath or "")
    if key in _ALPHA_CACHE:
        return _ALPHA_CACHE[key]
    try:
        import numpy as np
        w, h = int(img.size[0]), int(img.size[1])
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        a = buf[3::4]
        mid = float(np.mean((a > 0.01) & (a < 0.99)))
        below = float(np.mean(a < 0.5))
        out = (mid, below)
    except Exception as e:
        print("[liltoon] alpha stats fail", img.name, e)
        out = None
    _ALPHA_CACHE[key] = out
    return out


def classify_alpha(img):
    """0 = OPAQUE, 1 = CUTOUT, 2 = BLENDED."""
    st = image_alpha_stats(img)
    if st is None:
        return 0
    mid, below = st
    if mid > 0.05 and below > 0.01:
        return 2
    if mid <= 0.05 and below > 0.002:
        return 1
    return 0


def alpha_mode_name(mode):
    return {0: "OPAQUE", 1: "CUTOUT", 2: "BLENDED"}.get(int(mode), "OPAQUE")


# --------------------------------------------------------------------------- light
def character_axes(arm, roles):
    """World-space (forward, left, up) from the rest armature."""
    up = Vector((0.0, 0.0, 1.0))

    def wpos(role):
        bn = roles.get(role)
        if not bn:
            return None
        b = arm.data.bones.get(bn)
        if b is None:
            return None
        return arm.matrix_world @ b.head_local

    la = wpos("left_upper_arm")
    ra = wpos("right_upper_arm")
    if la is not None and ra is not None:
        left = la - ra
        left.z = 0.0
        if left.length > 1e-6:
            left.normalize()
            fwd = left.cross(up)
            fwd.normalize()
            return fwd, left, up
    return Vector((0.0, -1.0, 0.0)), Vector((1.0, 0.0, 0.0)), up


def light_direction(arm, roles, environment):
    """Unit vector pointing toward the key light (character-relative yaw/pitch)."""
    env = environment or {}
    yaw = math.radians(float(env.get("light_yaw", -35.0)))
    pitch = math.radians(float(env.get("light_pitch", 35.0)))
    fwd, left, up = character_axes(arm, roles)
    d = (fwd * (math.cos(pitch) * math.cos(yaw)) +
         left * (math.cos(pitch) * math.sin(yaw)) +
         up * math.sin(pitch))
    if d.length < 1e-6:
        return Vector((0.0, 0.0, 1.0))
    return d.normalized()


# --------------------------------------------------------------------------- node helpers
def _math(nt, op, a=None, b=None, c=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    for i, v in enumerate((a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = float(v)
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _vdot(nt, a, b):
    n = nt.nodes.new("ShaderNodeVectorMath")
    n.operation = "DOT_PRODUCT"
    for i, v in enumerate((a, b)):
        if isinstance(v, (tuple, list, Vector)):
            n.inputs[i].default_value = tuple(v)
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[1]


def _mixc(nt, fac, a, b, blend="MIX"):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.blend_type = blend
    for idx, val in ((0, fac), (6, a), (7, b)):
        if isinstance(val, (int, float)):
            n.inputs[idx].default_value = float(val)
        elif isinstance(val, (tuple, list)):
            vals = [float(x) for x in val]
            while len(vals) < 4:
                vals.append(1.0)
            n.inputs[idx].default_value = tuple(vals[:4])
        else:
            nt.links.new(val, n.inputs[idx])
    return n.outputs[2]


def _scale_color(nt, col, scalar):
    comb = nt.nodes.new("ShaderNodeCombineColor")
    for nm in ("Red", "Green", "Blue"):
        nt.links.new(scalar, comb.inputs[nm])
    return _mixc(nt, 1.0, col, comb.outputs[0], "MULTIPLY")


def _band(nt, raw, border, blur):
    half = _math(nt, "MULTIPLY", blur, 0.5)
    bmin = _math(nt, "SUBTRACT", border, half)
    bmax = _math(nt, "ADD", border, half)
    denom = _math(nt, "MAXIMUM", _math(nt, "SUBTRACT", bmax, bmin), 0.0001)
    return _math(nt, "DIVIDE", _math(nt, "SUBTRACT", raw, bmin), denom, clamp=True)


# --------------------------------------------------------------------------- node group
def ensure_toon_group():
    ng = bpy.data.node_groups.get(GROUP_NAME)
    if ng is not None:
        return ng
    ng = bpy.data.node_groups.new(GROUP_NAME, "ShaderNodeTree")

    def add_in(name, stype, default=None):
        s = ng.interface.new_socket(name=name, in_out="INPUT", socket_type=stype)
        if default is not None:
            s.default_value = default
        return s

    add_in("Texture Color", "NodeSocketColor", (1.0, 1.0, 1.0, 1.0))
    add_in("Texture Alpha", "NodeSocketFloat", 1.0)
    add_in("Base Color", "NodeSocketColor", (1.0, 1.0, 1.0, 1.0))
    add_in("Use Texture", "NodeSocketFloat", 1.0)
    add_in("Shadow Color", "NodeSocketColor", (1.0, 1.0, 1.0, 1.0))
    add_in("Shadow Strength", "NodeSocketFloat", 1.0)
    add_in("Shadow Border", "NodeSocketFloat", 0.5)
    add_in("Shadow Blur", "NodeSocketFloat", 0.1)
    add_in("Shadow2 Color", "NodeSocketColor", (1.0, 1.0, 1.0, 1.0))
    add_in("Shadow2 Border", "NodeSocketFloat", 0.5)
    add_in("Shadow2 Blur", "NodeSocketFloat", 0.1)
    add_in("Shadow2 Alpha", "NodeSocketFloat", 0.0)
    add_in("Rim Color", "NodeSocketColor", (1.0, 1.0, 1.0, 1.0))
    add_in("Rim Strength", "NodeSocketFloat", 0.0)
    add_in("Rim Border", "NodeSocketFloat", 0.5)
    add_in("Rim Blur", "NodeSocketFloat", 0.1)
    add_in("Rim Fresnel Power", "NodeSocketFloat", 3.0)
    add_in("Rim Shadow Mask", "NodeSocketFloat", 0.0)
    add_in("Light Dir", "NodeSocketVector", (0.0, 0.0, 1.0))
    add_in("Cutoff", "NodeSocketFloat", 0.5)
    add_in("Alpha Mode", "NodeSocketFloat", 0.0)
    ng.interface.new_socket(name="Shader", in_out="OUTPUT", socket_type="NodeSocketShader")

    N = ng.nodes
    I = lambda name: ng.nodes["Group Input"].outputs[name]
    gi = N.new("NodeGroupInput")
    go = N.new("NodeGroupOutput")
    geo = N.new("ShaderNodeNewGeometry")
    I = lambda name: gi.outputs[name]

    # base = mix(white, tex, use_tex) * base_color
    tex_factor = _mixc(ng, I("Use Texture"), (1.0, 1.0, 1.0, 1.0), I("Texture Color"))
    base = _mixc(ng, 1.0, I("Base Color"), tex_factor, "MULTIPLY")

    # diffuse band
    raw = _math(ng, "MAXIMUM", _vdot(ng, geo.outputs["Normal"], I("Light Dir")), 0.0)
    raw = _math(ng, "MINIMUM", raw, 1.0)
    b1 = _band(ng, raw, I("Shadow Border"), I("Shadow Blur"))
    band = _math(ng, "ADD", 1.0,
                 _math(ng, "MULTIPLY", _math(ng, "SUBTRACT", b1, 1.0),
                       _math(ng, "MINIMUM", _math(ng, "MAXIMUM", I("Shadow Strength"), 0.0), 1.0)))

    shade = _mixc(ng, b1, I("Shadow Color"), (1.0, 1.0, 1.0, 1.0))
    b2 = _band(ng, raw, I("Shadow2 Border"), I("Shadow2 Blur"))
    f2 = _math(ng, "MULTIPLY", _math(ng, "MINIMUM", _math(ng, "MAXIMUM", I("Shadow2 Alpha"), 0.0), 1.0),
               _math(ng, "SUBTRACT", 1.0, b2))
    shade = _mixc(ng, f2, shade, I("Shadow2 Color"))
    shadowed = _mixc(ng, band, shade, (1.0, 1.0, 1.0, 1.0))
    lit = _mixc(ng, 1.0, base, shadowed, "MULTIPLY")

    # rim: (1 - |N.V|)^power banded by border/blur, masked by shadow band
    cosv = _math(ng, "ABSOLUTE", _vdot(ng, geo.outputs["Normal"], geo.outputs["Incoming"]))
    cosv = _math(ng, "MINIMUM", cosv, 1.0)
    om = _math(ng, "MAXIMUM", _math(ng, "SUBTRACT", 1.0, cosv), 0.0)
    rim_pow = _math(ng, "MAXIMUM", I("Rim Fresnel Power"), 0.1)
    rf = _math(ng, "POWER", om, rim_pow)
    r_band = _band(ng, rf, I("Rim Border"), I("Rim Blur"))
    mask = _math(ng, "MINIMUM", _math(ng, "MAXIMUM", I("Rim Shadow Mask"), 0.0), 1.0)
    r_masked = _math(ng, "MULTIPLY", r_band,
                     _math(ng, "SUBTRACT", 1.0, _math(ng, "MULTIPLY", mask, _math(ng, "SUBTRACT", 1.0, band))))
    rim_scaled = _math(ng, "MULTIPLY", r_masked,
                       _math(ng, "MAXIMUM", I("Rim Strength"), 0.0))
    rim_add = _scale_color(ng, I("Rim Color"), rim_scaled)
    total = _mixc(ng, 1.0, lit, rim_add, "ADD")

    # alpha factor (0 opaque, 1 cutout, 2 blended)
    mode = I("Alpha Mode")
    alpha = I("Texture Alpha")
    m1 = _math(ng, "GREATER_THAN", mode, 0.5)
    m2 = _math(ng, "GREATER_THAN", mode, 1.5)
    a_cut = _math(ng, "GREATER_THAN", alpha, I("Cutoff"))
    fac12 = _math(ng, "ADD", a_cut,
                  _math(ng, "MULTIPLY", _math(ng, "SUBTRACT", alpha, a_cut), m2))
    fac = _math(ng, "ADD", 1.0,
                _math(ng, "MULTIPLY", _math(ng, "SUBTRACT", fac12, 1.0), m1))

    em = N.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    ng.links.new(total, em.inputs["Color"])
    tr = N.new("ShaderNodeBsdfTransparent")
    mx = N.new("ShaderNodeMixShader")
    ng.links.new(fac, mx.inputs[0])
    ng.links.new(tr.outputs[0], mx.inputs[1])
    ng.links.new(em.outputs[0], mx.inputs[2])
    ng.links.new(mx.outputs[0], go.inputs["Shader"])
    return ng


# --------------------------------------------------------------------------- material
def _resolve_texture(pdir, pack_dir, rel_tex):
    """Prefer the exported copy under <project>/export/textures, else the pack file."""
    if not rel_tex:
        return "", ""
    fn = os.path.basename(rel_tex.replace("\\", "/"))
    exported = os.path.join(pdir, "export", "textures", fn)
    source = os.path.normpath(os.path.join(pack_dir, rel_tex.replace("/", os.sep)))
    if os.path.exists(exported):
        return exported, fn
    if os.path.exists(source):
        return source, fn
    return "", fn


def build_toon_material(mat, mat_def, img, tex_rel, light_dir):
    """Replace mat's nodes with the KL_LilToon node group instance."""
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (620, 0)
    mode = classify_alpha(img) if img is not None else 0

    grp = nt.nodes.new("ShaderNodeGroup")
    grp.node_tree = ensure_toon_group()
    grp.name = "KL_LilToon"
    grp.label = "lilToon · definition"
    grp.location = (-80, 0)
    gi = grp.inputs

    if img is not None:
        tn = nt.nodes.new("ShaderNodeTexImage")
        tn.name = "ProjectTexture"
        tn.label = tex_rel or img.name
        tn.image = img
        tn.location = (-560, 80)
        try:
            tn.interpolation = "Linear"
            tn.extension = "REPEAT"
        except Exception:
            pass
        nt.links.new(tn.outputs["Color"], gi["Texture Color"])
        nt.links.new(tn.outputs["Alpha"], gi["Texture Alpha"])
        _setf(gi["Use Texture"], 1.0)
        img.colorspace_settings.name = "sRGB"
    else:
        _setf(gi["Use Texture"], 0.0)

    _setc(gi["Base Color"], mat_def.get("color", (1, 1, 1, 1)))
    _setc(gi["Shadow Color"], mat_def.get("shadow_color", (1, 1, 1, 1)))
    _setf(gi["Shadow Strength"], mat_def.get("shadow_strength", 1.0), 1.0)
    _setf(gi["Shadow Border"], mat_def.get("shadow_border", 0.5), 0.5)
    _setf(gi["Shadow Blur"], mat_def.get("shadow_blur", 0.1), 0.1)
    s2 = mat_def.get("shadow2_color", (1, 1, 1, 1))
    _setc(gi["Shadow2 Color"], s2)
    _setf(gi["Shadow2 Border"], mat_def.get("shadow2_border", 0.5), 0.5)
    _setf(gi["Shadow2 Blur"], mat_def.get("shadow2_blur", 0.1), 0.1)
    s2a = mat_def.get("shadow2_alpha", None)
    if s2a is None and isinstance(s2, (list, tuple)) and len(s2) > 3:
        s2a = s2[3]
    _setf(gi["Shadow2 Alpha"], s2a if s2a is not None else 0.0)
    _setc(gi["Rim Color"], mat_def.get("rim_color", (1, 1, 1, 1)))
    _setf(gi["Rim Strength"], mat_def.get("rim_strength", 0.0))
    _setf(gi["Rim Border"], mat_def.get("rim_border", 0.5), 0.5)
    _setf(gi["Rim Blur"], mat_def.get("rim_blur", 0.1), 0.1)
    _setf(gi["Rim Fresnel Power"], mat_def.get("rim_fresnel_power", 3.0), 3.0)
    _setf(gi["Rim Shadow Mask"], mat_def.get("rim_shadow_mask", 0.0))
    _setf(gi["Cutoff"], 0.5)
    _setf(gi["Alpha Mode"], float(mode))
    gi["Light Dir"].default_value = (float(light_dir.x), float(light_dir.y), float(light_dir.z))

    nt.links.new(grp.outputs["Shader"], out.inputs["Surface"])
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED" if mode == 2 else "DITHERED"
    try:
        mat.use_backface_culling = False
    except Exception:
        pass
    base = lin4(mat_def.get("color", (1, 1, 1, 1)))
    mat.diffuse_color = (base[0], base[1], base[2], 1.0 if mode == 0 else 0.65)
    mat["kl_liltoon"] = 1
    mat["kl_alpha_mode"] = int(mode)
    mat["kl_texture"] = tex_rel or ""
    mat["kl_texture_file"] = os.path.basename(tex_rel.replace("\\", "/")) if tex_rel else ""
    print("[liltoon]", mat.name, "alpha=", alpha_mode_name(mode), "tex=", tex_rel)
    return mode


# --------------------------------------------------------------------------- outlines
def outline_world_width(mat_def):
    w = float(mat_def.get("lil_outline_width", 0.0) or 0.0)
    if w <= 0.0:
        return 0.0
    fix = min(1.0, max(0.0, float(mat_def.get("lil_outline_fix_width", 0.0) or 0.0)))
    # lilToon width is authored in metres; the runtime scales by 0.01.
    return w * 0.01 * (1.0 - 0.2 * fix)


def outline_material(src_mat, mat_def, light_dir):
    name = OUTLINE_PREFIX + src_mat.name
    om = bpy.data.materials.get(name)
    if om is None:
        om = bpy.data.materials.new(name)
    om.use_nodes = True
    nt = om.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (460, 0)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-660, 0)
    lv = nt.nodes.new("ShaderNodeCombineXYZ")
    lv.location = (-660, -200)
    lv.inputs[0].default_value = float(light_dir.x)
    lv.inputs[1].default_value = float(light_dir.y)
    lv.inputs[2].default_value = float(light_dir.z)
    raw = _math(nt, "MINIMUM", _math(nt, "MAXIMUM", _vdot(nt, geo.outputs["Normal"], lv.outputs[0]), 0.0), 1.0)
    ls = float(mat_def.get("lil_outline_lit_scale", 1.0) or 0.0)
    lo = float(mat_def.get("lil_outline_lit_offset", 0.0) or 0.0)
    la = float(mat_def.get("lil_outline_lit_alpha", 0.0) or 0.0)
    if float(mat_def.get("lil_outline_enable_lighting", 1.0) or 0.0) < 0.5:
        la = 0.0
    lit = _math(nt, "ADD", _math(nt, "MULTIPLY", raw, ls), lo)
    lit = _math(nt, "MULTIPLY",
                _math(nt, "MAXIMUM", _math(nt, "MINIMUM", lit, 1.0), 0.0), la)
    oc = mat_def.get("lil_outline_color") or mat_def.get("outline_color") or (0.1, 0.1, 0.1, 1.0)
    lc = mat_def.get("lil_outline_lit_color") or oc
    col = _mixc(nt, lit, lin4(oc), lin4(lc), "MIX")
    em = nt.nodes.new("ShaderNodeEmission")
    em.location = (200, 0)
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(col, em.inputs["Color"])
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    try:
        om.use_backface_culling = True
        om.use_backface_culling_shadow = True
    except Exception:
        pass
    if hasattr(om, "surface_render_method"):
        om.surface_render_method = "DITHERED"
    om["kl_outline"] = 1
    om["kl_outline_width"] = outline_world_width(mat_def)
    om.diffuse_color = lin4(oc)
    return om


def _world_scale(obj):
    s = obj.matrix_world.to_scale()
    return max(1e-6, (abs(s.x) + abs(s.y) + abs(s.z)) / 3.0)


def apply_outlines(scene, mat_defs, light_dir):
    """Add a Solidify inverted-hull outline (+ material) to visible character meshes."""
    defs = {m.name: d for m, d in mat_defs.items()}
    count = 0
    skipped_mixed = []
    for obj in list(scene.objects):
        if obj.type != "MESH":
            continue
        if obj.hide_render or obj.hide_viewport:
            continue
        if obj.name.startswith("WGT_") or obj.name.startswith("Icosphere") or obj.name.endswith("_cloth"):
            continue
        for mod in list(obj.modifiers):
            if mod.name == "KL_Outline":
                obj.modifiers.remove(mod)
        mesh = obj.data
        used = sorted({int(p.material_index) for p in mesh.polygons})
        if not used:
            continue
        best = None
        widths = {}
        for si in used:
            if si >= len(obj.material_slots):
                continue
            m = obj.material_slots[si].material
            if m is None or m.name not in defs:
                continue
            w = outline_world_width(defs[m.name])
            widths[m.name] = w
            if w > 1e-5 and (best is None or w > best[1]):
                best = (si, w, m)
        if best is None:
            continue
        if len(used) > 1 and len({round(w, 5) for w in widths.values()}) > 1:
            skipped_mixed.append(obj.name)
        si, w_world, mat = best
        d = defs[mat.name]
        om = outline_material(mat, d, light_dir)
        names = [mm.name if mm else "" for mm in obj.material_slots]
        if om.name not in names:
            mesh.materials.append(om)
        om_idx = len(obj.material_slots) - 1
        thickness_local = w_world / _world_scale(obj)
        mod = obj.modifiers.new(name="KL_Outline", type="SOLIDIFY")
        mod.thickness = thickness_local
        mod.offset = 1.0
        mod.use_flip_normals = True
        # Even offset divides by cos(angle) at creased vertices -> metre-scale spikes on
        # grafted meshes; plain normal offset keeps the hull within a few millimetres.
        mod.use_even_offset = False
        mod.use_rim = True
        mod.material_offset = om_idx - si
        try:
            mod.material_offset_rim = om_idx - si
            mod.solidify_mode = "EXTRUDE"
            mod.use_quality_normals = True
        except Exception:
            pass
        count += 1
    if skipped_mixed:
        print("[liltoon] mixed-width meshes use widest outline:", skipped_mixed)
    return count
