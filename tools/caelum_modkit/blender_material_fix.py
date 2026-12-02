"""Caelum Modkit - material fix for Blender (4.2 or newer).

Run it after importing a Modkit .glb (File > Import > glTF 2.0): Scripting workspace > New text > paste > Run Script.
It rebuilds every material that carries the Modkit's "caelum_render" custom property so it looks as it does in
Episode III, and sets the World colour to the scene's ambient light when the file has one ("caelum_ambient" on the
sun). Running it again is safe. Nothing else in the scene is changed.

How the game draws a material (from the ported draw code; the Modkit writes these facts on each material):
- the texture is multiplied by a colour, alpha included (GX_MODULATE);
- that colour is the vertex colours (COLOR_0) or the material colour ("colour"), and it is lit by the sun and the
  ambient light ("lit": true) or used as it is ("lit": false: full brightness, here an Emission shader);
- "blend" says how it is blended over what is behind it: opaque (cut out where the texture is transparent), alpha
  (transparency), additive (glow: added to what is behind), multiply (darkens what is behind) or custom (treated as
  alpha);
- every face is visible from both sides (the game draws characters and objects with culling off).
- "env_map": the texture is an environment map: its UVs come from the normal in view space (the cape of the
  Chaos Sorcerer, mags), rebuilt here with Geometry > Vector Transform (to camera) > Mapping.

Texture animation (material custom properties; the game steps it once per game frame, 30 per second):
- caelum_uv_scroll = [U, V]: texture repeats per second added to the UVs;
- caelum_flipbook_grid = [columns, rows]: a sprite sheet, frames left to right, top to bottom, with
  caelum_flipbook_frames (default columns x rows) and caelum_flipbook_uvs ("first cell", the default: the UVs lie on
  the top-left frame; "whole frame": they span one frame and a Mapping node shrinks them);
- caelum_flipbook_textures = the stock texture numbers shown in turn (the other frames' images must be in the file);
- caelum_flipbook_durations = game frames per frame (repeating), else caelum_flipbook_fps (default 10).
They are played with nodes driven by the scene's current frame ("Caelum time" = frame_current / fps, a simple driver
expression that needs no Python auto-run), so they move on playback and on any frame without keyframes.
"""
import bpy

CLIP = 0x1F / 255   # the game's alpha test for opaque textures with transparency (alpha reference 0x1F)
GAME_FPS = 30       # texture animation steps once per game frame (scene_replacement.GAME_FPS in the Modkit)
ANIM = "Caelum anim"   # label of every node the animation adds; each run removes them and builds them again
NOTES = []          # what could not be animated, for the summary


def props(holder, key):
    value = holder.get(key) if holder is not None else None
    if value is None:
        return None
    return value.to_dict() if hasattr(value, "to_dict") else (list(value) if hasattr(value, "__len__") and not isinstance(value, str) else value)


def image_node(tree):
    return next((n for n in tree.nodes if n.type == "TEX_IMAGE" and n.image is not None), None)


def set_render_method(material, blended, clip):
    material.use_backface_culling = False
    if hasattr(material, "surface_render_method"):      # Blender 4.2+ (EEVEE Next)
        material.surface_render_method = "BLENDED" if blended else "DITHERED"
    if hasattr(material, "blend_method"):
        try:
            material.blend_method = "BLEND" if blended else ("CLIP" if clip else "OPAQUE")
        except TypeError:
            pass
    if hasattr(material, "use_transparency_overlap"):
        material.use_transparency_overlap = True


def clear_animation(tree):
    """Remove the nodes and drivers an earlier run added for texture animation; the UV source feeds the nodes the
    animation's Mapping node fed again."""
    nodes, links = tree.nodes, tree.links
    for mapping in [n for n in nodes if n.label == ANIM + " UV"]:
        source = next((l.from_socket for l in links if l.to_node == mapping and l.to_socket.name == "Vector"), None)
        for target in [l.to_socket for l in links if l.from_node == mapping]:
            if source is not None and not source.node.label.startswith(ANIM):
                links.new(source, target)
    gone = {n.name for n in nodes if n.label.startswith(ANIM)}
    data = tree.animation_data
    if data is not None:
        for curve in list(data.drivers):
            if any('nodes["%s"]' % name in curve.data_path for name in gone):
                data.drivers.remove(curve)
    for n in [n for n in nodes if n.name in gone]:
        nodes.remove(n)


