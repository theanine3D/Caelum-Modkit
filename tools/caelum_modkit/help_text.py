"""End-user help for each tab: what can be edited there and the rules an edit must follow (the Help button).

Plain language for players and 3D artists; no file-format or code detail. Keep in step with the editors' real limits
(README.md has the technical version). New or changed Help text, subpages and link titles need Japanese, Spanish,
German and French translations in translations/*.json and entries in translations/sources.json. When adding a
link, update the translated parent paragraph too. Check check_modkit_i18n.TableTests before shipping."""

from .decorative_help import DECORATIVE_OBJECTS, DECORATIVE_CATALOG

GENERAL = """Editing needs a project: open a disc, then press any edit button (it offers to create one) or use Project → New Project. Project → Open Recent reopens one of your last ten projects. Edits are kept in the project until you \
Save Project (Save Project As... moves the whole project to a new folder), and Build Modpack turns them into a ZIP you \
install from Caelum\'s Mods page. After a build, Test in Caelum starts Caelum straight into the game with that pack, using \
copies of your memory cards and leaving your own mods and saves alone. Undo, Redo and Restore Asset work for every \
kind of edit. File → Clear Undo History makes the project folder smaller: it keeps the current state, saves the \
project and deletes the old versions that only Undo and Redo used. It cannot be undone. An Episode I&II project \
builds the same kind of ZIP: its changed disc files (an edit also goes to every identical copy inside the area GSL \
archives) and its texture edits as texturepack PNGs, with game=ep12 or ep12plus in mod.txt; Caelum runs Episode III, \
so there is no Test in Caelum for it.

Click any table column heading to sort by that column. Click it again to reverse the order; \
the arrow shows the current direction. Bytes and other numbers sort numerically. Each tab remembers \
its sort while you filter or refresh; sorting changes the view, not your project.

What a New… tool adds is listed in its own subcategory of that tab: Custom cards (Cards), Custom chapters (Quests), Custom stages and Custom Lobbies (Scenes), Custom NPCs (NPCs). A new Story Character card is also listed in the NPCs tab, under New Story Characters, where its model is previewed, exported, imported and restored.

When the list has subcategories (City, Lobby and Battle scenes, City in Props, the groups of NPCs, the motions in Files or Cards), Expand All and Collapse All \
appear next to Filter; the + and - keys do the same while you are not typing in a text field. Disc Options... (left of the \
toolbar) opens, rescans or changes the disc: Open Disc..., Rescan Disc, Cancel Scan and Rebind Disc... (a project \
whose disc image moved)."""

