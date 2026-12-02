"""Caelum Modkit - reimport properties for Blender (4.2 or newer).

Run it before exporting a model or scene for the Modkit (File > Export > glTF 2.0): Scripting workspace > New text >
paste > Run Script. It reads how each material is set up in Blender and writes the custom properties the Modkit's
import reads, so a scene that already looks right in Blender (transparency, glow, full-bright parts, vertex colours,
scrolling or flipbook textures) looks the same in Episode III. Running it again is safe. Material custom properties
change, and collision objects get a flag material (below); nodes, images and mesh shapes stay as they are.

Export settings: the scene's glTF export dialog is set to start with Include > Custom Properties, Data > Mesh >
Attributes and Data > Mesh > Vertex Color: Active (stored as Blender's Remember Export Settings on the scene). Vertex
Color "Active" matters for baked light: the default, "Material", only finds a colour attribute feeding a Base Color, so
an unlit (Emission) vertex-coloured material, as the Material Fix Script builds for most stock scene parts, would
export white vertex colours. Meshes whose colour attribute no material uses, or whose material reads a colour attribute
other than the active render one, are listed in the notes.

Collision: every mesh object whose name starts with "collision_" and has no "Collision flags 0x…" material yet gets
the flag material that fits it best (the import reads a face's flags from its material name). Stock collision uses
0x0101 for walkable floors (8,253 faces, nearly all facing up) and 0x0120 for walls (9,202 faces, nearly all steep);
the rarer flags belong to particular scenes and are left to the author. So: an object with no height (perfectly flat)
is floor 0x0101; otherwise its face area is weighed, faces pointing down left out: mostly facing up (normal Z at least
0.7, the import's own floor slope) is floor, mostly steeper is wall 0x0120, and an object with plenty of both is split
face by face. Objects that already have a flag material keep it.

What it writes on each material:
- caelum_render: blend (opaque, cut out where the texture is transparent / alpha / additive glow / multiply),
  blend_src and blend_dst (the GameCube blend factors), lit (shaded by the scene lights, else full brightness),
  vertex_colors (the colour comes from the mesh's colour attribute) and colour (a constant tint, RGBA 0-1);
- texture animation, from drivers or keyframes on the nodes in front of the image (sampled at the game's 30 frames
  per second): caelum_uv_scroll = [U, V] repeats per second (a Mapping node whose Location moves steadily);
  caelum_flipbook_grid = [columns, rows] with caelum_flipbook_frames, caelum_flipbook_uvs and
  caelum_flipbook_durations (a Mapping node that steps through the cells of a sprite sheet); or
  caelum_flipbook_textures (Mix nodes switching between the file's stock textures).

How the shader is read:
- Emission or Background: full brightness (unlit); Emission added to Transparent BSDF: additive glow, its
  strength from the alpha when it is linked to it;
- Principled, Diffuse or another BSDF: lit; a Principled BSDF that only glows (black base, emission on) is unlit;
- Mix Shader of Transparent BSDF and a surface: transparency from the mix factor; a hard threshold (Math Greater
  Than, Less Than, Round, Compare) is a cut-out, as is texture alpha that is only fully clear or solid when the
  Render Method is Dithered; Blended render method, a constant alpha or soft texture alpha is alpha blending;
- Transparent BSDF alone, coloured: multiply (darkens what is behind it).
Materials exported by the Modkit that the Material Fix Script has not rebuilt keep their properties (their nodes are
still the importer's defaults, not their look); run the fix script first to edit their look here.
"""
import math
import re
import bpy

GAME_FPS = 30          # the game steps texture animation once per game frame (scene_replacement.GAME_FPS)
SAMPLES = GAME_FPS * 120   # game frames sampled for a material with drivers or keyframes (two minutes)
ANIMATION_KEYS = ("caelum_uv_scroll", "caelum_uv_scroll_conflict", "caelum_flipbook_grid", "caelum_flipbook_frames",
                  "caelum_flipbook_uvs", "caelum_flipbook_fps", "caelum_flipbook_durations", "caelum_flipbook_textures")
GX = ("zero", "one", "colour", "inverse colour", "source alpha", "inverse source alpha", "destination alpha",
      "inverse destination alpha")
NOTES = []


class Unsupported(Exception):
    pass


def props(holder, key):
    value = holder.get(key) if holder is not None else None
    if value is None:
        return None
    return value.to_dict() if hasattr(value, "to_dict") else (list(value) if hasattr(value, "__len__") and not isinstance(value, str) else value)


def link_into(tree, socket):
    return next((l for l in tree.links if l.to_socket == socket and not l.is_muted), None) if socket.is_linked else None


def upstream(tree, socket):
    """Every node feeding `socket`."""
    seen, stack = [], [socket]
    while stack:
        link = link_into(tree, stack.pop())
        if link is None or link.from_node in seen:
            continue
        seen.append(link.from_node)
        stack += [i for i in link.from_node.inputs if i.is_linked]
    return seen


# ---- animated values: drivers and keyframes on the node tree ----

def action_curves(data):
    """The F-curves of an animation data's action (Blender 4.4+ slotted actions included)."""
    action = getattr(data, "action", None)
    if action is None:
        return []
    try:
        return list(action.fcurves)
    except AttributeError:
        pass
    try:
        from bpy_extras import anim_utils
        bag = anim_utils.action_get_channelbag_for_slot(action, data.action_slot)
        return list(bag.fcurves) if bag is not None else []
    except Exception:
        return []