def number_list(value, count=None, whole=False):
    """value as a list of numbers (count of them when given), else None."""
    if not isinstance(value, (list, tuple)) or not value or (count is not None and len(value) != count):
        return None
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in value):
        return None
    return [int(v) for v in value] if whole else [float(v) for v in value]


def frame_durations(material, count):
    """Game frames each flipbook frame shows, as the Modkit import writes the TAM sequence (durations repeat)."""
    durations = number_list(props(material, "caelum_flipbook_durations"), whole=True)
    if durations and all(d >= 1 for d in durations):
        return [durations[k % len(durations)] for k in range(count)]
    fps = props(material, "caelum_flipbook_fps")
    fps = float(fps) if isinstance(fps, (int, float)) and not isinstance(fps, bool) and 0 < fps <= GAME_FPS else 10.0
    return [max(1, round(GAME_FPS / fps))] * count


def stock_image(number):
    """The image of stock texture `number` in this file: the one of the material that carries it."""
    for material in bpy.data.materials:
        if props(material, "caelum_texture_index") == number and material.node_tree is not None:
            texture = next((n for n in material.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None
                            and not n.label.startswith(ANIM)), None)
            if texture is not None:
                return texture.image
    return None


def uv_source(tree, texture):
    """The socket the texture's UVs start from (its UV map, before any wrap nodes the importer added); a new UV Map
    node (the active UV map) when the texture has no coordinate input."""
    links = tree.links
    socket = texture.inputs["Vector"]
    while True:
        link = next((l for l in links if l.to_socket == socket), None)
        if link is None:
            break
        node = link.from_node
        upstream = next((i for i in node.inputs if i.is_linked), None)
        if node.type in ("UVMAP", "TEX_COORD", "ATTRIBUTE") or upstream is None:
            return link.from_socket
        socket = upstream
    uv = tree.nodes.new("ShaderNodeUVMap");uv.label = ANIM + " UV source";uv.location = texture.location.x - 700, texture.location.y - 300
    links.new(uv.outputs["UV"], socket)
    return uv.outputs["UV"]