HELP = {
    "Scenes": """FINDING A SCENE
The list is split into City scenes (the town), Lobby scenes (the online lobbies,
soccer fields and card lobbies; Custom Lobbies holds the lobbies your project adds)
and Battle scenes (the card-battle stages). A search opens the groups it matches.
On an Episode I&II disc the groups are the game's areas (Forest, Caves, Mines, Ruins, the
bosses, VR Temple, VR Spaceship, Central Control Area, Control Tower, Seabed, lobbies and
Battle mode stages), with a node per floor of the game's scene tables; a floor holds its
normal and Ultimate files. Scene tables holds the fog, light and indirect-texture tables.

EDIT A SCENE IN BLENDER
1. Select the scene's render file (a name ending in n.rel) and press Export: glTF….
   One GLB holds the whole scene: every object, its textures and vertex colours,
   animated textures, the scene's sun and fog, and the collision (a group named
   "Caelum collision"; hide it while you work on the scene). Units are metres
   (10 game units = 1 m).
2. In Blender, edit freely: rename, duplicate, add or delete objects, reshape
   geometry, change textures, lighting or collision. No section names or object
   names are required. Export the GLB with textures, vertex colours and normals.
   Custom Properties are optional: they help preserve unchanged original objects
   and identify collision, fog and animated textures. Copies can keep them too.
   You can also import a completely new GLB; it replaces the scene's geometry.
3. Select the same scene and press Import: Scene GLB…. The Modkit compares every
   object with the game data and shows what will change:
   • objects with the same shape keep their original data; UV, vertex colour,
     position and normal edits go straight into it;
   • reshaped, moved, re-textured or new objects are compiled as new models
     (unchanged stock textures are reused; new images become new textures);
   • deleted objects are hidden;
   • sun, ambient light and fog, animated textures and collision are updated.
   Everything is one Undo step. Save the project, then Build Modpack.

If you edit the scene again, export it again from the project first.

STAGES
Stages… (top right of this tab) shows how battles reach scenes: a battle names a map,
the map names a stage (0-18), and the stage decides the scene, its light and fog
records, music, battle camera and stage props. Select a stage to see its battles;
with a project open you can move a battle to another stage (all languages, one Undo
step) or back to its own.

NEW SCENES
New Scene… (top right of this tab) makes a battle stage the game never had. The game
lists two stages without files, 10 and 16; a new scene fills one with a copy of a
stock stage (scenery, collision, sky, light and fog), and the Battles step moves maps
onto it. It then appears here (Scene/MapMann.rel or Scene/n_map_13n.rel) to edit like
any scene. The stage plays duel2.adx, uses the Unguis Lapis battle camera and has no
stage props (such as Via Tubus's trains). New scenes are offline content.

NEW LOBBIES
New Lobby… (top right of this tab) adds an online card lobby after the game's 20:
a copy of one of the five card lobbies with its own teleporter name, listed under
Lobby scenes > Custom Lobbies to edit like any scene. Lobby 20 is map_cardlobby06,
21 map_cardlobby07, and so on; the room banner shows C6, C7, ... It plays like a card
lobby (menu, music, the copied lobby's counters, tables and teleporters).
Players see it only on a server that lists it. On Teaserv, put the built pack in
system/caelum-modpacks.txt and the lobby's line ("20 LOBBY-CARD06") in
system/caelum-lobbies.txt; select Custom Lobbies to see the lines. Other servers and
the stock game show the usual 20 lobbies.

LIGHT, FOG AND COLLISION
The sun is "Caelum scene light" (colour × strength is the game's light colour;
custom property caelum_ambient is the ambient light). The empty "Caelum fog" holds
caelum_fog_color, caelum_fog_near and caelum_fog_far (metres). Light and fog records
are shared by several scenes (all city variants); the import lists them. Each lobby's
light and fog are its own (caelum_lobby_lights.bin): an edit changes no other lobby,
and only Caelum players see it. Pre-lit scene geometry keeps its vertex colours; the light changes characters,
props and other lit models. Collision faces get their type from their material name
("Collision flags 0x0120"); faces without one become floor when facing up, else wall.

SKIES
A scene's sky is its …s.gj model, …s.gvm textures and, for most, …s.njm motion (the
slow turning of clouds and backdrops). Export glTF… on the sky model gives it on its
skeleton (bones model_000, …) with that motion. Import Scene GLB… on the scene (or
Import Sky GLB… on the sky model) brings a sky GLB back: any scene's sky, so another
stage's animated sky can go into a lobby, with its skeleton, textures and motion.
Edits made in Blender are kept: a changed model (skinned to the exported bones to
keep its parts moving) and changed animation keys. A sky without a motion going
into a scene that has one gets a still motion.

ANIMATED TEXTURES
Stock scrolling and flipbook textures appear as material Custom Properties. On any
material: caelum_uv_scroll = [U, V] texture repeats per second; caelum_flipbook_grid
= [columns, rows] on a sprite-sheet image (frames left to right, top to bottom; UV the
first cell, or caelum_flipbook_uvs = "whole frame" when the UVs span one frame) with
caelum_flipbook_fps (default 10); or caelum_flipbook_textures = stock texture numbers,
as exported. Scene imports play them in game.

BLENDER MATERIAL SCRIPTS
The glTF windows copy two Python scripts for Blender 4.2 or newer (Scripting
workspace > New text > paste > Run Script; both are safe to run again):
• Copy Material Fix Script (export windows), after importing a Modkit GLB: every
  material looks as it does in game (glow, transparency, full-bright parts, vertex
  colours); scrolling and flipbook textures play, driven by the current frame.
  It also repairs the shading of each mesh once: clears the custom normals, merges
  vertices by distance and recalculates the normals. The file can still be imported.
• Copy Reimport Script (import windows), before exporting for the
  Modkit: reads each material's shader and writes the custom properties the import
  uses: caelum_render (blend: opaque, cut-out where the texture alpha is a hard step
  or the Render Method is Dithered with clear/solid alpha; alpha with Blended or soft
  alpha; additive for Emission + Transparent; multiply for a coloured Transparent
  BSDF; lit or full-bright; vertex colours; tint) and the texture animation of
  drivers or keyframes on a Mapping node (a steady move = scroll, cell steps on a
  sprite sheet = flipbook) or of Mix nodes switching between stock textures. So a
  Blender scene that already looks right keeps its look in game. Materials still as
  the Modkit exported them keep their properties until the fix script rebuilt them.
  Objects named collision_… without a "Collision flags 0x…" material get the one
  that fits: floor 0x0101 when flat or mostly facing up, wall 0x0120 when mostly
  steep, split face by face when they are both (faces pointing down not counted).
  It also sets the scene's glTF export dialog to start with Custom Properties,
  Attributes and Vertex Color: Active. Keep Vertex Color on Active: the default,
  Material, writes white vertex colours for full-bright (Emission) materials, so a
  scene's baked light would be lost. It lists meshes whose colour attribute no
  material uses (the game ignores it there). Files exported with the default still
  import their vertex colours when the mesh has a single colour attribute.
Export the GLB with Include → Custom Properties on.

REPLACE A PROP MODEL
Select a GX prop model (.gj, or one inside a BML archive with its own texture bank)
and press Import: Model GLB…. The stock node tree is kept so animations
still apply. BML members must stay small (about 4,700 triangles).

ANIMATED PROPS (pumpkins, bells, doors, windmill, flying mekas…)
Export glTF… writes them on their skeleton (bones model_000, model_001, …) in metres,
with vertex colours, textures and, with "Include animations", their motion after a
"Rest pose" animation. Bring the file back with Import: Model GLB…: an edited
animation is written, a model you did not change stays as it is. To replace the model,
skin it to that skeleton (parent with automatic or empty groups, then weight each part
to its bone); each part follows its bone in game. Tick "Include animations" to write
an edited animation from the same file too. A model without a skin is drawn by the root
bone alone. The city ship and the lobby pigeons and crows also fly paths: each path is
an animation "Path #…" of the node prop_path above the skeleton; move its keys to change
the path (the game turns and banks the prop along it by itself).

LIMITS
Animated scene entries preview in their rest pose. Quest-spawned objects (NPCs,
shops, warps) are not part of the scene file. New images become power-of-two textures
(up to 1024; other sizes are resampled and reported). Metal/roughness, normal,
occlusion and emissive maps are not used by the game and are reported.
Previews: left-drag orbits, middle-drag pans, the wheel zooms. Preview Spawn Area (scenes where a quest or
lobby places players) starts a perspective camera at the players' spawn point, behind and above them, with railings and
door frames right in front of the camera cut away; Preview 3D shows the whole scene.

RELATED FILES AND FILE TYPES
The Type column names each asset in plain words; selecting one shows what it is,
what uses it and what you can do. The Related list below it opens companion files
(collision, texture bank, light and fog records, story chapters…) in their tabs; drag the
bar above it to make it taller. The View buttons (Preview 3D, Chapter…) are in the
top row, above the 3D view.""",
    "NPCs": """WHAT YOU CAN EDIT
• Named appearances (Story Characters and the other named players): textures, hair and cap shapes, and UV maps.
• Field NPCs (town citizens, soldiers, scientists, aides, governors, secretary, walking mekas): textures, shape, \
UV maps, and adding or deleting faces.
• Unused NPCs: they export and import like the others, but the game never shows them, so edits to them have no effect in game. To bring one into the game, make it a New NPC (below).
• New NPCs: NPCs the original game never shows, added by your modpack (New NPC…, next section).

NEW NPCS (New NPC… at the top right of this tab)
The game can only spawn NPC classes from its own table, but 21 of the city's NPC classes are placed by no quest on the disc. These free NPC slots are marked "free slot" in the Field NPC classes list. A new NPC takes one of them:
1. Press New NPC… (a project must be open) and choose what it starts from: one of the 35 unused NPC models, a copy of any NPC on the town skeleton, or your own .glb skinned to an NPC skeleton the Modkit exported.
2. Give it a name. The Modkit shows the name; the game shows no NPC names. Choose its motions: female, male, or HFW00's own set. The slot decides which town motions it plays (idle, walk, talk). The wizard picks a free slot with those motions, preferring one with the same model form (BML or model REL) so the model is copied byte for byte; another form is converted.
3. Optionally place one copy now: pick a chapter or city NPC set, an NPC to stand beside, and a message label (the script label it runs when spoken to; 0 = it says nothing).
4. The summary lists every file it writes. Finish adds it as one Undo step.
The new NPC appears under New NPCs at the top of this list. Export, edit, import and Replace it like any NPC. In the Placements editor it is listed as "New NPC: <name>"; place more copies there, or move them. Write its lines with the chapter's Script and Dialogue editors. Undo of the New NPC step frees the slot again.
Good to know:
• Its model goes into the slot's own files, which the game loads in every city anyway: placing it costs nothing extra.
• New NPCs live in the city (story chapters and the free-battle city). The lobbies' table has only the Male base class.
• A slot your project already places with its stock look, or whose model you replaced another way, is not offered.
• Two modpacks that use the same slot clash, like any two packs that change the same file.

UNUSED NPCS
35 NPC models on the disc that no code or data of this game loads: the appraisers (n_kantei*), Elly, Karen, Leo, Michel, Nol, Paganini, Delta, the doctor, nurse and trunk, the nc* citizens, gunsinei, kenkyuw2, rico, and the model RELs npc_b01, c01, d00, d01, e00, g01, i01. All of them share the town NPC skeleton, so their models play the town motions unchanged. They preview and export like any NPC. Editing them changes nothing in game until you copy one into a free slot with New NPC….

THE WORKFLOW
1. Select a character and press Export Character glTF… to save a .glb.
2. Open it in Blender (File → Import → glTF 2.0). You get an armature, the mesh skinned to it, and the textures.
3. Edit, then export from Blender (File → Export → glTF 2.0, format "glTF Binary (.glb)") with these options:
   • Include → Custom Properties: ON (tells the Modkit which character the file is).
   • Include → Attributes: ON (needed for any change to the shape or UVs).
   • Mesh → Apply Modifiers: OFF.  Skinning: ON.  Animation: OFF is fine.
4. In the Modkit, press Import Character glTF…. It shows exactly what will change and asks first.
   If you exported without Custom Properties, select the character before importing; the file must then match it.

TEXTURES
• Paint over the existing images. Keep each image the same size (width and height).
• Don't add, remove or rename materials, and don't swap which image a material uses.
• The hair colour of named characters comes from their appearance, not the material: leave the material colour as it is.
• Textures are replaced by their content: if another character uses the identical image, it changes too. The details \
panel and the import window list everyone affected.

MOVING VERTICES AND EDITING UV MAPS
• You can move vertices and change UVs on hair, caps and field NPCs. The body and head of named characters are \
shaped through shape keys (next section).
• Story characters' own hair, caps and heads: in the city seven story characters (Orland, Sil'fer, Stella, Ino'lis, \
Relmitos, Endu, Break) wear models from a bm_cardplayer_…_parts.bml in place of the ones their appearance names \
(Sil'fer's ponytail, for example; Ino'lis has no cap). The preview and the export show those, and the details panel \
names the archive. Their heads are drawn as stored (no proportion mix), so a story head is edited like hair. Export \
these characters again if your file was made with Modkit 0.6.69 or older.
• These story models have faces pointing both ways. The game draws characters from both sides, and so do the preview \
and the exported file (double-sided materials); in Blender, keep Backface Culling off to see them whole.

PROPORTION SHAPE KEYS (body and head of named characters)
• The game builds a named character's body and head by mixing three of its class's seven proportion shapes. An \
exported character has shape 0 as the mesh and "Shape 1" to "Shape 6" as shape keys; their values are this \
character's mix, so Blender shows the character as the game draws it (within a few percent).
• Edit the Basis (it carries into every key) to change every proportion, or edit one key to change only characters \
that use that shape. Keep the key names, and export with Shape Keys and Attributes on.
• The shapes are shared by every character and player of the class (and head type): the import lists them.
• You can also add and delete faces on the body and head: give new vertices weights and shape keys (Blender does \
when you extrude or duplicate from existing ones). The body, the head and all seven shapes are written again.
• Size limit: a character's body, hair, cap and head share one 40 KB load slot in the game. Classes already near \
it allow only small additions; the import says how many bytes your edit needs and how many the class has left.
• Keep vertices that sit on the same spot together (move them as one). Splitting them apart is refused.
• Moved vertices keep their shading: the stored normals turn with the surface around them.
• Preview Character and Export glTF show your project's edits (shapes, new faces, textures); the preview redraws after an import, Undo or Redo. Import a file exported this way to change the character further. After an Undo or another import, export again first: an older file is refused.
• UVs are stored at 1/256 precision; very small UV changes may round away.

ADDING AND DELETING FACES (hair, caps and all field NPCs)
• You can delete faces, duplicate, extrude or model new faces.
• New faces must use one of the part's existing materials (textures). New materials are refused.
• Weight new vertices only to bones of the same part (for hair: the hair bones, not the body's). Bones can't be \
added, removed or renamed, and you can't change the skeleton.
• Weights are stored in steps of 1/256 and always made to add up to 100%.
• Existing faces keep how the game drew them (shine, transparency and the like); new faces take the usual settings of \
their material.
• Body and head of named characters: faces can be added and deleted with the proportion shape keys kept (see \
Proportion shape keys), within the class's load-slot size.
• Keep the model reasonable: a part can have up to about 8,000 distinct vertices.

WHERE AN NPC STANDS
Selecting a field NPC lists where the story chapters and the free-battle city place it ("Placed … by the
NPC sets of …"), and the Related list has one row per placement: double-click opens the Placements window at
that NPC (with a project open; otherwise its set in the Quests tab). In the Placements window, Open NPC Model
comes back here. Scientists and aides pick their model from the placement's Angle X, as the game does.
Selecting a named appearance lists in Related the quest scripts that create it as an NPC player (one row
per script, its language copies folded into one): double-click opens the script in the Quests tab. On
Episode III these are the story chapters' city scripts, on Episode I&II the quests that bring the NPC.
On Episode I&II a quest can also draw an NPC it creates with a look of its own, which can be another
character entirely (Soul of Steel draws TACHIBANA as SAKON; Seat of the Heart puts MARVEL in HOPKINS's
place). These looks are listed under Quest appearances (preview and export only; search finds them by
the NPC they replace too), and the NPC's Related list has a "Replaced by" row that leads to the look.

REPLACING A FIELD NPC'S MODEL (Import Character glTF…)
For field NPCs (citizens, soldiers, scientists, aides, governors, secretary, walking mekas, and the
model-REL NPCs ARW00, HFW00, HHM00, NFM00, NFM01, NFW00, NHW00):
1. Export Character glTF… for the NPC, open it in Blender.
2. Delete its mesh and model anything: any shape, any number of materials and images. Parent your mesh to
   the exported armature (Ctrl+P → With Automatic Weights is fine) so the NPC's animations still move it.
3. Export GLB (Custom Properties on), select the same NPC and press Import Character glTF…: a model of a new
   shape is built as the NPC's whole new model.
An image identical to one of the NPC's own textures reuses it; every other image becomes a new texture
(power-of-two sides up to 256; others are resampled and reported) added to the NPC's texture bank.
Weights on bones the game draws nothing for move to their nearest drawn parent bone (reported). The NPC's
model files are replaced whole in the modpack; one Undo step. Named characters' body/head: see Proportion shape keys.
Note: no story chapter places the model-REL NPCs; change a placement's class to one of them (Edit → Placements…)
to see it in the city, or use New NPC…, which also names it.

BONE NAMES
• Characters and NPCs are exported with descriptive bone names, as in Blender's human rig: spine, thigh.L, shin.L, foot.L, shoulder.L, upper_arm.L, forearm.L, hand.L, neck, head and so on. Tools such as Unity can use them to retarget the model and its animations.
• Bones named attach_… are where the game hangs weapons, shields, armor, mags, the head and the hair.
• Files exported by older versions, with numbered bones such as body_028 or model_028, still import with their weights and animations; their names are converted automatically. Creatures with arms and legs, such as Boomas, Rappies, Hildebears, Sinows, Dubchics, Gibbons, Belras and Delsaber, have descriptive names too; other creatures and the walking mekas keep numbered bones.

GOOD TO KNOW
• With "Include animations (if found)" ticked, the export carries the NPC's motions after a "Rest pose" animation; ANIMATIONS ARE EDITED THROUGH A MODEL below explains editing them. Rigging changes are not imported.
• Some files are shared. Hair and cap files are used by every player character who picks that hair; the details panel \
lists who shares a file, and the import window repeats it. Edits show in the lobby and battles but not in the \
character creation menu, which keeps its own copies.
• Importing a file you didn't change reports "no changes".
• Test edited models in game (Build Modpack, then Test in Caelum) before sharing a pack.

ANIMATIONS ARE EDITED THROUGH A MODEL
Animations are not edited on their own. An animation goes out and comes back with a model that plays it, from the
tab where that model is:
• Player and story-character motions (PlyMotionData.rlc): select a named character in the NPCs tab (or one of its
  part files in Characters) and press Export Character glTF… with "Include animations (if found)" ticked.
• Town NPC motions (PlyMotionNpcTown.cpt) and the walking mekas' own motions: select the field NPC in the NPCs tab and
  export it the same way.
• Creature and boss motions: Creatures tab → Export Creature glTF… carries them to Blender for reference; bringing
  edited creature motions back is not supported yet.
In Blender the model opens in its rest pose ("Rest pose" is the active action); each motion is a muted track in the
NLA editor: unmute one, or make its action active, to play it. Animation names give the motion number and where the
game plays it; one motion frame is one Blender frame. Edit the keys, export the GLB and import it back in the same tab
(Import Character glTF…): the bones you changed are written into the motion, every other key stays exactly as the
game has it. A file without animations, or with only some, never removes or changes the motions it does not contain.
Keep bone lengths; animate rotations (and the root's position).

WHERE THE MOTIONS ARE LISTED
• Files tab, at the top: Player motions in PlyMotionData.rlc, one row per motion with its frames, bones and where the
  game plays it (lobby, field per class group and weapon kind, battle), and the four Town NPC motions (shared by every
  town NPC). Select one: Related lists the characters or NPCs that play it; double-click to jump to them.
• The motion files themselves (.njm, motion BMLs, PlyMotionData.rlc …) are listed in Files with the other files.
  PlyMotionData.rel, PlyMotionNpcTown.rel and PlyEndingMotionData.rel are never loaded by the game.

NPC MOTIONS
Select a field NPC in the NPCs tab: Related lists the motions it plays (the town NPC motions, or a walking meka's own
two). New NPCs play the town motions of their slot's group (female, male or HFW00), which the New NPC wizard lets
you choose.

ANIMATED 3D PREVIEW
The 3D preview plays a character's motions: ◀ ▶ at its lower left step from the reference pose through them, ⏸
pauses. A named character or Story Character plays its class's player motions (PlyMotionData.rlc); a field NPC its
own motions (the town NPC motions, or its own file's). A model with the player body's skeleton and no motions of its
own (the unused NPC models, the player parts; in the Characters tab too) plays the player motions instead, and Export
glTF… carries them. They are every player's motions, so an edited one is not imported from such a model: edit it on
a named character.""",

    "Textures": """WHAT YOU CAN EDIT
Any individual texture the Modkit lists: select one to see it.

THE WORKFLOW
1. Select a single texture, press Export PNG…, and edit the PNG in any image editor.
2. Press Import PNG… and pick your edited file.
3. Save Project, then Build Modpack.

RULES
• The PNG must have exactly the same width and height as the original.
• Transparency is kept. Colours are stored exactly in the normal pack.
• Textures are replaced by their content: every place in the game that uses the identical image changes too.
• If two identical images get different edits, the build stops and asks you to make them the same.
• Restore Asset restores every texture in the same bank, not just the selected one (it can be undone).

UI LAYOUTS (.pae)
The game's 2D screens (title, file select, menus, battle and auction results, deck icons ...) are .pae packages: textures
plus an animation of elements. Select a .pae file and press Edit → UI Layout… to open the editor: pick a clip, play
or scrub it, click an element to select it and drag it to move it, and change its timing, size, keyframes (position,
scale, rotation, opacity, colour, pivot, corners) and its sprite (the rectangle of a texture it shows). Hooks are the
places the game fills with text, cards or numbers; the preview shows their placeholder. Element and sprite numbers
stay fixed because the game's code uses them: elements are hidden with their times or opacity rather than removed, and
new sprites are added at the end. Apply stores the package in the project as one Undo step; Export… and Import… write
and read the animation as JSON. The package's textures are still edited here with Export PNG… / Import PNG…, and both
kinds of edit build together.""",

    "Audio": """WHAT YOU CAN EDIT
• Music streams (.adx) and the four jingles (.acx): replace them with your own audio.
• Which track a story chapter's city or a character episode plays (Choose Track…).
• New music tracks (Add Track…), and tracks for names the game asks for but the disc lacks (Fill Slot…).
• Sound effects: replace individual samples in a sound group.

THE LIST
• Music: By scene shows which track each scene plays (battle stages, story city, character episodes, lobby and its \
events, menus and screens, jukebox, sound test); Tracks lists each stream once with every scene that uses it.
• Free slots: names the game's executable asks for that this disc does not have (open.adx is the music of lobby \
event 6). Those places are silent until a pack adds the file.
• Jingles, Sound effects, and Movies and unused hold the other audio files. Previous / Next in the player stay in \
the part of the list you are in.

BATTLE ANNOUNCER
The voice that calls each battle phase as its banner comes up: Dice, Set, Move, Action, Draw and Defense. The six lines
are samples of the system sound group in sound.bin. Select one and press Edit Sound Effects…: the window opens on that
line to play it, export it as WAV or import your own recording (converted to the sample's rate, mono). Every battle
uses them, in every language.

CHOOSING A SCENE'S TRACK
• Story city: Choose Track… picks one of the ten story names; the chapter's city script changes in every language.
• Character episodes: Choose Track… picks any stream, including ones you added (names up to 15 characters before \
.adx); the episode changes in every language.
• Every other scene's track is fixed in the game's executable, which a pack can't change: replace the stream itself \
with Import WAV…. The details list the other scenes that play the same file, because they change too.
• Restore Track Choice puts the scene's original track back.

NEW TRACKS
• Add Track… turns a WAV into a new stream (mono or stereo, 4 to 96 kHz; other WAVs are converted to 48 kHz stereo \
with FFmpeg). Without a loop in the WAV the whole track loops; change it with Loop start. Undo or Restore Asset \
removes it again.
• Fill Slot… does the same under the missing name, so the game plays it there with no other change.
• Caelum finds pack files by name before the disc's, which is why new names work. Music works online too.

MUSIC, VOICES AND JINGLES
1. Select the stream. Use the player above the list to listen to it.
2. Export WAV… saves it; edit it or prepare your own WAV.
3. Import WAV… brings it back.
• The game needs 16-bit PCM with the same number of channels and sample rate as the original. If FFmpeg is installed, \
the Modkit converts other WAVs for you; otherwise it explains what to change.
• The length can change.
• Looping: looped streams export their loop points in the WAV. If your WAV has no loop, the whole track loops. To set \
a loop start, type a time such as 1:34 or 1:34.5 in "Loop start" and press Apply; leave it blank for no loop.
• The format is lossy: re-import only when you need to.
• The jingles need a Caelum version with the jingle playback fix.

SOUND EFFECTS
• Select a group's .samp or .sdir file and choose Edit Sound Effects….
• Samples must be mono at the rate the list shows (FFmpeg converts if installed).
• Names in the list are hints: use Search and Play to find the sound you want.
• SMPL_MEM.ACX and space.afs are not editable (the game doesn't seem to use them).

CUSTOM SOUNDS
Custom Sounds lists every sound of the project's new creature cards, one row per sound of the base creature's figure.
Play / Stop plays what the card plays for it, Export WAV… saves it, Import WAV… gives the card a WAV of its own for it
(it goes into the pack; the base creature keeps its sound) and Use Base Sound goes back to the base creature's.""",

    "Cards": """WHAT YOU CAN EDIT
Every card also has its own row below the card files, grouped by type (Hunter SC, Arkz SC, Item, Creature, Action,
Assist cards (N)): select one to see its artwork in the picture area, its type and, for creature and item cards,
its model (double-click it in Related to open it in the Creatures or Items tab). With a card selected, Edit →
Card Stats… and Card Text… open at that card. Card Stats… also works on the card table itself. The project's new cards (Custom cards) are listed in Card Stats too, after the table's cards: Apply changes their stats and names, Restore gives them their base card's stats again; their abilities are the base card's. Card Text… lists them too ("(new card)"): Apply Page keeps their pages for that language in the project, Restore Card Text gives them their base card's pages with the new name. A line of card text holds at most 16 characters (Japanese: 9 full-width): the game breaks lines only where the text has a new line, so a longer line runs past the card. The editors mark the part past the limit in red and stop typing there; Apply and the New Card wizard refuse longer lines, except lines exactly as the disc has them. A new card name longer than a line is broken at a space in the pages made for the other languages.
CARD ART: every card picture has up to three versions: the big art of the Browse Card view (four 256x256 tiles
drawn 2x2; Story Characters have none), the full art (256x256, card viewer and previews) and the thumbnail
(64x64, card lists and the battle field). Export → Card Art PNG… saves all of them, cropped to the part the game
draws (big 512x400, full 184x145, thumbnail 58x43; the black rest of each texture is never shown). Import → Card
Art PNG… takes those sizes back unstretched and puts the black part back: the card's largest version (big art, or
the full art for Story Characters, which have no big art) makes every version, a smaller version's size replaces
only that version. Other sizes make every version, stretched to the shown parts; 2x/4x of a shown size gives
sharper textures. A whole texture (512x512, 256x256, 64x64) replaces only that version. Export → Copy to Clipboard
copies the picture in the 2D view (a card: its largest version only; a texture on the Textures tab: the texture)
for pasting into a paint program. Import →
Restore Card Art (next to Card Art PNG…) puts all versions back. The pack carries texture replacements (any disc region). Where the game
files hold the same picture for several cards (new cards all start with the "C.A.R.D Revolution" placeholder), the
pack gives the edited card its own copy (caelum_cardtex_<member>.gvm), so the others keep theirs; that needs Caelum
from 2026-11-11 or newer.
• Cost (0–7), HP, AP and TP (value 0–127, or 999 for "variable"), movement (0–9), and how each value is used \
(absolute, bonus, negative, special).
• Card names embedded in the card table (used by battle hand labels and the card details title).
• Who may use an item card (Edit Class Limits…): story characters of chosen classes (Hunters, Rangers, Forces, any \
mix; all three = anyone) or one of the game's fixed character lists. The sidebar shows it as "Can be used by". \
Other card types use that byte for their target, so the button is for item cards only.
• Existing abilities (Edit Abilities…, stock and new cards): replace an ability with one that already exists on \
another card, or change its strength (−127 to 127). The window names each ability from the card's text (for example \
Link:Snatch), shows the game's description of it, and explains the magnitude in plain words: rdm//2 means "the damage \
of the last hit, divided by 2, rounded down" ("What do the value names mean?" lists all 39). A new card's abilities \
start as its base card's.

NEW CARDS
New Card… (top right of this tab) makes a card the game never had: pick a stock card to start from (item, creature,
action or assist), then its number (one of the 51 numbers the disc leaves free), names, stats, rarity, text pages and
an optional picture. The new card plays like its stock card (same effects, range and type) and, in Caelum, shows the
stock card's 3D model. A new creature can take another model in the Model step: one with the same skeleton as the
stock figure, so the stock animations play on it (the Episode I/II models the game never uses are listed first,
e.g. the old sharks for a Booma), or a model of your own: Export the Base Creature (glTF)…, change it in Blender
on the same skeleton, Import a Model (glTF)… (it goes into the pack as new files). The Sounds step gives the new
card its own sounds: another sound id, silence or a WAV; Play / Stop plays each one. The build writes caelum_card_skin.txt and
caelum_card_sound.txt for Caelum. It is offline content: it drops in battles like other cards of its rarity, and Caelum's Debug
menu → Battle → Give card adds copies while testing. Undo removes it; the New Card welcome page lists and removes
this project's new cards. Change Card Number… (with a new card selected) moves it, with its text, art, model and
sounds, to another free number: Caelum enables several card packs together, but not two that add a card of the
same number.

NEW STORY CHARACTERS
In New Card…, start from one of the 24 Story Character cards (listed after the other cards, type "Story Character") to make a new Story Character. Caelum gives it its own row in the deck editor's character list, on its base character's side. "Auto-unlock new character" (Number and name page, on by default) gives the player one copy of the card when that list opens, because no stock quest rewards a new card; turn it off when a quest of your own gives it. The Picture page also takes the Large Portrait (the full-body picture of the character select screen) and the Strip Icon (the face strip of its row). The Model page has two steps. 1. Appearance: the base character's or any named character's; it gives the class (so the battle motions and voice) and, without a model, the look. 2. Model (optional, one of three): none (the appearance is drawn), an unused NPC model from the disc (such as rico_body.bml; 34 of them fit the players' skeleton; drawn from the disc, nothing is copied into the pack), or your own model: export the character on the NPCs tab, change it in Blender on the same skeleton and import the GLB there. Later, select the card on this tab: Import → Card Art PNG… asks which of the four pictures to replace. Online, a new Story Character works only on a server that lists the pack.

DECK IMAGE
The tiles of a new Story Character's decks in the deck editor's deck list show its Deck Image (131x93, the character's face). Without one it is made from the top of the card picture when you build the modpack; without a card picture the tiles show the base character's face. Give it its own on the New Card wizard's Picture page, or later with Import → Card Art PNG… → Deck Image; Restore Card Art takes it out again. The 24 stock Story Characters keep the game's.

STORY CHARACTER WEAPONS
Story Character Weapons… (top right of this tab) sets the weapon each Story Character holds from the start of a battle. In the original game the Arkz characters hold the weapon of one item card each (Endu: Flowen's Sword) and the Hunters characters hold nothing until an item card is played. Select a character, then a weapon item card and Give This Weapon (or double-click it), or No Weapon; Restore gives back the game's own. The weapon also picks the character's stance and attack moves; HP, attacks and other battle rules do not change. A new Story Character holds its base character's weapon (and follows that character's change) unless you give it its own. Caelum reads the changes from the modpack (caelum_sc_weapons.txt); online, only from a modpack the server provides.

NEW CARD ABILITIES
A new card starts with its base card's abilities. On the wizard's Stats and Abilities page, untick the ones the new card should not have; its text then starts without them. The abilities it keeps can be changed like any card's (Card Stats, Edit Abilities…). Abilities cannot be added.

RULES
• Existing cards keep their IDs; new cards use the free numbers up to 751 (the save's collection range).
• Abilities: only slots that already have an ability can change. Changing an ability does not update the card's rules \
text: edit that in the Text tab.
• Card names live in two places: the card table (edited here) and the card text files (Text tab, used by the GUIDE \
panel). Rename both.
• Story Characters' HP is the battle's HP setting plus the card value.
• Some abilities only make sense on certain card types; check your edits in a battle.""",

    "Text": """WHAT YOU CAN EDIT
• Card names and rules text in the card text files (TextCardE / F / G / J / S): select one and press Edit Card Text….
• The game's own menu and screen text (class names, music titles, menu labels, CPU lines) in TextEnglish / French / German / Japanese / Spanish: select TextEnglish.pr2.decoded (or .pr3.decoded) and press Edit UI Text…. Strings are listed by group and number; Find searches the text.
• Dice event names and descriptions (TextDiceE…S.bin) and battle status names and descriptions (TextStateE…S.bin): select one and press Edit Dice/Status Text….
• Shop menus and clerk lines (TextShopEnglish / French / German / Japanese / Spanish.rel): select one and press \nEdit Shop Text…. ShopMes_*.rel files are never loaded by the game, so they can't be edited.

RULES
• Page 1 holds the card's name; later pages hold its rules text.
• Keep every formatting code (such as \\tCG or \\tS) and every line break exactly where it is.
• Each piece of text between codes and line breaks can't grow longer (in bytes) than the original. Accented letters \
take one byte; Japanese characters take two.
• Use only characters that already appear in that language's original text.
• Pages, strings and translations can't be added.
• Some menu strings are shared by several screens in the original; an edit changes only the one you picked.
• The game's font is proportional, so check that long lines still fit on screen.""",

    "Battles": """THE LIST
• Download quests for the server come first, then Battle maps: one node per map number, titled from the English \
map list (11: Fossil Find 1), holding that map's language files. Then the map lists (selection indexes), the AI \
personalities and any other battle files.
• A search matches file names and map titles: typing fossil lists both Fossil Find maps with all their files.

WHAT YOU CAN EDIT
• Battle maps (Edit Map…): which cells are floor or blocked, the battle rules, and the CPU opponents' decks and AI.
• Initial start tiles (Edit Map…, shown as S plus the marker number): select one, Pick Up Start, select an empty \
interior floor cell, then Move Start Here. Facing and team assignments stay fixed. Restore Starts retains other edits.
• Warp pairs and random spots (W0-W3 and R0-R4): add, remove, or pick up and drop them on interior floor cells. \
Each warp group keeps 1-2 cells and each random group 1-8 spots. Only existing groups can be edited.
• A map's own AI tables (Edit Map… → Edit Map AI…): the numbers of the per-map AI personalities some story opponents \
use instead of a global one. Same parameters and rules as Edit AI.
• AI personalities (select aiprm.dat, then Edit AI…): the numbers behind each of the 30 CPU personalities.

MAP GRIDS
• Only ordinary interior cells can be switched between floor and blocked. Borders, start tiles, special tiles and \
cells with placements are protected.
• This changes the battle grid, not the 3D scenery: check that routes still make sense in game.
• Each language has its own copy of a map; editing one doesn't change the others.

RULES
• Any indexed map's rules can be changed: times, allowed card ranks, dice range, HP, assists, \
dice exchange and boost. Each field explains its units.
• Free-battle maps inherit every rule in stock. A value you set there is fixed for that map and locked in the \
in-game rule menu.
• "Inherit" means the player's own setting is used. Dice minimum can't exceed maximum; a maximum of 1 or 2 needs \
dice boost disabled.

OPPONENTS
• Opponent rating (read-only) shows the signed raw value used in team-rating calculations. Its effect on AI \
difficulty and valid authoring bounds remain unverified; the value stays protected, including -1.
• Edit Opponents also lets you rename a normal CPU deck. Names allow 15 encoded bytes; Japanese characters \
usually take two. Names apply only to this map language. Apply Opponent commits the name with the cards and AI; \
Reset Draft discards it and Restore Opponent restores its stock bytes. This does not rename the Story Character card.
• A CPU opponent's Story Character can be swapped for another of the same side (Hunters or Arkz) in Edit \
Opponents. Its battle lines follow the new character; every card must then be one that character uses (cards marked ! \
need replacing before Apply).
• For maps with normal CPU decks: replace cards with ones from the same Story Character's stock decks, and pick an \
AI personality.
• A deck keeps 30 cards and at most three copies of any card. Boss and special decks are read-only.

DIALOGUE, REWARDS AND DOWNLOAD QUESTS
• Edit Map… → Edit Dialogue…: the messages shown before the battle, after it and when choosing a deck, and each CPU's battle lines per situation (chance in percent, up to four lines; one is picked at random). Per language file.
• Edit Map… → Rewards and Characters…: the reward cards given on a win (up to 16), the level the post-battle drops use and the Story Characters the player may not lead with. On a disc map only this language's file changes.
• Download quests for the server (New Free Battle Quest…, top right): battle maps this project adds for Teaserv / newserv, listed at the top under Download quests for the server. Edit Map… edits them like disc maps, and their grid, start, rule, opponent, AI and reward edits reach every language file. Export → Download Quest (.mnm)… writes them for the server (see FREE BATTLE QUESTS FOR THE SERVER in the Quests help).

COM DECKS
• Edit COM Decks… (top right): the decks a player picks for a COM seat in Free Battle and at online battle tables. The game has 180, in one folder per Story Character (up to 12 each). Story battles and download quests use the decks in their maps instead (Edit Opponents above).
• Change any field of a stock deck, hide it or restore it; New Deck adds a copy of the selected deck to its folder. With Caelum a folder holds 64 decks, and this project's new Story Characters get folders too.
• A deck: name (up to 24 Latin letters or 12 Japanese characters), Story Character, AI personality of the character's side, when it becomes available and 30 cards. The card list on the right shows only cards that character can use; the game greys out a deck that breaks the deck rules (30 cards, at most 3 copies). Apply stores the deck as one Undo step.
• A deck is listed once its condition is met and the player owns its Story Character: from the start, or with a stock deck's own condition.
• Caelum reads the changes from the modpack (caelum_com_decks.txt) once its COM deck support is installed; until then the game keeps its own decks. A pick sends the whole deck, so other players need no modpack. Online, Caelum uses the file only from a modpack the server provides.

AI PERSONALITIES
• Each value is a whole number from −32768 to 32767. Names, factions and combo recipes can't change.
• Editing a personality changes every opponent that uses it.""",

    "Parameters": """WHAT YOU CAN EDIT
Particle effects: select particleentry.dat (effects 0x000-0x1FF, used in every scene) or a per-area
particleentryaNN.dat / particleentryacard.dat (effects 0x200-0x23F of that area or of the battle stages) and press
Edit → Particles…. Each effect has a name, an element mode (Emit, Spiral, Vacuum), a texture from effect_nt.gvm
(with a preview) and the fields of the game's own particle editor: emission (spread, creation interval and rate),
size and its change per frame, motion (speeds, random ranges, speed kept per frame, gravity), lifetime and fade,
colour and its change over the life, the mode options and seven flags. Hover a field for what it does.

RULES
• A table keeps its size: the game loads exactly 512 (base) or 64 (area) effects, so effects are changed, not added.
• Names are 1 to 15 plain characters; lifetimes are whole frames; other values are numbers. The grey hint is the
  disc value; the game editor's ranges are shown on hover, other values are accepted.
• Particle edits only change how effects look, so Caelum keeps them online too (like textures, models and sound).
• The AI personality file (aiprm.dat) may also appear here in older projects: select it and press Edit AI…. See the
  Battles tab's help for its rules. Other files here can be viewed and exported, not edited.

WHAT IS HERE
The list has subcategories: Particle effects, Other game data and Episode I/II leftovers (closed; tables the
shared engine still carries for the earlier games, including the Battle and Challenge mode stages, which Episode
III does not use - skip them when modding). Expand All / Collapse All (or + / -) open and close them.
Game parameter tables: particle effect tables (particleentry*.dat), the Episode I/II enemy, item, technique and mag
tables the engine still carries (with the Battle and Challenge mode stages), map-name tables and item model tables. Card pictures
and story character textures are in Textures, episode and tutorial dialogue and the chat word lists in Text, battle
cameras and CPU combo recipes in Battles, and fog, light and placement tables in Scenes.
On an Episode I&II disc the subcategories are that game's own tables: Particle effects, Enemy parameters, Item
and technique tables, Item drop tables, Map data (one node per area, as in Scenes), Battle and Challenge modes
and Other game data. The tables the Episode III list calls leftovers are in use there.""",
}