class Clock:
    """Values of a node tree's sockets at a given (fractional) scene frame, from its drivers and keyframes."""
    NAMES = {name: getattr(math, name) for name in ("floor", "ceil", "trunc", "sin", "cos", "tan", "asin", "acos", "atan",
                                                     "atan2", "exp", "log", "sqrt", "pow", "fmod", "radians", "degrees", "pi")}
    NAMES.update(min=min, max=max, abs=abs, round=round, int=int, float=float, fabs=math.fabs)

    def __init__(self, tree):
        self.tree = tree
        data = tree.animation_data
        self.drivers = {(c.data_path, c.array_index): c for c in (data.drivers if data else [])}
        self.keys = {(c.data_path, c.array_index): c for c in action_curves(data)} if data else {}
        self.animated = bool(self.drivers or self.keys)

    def driver_value(self, curve, frame):
        driver = curve.driver
        values = {}
        for variable in driver.variables:
            target = variable.targets[0]
            if variable.type == "SINGLE_PROP" and target.id is not None:
                if target.data_path in ("frame_current", "frame_float") and isinstance(target.id, bpy.types.Scene):
                    values[variable.name] = frame
                    continue
                try:
                    value = target.id.path_resolve(target.data_path)
                except Exception:
                    raise Unsupported(f"driver variable {variable.name} reads {target.data_path!r}")
                values[variable.name] = float(value)
            elif variable.type == "CONTEXT_PROP":
                raise Unsupported(f"driver variable {variable.name} reads the context")
            else:
                raise Unsupported(f"driver variable {variable.name} is a {variable.type.lower()} variable")
        if driver.type == "SCRIPTED":
            names = dict(self.NAMES, frame=frame, **values)
            try:
                value = float(eval(driver.expression, {"__builtins__": {}}, names))
            except Exception as error:
                raise Unsupported(f"driver expression {driver.expression!r}: {error}")
        elif not values:
            value = 0.0
        elif driver.type == "AVERAGE":
            value = sum(values.values()) / len(values)
        elif driver.type == "SUM":
            value = sum(values.values())
        elif driver.type == "MIN":
            value = min(values.values())
        else:
            value = max(values.values())
        if len(curve.keyframe_points) or len(curve.modifiers):
            value = curve.evaluate(value)
        return value

    def value(self, path, index, current, frame):
        curve = self.drivers.get((path, index))
        if curve is not None and not curve.mute:
            return self.driver_value(curve, frame)
        curve = self.keys.get((path, index))
        if curve is not None and not curve.mute:
            return curve.evaluate(frame)
        return current

    def socket_default(self, socket, frame):
        node = socket.node
        group = "inputs" if not socket.is_output else "outputs"
        sockets = getattr(node, group)
        number = next(i for i, s in enumerate(sockets) if s == socket)
        path = 'nodes["%s"].%s[%d].default_value' % (node.name.replace('"', '\\"'), group, number)
        value = socket.default_value
        if hasattr(value, "__len__"):
            return [self.value(path, i, float(v), frame) for i, v in enumerate(value)]
        return self.value(path, 0, float(value), frame)


def as_vector(value):
    return list(value) + [0.0] * (3 - len(value)) if isinstance(value, list) else [float(value)] * 3


def as_float(value):
    return sum(value[:3]) / 3 if isinstance(value, list) else float(value)


MATH = {
    "ADD": lambda a, b, c: a + b, "SUBTRACT": lambda a, b, c: a - b, "MULTIPLY": lambda a, b, c: a * b,
    "DIVIDE": lambda a, b, c: a / b if b else 0.0, "MULTIPLY_ADD": lambda a, b, c: a * b + c,
    "POWER": lambda a, b, c: a ** b if a > 0 or float(b).is_integer() else 0.0,
    "MINIMUM": lambda a, b, c: min(a, b), "MAXIMUM": lambda a, b, c: max(a, b),
    "LESS_THAN": lambda a, b, c: float(a < b), "GREATER_THAN": lambda a, b, c: float(a > b),
    "COMPARE": lambda a, b, c: float(abs(a - b) <= max(c, 1e-5)), "SIGN": lambda a, b, c: float((a > 0) - (a < 0)),
    "ROUND": lambda a, b, c: math.floor(a + 0.5), "FLOOR": lambda a, b, c: math.floor(a), "CEIL": lambda a, b, c: math.ceil(a),
    "TRUNC": lambda a, b, c: float(math.trunc(a)), "MODULO": lambda a, b, c: math.fmod(a, b) if b else 0.0,
    "FLOORED_MODULO": lambda a, b, c: a - b * math.floor(a / b) if b else 0.0, "ABSOLUTE": lambda a, b, c: abs(a),
    "SNAP": lambda a, b, c: math.floor(a / b) * b if b else 0.0, "SINE": lambda a, b, c: math.sin(a),
    "COSINE": lambda a, b, c: math.cos(a), "SQRT": lambda a, b, c: math.sqrt(a) if a > 0 else 0.0,
    # the texture's wrap (repeat / mirror / fraction): the game's sampler does it, so it is no part of the motion
    "WRAP": lambda a, b, c: a, "PINGPONG": lambda a, b, c: a, "FRACT": lambda a, b, c: a,
}
VECTOR_MATH = {
    "ADD": lambda a, b, s: [x + y for x, y in zip(a, b)], "SUBTRACT": lambda a, b, s: [x - y for x, y in zip(a, b)],
    "MULTIPLY": lambda a, b, s: [x * y for x, y in zip(a, b)],
    "DIVIDE": lambda a, b, s: [x / y if y else 0.0 for x, y in zip(a, b)], "SCALE": lambda a, b, s: [x * s for x in a],
    "FLOOR": lambda a, b, s: [math.floor(x) for x in a],
    "MULTIPLY_ADD": None, "WRAP": lambda a, b, s: a, "FRACTION": lambda a, b, s: a, "MODULO": lambda a, b, s: a,
}