def animate(material, tree, texture, colour, alpha):
    """Texture animation from the material's custom properties (see the top of this script): returns the colour
    and alpha to use after it (the flipbook's current frame for stock frame lists)."""
    scroll = number_list(props(material, "caelum_uv_scroll"), 2)
    grid = number_list(props(material, "caelum_flipbook_grid"), 2, whole=True)
    stock = number_list(props(material, "caelum_flipbook_textures"), whole=True)
    if scroll is not None and not any(scroll):
        scroll = None
    if grid is not None and (min(grid) < 1 or grid == [1, 1]):
        grid = None
    if grid is not None:
        stock = None
    if stock is not None and len(stock) < 2:
        stock = None
    if not (scroll or grid or stock):
        return colour, alpha
    nodes, links = tree.nodes, tree.links
    base = texture.location
    place = [base.x - 1900, base.y - 500]

    def node(kind, **values):
        n = nodes.new(kind);n.label = ANIM;n.location = tuple(place);place[1] -= 160
        for k, v in values.items():
            setattr(n, k, v)
        return n

    def math(operation, a, b=None, c=None):
        m = node("ShaderNodeMath", operation=operation)
        for i, value in enumerate((a, b, c)):
            if value is None:
                continue
            if isinstance(value, (int, float)):
                m.inputs[i].default_value = float(value)
            else:
                links.new(value, m.inputs[i])
        return m.outputs[0]

    frames = None
    if stock is not None:
        images = [stock_image(n) for n in stock[1:]]
        missing = [n for n, image in zip(stock[1:], images) if image is None]
        if missing:
            NOTES.append(f"{material.name}: flipbook frame texture(s) {missing} are not in this file; it stays on its first frame")
            stock = None
            if not (scroll or grid):
                return colour, alpha
        else:
            frames = images
    # the scene time in seconds: a driver on the current frame, fps and fps base (no Python auto-run needed)
    clock = node("ShaderNodeValue");clock.label = ANIM + " time";clock.name = "Caelum time"
    curve = clock.outputs[0].driver_add("default_value")
    driver = curve.driver;driver.type = "SCRIPTED"
    for name, path in (("f", "frame_current"), ("r", "render.fps"), ("b", "render.fps_base")):
        variable = driver.variables.new();variable.name = name;variable.type = "SINGLE_PROP"
        target = variable.targets[0];target.id_type = "SCENE";target.id = bpy.context.scene;target.data_path = path
    driver.expression = "f * b / r"
    seconds = clock.outputs[0]
    count = len(stock) if stock else (props(material, "caelum_flipbook_frames") if grid else 0)
    if grid:
        count = count if isinstance(count, int) and not isinstance(count, bool) and 1 <= count <= grid[0] * grid[1] else grid[0] * grid[1]
    phase = index = None
    if grid or stock:
        durations = frame_durations(material, count)
        phase = math("FLOORED_MODULO", math("MULTIPLY", seconds, GAME_FPS), sum(durations))
        if len(set(durations)) == 1:
            index = math("FLOOR", math("DIVIDE", phase, durations[0]))
        else:   # frame k from frame 1 on while the phase has reached its start
            start = 0
            for d in durations[:-1]:
                start += d
                step = math("GREATER_THAN", phase, start - 0.001)
                index = step if index is None else math("ADD", index, step)
    if scroll or grid:
        x = y = None
        if scroll:   # glTF V runs down the image, Blender's up
            x, y = math("MULTIPLY", seconds, scroll[0]), math("MULTIPLY", seconds, -scroll[1])
        mapping = node("ShaderNodeMapping", vector_type="POINT");mapping.label = ANIM + " UV"
        if grid:
            columns, rows = grid
            whole = props(material, "caelum_flipbook_uvs") == "whole frame"
            column = math("FLOORED_MODULO", index, columns)
            row = math("FLOOR", math("DIVIDE", index, columns))
            cell_x = math("DIVIDE", column, columns)
            # first cell: v (Blender) - row / rows; whole frame: v / rows + (rows - 1 - row) / rows
            cell_y = math("MULTIPLY_ADD", row, -1.0 / rows, (rows - 1) / rows if whole else 0.0)
            if whole:
                mapping.inputs["Scale"].default_value = (1.0 / columns, 1.0 / rows, 1.0)
            x = cell_x if x is None else math("ADD", x, cell_x)
            y = cell_y if y is None else math("ADD", y, cell_y)
        combine = node("ShaderNodeCombineXYZ")
        links.new(x, combine.inputs[0]);links.new(y, combine.inputs[1])
        links.new(combine.outputs[0], mapping.inputs["Location"])
        source = uv_source(tree, texture)
        for target in [l.to_socket for l in links if l.from_socket == source]:
            links.new(mapping.outputs["Vector"], target)
        links.new(source, mapping.inputs["Vector"])
        mapping.location = (base.x - 400, base.y - 250)
    if frames:
        vector = next((l.from_socket for l in links if l.to_socket == texture.inputs["Vector"]), None)
        start = 0
        for k, image in enumerate(frames, 1):
            start += durations[k - 1]
            picture = node("ShaderNodeTexImage", image=image, interpolation=texture.interpolation,
                           extension=texture.extension)
            picture.location = (base.x, base.y - 300 * k)
            if vector is not None:
                links.new(vector, picture.inputs["Vector"])
            shown = math("GREATER_THAN", phase, start - 0.001)
            mix = node("ShaderNodeMix", data_type="RGBA", blend_type="MIX")
            links.new(shown, mix.inputs[0]);links.new(colour, mix.inputs[6]);links.new(picture.outputs["Color"], mix.inputs[7])
            colour = mix.outputs[2]
            if alpha is not None:
                blend = node("ShaderNodeMix", data_type="FLOAT")
                links.new(shown, blend.inputs[0]);links.new(alpha, blend.inputs[2]);links.new(picture.outputs["Alpha"], blend.inputs[3])
                alpha = blend.outputs[0]
    material["caelum_animated"] = True
    return colour, alpha