VIEW_ONLY = """Nothing in this tab can be edited yet. You can browse, preview and export what's here (Preview 3D, \
Export glTF…, Export Raw Asset…).

Model exports (Export glTF…) are static copies for viewing or reference: one mesh, no bones or animation. They can't be \
imported back. To edit a character's model, use the NPCs tab."""

HELP["Characters"] = """SUBCATEGORIES
Players, Creatures and bosses, NPCs and story characters, Objects and scenery, Effects and markers, and \
Unused (never loaded). A file's members (models, textures, motions) sit under the same group as the file.

UNUSED (NEVER LOADED)
294 files that no code or data on the disc names, so the game never loads them: mostly Episode I/II \
leftovers (the Dragon, De Rol Le, Vol Opt, Gryphon, Dark Falz, Episode I/II enemies, NPCs and field \
objects). Editing them changes nothing in game. They are free content, not free slots: export one \
(Export glTF…) and import it over a model the game does load. Select a file to see whether a loaded \
model has the same node tree; then that model's animations play on it unchanged (for example the \
Episode I/II sharks on the Booma family, the Hildebears, Rappies, Gibbons). The 35 unused NPC models can \
also start a new NPC (NPCs tab → New NPC…).

EDIT A CHARACTER PART IN BLENDER
1. Select a part model, a .nj file (plAbdy00.nj, plAhai01.nj …) or a .nj model inside a character
   BML, and press Export: glTF…. The GLB holds the part on its own bones. It has no textures: a part
   takes them from the character that wears it (edit textures in the Textures tab).
2. In Blender, move vertices or change normals, UVs and vertex colours. Keep the faces (none added or
   removed), the bones and the Custom Properties; export with Custom Properties enabled.
3. With a project open, select any part and press Import: glTF…. The Modkit finds the part the file
   names, lists what changes and every named character that wears the part, and rewrites the part file
   (one Undo step).
A whole character exported from the NPCs tab (Export Character glTF…) comes back with the same button.

OTHER MODELS
The .gj models (scenery, objects, effects, items) come back with Import: Model GLB…: a changed model and its
textures, the texture file grown with new pictures. The proportion shapes of plZsmpnj.afs (member_*.bin) are
parts like the others (Import: glTF…). GX item models that no item uses have no import: no item names their
texture file, and the game never draws them. Creatures, items and props have their own tabs too."""
for tab in ("Scenes", "Characters", "Quests", "Files", "Audit"):
    HELP.setdefault(tab, VIEW_ONLY)