class Evaluator:
    """Evaluates the coordinate and factor sockets in front of an image at a frame, with the UV source set to `uv`."""

    def __init__(self, tree, clock):
        self.tree, self.clock = tree, clock

    def input(self, socket, frame, uv):
        link = link_into(self.tree, socket)
        if link is not None:
            return self.output(link.from_socket, frame, uv)
        if socket.type in ("VALUE", "INT", "VECTOR", "RGBA", "BOOLEAN"):
            return self.clock.socket_default(socket, frame)
        raise Unsupported(f"{socket.node.name}: {socket.name} cannot be evaluated")

    def output(self, socket, frame, uv):
        node = socket.node
        kind = node.type
        if kind in ("UVMAP", "TEX_COORD", "ATTRIBUTE"):
            return list(uv)
        if kind == "REROUTE":
            return self.input(node.inputs[0], frame, uv)
        if kind == "VALUE":
            return self.clock.socket_default(node.outputs[0], frame)
        if kind == "MATH":
            a, b, c = (as_float(self.input(node.inputs[i], frame, uv)) if i < len(node.inputs) and node.inputs[i].enabled else 0.0
                       for i in range(3))
            if node.operation not in MATH:
                raise Unsupported(f"{node.name}: Math {node.operation.title()}")
            value = MATH[node.operation](a, b, c)
            return min(max(value, 0.0), 1.0) if node.use_clamp else value
        if kind == "VECT_MATH":
            a = as_vector(self.input(node.inputs[0], frame, uv))
            b = as_vector(self.input(node.inputs[1], frame, uv)) if node.inputs[1].enabled else [0.0] * 3
            scale = as_float(self.input(node.inputs["Scale"], frame, uv)) if node.inputs["Scale"].enabled else 1.0
            if node.operation == "MULTIPLY_ADD":
                c = as_vector(self.input(node.inputs[2], frame, uv))
                return [x * y + z for x, y, z in zip(a, b, c)]
            if VECTOR_MATH.get(node.operation) is None:
                raise Unsupported(f"{node.name}: Vector Math {node.operation.title()}")
            return VECTOR_MATH[node.operation](a, b, scale)
        if kind == "COMBXYZ":
            return [as_float(self.input(node.inputs[i], frame, uv)) for i in range(3)]
        if kind == "SEPXYZ":
            return as_vector(self.input(node.inputs[0], frame, uv))["XYZ".index(socket.name)]
        if kind == "MAPPING":
            vector = as_vector(self.input(node.inputs["Vector"], frame, uv))
            location = as_vector(self.input(node.inputs["Location"], frame, uv)) if node.inputs["Location"].enabled else [0.0] * 3
            rotation = as_vector(self.input(node.inputs["Rotation"], frame, uv))
            scale = as_vector(self.input(node.inputs["Scale"], frame, uv))
            if any(abs(r) > 1e-6 for r in rotation):
                raise Unsupported(f"{node.name}: a rotated Mapping node")
            if node.vector_type == "POINT":
                return [v * s + l for v, s, l in zip(vector, scale, location)]
            if node.vector_type == "TEXTURE":
                return [(v - l) / s if s else 0.0 for v, s, l in zip(vector, scale, location)]
            return [v * s for v, s in zip(vector, scale)]
        if kind == "MAP_RANGE" and node.data_type == "FLOAT" and node.interpolation_type == "LINEAR":
            value, a, b, c, d = (as_float(self.input(node.inputs[i], frame, uv)) for i in range(5))
            out = c + (value - a) * (d - c) / (b - a) if b != a else c
            return min(max(out, min(c, d)), max(c, d)) if node.clamp else out
        if kind == "CLAMP":
            value, low, high = (as_float(self.input(node.inputs[i], frame, uv)) for i in range(3))
            return min(max(value, low), high)
        raise Unsupported(f"{node.name}: {node.bl_label} node in front of the image")


# ---- the shader ----

def surface_link(tree):
    outputs = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL"]
    output = next((n for n in outputs if n.is_active_output), outputs[0] if outputs else None)
    return link_into(tree, output.inputs["Surface"]) if output is not None else None


def colour_input(node):
    for name in ("Base Color", "Color", "Emission Color"):
        if name in node.inputs:
            return node.inputs[name]
    return None


def is_black(socket):
    return not socket.is_linked and max(socket.default_value[:3]) <= 1e-4


def glows_only(node):
    """A Principled BSDF that only emits: black base colour, emission strength above zero."""
    strength = node.inputs.get("Emission Strength")
    emission = node.inputs.get("Emission Color") or node.inputs.get("Emission")
    if strength is None or emission is None or (not strength.is_linked and strength.default_value <= 0):
        return False
    return is_black(node.inputs["Base Color"]) and not is_black(emission)