def fix_material(material):
    render = props(material, "caelum_render")
    if not isinstance(render, dict) or material.node_tree is None:
        return False
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    clear_animation(tree)
    if "caelum_animated" in material:
        del material["caelum_animated"]
    texture = image_node(tree)
    keep = {texture.name} if texture else set()
    # keep the texture's UV mapping nodes (the importer adds them for wrap / transforms)
    if texture:
        stack = [l.from_node for l in links if l.to_node == texture]
        while stack:
            n = stack.pop()
            if n.name not in keep:
                keep.add(n.name)
                stack += [l.from_node for l in links if l.to_node == n]
    for n in list(nodes):
        if n.name not in keep:
            nodes.remove(n)
    output = nodes.new("ShaderNodeOutputMaterial");output.location = (900, 0)
    x = 0

    def node(kind, location, **values):
        n = nodes.new(kind);n.location = location
        for k, v in values.items():
            setattr(n, k, v)
        return n

    def multiply(a, b, location):
        m = node("ShaderNodeMix", location, data_type="RGBA", blend_type="MULTIPLY")
        m.inputs[0].default_value = 1.0
        links.new(a, m.inputs[6]);links.new(b, m.inputs[7])
        return m.outputs[2]

    def times(a, b, location):
        m = node("ShaderNodeMath", location, operation="MULTIPLY")
        links.new(a, m.inputs[0])
        if isinstance(b, float):
            m.inputs[1].default_value = b
        else:
            links.new(b, m.inputs[1])
        return m.outputs[0]

    # colour and alpha: texture x (vertex colours or material colour)
    colour = alpha = None
    if texture:
        texture.location = (-700, 200)
        colour, alpha = texture.outputs["Color"], texture.outputs["Alpha"]
    if texture and render.get("env_map"):
        # Environment map (Ninja strip flag 0x40): the game makes the UVs from the normal in view space,
        # u = 0.5 - 0.5 nx, v = 0.5 - 0.5 ny (top-down; Blender's V goes up: 0.5 + 0.5 ny). Geometry normal ->
        # camera space -> that mapping, in place of the UV map (which only holds the front view).
        for l in [l for l in links if l.to_node == texture and l.to_socket.name == "Vector"]:
            links.remove(l)
        geometry = node("ShaderNodeNewGeometry", (-1300, 300))
        to_camera = node("ShaderNodeVectorTransform", (-1100, 300), vector_type="NORMAL", convert_from="WORLD",
                         convert_to="CAMERA")
        mapping = node("ShaderNodeMapping", (-900, 300), vector_type="POINT")
        mapping.inputs["Scale"].default_value = (-0.5, 0.5, 1.0)
        mapping.inputs["Location"].default_value = (0.5, 0.5, 0.0)
        links.new(geometry.outputs["Normal"], to_camera.inputs["Vector"])
        links.new(to_camera.outputs["Vector"], mapping.inputs["Vector"])
        links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
        texture.extension = "REPEAT"
    if texture and not render.get("env_map"):
        colour, alpha = animate(material, tree, texture, colour, alpha)
    if render.get("vertex_colors"):
        attribute = node("ShaderNodeVertexColor", (-700, -150))   # the mesh's active colour attribute (COLOR_0)
        colour = multiply(colour, attribute.outputs["Color"], (-400, 150)) if colour else attribute.outputs["Color"]
        alpha = times(alpha, attribute.outputs["Alpha"], (-400, -100)) if alpha else attribute.outputs["Alpha"]
    material_colour = render.get("colour")
    if material_colour:
        rgb = node("ShaderNodeRGB", (-700, -400))
        rgb.outputs[0].default_value = (*material_colour[:3], 1.0)
        colour = multiply(colour, rgb.outputs[0], (-200, 150)) if colour else rgb.outputs[0]
        alpha = times(alpha, float(material_colour[3]), (-200, -100)) if alpha else None
        if alpha is None and material_colour[3] < 1.0:
            value = node("ShaderNodeValue", (-400, -400));value.outputs[0].default_value = float(material_colour[3])
            alpha = value.outputs[0]

    blend = render.get("blend", "opaque")
    lit = render.get("lit", True)
    blended = blend != "opaque"
    if blend == "additive":
        # glow: source x (alpha when the source factor is source alpha) added to what is behind
        emission = node("ShaderNodeEmission", (300, 100))
        if colour:
            links.new(colour, emission.inputs["Color"])
        strength = alpha if (alpha is not None and render.get("blend_src") == "source alpha") else None
        if strength is not None:
            links.new(strength, emission.inputs["Strength"])
        transparent = node("ShaderNodeBsdfTransparent", (300, -100))
        add = node("ShaderNodeAddShader", (600, 0))
        links.new(emission.outputs[0], add.inputs[0]);links.new(transparent.outputs[0], add.inputs[1])
        links.new(add.outputs[0], output.inputs["Surface"])
    elif blend == "multiply":
        transparent = node("ShaderNodeBsdfTransparent", (450, 100))
        if colour:
            links.new(colour, transparent.inputs["Color"])
        # Blender's glTF export writes no texture for a Transparent BSDF: a Principled BSDF with the same colour,
        # mixed in at factor 0 (not drawn), carries it to the exported file
        carrier = node("ShaderNodeBsdfPrincipled", (300, -150))
        if colour:
            links.new(colour, carrier.inputs["Base Color"])
        mix = node("ShaderNodeMixShader", (650, 0))
        mix.inputs[0].default_value = 0.0
        links.new(transparent.outputs[0], mix.inputs[1]);links.new(carrier.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], output.inputs["Surface"])
    else:
        if lit:
            shader = node("ShaderNodeBsdfPrincipled", (300, 0))
            if colour:
                links.new(colour, shader.inputs["Base Color"])
            for name, value in (("Metallic", 0.0), ("Roughness", 1.0), ("Specular IOR Level", 0.0), ("Specular", 0.0)):
                if name in shader.inputs:
                    shader.inputs[name].default_value = value
            surface = shader.outputs[0]
        else:
            shader = node("ShaderNodeEmission", (300, 0))   # unlit: the colour at full brightness
            if colour:
                links.new(colour, shader.inputs["Color"])
            surface = shader.outputs[0]
        cut = None
        if alpha is not None:
            if blend == "opaque":
                # cut out like the game's alpha test
                test = node("ShaderNodeMath", (300, -250), operation="GREATER_THAN")
                links.new(alpha, test.inputs[0]);test.inputs[1].default_value = CLIP
                cut = test.outputs[0]
            else:
                cut = alpha
        if cut is not None:
            transparent = node("ShaderNodeBsdfTransparent", (450, -200))
            mix = node("ShaderNodeMixShader", (650, 0))
            links.new(cut, mix.inputs[0]);links.new(transparent.outputs[0], mix.inputs[1]);links.new(surface, mix.inputs[2])
            surface = mix.outputs[0]
        links.new(surface, output.inputs["Surface"])
    set_render_method(material, blended, blend == "opaque" and alpha is not None)
    material["caelum_fixed"] = True
    return True