HELP["Quests"] = """STORY CHAPTERS
Each story chapter (Scenario/snr_hero_NN = Hunters, snr_dark_NN = Arkz) has a script per language
(_e/_f/_g/_j/_s .bin), an NPC set (_e.dat), an object set (_o.dat) and a descriptor (hero_NN.bin).
Outside story mode the city uses Scenario/battle_off (and battle_on during a card battle).
Select a file and look at the Related list to jump between them and to the city scene.

NPC AND OBJECT PLACEMENTS
The details panel lists what a set places. Two ways to edit it (a project is needed):
• Edit → Placements… opens a table. Select a row, change it on the right, press Apply;
  Duplicate / Delete add or remove rows; Save to Project stores the set as one Undo step.
  Positions are game units (10 = 1 m); facing is degrees around the vertical axis.
  Copy (next to Apply) puts every setting below Class on the clipboard, exactly; Paste writes them onto the
  selected placement (its class stays) at once, as Apply does. NPC settings paste only onto NPCs, object onto objects.
• Export → Placements GLB… asks how to show them: Arrows Only (one arrow per NPC/object)
  or Meshes + Textures (each drawn with its NPC or prop model, turned as the game turns it;
  placements without a known model keep their arrow). The file holds only the placements,
  under "Caelum placements", at the positions of the scene's own GLB: import it into the
  Blender file of the city (or lobby/stage) scene (Export → glTF… on its render file), with
  no second copy of the scene, its collision or fog.
• In Blender move and turn the placements (around the vertical axis only): the arrows, or the
  objects named with the placement number when models are shown (not the model inside them).
  Duplicate them with Shift+D to add NPCs/objects, delete them to remove, and change their
  custom properties. Export GLB with Custom Properties.
  Import → Placements GLB… on the same set reads positions, facing and custom properties
  (never the models' geometry), shows the changes and applies them.
• Below the form, Model names the model file the game draws for the selected placement and the
  archive it is in (Card City doors: each variant's own door). Show in Props Tab opens it in the Props tab;
  for an NPC, Open NPC Model opens it in the NPCs tab. "One or more of" lists the models a class may draw.

NPC FIELDS (from the game's own map editor)
• Class, position and facing: what the NPC is, where it stands and which way it looks.
• Show when flag set / Hide when flag set: 0 = none; numbers from 1000 use the second flag set.
• Object number: the number scripts use for this NPC (as a speaker and as a target).
• Message label: the script label that runs when the NPC is talked to.
• TYPE (movement): 0 stands, 1 wanders up to WORK 1 units from its place.
• Angle X: the model number of scientists and aides.
• Block / Wave: the spawn group. Keep Block 1 and Wave 0 for NPCs; other waves only appear
  through a script (construct_delayed_enemy).
What every field does in detail:
[[npc_parameters]]

OBJECT FIELDS
• Scale X/Y/Z and WORK 1-3: each class reads them its own way; the form names them and says
  what the class does.
• Shop generators use WORK 1 as the shop number.
• Block / Wave: keep them unless a script creates the group later (construct_delayed_object).
• A set holds at most 455 NPCs or 481 objects (32 KB per set).

WARPS
Two kinds of warp move players. A map warp moves them inside the loaded scene, with no loading
screen, to Destination X/Y/Z (the Scale fields: a world position in game units, 10 = 1 m), facing
WORK 1 on arrival (65536 = 360°). An area warp loads another area (loading screen): the area
number is WORK 1. Other warps choose the destination themselves (a menu, a fixed place) or are
only decorations. How each type reads its fields:
|Type|Goes to|Scale X/Y/Z|WORK 1|WORK 2|WORK 3
|Map Force Warp (697)|same scene|destination|facing|floor number|1 = hide number
|Map warps (Ep. I&II)|same scene|destination|facing|see full chart|see full chart
|Area warps (Ep. I&II)|another area|-|area number|-|colour / mode
|City Area Warp (68)|the card lobby|-|ignored|-|-
|Warp Lobby (385)|lobby list|-|-|1 = hide beam|-
|City Warp Off, Card City Map Warp 0-2|decoration|-|-|-|-
Episode III's own chapters and lobbies place only Warp Lobby, City Area Warp and the decorations
(City Warp Off 45 times, the Card City Map Warp pads 47 times). Map Force Warp comes from Episode
II's Control Tower (Episode I&II Plus quests 27-29) and is never placed in Episode III, but it works
in the city's class table: place it for a teleport inside a city. The
Edit Placements form names each class's fields and says what it does. Every type, both games:
[[warps_ep3]]
[[warps_ep12]]
[[collision_relationships]]

[[decorative_objects]]

LOBBY MAP FORCE WARP (CAELUM)
Map Force Warp (697) is available in the city and lobby Placements lists, including custom lobbies.
Position is the source; Destination X/Y/Z (Scale) is the target. WORK 1 sets arrival facing; use
WORK 3 = 1 to hide the floor-number banner. No sample warps or visible pads are added automatically.
Add a separate decoration if wanted; see DECORATIVE OBJECTS. For online placements, use the server's
lobby modpack and updated Caelum clients. Other city-only classes are not unlocked by this feature.

LOBBY CARD CITY WARP PADS (CAELUM)
The three Card City Map Warp pads (723, 729, 739; the animated rings of the city's map warps) are in the lobby
Placements lists too, including custom lobbies. They are decoration only: pair one with a Map Force Warp for a
working warp. When a lobby set places one, Caelum loads the city's bm_obj_card_city.bml for the lobby, in its PC
memory (under 1 MB), and frees it when the player leaves. For online placements, use the server's lobby modpack.

BLENDER POSITIONS IN GAME UNITS
The Placements window shows game units; every GLB the Modkit writes (scenes, placements, characters, NPCs) uses
1 Blender metre = 10 game units. Blender turns the file's Y-up axes into its own Z-up axes, so a point at Blender
location (X, Y, Z) is, in the Placements window: X = Blender X x 10, Y (height) = Blender Z x 10,
Z = -(Blender Y) x 10. Example: Blender (25, 25, 25) is X 250, Y 250, Z -250. This holds for a placement's
position and for a warp's Destination X/Y/Z alike (Export / Import Placements GLB converts positions this way).

EPISODE I&II QUESTS
On an Episode I&II disc each offline quest is listed under Offline quests with its scripts
(Quest/questNN_<lang>.bin) and its placement file questNN_j.dat (disc root; one file for every
language). The file holds an object section and an enemy section for each floor the quest visits,
plus wave events, which are kept as they are. Placements… on it opens Edit Placements with a Section
list: pick a floor's objects or enemies, edit them as in any set, and Save to Project stores the
whole file as one Undo step. Types come from that floor's table in the quest's episode (quests
27-29 of the Plus discs are Episode II). Export Placements GLB… asks for the section and writes that floor's
placements (import the file into that floor's scene in Blender); Import Placements GLB… reads the section from the
file and stores the whole quest file as one Undo step. With Meshes + Textures the objects are drawn with their
Props tab models (enemies, and object types with no model, keep their arrow).

CITY COUNTERS (SHOP GENERATOR)
A Shop Generator makes a counter usable: when the player stands within 20 units (2 m) of it, faces it
and presses A, it opens the counter its WORK 1 names. The counter's model is a separate object, and
Scale, angles and WORK 2-3 are not read. Every Episode III city set has 7, 8 (one or two), 9, 10
and 11; the online battle city also has 13.
|WORK 1|Counter|Opens
|7|CARDEDIT|deck editor
|8|COUNTER_A|battle counter (Battle Preparation Menu)
|12|COUNTER_B|battle counter, a second group with its own seats
|9 / 10|CARD TRADE L / R|card trade, left / right seat
|11|CARD AUCTION|card auction
|13|GACHAGACHA|card gacha
|0-6|DUMMY0-6|nothing (unused slots)
Other values remove the generator. Changing WORK 1 changes what the counter opens: a battle counter
set to 7 opens the deck editor.

SCRIPTS AND DIALOGUE
Select a chapter script (map_city_scenario_..._e.bin = English; f French, g German,
j Japanese, s Spanish) and press Edit → Dialogue / Script…. The left list shows every label, who
starts it (an NPC whose Message label it is, or the labels that call it) and its first line.
The listing shows the label's instructions; message lines are blue. The speaker of a
message is the NPC whose Object number matches. Without a project the window is read-only.
With a project open, edit the dialogue there: select a line, change the text,
press Apply Line, then Save to Project (one Undo step). Line breaks are kept as typed;
markup like <color 4>…<color 0> and <name hero> stays as text. Each language is its own file.
From Edit Placements…, an NPC's "Show Script" button opens its Message label.

SCRIPT INSTRUCTIONS
With a project open, the text box of the Script window is editable: one instruction per line,
"label N:" before the instruction a label starts at, "#" for comments. Arguments follow each
instruction's fixed layout: rN = register, label N = jump/call target, numbers (decimal, 0x hex,
or with a "." for a float), "text" with \\n (new line), \\" (quote), \\\\ (backslash) and \\xNN (a byte). The arg_push… lines feed the instruction
after them (e.g. arg_pushl 1000 / arg_pushs "Hi" / message). Press Assemble Label: errors name the
line; unknown instructions, wrong argument counts and jumps to labels that do not exist are refused.
You may add labels (label numbers up to 65535). Export Script Text… / Import Script Text… edit the
whole script in any text editor. Save to Project stores it as one Undo step.
Flags: gset N / gclear N / gget N, rM set, clear or read story flag N (0-8191).

STORY FLAGS
The Flags… button (top right, Quests tab) lists the 8,192 story flags. Names come from the game code where it gives a
flag a meaning (5000/5001 Entry Counter open, 8000/8001 story cleared, 8004/8005 chapter won,
8006/8007 chapter reward given, 6000+ story unlocks, 2NNN map m000NNNp offered, 4NNN map won)
or from the range the game resets: Hunters 50-499 story / 500-999 chapter, Arkz 1050-1499 /
1500-1999 (chapter flags are cleared at every chapter start). Select a flag to see where the
English scripts set, clear or test it; double-click to open that label. With a project open you
can give flags your own names; they appear as comments in the Script window (comments are
ignored when assembling) and are saved with the project.

NEW QUESTS
The New Quest… button (top right, Quests tab, with a project open) first asks which kind of quest to make: a story
chapter or a Free Battle quest (see FREE BATTLE QUESTS FOR THE SERVER). A story chapter is made from an existing
one, step by step. The game plays chapters by number, one after another, so the new chapter comes after the last
chapter of its side (Hunters 23, then 24, …); you choose which of the last chapter's ending battles lead on to it (or
leave it unlinked). Its files are copies of the template's with new names, so the template stays as it is. You can
change its battle maps (the copied scripts follow) and opponents and pick the story characters decks may use. Maps
an earlier chapter already played have their offered/played/won flags cleared once when the player first enters
the new chapter (recommended; the copied script then starts as the template's did). Afterwards the chapter is in the
Quests list: edit its descriptor, script, dialogue and placements like any chapter. Undo removes it.

FREE BATTLE QUESTS FOR THE SERVER
A Free Battle quest is a battle map: a free battle, or a quest with CPU opponents, their dialogue and reward cards.
Teaserv / newserv offer such maps under Download quests (and in the online battle list) and send them to the player's
game, so players need no modpack. New Quest… > Free Battle quest makes one from a disc battle map or from a server map
file (.mnm, such as Teaserv's system/ep3/maps/download-final/e901-gc3-e.mnm; its other language files come along).
Give it a map number no disc map uses (1000 and up also avoids Teaserv's own 500-971), its names, location and
description per language, its kind and its stage; the grid, CPU decks, dialogue, rules and rewards start as the
template's. It is listed in the Battles tab under Download quests for the server (New Free Battle Quest… there
makes one too): Edit → Download Quest… changes those texts, kind and stage,
Edit → Map… the grid, starts, rules, CPU decks and map AI (every language follows), with Edit Dialogue… the
three messages and each CPU's battle lines (per language), and with Rewards and Characters… the reward cards,
the drop levels and the Story Characters the player may not lead with;
Export → Download Quest (.mnm)… writes e<number>-gc3-<language>.mnm into a server category folder
(system/ep3/maps/<category>/, with a category.json when it has none) - restart the server to list it. Build Modpack
leaves these maps out. Every language of one map shares its gameplay data (the server takes no version that differs
elsewhere), so two disc maps (512, 532) leave their Japanese version out.

CHARACTER EPISODE TEXT
The manga cutscenes of the character episodes (Scenario/<character>NN_<language>.bin, one file per language) are under
Character episode text, one row per episode. Edit → Episode Text… lists the messages the scene shows; select one, edit
it and press Apply, then Save to Project (one Undo step). {page} starts a speech page, {wait} waits for the button and
ends the page, a line break breaks the line, \t starts a colour code (\tC1 highlight, \tC0 normal); a page may continue
in the next message. The text box does not wrap, so keep lines about as long as the game's (the window warns about
longer ones). The pictures, timing and music stay as they are; the music cues are chosen in the Audio tab.

STORY GRAPH
The Story Graph… button (top right, Quests tab) draws both campaigns: one box per chapter with its battle maps. Green means
winning there moves to the next chapter (arrow), red ends the story, blue chains into another map,
grey keeps the chapter going; ♪ marks a character episode. Click a chapter for who offers each map
(script labels), every outcome and the game-wide flags its script uses; Open Chapter… / Open Script…
jump there. Export Graphviz (.dot)… saves the graph for other tools. It reflects your project's edits.

CHAPTER DESCRIPTORS
Select hero_NN.bin / dark_NN.bin and press View → Chapter…. Battles: one row per outcome — the map,
the opponent it applies to (ALL = any), what winning does (NEXT chapter, END of story, CHAIN to
another battle), the flag set when won, and the files it plays: event files for scenes 0x14 / 0x15
(character episodes such as silfer01) and a CPU chat file. Maps: the chapter's battle maps, offered at
the Entry Counter while flag 2000+map is set (the chapter script sets them). Characters: the story
characters a deck may use (flag 6000+n). "Reward" is the value a flag gets when the chapter reward
is granted. With a project open everything is editable; Save to Project stores it as one Undo step.
City: a Hunters chapter's story city is Normal (map_city00) or Alternate (map_city02, the city of
chapters 17-18). Arkz chapters always use map_city01. Replacing map_city02's scene in the Scenes tab
changes it for every chapter that uses it.

NOT IN THIS TAB
QtOff*.rel (Files tab) are Episode I/II offline quest and Challenge lists left on the disc; Episode III
never loads them, so they are listed as unused and only exported raw."""
ONLINE = """

ONLINE PLAY
Online, Caelum keeps the looks and sound of the packs you installed yourself: replaced textures, models, scenes, motions,
2D screens and audio. Gameplay changes (cards, battle maps and their rules, AI, story scripts) and text are switched
off online, so every player plays by the same rules; packs the server asks for are used as before. Build Modpack's
status line says how much of a pack stays active online.

SAVEFILE TOOLS
File → Savefile Tools (with a disc loaded; no project needed) lists the characters in Caelum's memory-card saves: name, class, section
ID, level, region and card. Tick some and press Export GLTF to write each as a skinned .glb into a folder you choose,
with its class's parts, colours and the body proportions from character creation (as shape keys). "Include animations"
(on by default) adds the class's motions, as in the NPCs tab; it takes about 17 seconds per character. The models come
from the loaded disc. Saves are only read."""
HELP["Creatures"] = """WHAT THIS TAB SHOWS
One row per creature and boss card: the model its battle figure draws (Booma, Hildebear, the four bosses…). The game
picks it per card in each creature's own figure code; the Modkit lists what that code loads. Several cards can share
files: Booma, Gobooma and Gigobooma each have their own model but share one motion file; a boss may appear on two cards.

USING IT
Select a card: the 3D view previews its model, the details list the model, motion and texture files, and Related
opens the card (in the Cards tab), each file, and other cards that use the same model. Preview 3D and Export glTF…
act on the model. Editing a file changes every card that uses it.

REPLACING A CREATURE'S MODEL
1. Export → Creature glTF… saves the creature on its skeleton, with its motions as muted NLA tracks after a
   "Rest pose" animation.
2. In Blender, delete its mesh and model anything. Parent your mesh to the exported armature (Ctrl+P → With
   Automatic Weights is fine) so the creature's motions still move it. Keep the bone names.
3. Export GLB (Custom Properties on), select the same card and press Import → Creature GLB….
The review lists the triangles, new textures and everything that shares the files: other cards with the same model,
and other BML files that load the same texture file. One Undo step. Images identical to the creature's own textures
reuse them; others become new textures (power-of-two, up to 256) in its texture file, which may be at most 225 KB.
Two creatures use another model format and cannot be replaced yet.

ANIMATIONS
Export → Creature glTF… asks where to save and has "Include animations (if found)": ticked, the creature's motions come
along as muted NLA tracks after a "Rest pose" animation. Edit a motion's keys in Blender, export the GLB and press
Import → Creature GLB…: the bones you changed are written into that motion, every other key stays as the game has it.
A model you did not change stays as it is; a new model and its edited animations come in together. Motions are shared: Booma, Gobooma and Gigobooma play the same ones. Six creature motions use another
kind of rotation key and are left out of exports.

LINKS WITH CARDS
In the Cards tab every card has its own row (under its type, e.g. Creature cards (N)); a creature card's Related list
opens its model here.
The card stats window (Edit → Card Stats…) has Open Model for the selected card.

CUSTOM CREATURES
The project's new creature cards (New Card…) are listed first, under Custom Creatures. A new card draws its base card's
model until it gets one of its own: select it, Export Creature glTF…, change the model in Blender on the same skeleton
and Import Creature GLB…. The model becomes a new file in the pack, so the base card and every other card keep theirs;
Use Base Model drops it again. Its sounds are in Audio > Custom Sounds, and the card's Related list opens both.

LIMITS
Worked out for the PAL disc. Story characters' cards draw player models (NPCs tab); action and assist cards have no
model. Replacing a creature model is not checked in game yet.

EPISODE I&II DISCS
On an Episode I&II disc the tab lists every enemy and boss model by creature: the BML archive the enemy's own code
loads, its Ultimate archive, its split-screen archive (Episode II) and the online event Rappies, read from inside the
area GSL archives as the game does. Select one to preview it with its textures and motions; Export glTF… writes it
with its motions. Import Creature GLB… brings it back as on Episode III: a changed model on the creature's skeleton,
its textures (the GVM inside its BML grows with new pictures) and edited motions; the BML is rebuilt inside its area
GSL, and every identical copy of the GSL changes too. Models without a texture list of their own (Canadine, De Rol
Le) keep the textures they have. GX creatures (Sinow Berill) come back with Import Model GLB…."""
HELP["Items"] = """WHAT THIS TAB SHOWS
One row per item card: the weapon, shield or mag the story character holds when the card is equipped. The game finds
the card in its equip tables, turns it into a PSO item, and loads that item's model from ItemModel.afs and its
textures from ItemTexture.afs (members picked through ItemPMT, as in Episode I and II).

USING IT
Select a card: the 3D view previews the item with its own textures, the details give the item code and the archive
members, and Related opens the card (Cards tab), the model and texture members, and other cards with the same model
(several cards share one weapon model). Preview 3D and Export glTF… act on the model. Editing a member changes every
card and item that uses it.

REPLACING AN ITEM'S MODEL
1. Export glTF… saves the item model with its textures.
2. Model anything in Blender (no skeleton needed); give materials Base Color images.
3. Export GLB and press Replace → Item Model from GLB… with the card selected.
Images identical to the item's own textures reuse them; others are added to its texture file. Items must stay small:
the game gives each item model about 11 KB once loaded (a few hundred triangles); the review shows how much it uses
and a model that does not fit is refused. Weapons with extra parts (a second blade, effects) keep those parts.

ANIMATIONS
Four items are animated in the game files: Dark Bridge, Rabbit Wand and the Naga and Sato mags. Their Export glTF…
dialog has "Include animations (if found)": ticked, the file holds the model on its bones with its animation. Edit it in
Blender and use Import → Item glTF… to write the edited animation back. Every other item has no animation: its export
dialog shows the box greyed out, and models are replaced without animations.

LINKS WITH CARDS
A card's row in the Cards tab links here from its Related list; the card stats window (Edit → Card Stats…) has Open
Model for the selected card.

LIMITS
Worked out for the PAL disc. A few item cards have no model of their own (ItemPMT gives them none), and some use a
card's own texture instead of an ItemTexture.afs member; the details say so.

EPISODE I&II DISCS
On an Episode I&II disc the tab lists every weapon, shield and mag with a model, by the game's own names: ItemPMT
gives each item its ItemModel.afs and ItemTexture.afs members. Frames and units have no model. Select one to preview
it; Export glTF… writes it. Replace Item Model with GLB… replaces a weapon, shield or mag model with its textures
(ItemTexture.afs grows with new pictures); an animated item (Naga, Rabbit Wand) brings its edited animation back with
Import Item glTF…."""
HELP["Props"] = """WHAT THIS TAB SHOWS
The props of the city, the CARD lobby and the battle stages: doors and warps, labo furniture, the lobby fountain,
aquarium and jukebox, the battle stages' moving parts and the battle board grid. The Modkit runs each area's own load
list (the routines the game calls when the city or lobby loads) to see which model files load, and the object tables
to see which object class draws each model. One row per model, grouped by area.

LOBBY DECORATIONS
The decorations the lobby event turns on: the Halloween pumpkins, the Christmas tree, Easter eggs, the wedding bell,
New Year pine, spring/summer curtains and the like. The server picks the event (newserv / Teaserv: the $event command,
or LobbyEvent / LobbyEvents in its config) and sends it to every client in the lobby. Each row says when it shows. The
big centre piece of a lobby is one model per event (bm_obj_lobby_main.bml); pumpkins, bell, curtains and stained glass
are objects that the lobby's object sets place and that appear only during their event. Most lobby decorations draw
with one shared texture file, obj_lobby_main.GVM.

USING IT
Select a prop: the 3D view previews it with the textures the game binds, the details say which object classes draw
it, when it shows, which texture file it uses and where it is placed. Related opens the model file, the texture file,
the animation (if any), each object set that places it and the other models of the same file.

REPLACING A PROP
Export → glTF… saves the prop for Blender. Model anything in its place (same position and size as a guide), export a
GLB (Custom Properties on) and press Import → Model GLB…. Any topology, materials and textures: images equal
to a texture the prop already draws with keep it, others become new textures. A prop with its own texture file grows
that file; a lobby decoration adds its new textures to the end of obj_lobby_main.GVM, so every other decoration keeps
its own. The review lists triangles, materials and new textures; one Undo step. Chunk models (.nj: the pigeons, the
city ship) are exported and their textures can be edited, but are not replaced yet. Editing a model changes every
object that draws it (all city doors share one file).

EPISODE I&II DISCS
On an Episode I&II disc (original, Europe or Plus) the tab lists the loose prop files: bm_obj_*, bm_fs_*, fs_obj_*,
bm_o_* and the like (bm_obj_city_common.bml holds the Pioneer 2 doors and warps). Each object type of the area
tables is linked to the prop file its own code names (worked out from the USA executable; the other versions place
the same files) and to the models it draws: a warp is its base and its beam, a city door its own model of the
shared city file. Groups are areas (where the object sets place the prop most); Other prop files are files no
object type names (scenery, bosses, events). Preview, Export glTF… and the texture tools work, and Import Model
GLB… replaces a prop model: with the GVM of its own BML entry, or with the textures of another entry's GVM it draws
by name or by number (new pictures are added only where the model has a texture file of its own). The jungle rocks
(bm_o_rock_jungle.bml) hold no textures the Modkit can find, so they cannot be replaced. Export Placements GLB… with
Meshes + Textures draws these models (Quests tab).

ONLINE (THE LOBBY)
The lobby is online. A new model or texture in your own modpack shows for you there (it is a cosmetic file). New
placements in the lobby's object sets reach the lobby only through a pack the server requires, so that every player
sees the same lobby.

LIMITS
Worked out from the PAL game. Props are replaced, not added: the game places only the object classes of its own
tables, and the lobby events and their decorations are fixed (edit the existing ones). Battle stage props with
several texture files are previewed by texture name and cannot be replaced yet."""
HELP["Files"] = """Files lists every file on the disc for browsing and raw export (Export Raw Asset…). Editing happens \
in each category's own tab; open its Help for the rules.

BATCH EXPORT
Batch Export (top right) exports a whole set at once into a folder you choose, with a progress window; Cancel stops \
after the current file, and at the end the window says how many files were exported.
- Export All Card Artwork: every card's picture as PNG at its largest size (big art 512 x 400, else the full art \
184 x 145), named after the card (Japanese names on a Japanese disc). Placeholder pictures and repeated pictures are \
left out. With a project open, edited card art is exported as it will show.
- Export All Music Tracks: every music track and jingle as WAV, named after its stream (lobby.wav ...), with its loop.
- Export All Textures: every texture of the disc as PNG, under the name Caelum and Dolphin match a texture-pack PNG \
by (tex1_<width>x<height>_<hash>_<format>.png, as Dolphin's Dump Textures writes them), sorted by use into \
Cards, UI, Scenes, Characters, NPCs, Creatures, Items, Props, Effects, Characters - Ep1&2, Objects - Ep1&2 \
(Episode I/II leftovers the game still names) and Other (by the tab that lists the file, else by its name), one \
folder per disc file in each; a texture used in several \
places is written once, in the first of these groups. Edit or upscale a file (keep its shape), keep its name, and put it \
in a modpack's texturepack/ folder (subfolders are fine): it replaces that texture in game, without playing through \
the game to dump it. The disc's pictures are exported, not the project's edits. Colour-indexed textures without \
their palette are left out (Caelum's Dump Textures option writes those). Works on Episode I&II discs too (Dolphin \
texture packs); the card art and music exports need an Episode III disc.
Files with the same name in that folder are replaced.

MOTIONS
The two groups at the top list the player motions (PlyMotionData.rlc) and the town NPC motions (PlyMotionNpcTown.cpt):
frames, bones and where the game plays each one; Related lists who plays it. Motions are edited through a model that
plays them: see ANIMATIONS ARE EDITED THROUGH A MODEL in the NPCs tab's Help."""
HELP["Audit"] = """Audit shows what the Modkit found on the disc: formats, counts and anything it couldn't read. \
Nothing here is edited."""