def read_shader(tree, node, info):
    """Fills info (blend, lit, colour socket, alpha socket, strength from alpha) from the shader node `node`."""
    kind = node.type
    if kind == "MIX_SHADER":
        a, b = (link_into(tree, node.inputs[i]) for i in (1, 2))
        a, b = (l.from_node if l else None for l in (a, b))
        factor = node.inputs[0]
        if not factor.is_linked and factor.default_value in (0.0, 1.0):   # only one of the two is drawn
            shown = a if factor.default_value == 0.0 else b
            if shown is not None:
                read_shader(tree, shown, info)
            return
        if a is not None and a.type == "BSDF_TRANSPARENT" and b is not None:
            info["alpha"] = ("factor", factor);read_shader(tree, b, info)
        elif b is not None and b.type == "BSDF_TRANSPARENT" and a is not None:
            info["alpha"] = ("inverse factor", factor);read_shader(tree, a, info)
        else:
            info["notes"].append("a Mix Shader of two surfaces (only the second one is used)")
            if b is not None or a is not None:
                read_shader(tree, b or a, info)
        return
    if kind == "ADD_SHADER":
        a, b = (link_into(tree, node.inputs[i]) for i in (0, 1))
        a, b = (l.from_node if l else None for l in (a, b))
        parts = [n for n in (a, b) if n is not None]
        emission = next((n for n in parts if n.type in ("EMISSION", "BACKGROUND")), None)
        if emission is not None:
            info["blend"] = "additive";info["lit"] = False;info["colour"] = emission.inputs["Color"]
            strength = emission.inputs["Strength"]
            info["source_alpha"] = strength.is_linked
            if strength.is_linked:
                info["alpha"] = ("strength", strength)
            if len(parts) == 2 and not any(n.type == "BSDF_TRANSPARENT" for n in parts):
                info["notes"].append("an Add Shader of a surface and a glow (drawn as additive glow)")
            return
        info["notes"].append("an Add Shader without Emission (the first shader is used)")
        if parts:
            read_shader(tree, parts[0], info)
        return
    if kind in ("EMISSION", "BACKGROUND"):
        info["lit"] = False;info["colour"] = node.inputs["Color"]
        return
    if kind == "BSDF_TRANSPARENT":
        if info.get("alpha") is None and node.inputs["Color"].is_linked:
            info["blend"] = "multiply";info["lit"] = False;info["colour"] = node.inputs["Color"]
            if not any(n.type == "BSDF_PRINCIPLED" for n in info["tree"].nodes):
                info["notes"].append("Blender's glTF export leaves out a Transparent BSDF's texture: mix it (Mix Shader, "
                                     "factor 0) with a Principled BSDF using the same colour, as the Material Fix Script does")
        else:
            info["blend"] = "alpha";info["constant_alpha"] = 0.0
        return
    if kind == "BSDF_PRINCIPLED":
        if glows_only(node):
            info["lit"] = False;info["colour"] = node.inputs.get("Emission Color") or node.inputs.get("Emission")
        else:
            info["lit"] = True;info["colour"] = node.inputs["Base Color"]
            strength = node.inputs.get("Emission Strength")
            if strength is not None and (strength.is_linked or strength.default_value > 0) and not is_black(node.inputs.get("Emission Color") or node.inputs.get("Emission")):
                info["notes"].append("a lit surface that also glows (the glow is not drawn by the game)")
        alpha = node.inputs.get("Alpha")
        if alpha is not None and info.get("alpha") is None:
            if alpha.is_linked:
                info["alpha"] = ("factor", alpha)
            elif alpha.default_value < 1:
                info["constant_alpha"] = alpha.default_value
        return
    if kind.startswith("BSDF_") or kind in ("SUBSURFACE_SCATTERING", "EEVEE_SPECULAR"):
        info["lit"] = True;info["colour"] = colour_input(node)
        return
    info["notes"].append(f"a {node.bl_label} shader (read as lit)")
    info["lit"] = True;info["colour"] = colour_input(node)


THRESHOLDS = {"GREATER_THAN", "LESS_THAN", "ROUND", "COMPARE", "FLOOR", "CEIL", "SIGN", "TRUNC"}


def hard_threshold(tree, socket):
    """True when the alpha passes through a step (cut-out): a thresholding Math node or a Constant colour ramp."""
    for node in upstream(tree, socket):
        if node.type == "MATH" and node.operation in THRESHOLDS:
            return True
        if node.type == "VALTORGB" and node.color_ramp.interpolation == "CONSTANT":
            return True
        if node.type == "TEX_IMAGE":
            break
    return False