def fix_world():
    """The World colour from the scene's ambient light (caelum_ambient on the sun of a scene export)."""
    ambient = None
    for obj in bpy.data.objects:
        for holder in (obj, getattr(obj, "data", None)):
            value = props(holder, "caelum_ambient")
            if value and len(value) == 3:
                ambient = [float(c) for c in value]
                break
        if ambient:
            break
    if ambient is None:
        return False
    world = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    if world.node_tree is None and hasattr(world, "use_nodes"):
        world.use_nodes = True   # Blender 4.x; 5.x worlds always have nodes
    background = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if background is None:
        background = world.node_tree.nodes.new("ShaderNodeBackground")
        out = next((n for n in world.node_tree.nodes if n.type == "OUTPUT_WORLD"), None) or world.node_tree.nodes.new("ShaderNodeOutputWorld")
        world.node_tree.links.new(background.outputs[0], out.inputs[0])
    background.inputs["Color"].default_value = (*ambient, 1.0)
    background.inputs["Strength"].default_value = 1.0
    world["caelum_ambient"] = ambient
    return True


def main():
    NOTES.clear()
    fixed = sum(fix_material(m) for m in bpy.data.materials)
    animated = sum(1 for m in bpy.data.materials if m.get("caelum_animated"))
    world = fix_world()
    message = (f"Caelum material fix: {fixed} material(s) set up" + (f", {animated} animated" if animated else "")
               + ("; World colour = the scene's ambient light" if world else ""))
    print(message)
    for note in NOTES:
        print("  " + note)
    if not bpy.app.background:   # a popup needs a window
        def draw(self, context):
            self.layout.label(text=message)
            for note in NOTES[:12]:
                self.layout.label(text=note)
        bpy.context.window_manager.popup_menu(draw, title="Caelum Modkit")


main()