LANGUAGE_NOTE = "LANGUAGE\nLanguage (menu bar) switches the Modkit's own interface between English, Japanese, Spanish, German and French at once; the choice is kept for the next start. Without a choice the Modkit follows your system's language when it is one of these, else English. It does not depend on the disc: any disc (PAL, USA or Japan) can be edited in any interface language, and it changes nothing in the game's files or in which language the game uses."


FLY_NOTE = "\n\nFLYING THROUGH A SCENE\nIn this tab the 3D preview flies instead of orbiting: click it to capture the mouse, then look around with the mouse and move with W / S (forward / back), A / D (sideways) and Q / E (down / up). Shift is four times faster, the wheel sets the speed, Esc releases the mouse. You fly through walls; selecting another scene starts again inside it."

SOUND_NOTE = "\n\nOPENING A SOUND\nDouble-click a sound effect row (a .samp or .sdir of sound.bin, or a Battle announcer line) to open it in the Sound Effects window, as Edit Sound Effects… does."
JUKEBOX_NOTE = "\n\nJUKEBOX AND NEW MUSIC (CAELUM)\nNew Music… (top right of this tab) adds a music track the game never had, from a WAV, or an MP3 when FFmpeg is installed. It gets a music number from 10 up and a label, and joins the game's music list through the modpack's caelum_music.txt, which Caelum reads (the original game ignores it).\n• Story city: Choose Track… on a chapter's row also offers the new music tracks; quest scripts play them with set_bgm and the music number.\n• Battle stages: Choose Track… on a stage's row picks any track for every battle on that stage; Restore Track Choice gives it its own track back.\n• Edit Jukebox… sets the online lobby jukebox's price per song (the game charges 100 Meseta; the help window shows the new price) and adds songs after its 52, each playing a stock track or a new one, with its own label. The added songs are listed under By scene > Jukebox. Online they work only when the server provides the modpack (Teaserv: system/caelum-modpacks.txt): a pack the player installed is switched off online, so the server decides the price.\n• New Music… lists the project's new tracks on its Welcome page: rename or remove them there, or with Undo."
CITY_NOTE = "\n\nNEW CITIES\nNew City… (top right of this tab) adds a city scene for the offline story: a copy of the Hunters city, the Arkz city or the alternate Hunters city, listed under City scenes > Custom cities to edit like any scene. A story chapter loads it in place of its own city when you choose it in the chapter's Chapter window (Quests tab, View Chapter…, City scene); several chapters can share one, and each keeps its own city's lights, music, objects and NPCs. It needs Caelum, which reads caelum_cities.txt from the modpack."