def binary_alpha(image):
    """True when the image's alpha is only fully clear or fully solid (a cut-out texture)."""
    try:
        import numpy
        pixels = numpy.empty(len(image.pixels), dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        alpha = pixels[3::4]
        return bool(numpy.all((alpha <= 1 / 255) | (alpha >= 254 / 255)))
    except Exception:
        return False


def constant_tint(tree, socket):
    """The constant colour multiplied into `socket` (RGB nodes, unlinked colours of Multiply mixes, an unlinked
    socket's own value); None when it is white."""
    if socket is None:
        return None
    tint = [1.0, 1.0, 1.0]
    if not socket.is_linked:
        value = socket.default_value
        tint = [float(v) for v in value[:3]] if hasattr(value, "__len__") else [float(value)] * 3
    for node in upstream(tree, socket):
        colour = None
        if node.type == "RGB":
            colour = node.outputs[0].default_value
        elif node.type == "MIX" and getattr(node, "data_type", "") == "RGBA" and node.blend_type == "MULTIPLY":
            for i in (6, 7):
                if not node.inputs[i].is_linked:
                    colour = node.inputs[i].default_value
        elif node.type == "MIX_RGB" and node.blend_type == "MULTIPLY":
            for i in (1, 2):
                if not node.inputs[i].is_linked:
                    colour = node.inputs[i].default_value
        if colour is not None:
            tint = [t * float(c) for t, c in zip(tint, colour[:3])]
    return None if all(abs(t - 1) < 1e-4 for t in tint) else tint


def constant_alpha_factor(tree, socket):
    """A constant multiplied into the alpha (Math Multiply with an unlinked number)."""
    factor = 1.0
    for node in upstream(tree, socket):
        if node.type == "MATH" and node.operation == "MULTIPLY":
            for i in (0, 1):
                if not node.inputs[i].is_linked:
                    factor *= node.inputs[i].default_value
    return factor


def read_render(material, tree, notes):
    """The caelum_render properties of the material's shader."""
    link = surface_link(tree)
    if link is None:
        notes.append("no shader is connected to the Material Output")
        return {"blend": "opaque", "lit": True, "vertex_colors": False}
    info = {"blend": None, "lit": True, "colour": None, "alpha": None, "notes": notes, "tree": tree}
    read_shader(tree, link.from_node, info)
    blend = info["blend"]
    alpha_socket = info["alpha"][1] if info.get("alpha") else None
    method = getattr(material, "surface_render_method", None)
    legacy = getattr(material, "blend_method", None)
    blended = method == "BLENDED" or (method is None and legacy == "BLEND")
    if blend is None:
        if alpha_socket is not None:
            if hard_threshold(tree, alpha_socket):
                blend = "opaque"
            elif blended:
                blend = "alpha"
            else:
                images = [n.image for n in upstream(tree, alpha_socket) if n.type == "TEX_IMAGE" and n.image is not None]
                blend = "opaque" if images and all(binary_alpha(i) for i in images) else "alpha"
        elif info.get("constant_alpha", 1.0) < 1.0:
            blend = "alpha"
        else:
            blend = "opaque"
    out = {"blend": blend, "lit": bool(info["lit"])}
    src, dst = {"opaque": (4, 5), "alpha": (4, 5), "multiply": (0, 2)}.get(blend, (4 if info.get("source_alpha") else 1, 1))
    out["blend_src"], out["blend_dst"] = GX[src], GX[dst]
    sockets = [s for s in (info["colour"], alpha_socket) if s is not None]
    found = [n for s in sockets for n in upstream(tree, s)]
    out["vertex_colors"] = any(n.type == "VERTEX_COLOR" or (n.type == "ATTRIBUTE" and n.attribute_type == "GEOMETRY") for n in found)
    tint = constant_tint(tree, info["colour"])
    alpha = info.get("constant_alpha", 1.0)
    if alpha_socket is not None:
        alpha = alpha * constant_alpha_factor(tree, alpha_socket) if any(n.type == "TEX_IMAGE" for n in upstream(tree, alpha_socket)) else alpha
        if not alpha_socket.is_linked:
            alpha = float(alpha_socket.default_value)
    if tint is not None or alpha < 1.0 or not out["vertex_colors"]:   # the game's material colour when there are no vertex colours
        out["colour"] = [round(min(max(c, 0.0), 1.0), 4) for c in (tint or [1.0, 1.0, 1.0])] + [round(min(max(alpha, 0.0), 1.0), 4)]
    if blend != "opaque":
        out["translucent_pass"] = True
    images = [n for s in sockets for n in upstream(tree, s) if n.type == "TEX_IMAGE"]
    for image in images:
        if any(n.type == "VECT_TRANSFORM" and n.convert_to == "CAMERA" for n in upstream(tree, image.inputs["Vector"])):
            out["env_map"] = True
    return out


# ---- texture animation ----

def main_image(tree, socket):
    """The image node that makes the colour (the first one in front of `socket`)."""
    return next((n for n in upstream(tree, socket) if n.type == "TEX_IMAGE" and n.image is not None), None) if socket else None


def stock_number(image):
    """The stock texture number of an image the Modkit exported: the caelum_texture_index of the material whose own
    texture it is (not a flipbook frame node the Material Fix Script added), else its name texture_<number>."""
    for material in bpy.data.materials:
        number = props(material, "caelum_texture_index")
        if isinstance(number, int) and number >= 0 and material.node_tree is not None:
            own = next((n for n in material.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None
                        and not n.label.startswith("Caelum anim")), None)
            if own is not None and own.image == image:
                return number
    name = image.name.split(".")[0]
    if name.startswith("texture_") and name[8:].isdigit():
        return int(name[8:])
    return None


def visible_image(tree, evaluator, socket, frame, depth=0):
    """The image the colour shows at `frame`, following Mix nodes by their (animated) factor."""
    link = link_into(tree, socket)
    if link is None or depth > 64:
        return None
    node = link.from_node
    if node.type == "TEX_IMAGE":
        return node.image
    if node.type == "MIX" and getattr(node, "data_type", "") == "RGBA" and node.blend_type == "MIX":
        factor = as_float(evaluator.input(node.inputs[0], frame, (0.0, 0.0, 0.0)))
        return visible_image(tree, evaluator, node.inputs[7 if factor >= 0.5 else 6], frame, depth + 1)
    if node.type == "MIX_RGB" and node.blend_type == "MIX":
        factor = as_float(evaluator.input(node.inputs[0], frame, (0.0, 0.0, 0.0)))
        return visible_image(tree, evaluator, node.inputs[2 if factor >= 0.5 else 1], frame, depth + 1)
    for i in node.inputs:
        if i.is_linked and any(n.type == "TEX_IMAGE" for n in upstream(tree, i)):
            return visible_image(tree, evaluator, i, frame, depth + 1)
    return None


def runs(values, same):
    """[(value, length)] of consecutive equal samples."""
    out = []
    for value in values:
        if out and same(out[-1][0], value):
            out[-1][1] += 1
        else:
            out.append([value, 1])
    return out


def one_cycle(seq, same):
    """The shortest period of the sample sequence (whole cycles seen), else None."""
    n = len(seq)
    for period in range(1, n // 2 + 1):
        if all(same(seq[i], seq[i + period]) for i in range(n - period)):
            return period
    return None


def read_animation(material, tree, colour_socket, notes):
    """{property: value} of the texture animation, {} when there is none; raises Unsupported."""
    clock = Clock(tree)
    if not clock.animated:
        return {}
    image = main_image(tree, colour_socket)
    if image is None:
        return {}
    for node in upstream(tree, colour_socket):
        if node.type == "TEX_IMAGE" and node.image is not None and node.image.source in ("SEQUENCE", "MOVIE"):
            raise Unsupported("an image sequence or movie (use a sprite sheet with a Mapping node, or Mix nodes between stock textures)")
    evaluator = Evaluator(tree, clock)
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    first = scene.frame_start
    frames = [first + g * fps / GAME_FPS for g in range(SAMPLES)]
    out = {}
    # 1. which image is shown (Mix nodes switching between images)
    shown = [visible_image(tree, evaluator, colour_socket, f) for f in frames]
    if len({id(i) for i in shown if i is not None}) > 1:
        period = one_cycle(shown, lambda a, b: a == b)
        if period is None:
            raise Unsupported("the switching images do not repeat within two minutes")
        cycle = runs(shown[:period], lambda a, b: a == b)
        if len(cycle) > 1 and cycle[0][0] == cycle[-1][0]:   # the cycle began inside a frame
            cycle[0][1] += cycle.pop()[1]
        numbers = [stock_number(i) for i, _ in cycle]
        if None in numbers:
            raise Unsupported("a flipbook between images that are not stock textures (use one sprite sheet image with "
                              "a Mapping node, or the stock textures this file was exported with)")
        out["caelum_flipbook_textures"] = numbers
        out["caelum_flipbook_durations"] = [n for _, n in cycle]
    # 2. the image coordinates: where UV (0, 0) lands and how far UV (1, 1) is from it
    vector = image.inputs["Vector"]
    if not vector.is_linked:
        return out
    try:
        origin = [as_vector(evaluator.input(vector, f, (0.0, 0.0, 0.0))) for f in frames]
        corner = [as_vector(evaluator.input(vector, f, (1.0, 1.0, 0.0))) for f in frames]
    except Unsupported:
        if out:
            return out
        raise
    scale = [[c[i] - o[i] for i in range(2)] for o, c in zip(origin, corner)]
    near = lambda a, b: all(abs(x - y) < 1e-4 for x, y in zip(a, b))
    if all(near(s, scale[0]) for s in scale) and all(near(o, origin[0]) for o in origin):
        return out
    if not all(near(s, scale[0]) for s in scale):
        raise Unsupported("the image's scale changes over time")
    sx, sy = scale[0]
    steps = runs([o[:2] for o in origin], near)
    if len(steps) >= len(origin) // 2:   # moves on (nearly) every sample: a scroll
        if out:
            raise Unsupported("a flipbook that also scrolls")
        rate = [(origin[-1][i] - origin[0][i]) / ((len(origin) - 1) / GAME_FPS) for i in range(2)]
        for g, o in enumerate(origin):
            if not near(o[:2], [origin[0][i] + rate[i] * g / GAME_FPS for i in range(2)]):
                raise Unsupported("the UVs move, but not at a steady speed")
        out["caelum_uv_scroll"] = [round(rate[0] / sx if sx else rate[0], 6), round(-rate[1] / sy if sy else -rate[1], 6)]
        return out
    if out:
        raise Unsupported("a flipbook that both switches images and moves the UVs")
    # a sprite sheet: the UVs jump from cell to cell
    places = [o[:2] for o in origin]
    period = one_cycle(places, near)
    if period is None:
        raise Unsupported("the UV steps do not repeat within two minutes")
    cycle = runs(places[:period], near)
    if len(cycle) > 1 and near(cycle[0][0], cycle[-1][0]):
        cycle[0][1] += cycle.pop()[1]
    whole = not (abs(sx - 1) < 1e-4 and abs(sy - 1) < 1e-4)
    if whole:
        columns, rows = round(1 / sx) if sx else 0, round(1 / sy) if sy else 0
        if columns < 1 or rows < 1 or abs(columns * sx - 1) > 1e-3 or abs(rows * sy - 1) > 1e-3:
            raise Unsupported("the Mapping scale is not one cell of a grid (1 / columns, 1 / rows)")
        cells = [(round(p[0] * columns) % columns, rows - 1 - round(p[1] * rows) % rows) for p, _ in cycle]
    else:
        def count(axis):
            moves = sorted({round(abs(p[axis] - cycle[0][0][axis]), 6) for p, _ in cycle} - {0.0})
            return round(1 / moves[0]) if moves else 1
        columns, rows = count(0), count(1)
        cells = [(round((p[0] - cycle[0][0][0]) * columns) % columns, round(-(p[1] - cycle[0][0][1]) * rows) % rows) for p, _ in cycle]
        if not near(cycle[0][0], [0.0, 0.0]):
            notes.append("the flipbook's first frame is not at the image's top-left cell: the UVs must lie on the "
                         "frame shown first")
    order = [row * columns + column for column, row in cells]
    start = order.index(0) if 0 in order else -1
    if start < 0 or order[start:] + order[:start] != list(range(len(order))):
        raise Unsupported("the flipbook's frames are not in sheet order (left to right, top to bottom)")
    lengths = [n for _, n in cycle]
    lengths = lengths[start:] + lengths[:start]
    if not 1 <= columns <= 64 or not 1 <= rows <= 64:
        raise Unsupported("a sprite sheet of more than 64 columns or rows")
    out["caelum_flipbook_grid"] = [columns, rows]
    out["caelum_flipbook_frames"] = len(order)
    out["caelum_flipbook_uvs"] = "whole frame" if whole else "first cell"
    out["caelum_flipbook_durations"] = [lengths[0]] if len(set(lengths)) == 1 else lengths
    return out


# ---- per material ----

def write_material(material):
    """'written', 'kept' (a Modkit material the fix script has not rebuilt) or None (nothing to read)."""
    tree = material.node_tree
    if tree is None or material.is_grease_pencil or FLAG_NAME.search(material.name):
        return None   # a collision flag material: only its name matters
    exported = props(material, "caelum_render")
    if isinstance(exported, dict) and not material.get("caelum_fixed"):
        return "kept"
    notes = []
    render = read_render(material, tree, notes)
    link = surface_link(tree)
    info = {"blend": None, "lit": True, "colour": None, "alpha": None, "notes": [], "tree": tree}
    if link is not None:
        read_shader(tree, link.from_node, info)
    try:
        animation = read_animation(material, tree, info["colour"], notes)
        failed = False
    except Unsupported as error:
        notes.append(f"texture animation not read: {error}")
        animation, failed = {}, True
    merged = dict(exported) if isinstance(exported, dict) else {}
    for key in ("colour", "translucent_pass", "env_map"):
        merged.pop(key, None)
    merged.update(render)
    merged["from_blender"] = True
    material["caelum_render"] = merged
    if animation:
        for key in ANIMATION_KEYS:
            if key in material:
                del material[key]
        for key, value in animation.items():
            material[key] = value
    elif not failed and material.get("caelum_animated"):
        # the fix script built this material's animation and the nodes no longer move it: it was removed here
        for key in ANIMATION_KEYS:
            if key in material:
                del material[key]
    for note in notes:
        NOTES.append(f"{material.name}: {note}")
    return "written"


# ---- collision objects ----

FLAG_NAME = re.compile(r"0x([0-9a-fA-F]{1,4})\b")   # the import reads a face's flags from this in its material name
FLOOR, WALL = 0x0101, 0x0120   # the stock floor and wall flags (collision_replacement.FLOOR / WALL in the Modkit)
FLOOR_NORMAL = 0.7             # facing up at least this much is floor (collision_replacement.FLOOR_NORMAL_Y)
FLAT = 1e-4                    # metres: an object no taller than this is flat
MIXED = 0.25                   # an object with at least this share of both floor and wall area is split per face
FLAG_COLOURS = {FLOOR: (0.0, 0.86, 1.0, 1.0), WALL: (1.0, 0.55, 0.0, 1.0)}


def flag_material(flags):
    """The material named for collision flags (the one the Modkit exported, else a new one)."""
    name = "Collision flags 0x%04X" % flags
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
        material.diffuse_color = FLAG_COLOURS.get(flags, (0.7, 0.5, 1.0, 1.0))
        if material.node_tree is not None:
            principled = next((n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if principled is not None:
                principled.inputs["Base Color"].default_value = material.diffuse_color
    return material


def face_slopes(obj):
    """[(world normal Z, world area)] of the object's faces, and its world height."""
    mesh, world = obj.data, obj.matrix_world
    points = [world @ v.co for v in mesh.vertices]
    faces = []
    for polygon in mesh.polygons:
        corners = [points[i] for i in polygon.vertices]
        normal = [0.0, 0.0, 0.0]   # Newell's method: area-weighted, any polygon
        for a, b in zip(corners, corners[1:] + corners[:1]):
            normal[0] += (a.y - b.y) * (a.z + b.z);normal[1] += (a.z - b.z) * (a.x + b.x);normal[2] += (a.x - b.x) * (a.y + b.y)
        length = math.sqrt(sum(c * c for c in normal))
        faces.append((normal[2] / length if length else 0.0, length / 2))
    height = (max(p.z for p in points) - min(p.z for p in points)) if points else 0.0
    return faces, height


def collision_flags(obj):
    """(flags per face, how it was chosen) for a collision object without a flag material."""
    faces, height = face_slopes(obj)
    if height <= FLAT:
        return [FLOOR] * len(faces), "flat: floor"
    floor = sum(area for z, area in faces if z >= FLOOR_NORMAL)
    wall = sum(area for z, area in faces if -FLOOR_NORMAL < z < FLOOR_NORMAL)
    weighed = floor + wall
    if weighed <= 0:   # only faces pointing down (a ceiling)
        return [WALL] * len(faces), "faces down only: wall"
    if floor >= (1 - MIXED) * weighed:
        return [FLOOR] * len(faces), "facing up: floor"
    if wall >= (1 - MIXED) * weighed:
        return [WALL] * len(faces), "steep: wall"
    return [FLOOR if z >= FLOOR_NORMAL else WALL for z, _ in faces], "floor and wall: split per face"


def write_collision():
    """Flag materials on collision_ objects that have none: {how chosen: object count}."""
    done = {}
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.name.lower().startswith("collision_"):
            continue
        mesh = obj.data
        if any(m is not None and FLAG_NAME.search(m.name) for m in mesh.materials):
            done["kept their flag material"] = done.get("kept their flag material", 0) + 1
            continue
        if not mesh.polygons:
            NOTES.append(f"{obj.name}: a collision object without faces")
            continue
        flags, how = collision_flags(obj)
        values = sorted(set(flags))
        mesh.materials.clear()
        for value in values:
            mesh.materials.append(flag_material(value))
        slots = [values.index(f) for f in flags]
        mesh.polygons.foreach_set("material_index", slots)
        mesh.update()
        done[how] = done.get(how, 0) + 1
    return done


# ---- vertex colours and the glTF export settings ----

# Blender's glTF export dialog starts from these for this scene (its "Remember Export Settings", stored on the scene).
# Custom Properties carry caelum_render; Attributes carry a Modkit scene export's native vertex identities; Vertex Color
# "Active" writes the mesh's active render colour attribute as COLOR_0 for every material. The default, "Material",
# only finds a colour attribute that feeds a Base Color, so the Material Fix Script's unlit (Emission) vertex-coloured
# materials, like most stock scene parts with their baked light, would export a white COLOR_0.
EXPORT_SETTINGS = {"export_extras": True, "export_attributes": True, "export_vertex_color": "ACTIVE"}
EXPORT_KEY = "glTF2ExportSettings"


def colour_nodes(material):
    """The colour attribute names the material's shader reads ("" = the mesh's active render colour attribute)."""
    tree = material.node_tree
    if tree is None:
        return set()
    link = surface_link(tree)
    found = upstream(tree, link.to_socket) if link is not None else []
    names = set()
    for n in found:
        if n.type == "VERTEX_COLOR":
            names.add(n.layer_name)
        elif n.type == "ATTRIBUTE" and n.attribute_type == "GEOMETRY":
            names.add(n.attribute_name)
    return names


def check_vertex_colours():
    """Notes on meshes whose colour attributes and materials do not agree; True when a material uses vertex colours."""
    used = False
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.name.lower().startswith("collision_"):
            continue
        attributes = obj.data.color_attributes
        active = attributes[attributes.render_color_index].name if attributes.render_color_index >= 0 else None
        unused, missing = [], []
        for material in {s.material for s in obj.material_slots if s.material is not None}:
            render = props(material, "caelum_render") or {}
            if not render.get("vertex_colors"):
                if active is not None and material.name not in unused:
                    unused.append(material.name)
                continue
            used = True
            if active is None:
                missing.append(material.name)
                continue
            for name in sorted(colour_nodes(material) - {"", active}):
                NOTES.append(f"{obj.name}: material {material.name} reads colour attribute '{name}', but the export writes "
                             f"the active render one, '{active}' (make '{name}' the render colour attribute)")
        if missing:
            NOTES.append(f"{obj.name}: material(s) {', '.join(sorted(missing))} use vertex colours, but the mesh has no "
                         "colour attribute (drawn white)")
        if unused:
            NOTES.append(f"{obj.name}: colour attribute '{active}' is not used by material(s) {', '.join(sorted(unused))}, so "
                         "the game ignores it there; connect a Color Attribute node to the colour (the Material Fix Script "
                         "multiplies it into the texture) to use it")
    return used


def write_export_settings():
    """Merge EXPORT_SETTINGS into the scene's remembered glTF export settings; the names that changed."""
    try:
        known = bpy.ops.export_scene.gltf.get_rna_type().properties
    except Exception:   # the glTF add-on is off
        NOTES.append("the glTF 2.0 exporter is not enabled; turn it on in Preferences > Add-ons")
        return []
    scene = bpy.context.scene
    settings = scene.get(EXPORT_KEY)
    settings = settings.to_dict() if hasattr(settings, "to_dict") else dict(settings or {})
    changed = [k for k, v in EXPORT_SETTINGS.items() if k in known and settings.get(k) != v]
    if changed:
        settings.update({k: EXPORT_SETTINGS[k] for k in changed})
        scene[EXPORT_KEY] = settings
    return changed


def main():
    NOTES.clear()
    collision = write_collision()
    results = [write_material(m) for m in bpy.data.materials if m.users]
    written, kept = results.count("written"), results.count("kept")
    animated = sum(1 for m in bpy.data.materials if m.users and any(k in m for k in ANIMATION_KEYS))
    vertex = check_vertex_colours()
    changed = write_export_settings()
    message = (f"Caelum reimport properties: {written} material(s) written, {animated} with texture animation"
               + (f"; {kept} kept as exported (run the Material Fix Script first to edit their look)" if kept else "")
               + ("; collision objects: " + ", ".join(f"{n} {how}" for how, n in sorted(collision.items())) if collision else "")
               + ("; vertex colours used" if vertex else "")
               + (". The glTF export dialog now starts with Custom Properties, Attributes and Vertex Color: Active"
                  if changed else ". Export with Include > Custom Properties and Attributes on, Vertex Color: Active"))
    print(message)
    for note in NOTES:
        print("  " + note)
    if not bpy.app.background:   # a popup needs a window
        def draw(self, context):
            self.layout.label(text=message)
            for note in NOTES[:15]:
                self.layout.label(text=note)
            if len(NOTES) > 15:
                self.layout.label(text=f"... {len(NOTES) - 15} more in the System Console")
        bpy.context.window_manager.popup_menu(draw, title="Caelum Modkit")


main()