CHARACTER_NOTE = ("\n\nCUSTOM CHARACTERS (CAELUM)\nNew Character… (top right of this tab) makes a character file of your own: a copy of one of the game's "
                  "character files under a new name. Pick the character to copy from the list (choose a group or type part of a name in "
                  "Search; names are shown where the Modkit knows them, such as Booma or Female NPC), then type a name using letters, "
                  "digits and _. The copy appears under Custom Characters at the top of this tab. Preview it, export it to Blender "
                  "(Export glTF…), bring your changed model back (Import glTF…) and replace its textures, exactly as with the game's "
                  "own characters. The original is never changed. To remove a custom character, open New Character… again and use "
                  "Remove selected; Undo also takes it back.\n\n"
                  "The game does not show a custom character by itself. It is meant for a server: a Teaserv concert shows it in a "
                  "lobby as the performer. Build the modpack, add the pack to the server's mod list, and in the concert settings "
                  "put the character's file name in \"model\" and one of its animations (a name ending in .njm) in \"motion\". "
                  "Choose a character whose file holds animations (the Animations column in the list), or it will stand still.")


PLUS_NOTE = ("\n\nEPISODE III PLUS\nFile → Convert Plus Mod… turns the files of the Episode III Plus mod into edits of this project "
             "(a project made from the European or USA disc). Choose the mod's folder (the one with PsoV3.dol, or the folder "
             "that holds its \"root\" folder) and press Check: the window lists what will change. Convert writes it all as one "
             "Undo step: the Plus card table, card text and changed card pictures, its COM decks and its game rules (cards per "
             "pack, the cards of a new save, the deck editor's card order, the deck check turned off and two extra sound chat "
             "sounds). Plus replaces the project's own changes to these. Caelum plays the game rules from the modpack's "
             "caelum_game_rules.txt; the original game ignores them.")


MULTI_EXPORT_NOTE = """

EXPORTING SEVERAL MODELS
Select several rows: Ctrl+click adds or removes one, Shift+click selects a range, and Ctrl+A selects every model in the open groups (use the search to narrow the list first). Export then shows Selected Models as glTF…, which saves each one as its own .glb file in a folder you choose, the same file its own export makes. A window shows the progress; Cancel stops after the current model. Files of the same name in that folder are replaced after you confirm. The preview and details follow the row you added last; to import, replace or edit, select a single row."""


def text_for(tab):
    viewport = ''
    if tab in ('Scenes','Characters','NPCs','Creatures','Items'):
        viewport = ('\n\n3D PREVIEWS\nLeft-drag to rotate; hold the middle mouse button and drag to pan; use the wheel to zoom. The GPU preview keeps textures visible while moving. '
                    'The heading identifies GPU, native software OpenGL or the slower CPU fallback. '
                    'Textures wrap as the game sets them, per axis: repeat, mirror (every other copy flipped) or clamp (the edge texels stretched); glTF exports carry the same setting as texture samplers, and Blender shows it on the Image Texture node (Repeat / Mirror / Extend, per axis through the importer\'s UV nodes). '
                    'First loading takes longer; repeated previews reuse cached data. Restart Modkit after updating its native helpers.')
    # The interface language (Language menu). Each piece is one translated text; tr_text falls back to the piece's
    # paragraphs (then lines), so a help text built from several texts, or one paragraph changed later, still shows
    # the translations the tables hold.
    from .i18n import tr_text as tr
    return (tr(HELP.get(tab, VIEW_ONLY)) + (tr(CITY_NOTE) if tab == 'Scenes' else '') + (tr(CHARACTER_NOTE) if tab == 'Characters' else '') + (tr(SOUND_NOTE) + tr(JUKEBOX_NOTE) if tab == 'Audio' else '') + tr(viewport) + (tr(MULTI_EXPORT_NOTE) if tab in ('Scenes', 'Characters', 'NPCs', 'Creatures', 'Items', 'Props') else '') + (tr(FLY_NOTE) if tab == 'Scenes' else '') + "\n\n" + tr("PROJECTS AND PACKS") + "\n" + tr(GENERAL) + tr(ONLINE) + tr(PLUS_NOTE)
            + "\n\n" + tr(LANGUAGE_NOTE))


# Quests tab > NPC FIELDS > NPC Parameters: what each NPC placement field does (traced 2026-11-23 in TObjNpcBase,
# 800A6A3C Update and its state handlers, checked in a running city; pso_ep3_caelum_modkit_npc_parameters.md).
NPC_PARAMETERS = """NPC PARAMETERS
What each setting of an NPC placement does, from the game's own NPC code and checked in a running
city (Hunters chapter 1, with placements changed for the test).

MOVEMENT (TYPE)
|Value|The NPC|WORK 1
|0|stands on its spot; after a talk it turns back to the facing it was placed with|not used
|1|wanders: walks to random points around its placed position, then stands a moment|how far it may go (game units)
|2|walks one of the game's two built-in routes, over and over|route 0 or 1
|3|the same route, stopping now and then|route 0 or 1
Other values count as 0 (the game keeps TYPE between 0 and 3).

Wander (1): each new point lies exactly WORK 1 units from the placed position, in a random direction,
and must be more than 10 units from where the NPC stands, or it waits and picks again. It walks
slowly there, stops on arrival or when it bumps into something, stands for 120 frames and picks
the next point. With WORK 1 = 0 it never moves: the Governor and the two Scientists on the
chapters' stage use TYPE 1 with WORK 1 = 0. The Aide at the Hunters' city centre (WORK 1 = 20) is
the NPC seen walking around.

Routes (2 and 3): the two routes are fixed points in world coordinates built into the game
(25 and 7 points). They do not fit any Episode III city (they lie 40 to 85 units above its floors)
and no Episode III placement uses TYPE 2 or 3, so use 0 or 1. Any WORK 1 other than 0 or 1 makes
the NPC stand still. Type 3 walks 900-1080 frames, then stops for 90-120 frames.

A walking NPC stops while a player is with it (talking) and walks on afterwards.

WORK FIELDS
WORK 1: the wander distance (TYPE 1) or the route (TYPE 2 and 3); not used with TYPE 0, even though
stock placements hold 10 or 20 there.
WORK 2: Show when flag set. 0 = always shown. Numbers from 1000 use the second flag set (number
minus 1000).
WORK 3: Hide when flag set (same numbering). When both are 0 the NPC is always shown.
WORK 4: Object number: the number scripts use for this NPC, as the speaker of a message and as a
target.
WORK 5: Message label: the script label that runs when a player talks to the NPC. 0 or less: it
cannot be talked to.

SPAWN GROUP: BLOCK AND WAVE
Wave: keep 0. When a city loads, only NPCs of Wave 0 are created; an NPC with another Wave appears
only when a script runs construct_delayed_enemy with that block and wave (no Episode III script
does). Tested: an NPC set to Wave 1 was missing.
Block: a city creates its NPCs whatever their Block (tested with Block 2); every stock placement
uses Block 1, so keep 1.

OTHER FIELDS
Facing (Angle Y) is the NPC's direction. Angle X is the model number of scientists and aides (the
form names it); Angle Z is not used by town NPCs. ID is not read by any NPC code found. ID NUM is
the number of sub-objects the game reserves for the placement (0 = the class's own count, filled in
when the set loads). Keep both 0, as in every stock placement.
"""

# Help subpages, opened from a link line "[[key]]" in a tab's help (gui.show_help): {key: (title, text)}.
PAGES = {
    "npc_parameters": ("NPC PARAMETERS", NPC_PARAMETERS),
    "decorative_objects": ("DECORATIVE OBJECTS", DECORATIVE_OBJECTS),
    "decorative_catalog": ("PARTICLE AND SPRITE CATALOG", DECORATIVE_CATALOG),
    "collision_relationships": ("COLLISION RELATIONSHIPS", """COLLISION RELATIONSHIPS
These notes describe Episode III's Deck Collision, Shop Generator and Map Force Warp objects.
An invisible interaction region does not necessarily need a separate collision placement:
Shop Generator and Map Force Warp each check the player's position themselves.

DECK EDIT: SHOP GENERATOR
Place a Shop Generator (type 64) and set WORK 1 to 7 to open the Deck Editor. The generator
has no visible model. Its Position is the interaction point: the player must be within
20 game units (2 m), face toward it and press A. This distance includes height. The player's
state must also allow the menu to open; it will not open over another busy interaction.

No Deck Collision is required. There is no matching ID, assignment, nearest-object search or
overlap rule linking a generator to a Deck Collision. Placing them together, next to each
other or inside one another does not pair them. The generator's own Scale, angles and
WORK 2-3 do not change its interaction region; WORK 1 chooses the menu.
If you want a visible counter or sign, place its visual object separately.

WHAT DECK COLLISION DOES
Deck Collision (type 88) is a separate, invisible proximity region. Its Position is its
centre and Scale X is its radius in game units. Its distance check uses X/Z (horizontal
position). It tracks proximity state for the first four player slots, but does not open
Deck Edit, and the native Deck Edit Shop Generator does not read that state.

Do not add it as a required companion to a Deck Edit generator, or assume several copies
will be assigned to different generators. For a normal Deck Edit station, use the generator's
own position and interaction range.

MAP FORCE WARP: WHERE TO WALK
Map Force Warp (type 697) supplies its own invisible trigger. An eligible player walking
within 10 game units (1 m) of its Position can activate it automatically, with no A-button
press. This check uses X/Z only: it does not test height. Warps must be enabled and the
player must be free to warp. No separate Collision or Deck Collision placement is needed.

|Field|Meaning for Map Force Warp
|Position X/Y/Z|Source: where the player walks to activate the warp
|Scale / Destination X/Y/Z|Destination: where the player arrives, not the trigger size
|WORK 1|Arrival facing (65536 = 360 degrees)
|WORK 2|Floor number shown on arrival
|WORK 3|0 = show the number; 1 or more = hide it

The trigger radius is fixed by the game; changing Scale moves the destination, not the
edge of the trigger. Several warp placements beside each other can cover a wider strip.
Because the range test ignores height, take care with positions directly above one another.

SOURCE TRIGGER AND ARRIVAL COLLISION ARE DIFFERENT
After activation, the warp checks candidate arrival points against registered object
collision before moving the player. Existing obstacles can therefore affect arrival,
but they do not define the source trigger. Choose a clear, reachable destination and avoid
placing a return warp so close that it immediately sends the player back.

Map Force Warp itself draws no pad or mesh. A visible warp pad is a separate decoration;
it does not have to provide the trigger. This warp stays inside the loaded scene, with
no loading screen.

SCENE AVAILABILITY
Caelum supports Map Force Warp (697) in cities and all lobby scenes, including custom lobbies.
Select it directly from the target scene's Placements class list. This does not unlock it in battle
scenes or enable other city-only classes. Shop Generator and Deck Collision still belong to the
city's object list; copying their type numbers into a lobby does not load their classes or resources."""),
    "warps_ep3": ("Full warp chart: Episode III", """WARPS IN EPISODE III
Object type numbers of the city (area 0) and lobby (area 15) class tables. Traced in the game's code and in the
online_warps_teleporters recording (pso_ep3_caelum_modkit_warps.md).
|Type|Class|Goes to|Scale X/Y/Z|WORK 1|WORK 2|WORK 3
|697|Map Force Warp|same scene|destination|facing|floor number|0 = show, 1 = hide
|68|City Area Warp|card lobby (fixed)|-|overwritten (15)|-|-
|385|Warp Lobby|lobby the player picks|-|-|0 = beam, 1 = none|-
|723 / 729 / 739|Card City Map Warp 0-2 (lobbies too, Caelum)|decoration|-|-|-|-
|742|City Warp Off|decoration|-|-|-|-
|724-738|Card City Door|door|-|-|-|-

MAP FORCE WARP
Moves up to four players inside the loaded scene to Destination X/Y/Z: they arrive side by side at fixed offsets
around that point, turned by the warp's own facing, and face WORK 1 (65536 = 360°). On arrival it shows the floor
number in WORK 2 as a banner, unless WORK 3 is 1 or more. No loading screen. Episode III never places it:
it is Episode II's Control Tower teleporter (Episode I&II Plus quests 27-29, Seat of the Heart, The East Tower and
The West Tower: 141 of them, floors 0-10), kept in Episode III's city class table.

THE OTHERS
City Area Warp takes the player to the card lobby with a loading screen; its destination is fixed by the game.
Warp Lobby opens the list of lobbies and moves the player to the chosen one. The Card City Map Warp pads and City
Warp Off are animated or switched-off models that move no one; Card City Door types are doors.
Episode III has no plain Map Warp or Area Warp type: they are only the base classes of the warps above.

GROUPS AND SCRIPTS
The game creates the records of one Block / Wave pair together; a script creates a later group with
construct_delayed_object (0x8A)."""),
    "warps_ep12": ("Full warp chart: Episode I&II", """WARPS IN EPISODE I&II
Object type numbers of the Episode I&II class tables (names as in newserv), traced in the USA v1.0 executable. Map
warps move players inside the loaded scene; area warps load another area (loading screen). Area numbers: map_city00
0, map_forest01 1, ... map_lobby 15, map_labo00 18 (the Placements GLB lists them).
|Type|Class|Kind|Scale X/Y/Z|WORK 1|WORK 2|WORK 3
|3|Map Warp|map|destination|facing|-|-
|69|City Map Warp|map|destination|facing|model type|sign: 0 Governor, 1 City, 2 Lab
|701|Labo Map Warp|map|destination|facing|model type|sign: 0 Governor, 1 City, 2 Lab
|321|Map Warp Ancient|map|destination|facing|negative = one way|-
|697|Map Force Warp|map|destination|facing|floor number shown|0 = show, 1 = hide
|2|Area Warp Forest|area|-|area number|-|0 blue, 1 red
|27|Area Warp Quest|area|-|area number|-|0 = removed in battle / challenge
|28|Area Warp Ending|area|-|area number|-|0 blue, 1 red
|700|Area Warp Ending Jung|area|-|area number|-|0 red, 1 blue
|513|Warp Jung|area|-|area number|-|-
|320|Goal Warp Ancient|area|-|area number|-|0 or more start, negative goal
|25|Warp Boss|area|-|chosen by the game|key ID|-
|85|City Main Warp Challenge|area|-|next stage number|key ID|-
|67|City Main Warp|menu|-|-|0 normal, 1 VR, 2 Control Center|-
|522|Warp Jung Main|menu|-|-|-|-
|68|City Area Warp|area|-|overwritten (15: lobby)|-|-
|385|Warp Lobby|lobby list|-|-|0 = beam, 1 = none|-
|72|City Door Warp|door|-|-|-|-

NOTES
Map warps: up to four players arrive side by side around Destination X/Y/Z and face WORK 1 (65536 = 360°).
Area warps: WORK 1 is the destination area. In battle and challenge mode, blue Area Warp Forest warps and Area Warp
Quest warps with WORK 3 = 0 remove themselves. City Main Warp and Warp Jung Main open a destination menu, Warp Boss
loads the stage the game picks, City Area Warp always goes to the lobby."""),
}


def page_text(key):
    """A help subpage's title and text in the interface language."""
    from .i18n import tr_text as tr
    title, text = PAGES[key]
    return tr(title), tr(text)


def display_lines(text):
    """The Help window's lines: ("heading" | "table" | "link" | "text", content). "|a|b|c" rows are table cells;
    a line "[[key]]" is a link to PAGES[key] (content = (key, translated title)). A heading is an upper-case first
    line of a paragraph (Japanese lines have no lower case, so later lines of a paragraph never count)."""
    from .i18n import tr_text as tr
    out = []
    first = True
    for line in text.split("\n"):
        if line.startswith("[[") and line.endswith("]]") and line[2:-2] in PAGES:
            out.append(("link", (line[2:-2], tr(PAGES[line[2:-2]][0]))))
        elif line.startswith("|"):
            out.append(("table", line[1:].split("|")))
        else:
            title = line.split(" (")[0]   # a heading may end in a lower-case note in brackets
            heading = first and title and title == title.upper() and any(c.isalpha() for c in title)
            # Japanese has no lower case, so the first line of every paragraph passed the test above. A Japanese
            # heading is short (at most 36 characters in the tables) and never holds a full stop.
            if heading and any(ord(c) >= 0x3000 for c in title):
                heading = "。" not in title and len(title) <= 40
            out.append(("heading" if heading else "text", line))
        first = not line.strip()
    return out


def shown_text(text):
    """What the Help window shows for a text, as plain text (tests): table cells joined by tabs, links by title."""
    return "\n".join("\t".join(c) if k == "table" else "→ " + c[1] if k == "link" else c for k, c in display_lines(text))
