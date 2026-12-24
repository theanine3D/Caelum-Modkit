"""Guides for AI agents that drive the Modkit over MCP (mcp_server / mcp_tools): how the Modkit works and the rules
the game imposes, in the agent's terms (tool names). Served by the `guide` tool and as resources caelum://guide/<topic>.

Every rule here is one the Modkit's own modules enforce or the game code shows (the module docstrings cite the game
functions): chapter numbering chapter_creator, descriptors chapter_descriptor, scripts quest_script, placements
quest_sets, flags quest_flags, cards cards / new_cards / card_text / card_art, model and scene imports scene_roundtrip
/ scene_replacement / character_import / npc_replacement / card_replacement / figure_skins / prop_replacement /
prop_rig, textures textures / pae.
"""

URI = 'caelum://guide/'

OVERVIEW = """# Caelum Modkit: overview for agents

Caelum is the PC version of Phantasy Star Online Episode III: C.A.R.D. Revolution (a card battle game with an offline
story for two sides, Hunters and Arkz). The Caelum Modkit edits the game's data and builds **modpacks** (ZIP files)
that Caelum installs. You are connected to the Modkit the user has open on their screen: what you change appears there
at once, and the user can watch, undo or continue by hand.

## The three things you work with
- **The disc**: the game's disc image, opened read-only. It holds about 43,000 **assets** (files, and the textures,
  models and other pieces inside archives). Every asset has a numeric **id** (list_assets). The disc is never changed.
- **The project**: a folder holding the mod: every edit, a copy of each changed original, and the Undo history. All
  edit tools need an open project (project_open / project_new). Each edit tool call is **one Undo step**
  (project_undo). Edits live in memory until **project_save**.
- **The modpack**: project_build writes the ZIP the user installs in Caelum. Save first. An Episode I&II project builds
  the same ZIP (mod.txt has game=ep12 or ep12plus): its changed disc files and texture PNGs.

## First steps
1. modkit_status: is a disc open, is a project open, what do the MCP settings allow?
2. No project? Ask the user which project to open, or make one with project_new (a NEW folder).
3. Read the guide of the area before editing there: guide("cards"), guide("quests"), guide("quest_scripts"),
   guide("placements"), guide("exports"), guide("models"). guide("limits") lists what cannot be done.
4. Edit, then tell the user what changed. Save (project_save) when the user wants the work kept, or when you need
   to build.

## Tool groups
- **General**: modkit_status, guide, modkit_help (the Modkit's own Help per tab), show_in_modkit (select an asset in
  the window so the user sees it).
- **Assets and exports**: list_kinds, list_assets, asset_info, export_asset, export_assets, batch_export,
  import_texture, import_textures, import_audio.
- **Music** (guide("music")): music_get, music_new, music_rename, music_remove, jukebox_set, music_set_scene.
- **COM decks** (its own guide topic): com_decks_get, com_deck_get, com_deck_set, com_deck_remove, com_deck_hide,
  com_deck_restore.
- **Models and scenes (files from Blender)**: import_scene; character_part_import (a Characters tab part exported
  with export_asset glb); character_list, character_export, character_import,
  npc_replace_model; card_model_get, card_export_model, card_import_animations, card_replace_model, card_set_model;
  prop_list, prop_export, prop_import_animation, prop_replace_model.
- **Project**: project_open, project_new, project_save, project_undo, project_redo, project_changes,
  project_restore_asset, project_set_metadata, project_build.
- **Cards**: card_list, card_get, card_set, card_restore, card_ability_catalog, card_set_ability,
  card_restore_ability, card_set_text, card_restore_text, card_set_art, card_restore_art, card_export_art,
  card_new_options, card_new, card_remove_new; Story Characters: card_set_auto_unlock, story_character_set_model,
  story_character_remove_model, story_character_set_appearance, sc_weapons_get, sc_weapon_set, sc_weapon_restore, sc_weapon_set_look.
- **Quests (story chapters)**: quest_list_chapters, quest_get_chapter, quest_set_chapter, quest_new_chapter,
  quest_get_script, quest_set_script, quest_get_dialogue, quest_set_dialogue, quest_script_ops,
  quest_get_placements, quest_edit_placements, import_placements, quest_flags, quest_name_flag, quest_story_graph,
  quest_get_episode_text, quest_set_episode_text (the character episodes' manga text).
- **Free Battle quests for the server (download quests)**: quest_list_download_quests, quest_new_download_quest,
  quest_edit_download_quest, quest_export_download_quest, quest_get_download_dialogue, quest_set_download_dialogue
  (see guide("quests"), "Free Battle quests").

## Working rules
- Tools refuse what the game cannot take and say why. Read the refusal; do not work around it with raw files.
- File paths you give are full paths on the user's computer. Export tools never replace an existing file unless you
  pass overwrite: true. The user may have limited writing to one folder (modkit_status: write_only_inside).
- Import tools read a file the user or you made (a GLB from Blender, PNGs, a WAV) and run the same checks as the
  window's Import and Replace buttons. Pass dry_run: true first when the user should see what will change.
- The Modkit also has editors that these tools do not cover (battle maps and opponents, AI, sound effects, particle
  effects, new scenes / lobbies / NPCs). For those, tell the user which tab and button to use: modkit_help(tab) has
  the instructions.
- Mods are for Caelum. New cards, new chapters and other added content do not work in the original GameCube game.
"""

PROJECTS = """# Projects, Undo, saving, building

- A project belongs to one disc image and region (PAL, USA or Japan). project_open brings its disc with it.
- project_new needs an open disc and a folder that does not exist yet. project_open and project_new are refused while
  the open project has unsaved changes: project_save first (or undo them).
- Every edit tool call is one Undo step. project_undo / project_redo take a number of steps. Undo also removes things
  the project added (a new chapter, a new card).
- project_changes lists what the project modifies and adds. project_restore_asset puts one asset back to the disc's.
- Nothing is on disk until project_save. If the user closes the Modkit with unsaved changes, it asks them.
- project_build(zip_path) needs a saved project and a ZIP path that does not exist. The user installs the ZIP in
  Caelum: launcher, Mods page. project_set_metadata sets the mod's name, author, version and website first.
- Episode I&II projects: project_build writes the same ZIP: each changed disc file at the ZIP's root by its name (an
  edit also goes to every identical copy of the file, loose or inside GSL archives, because the game reads the
  archive's copy first), texture edits as texturepack/ PNGs (matched by content), and game=ep12 / ep12plus in mod.txt.
  Caelum runs Episode III, so it refuses these packs; there is no Test in Caelum for them.
- After a build in the Modkit's own Build Modpack window (Project menu), its Test in Caelum button starts the game
  with the pack.
- Editor windows the user has open (Card Stats, Script, Placements...) show what they loaded: after your edits the
  user should reopen such a window before editing the same thing by hand.
"""

ASSETS = """# Assets: finding things on the disc

- list_kinds: every kind of asset, how many, which tab lists it, and its export formats.
- list_assets filters by category (the Modkit's tabs: Scenes, Characters, Textures, Audio, Quests, Cards,
  Battles, Parameters, Text, Files), kind (exact, from list_kinds), search (words of the name), inside (a container's
  id), modified_only. Always filter: the disc has over 40,000 assets. Results come in pages (next_offset).
- asset_info(id): what the asset is, what the game uses it for, how to work with it, its container and contents.
- Names are disc paths ("Scenario/snr_hero_01/hero_01.bin"). Assets inside archives have their container as "inside":
  a texture bank (kind "GVM texture bank") holds textures (kind "GX texture/palette"); .bml and .afs archives hold
  models, banks and motions.
- Useful starting points: music is kind "ADX stream"; story chapters are category Quests (better: quest_list_chapters);
  the card table is kind "Card definitions" (better: card_list); scenes are kind "Scene render/set REL"; models are
  kind "Ninja model"; a model's textures are the bank beside it in the same archive.
- show_in_modkit(id) selects the asset in the window, where the user sees its preview.
"""

EXPORTS = """# Exporting assets to folders

- **export_asset(asset_id, folder)** writes one asset. format "auto" picks the useful form:
  | asset | auto format |
  |---|---|
  | texture | PNG |
  | texture bank | a folder of PNGs, one per texture |
  | music stream, jingle | WAV (with its loop points) |
  | model | GLB (binary glTF, for Blender), with the textures the Modkit finds for it |
  | scene | GLB: geometry, textures, texture animation, sun, fog and collision |
  | quest / story script | .txt in the form quest_set_script takes |
  | NPC set, object set | JSON (format "glb": the placements alone for Blender, arrows or models) |
  | chapter descriptor | JSON |
  | character episode pictures (.pae) | a folder of PNGs |
  | sound effect group | a folder of WAVs (needs an open project) |
  | anything else | raw bytes |
  format "raw" always works and gives the bytes as the game stores them.
- **export_assets(folder, filter...)** writes every asset that matches a filter (category, kind, search, inside,
  modified_only) or a list asset_ids. Examples: all music: kind "ADX stream"; every texture of one bank: inside <bank
  id>; all quest scripts: kind "Quest bytecode"; all English scripts: kind "Quest bytecode", search "_e.bin".
  Files keep the disc's folder structure, archives becoming folders (flat: true puts everything in one folder as
  <id>_<name>). It exports at most `limit` assets per call (default 500): when the answer has next_offset, call again
  with offset set to it until it is gone. Failures are listed and do not stop the rest.
- **batch_export(kind, folder)**: "card_art" writes every card picture at its largest size, named after the card
  (about 670 PNGs, 2-3 minutes); "music" writes every track as WAV (about 2 GB).
- **card_export_art(card_id, folder)**: one card's pictures, every version.
- With a project open, exports show the project's state (edited textures, edited scripts...). Without one, the disc's.
- All 20,000 textures or all 2,600 models take long: export what the user asked for, and say how many files it is
  before a very large export.
- Importing back: import_texture (a PNG of the same size), import_textures (a folder of PNGs into a texture bank),
  import_audio (WAV), card_set_art, quest_set_script, quest_set_dialogue, quest_edit_placements, import_placements.
  Scenes, characters, NPC / card / prop models and animations come back from Blender as GLB files with the tools of
  guide("models"). asset_info(id) names the import tool of an asset (import_with).
- Characters, creature and item cards and animated props have their **own export tools** (character_export,
  card_export_model, prop_export): they write the model on its skeleton with its animations, which is the file their
  import tools take. export_asset on such a model file writes the plain mesh only.
"""

MODELS = """# Models, scenes, animations and textures: bringing files into the project

Every tool here does what one Import or Replace button of the Modkit's window does, with the same checks. The pattern
is always: **export** with the matching tool, **edit** the file (Blender for GLB, any picture editor for PNG),
**import** it back. An import is one Undo step. `dry_run: true` returns what would change without changing anything.
A refused file changes nothing and the error lists every reason.

## The file to edit comes from the matching export
| to change | export | bring back |
|---|---|---|
| one texture | export_asset (PNG) | import_texture |
| a whole texture bank, a texture archive, a 2D picture package (.pae) | export_asset on the bank / package (a folder of PNGs), or export_assets(inside: id) | import_textures |
| card artwork | card_export_art | card_set_art |
| a scene (city, lobby, battle stage): geometry, textures, light, fog, collision | export_asset on the scene (GLB) | import_scene |
| NPC / object placements, moved in Blender | export_asset format "glb" on the set | import_placements |
| a character or NPC: textures, vertices, UVs, faces, shape keys, animations | character_export | character_import |
| a field NPC's whole model | character_export (for its skeleton) | npc_replace_model |
| a creature's or animated item's animations | card_export_model | card_import_animations |
| a stock creature / item card's whole model | card_export_model | card_replace_model |
| a NEW card's own model | card_export_model on the new card (its base card's model) | card_set_model |
| an animated prop's animation | prop_export | prop_import_animation |
| a prop's whole model | prop_export | prop_replace_model |

Two kinds of import:
- **Import** tools (import_scene, character_import, card_import_animations, prop_import_animation, import_placements,
  import_textures) compare the file with what the project has and write only the differences. An unedited export
  changes nothing (applied: false). The file must come from the project's current state: after an import, an Undo or
  another edit of the same thing, export again before editing further ("export it again" refusals).
- **Replace** tools (npc_replace_model, card_replace_model, prop_replace_model) build a new model from whatever mesh
  the file holds: any topology, materials and textures. They rebuild the model even from an unedited export.

## Blender export settings that every GLB import needs
- Format **glTF Binary (.glb)**, one file (external image files are refused).
- Include > **Custom Properties** on: they tell the Modkit which scene object, character, placement or animation
  each thing is. Without them a scene or placement file is refused, and a character file needs the `character`
  argument and must match that character exactly.
- Include > **Attributes** on for any change to a character's shape or UVs (the vertex ids `_CAELUM_SLOT`), and for
  scene vertex colours (Vertex Color: Active).
- **Shape Keys** on for named characters (their proportion shapes "Shape 1" to "Shape 6").
- Lengths are metres in the file: 10 game units = 1 metre (since 0.7.42; older Modkit files at 20 units or, for
  characters, in game units still import: units.py).

## Scenes (import_scene)
- Objects that kept their shape take UV, vertex colour, position and normal edits in place. Reshaped, moved and new
  objects are compiled from the mesh: stock textures are reused when the image is unchanged, new images are added to
  the scene's texture file (at most 512 textures per scene; sides become powers of two, at most 1024). Deleted
  objects are hidden.
- The sun and ambient light, the fog object, texture animation (material custom properties caelum_uv_scroll,
  caelum_flipbook_…) and the "Caelum collision" group are read too. A collision face's flags come from its material
  name ("0x…"); collision may have any topology.
- Several scenes share light / fog records and some geometry: the result lists them
  (light_and_fog_records_shared_with, shared_geometry_also_changes). Tell the user.
- A lobby's light and fog are its own (caelum_lobby_lights.bin, result light_and_fog): the edit changes no other
  lobby, and only Caelum players see it (stock clients keep the shared records).
- Skies: export_asset of a scene's sky model (<stem>s.gj) gives it on its skeleton with its motion (spinning
  clouds). import_scene with that GLB (asset_id the scene or the sky) writes the scene's sky files; a sky from another
  scene brings its skeleton, textures and motion. Blender model edits must stay skinned to the exported bones.
- The online lobby loads scene files of at most 524,288 bytes. A rebuilt scene above that still loads in the city
  and the battle stages; the result's notes say when a scene has outgrown the lobby limit.

## Characters and NPCs (character_list, character_export, character_import)
- For one of the 24 **Story Characters** prefer story_character_set_model (guide("cards")): one custom model for its
  card, nothing shared changes. character_import on a Story Character edits the part files it shares with the player
  classes.
- character_list has two kinds of rows: **named appearances** ("npc<N>": story characters and other people assembled
  from body, head, hair and cap) and **field NPC classes** ("fld<N>": one model each).
- character_import accepts: repainted textures (the **same size**; no texture removed), moved vertices, changed UVs,
  added or removed faces, edited proportion shape keys (named characters), edited animations.
- It refuses: bones added, removed or renamed; materials added or renamed; a changed material colour (the hair tint
  comes from the character's appearance record); a different texture size; a file exported from another disc or
  from a project state that is gone.
- Many files are shared. A texture or part can belong to several characters and to player classes; the motion
  library is shared by every player and story character of a class group. The result lists all of them in
  also_changes and notes: report them to the user.
- A named character's body and head are stored as seven proportion shapes; adding or removing faces there rebuilds
  all seven, and body + head + hair + cap must fit the game's load slot (refused when too big).
- Bones have descriptive names (spine, spine.001, thigh.L, shin.L, foot.L, upper_arm.L, forearm.L, hand.L, neck, head;
  attach_… = where the game hangs weapons, shields, mags, head and hair). Files with the numbered names of older exports
  (body_028, model_028) import too; the names are converted automatically. Creatures with arms and
  legs (Booma, Rappy, Hildebear, Sinow, Dubchic, Gibbon, Belra, Delsaber families) are named the same way, with jaw, tail,
  crest and so on where they have them; other creatures and the walking mekas keep model_NNN.
- Animations use 24 frames per second. Animations missing from the file leave the motions as they are;
  include_animations: false ignores the file's animations.

## Replacing a field NPC's model (npc_replace_model)
- Only rows of character_list that list the tool (the model is a BML member or a model REL with its own texture
  file, and the game loads it).
- Start from that NPC's own character_export: keep its armature and bone names, and weight the new mesh to those
  bones. A file exported from another character is refused.
- Every material needs an image (Base Color) or must be one of the stock materials. New images are added to the NPC's
  texture file; a side is at most 256 and becomes a power of two.
- Weights on bones the game draws no model for move to the nearest drawn parent bone (a note says so).
- NPC classes that share the model file change together (also_changes).

## Card models (card_model_get, card_export_model, card_import_animations, card_replace_model, card_set_model)
- Only creature and item cards have a 3D model. card_model_get shows the model, its texture file, the cards that
  share it and which tools apply.
- **Creatures**: card_replace_model takes chunk models (most creatures); the new model must be skinned to the
  exported skeleton, and its texture file may hold at most 225,280 bytes. The same texture file is loaded by other
  model files of that creature family: the result lists them.
- **Items**: card_replace_model takes GX item models that have their own texture file. An item model is small: the
  game gives it 11,264 bytes (the result's item_slot shows the use). Up to 65,536 bytes works only in Caelum builds
  from 2026-11-11 on and a note says so: prefer staying under the stock limit (few triangles and materials, small
  textures).
- **Animations**: creatures' motions and the four animated items (cards 73, 409, 449, 654) can be edited. Bones you
  did not change keep the game's keys exactly. A few creature motions use quaternion keys and are left out of the
  export.
- Cards that draw the same model change together (same_model_cards_also_change).
- **New cards** (card_new) draw their base card's model. card_set_model gives one its own: a GLB made from the base
  card's export (a creature: the same skeleton, no bones added, removed or reordered; an item: a small static model),
  or a disc model from card_model_get model_options. An imported model is stored in the project and shipped as new
  files in the pack; the disc and the base card stay as they are. Needs Caelum.

## Props (prop_list, prop_export, prop_import_animation, prop_replace_model)
- prop_list: the models the city, the lobby and the battle stages place, and the lobby's event decorations.
- prop_replace_model takes GX models (.gj) whose texture file is known. New textures are added to the texture file
  the prop draws with; props sharing that file keep their own textures and are listed.
- An animated prop moves whole triangles with one node: skin the new model to the exported skeleton (bones
  model_000, …); each triangle follows the bone most of its corners use. An unskinned model is drawn by the root node
  alone.
- prop_import_animation writes an edited motion or flight path; every placement of the prop plays it.
- New props cannot be added: only existing ones are edited.

## Textures (import_texture, import_textures)
- A PNG must have exactly the size of the texture it replaces. There is no resizing for ordinary textures: to use a
  larger picture, scale it to the texture's size first. (Card artwork is the exception: card_set_art takes any size
  and makes every version; replaced models and scenes bring their own new textures.)
- import_textures names: <texture name>.png as the export wrote them; when a container holds a name twice, use
  <asset id>_<name>.png (export_assets with flat: true). Textures without a file stay; one wrong file refuses the
  whole folder.
- A texture can be shared by several models; asset_info on the bank or model shows the users.

## After an import
- Tell the user what changed and what else changed with it (the lists in the result).
- show_in_modkit(asset id) selects a changed asset so the user sees the preview.
- Nothing is on disk until project_save; project_undo takes the import back.
- These tools cannot show the result in the game: the user tests with Project > Build Modpack… > Test in Caelum.
"""

CARDS = """# Cards

The game has 700 cards (ids below 752), of six types: Hunter SC and Arkz SC (story characters), Item, Creature, Action,
Assist. card_list finds them; card_get shows one in full.

## What can change on a stock card (card_set)
- cost: 0-7.
- hp, ap, tp: a value 0-127 (or "variable") and a **mode**: absolute, bonus (+), negative (-), special, none.
  A plain number means absolute. Example: {"mode": "bonus", "value": 2}.
- mv (movement): 0-9; 0 means not applicable.
- name_en (at most 19 characters), short_en (at most 7), name_jp, short_jp: the names in the card table (battle hand
  labels, card details title). The name in the card's **text** is separate: change both (card_set_text page 1).
- usable_by (item cards only): 0 anyone, 1 Hunters only, 2 Rangers only, 3 Forces only, 10 / 27 / 28 mixes of two
  classes, 11-26 the game's fixed character lists. card_get shows the current meaning.
- Story Characters' HP in a battle is the battle's HP setting plus the card value.
- A card's id, type, range, target and rarity (stock cards) cannot change.

## Abilities (card_set_ability)
- A card has up to 3 ability slots. Only a slot that already holds an ability can change: abilities cannot be added
  to an empty slot or removed.
- A slot can take any ability that exists on a stock card: find it in card_ability_catalog (search by ability or card
  name) and pass its template_card and template_slot. Its strength can be set to a number -127..127 (magnitude).
- Strength formulas such as "rdm//2" are the game's own; card_get explains them in words, and
  card_ability_catalog(glossary: true) lists every value name. A formula can be kept (by copying the ability) or
  replaced by a plain number, not rewritten.
- Changing an ability does not change the card's text: update the text pages too, or the card will describe the old
  ability.
- Some abilities only make sense on some card types; say so to the user and suggest a test battle.

## Text (card_set_text)
- Five languages, one file each: E, F, G, J, S. A card has up to 9 pages. Page 1 is the card face: the name, a line
  of dashes, the type lines, then the ability names (lines starting with the control code written \\tCG\\tS). Later
  pages describe abilities (same code, then the description).
- Keep control codes and the page structure as card_get shows them. In the text you send, a control code is written
  with a backslash and a letter t (the two characters \\ and t), as card_get returns it.
- A line holds at most 16 characters (Japanese: 9 full-width); the game does not wrap. Longer lines are refused.
- **Stock cards keep the shape of each page**: the same control codes and line breaks in the same order, and each
  piece of text between them at most as long as the original piece (in bytes; shorter is fine). So a stock card's text
  can be reworded line by line within each line's original length, not restructured. Pages cannot be added, and only
  characters the language's font already has are accepted. Plan the wording to fit: read the page with card_get, keep
  every line break, and make each line no longer than the line it replaces.
- New cards have no such limit: card_set_text(pages: [...]) writes all pages of a language freely (16 characters per
  line).

## Artwork (card_set_art)
- Three versions: big art (shown 512x400; Story Characters have none), full art (184x145), thumbnail (58x43).
- Give a PNG of the card's largest shown size (card_get: art.largest_shown_size), or 2x of it for sharper art: every
  version is made from it. Other sizes are stretched. card_restore_art puts the disc's back.
- The free numbers new cards use have no big art: their largest version is the full art (184x145; 368x290 or 736x580
  for sharper art).

## New cards (card_new)
- A new card is a copy of a stock **Item, Creature, Action or Assist** card (a Story Character base: next section): it plays like
  its base card (same effects, range, type, 3D model, sounds) with its own number, names, stats, rarity (1-11), text
  and artwork. card_new_options lists the free numbers (about 50 on the PAL disc) and base cards.
- A new card can leave out some of its base card's abilities: drop_abilities [slots 1-3 of the base card] on card_new
  (or card_set later; [] keeps all again). The kept abilities move up to fill the slots, so card_get then numbers
  them from 1. Its text made from the base card drops the left-out abilities too. Abilities cannot be added.
- Afterwards it is edited like any card: card_set, card_set_ability (the slots card_get shows), card_set_text (pages:
  all pages of a language), card_set_art. card_remove_new removes it.
- New cards are offline content for Caelum: they drop in battles like other cards of their rarity.
- A new creature or item card can have its own 3D model: card_set_model (guide("models")). A card with its own
  sounds is made in the Modkit's New Card wizard (Cards tab), not here.

## New Story Characters (card_new with a Story Character base)
- card_new_options(type: "Story Character") lists the 24 Story Character cards. card_new with one of them as
  base_card makes a new Story Character of the same side (Hunters / Arkz): Caelum adds a row for it to the deck
  editor's character list. In battle it looks, moves and sounds like its base character.
- auto_unlock (default true): a Story Character can be chosen once the player owns its card, and no stock quest
  rewards a new card. On, Caelum gives one copy when the character list opens. Pass false (or card_set_auto_unlock
  later) when a quest of the pack gives the card.
- Its pictures: art_png (the card), large_portrait_png (the full-body picture of the character select screen,
  512x512 with a transparent background) and strip_icon_png (the face strip of its list row, 190x64). Later:
  card_set_art with artwork "large portrait" / "strip icon". deck_image_png / artwork "deck image" (131x93) is the
  face on the tiles of its decks in the deck list; without one it is made from the top of its card picture (and
  without a card picture it is the base character's). Without them: a placeholder portrait and the base
  character's strip. The same two artwork values edit the 24 stock Story Characters' pictures.
- Its own look: story_character_set_model(card_id, glb_path) takes ONE model for the whole body. Export the base
  character with character_export, edit it in Blender on the same 64-bone skeleton, import it for the new card (or
  for a stock Story Character card: only that card changes, no shared part file is written).
  story_character_remove_model takes it out again. card_get shows all of it under story_character.
- Its appearance record: by default its base character's. appearance_of on card_new (or
  story_character_set_appearance later) takes any named character's from character_list ("npc<N>"): that character's
  class (so battle motions and voice), body parts, colours and proportions. Choose it before importing a model: the
  model is built on the chosen character.
- Its weapon (also for the 24 stock Story Characters): the one a character holds from the start of a battle (Endu:
  Flowen's Sword; Hunters characters: none). sc_weapons_get lists them and the weapon item cards; sc_weapon_set(card,
  weapon) takes an item card number (its weapon), "none" or "code=<hex>"; sc_weapon_restore gives back the game's.
  In battle the game draws an Arkz character's weapon and other items with a projected hologram pattern;
  sc_weapon_set_look(card, real_materials=true) draws them with their own textures instead (Arkz only; look only).
  The weapon also picks the stance and attack moves, no battle rule. A new Story Character follows its base
  character's weapon unless it has its own. The pack carries caelum_sc_weapons.txt (Caelum).
- Online, a new Story Character works only on a server that lists the pack (as every new card). A few stock card
  abilities ask for specific Story Characters by card number (female, android, ...): a new one is in none of those
  groups, whatever its base is.

## 3D models of creature and item cards
- card_model_get(card_id) shows a card's model. card_export_model writes it for Blender; card_replace_model replaces
  a stock card's model; card_import_animations brings edited animations back. Read guide("models") first: the size
  limits of item models and the skeleton rule for creatures are there.
"""

QUESTS = """# Quests: the offline story chapters

In this game a "quest" is a **story chapter**: a visit to the city (talk to NPCs, watch scenes), then one or more card
battles chosen at the Entry Counter. Each side has its own chapters: Hunters ("hero") and Arkz ("dark"), 22 each on
the disc. quest_list_chapters shows them with the ids of their files; quest_story_graph shows how they connect.

## HARD RULE: chapters are played by number
The game finds a chapter by its number: the save holds a chapter counter per side, and the game loads
"snr_hero_<NN>" / "snr_dark_<NN>" for it. Winning a battle whose result is NEXT adds one to the counter.
- **A new chapter can only be the next number after the side's last chapter** (Hunters 23, then 24, ...; the same for
  Arkz). quest_new_chapter always makes exactly that number.
- **Nothing can be inserted before or between existing chapters** (no new chapter 5, no "chapter 21.5" before 22):
  every later chapter would have to be renumbered, and saves, flags and scripts depend on the numbers.
- To change what happens early in the story, **edit an existing chapter in place** (its script, dialogue,
  placements, battles). That is always possible.
- To continue the story after the ending, add chapters at the end and link them: the previous last chapter's battles
  that END the story become NEXT (quest_new_chapter does this with link: true).
- Chapter numbers stop at 99.

## A chapter's files (quest_list_chapters gives their ids)
- **Descriptor** (hero_NN.bin / dark_NN.bin): the chapter's battle maps, the story characters decks may use, and the
  battle outcomes. quest_get_chapter / quest_set_chapter.
- **Scripts**, one per language (…_e.bin English, _f French, _g German, _j Japanese, _s Spanish): what happens in the
  city: dialogue, scenes, flags, which maps are offered. Same logic in each, different text. guide("quest_scripts").
- **NPC set** (…_e.dat) and **object set** (…_o.dat): who and what stands where in the city. guide("placements").

## The descriptor
- **maps**: the chapter's battle maps (numbers 0-999). A map is offered at the Entry Counter while flag 2000+map is
  set; the chapter's script sets it (gset 2000+map) when the story reaches that point.
- **deck_characters**: the story characters a deck may use in this chapter (flag 6000+index).
- **battles**: one row per outcome. type MATCH: "winning on this map against this opponent" (opponent ALL = anyone);
  type COUNT: a number of wins. result: NONE (the chapter goes on), NEXT (chapter won: the next chapter starts), END
  (the story ends: credits), CHAIN (continue straight into battle chain_to_battle). won_flag: a flag set when this
  battle is won (usually 4000+map). event_a / event_b: character episode files played around the battle (existing
  file names such as silfer01); ai_talk: the opponent's chat file.
- **kept_by_reward** on a map or character: the value its flag gets when the chapter reward is granted (true = stays
  offered / allowed afterwards). This is the "reward" of a chapter in this game: which maps and characters stay
  unlocked. Cards won in battles come from the game's drop rules, not from chapter files.
- **city**: Hunters chapters use map_city00, or map_city02 when alternate_city is true; Arkz chapters always use
  map_city01. (A chapter can also be given a new city scene made in the Modkit: Scenes tab > New City…, then the
  Chapter window > City scene. That is done in the window.)
- A chapter needs at least one battle with result NEXT or END that the player can reach, or the story stops there.

## Flags (quest_flags)
8,192 story flags, set / cleared / tested by scripts (gset, gclear, gget) and by the game:
- Hunters: 50-499 story progress (kept between chapters), **500-999 chapter flags (cleared at the start of every
  chapter)**. Arkz: 1050-1499 story, **1500-1999 chapter flags**. Use chapter flags for "this NPC was talked to" and
  similar state inside one chapter.
- 2000+map: map offered at the Entry Counter. 3000+map: a battle on the map ended. 4000+map: map won.
  These belong to the map, not to the chapter: a map reused by a later chapter may already be "won".
  quest_new_chapter clears them once when the new chapter is first entered (reset_map_flags).
- 5000 / 5001: Entry Counter open (Hunters / Arkz). 6000+n: story character n allowed in decks.
- 8000 / 8001: story cleared. 8004 / 8005: chapter won (set by a NEXT battle; the game then advances the chapter).
  8006 / 8007: chapter reward given. 8008-8032 / 8033-8057: chapter progress checks.
- Flags below 50 and 1000-1049 have no fixed meaning and are never reset: avoid them for new logic.
- quest_flags(flag: N) shows the meaning and every script that uses it; check that a flag is free before using it.

## Free Battle quests for the server (download quests)
- A Free Battle quest is a battle map (MapDefinition, 0x5A18 bytes): a free battle (kind free) or a quest with CPU
  opponents, dialogue and reward cards (kind quest). Teaserv / newserv read them from system/ep3/maps/<category>/ as
  <anything>-<lang>.mnm (raw PRS of the map) and offer them under Download quests (and the online battle list); the
  player's game needs no modpack. Build Modpack leaves them out.
- quest_new_download_quest copies a disc battle map (template_map) or server .mnm files (template_files) with a new map
  number (not a disc map; 1000 and up avoid Teaserv's shipped 500-971), texts per language, kind and stage. The grid,
  CPU decks, dialogue, rules and rewards start as the template's: the window's Edit Map… edits the grid, starts, spots,
  rules, opponents and map AI (every language file follows) and its dialogue (per language); quest_get_download_dialogue /
  quest_set_download_dialogue edit the messages and CPU lines; quest_edit_download_quest also sets the reward cards,
  drop levels and unavailable Story Characters. quest_export_download_quest writes e<N>-gc3-<lang>.mnm
  files and a category.json (VisibilityFlags 15) when the folder has none; restart the server to list them.
- Every language file of one map must hold the same gameplay data (only texts differ); two disc maps (512, 532) have a
  Japanese version that differs, so it is left out by default.

## Making a new chapter (quest_new_chapter)
1. Pick a template chapter of the same side whose structure is close to what the user wants (number of battles,
   NPCs in the city). Run with dry_run: true and show the plan.
2. Options: title; map_mapping to play other battle maps (only maps some chapter of the disc already uses: battle
   maps themselves are made in the Battles tab, not here); opponents per battle index; deck_characters; link;
   ends_story (default true: the new chapter is the last one, so its NEXT battles become END).
3. Create it. It gets its own files (the template is untouched) and appears in quest_list_chapters.
4. Rewrite it: dialogue (quest_set_dialogue, all five languages or at least the user's), script logic
   (quest_set_script), NPCs (quest_edit_placements), battles (quest_set_chapter).
5. Tell the user how to test: Project > Build Modpack… in the Modkit, then Test in Caelum. The new chapter plays after
   the side's previous last chapter is won.
- Adding a second new chapter: make it after the first; set ends_story so only the last chapter ends the story.

## What a script must do in a chapter
- Label 0 runs when the city loads: it sets the music, opens or closes the Entry Counter (gset / gclear 5000 or
  5001) and calls the labels that set the chapter up.
- Each NPC's Message label (in the NPC set) is the script label that runs when the player talks to it.
- The script offers a battle by setting 2000+map (and opening the Entry Counter). Winning it sets 4000+map and the
  battle's won_flag; the script tests those (gget) to continue the story.
"""

QUEST_SCRIPTS = """# Quest scripts: reading and writing them

A script is a list of instructions for the game's quest VM, grouped under numbered **labels**. quest_get_script
returns an index of the labels; with label: N, that label's instructions as text; quest_set_script takes the text back.

## Text form
- One instruction per line: `name arg, arg, ...`. A label starts with a line `label N:`. `#` starts a comment
  (comments are dropped when assembling; the flag names you see as comments are added on reading).
- Arguments follow each instruction's fixed layout (quest_script_ops shows it):
  - `rN`: a register (r0-r255). Registers are the script's variables.
  - `label N`: a jump / call target. Numbers, never offsets: text can grow or shrink freely.
  - integers in decimal or 0x hex; a number with a "." is a float.
  - `"text"` with \\n (new line), \\" (quote), \\\\ (backslash), \\xNN (a byte).
  - `[label 1, label 2]` label lists, `[r1, r2]` register lists.
- Many instructions take their arguments from the stack: the `arg_pushl <number>`, `arg_pushr rN`,
  `arg_pushs "text"`, `arg_pushb`, `arg_pushw` lines **before** them. Keep those lines with their instruction.

## Common instructions
- Flow: `call label N` / `ret`, `jmp label N`, `jmpi_eq rN, value, label N` (and _ne, _gt, _lt...), `thread label N`
  (run in parallel), `sync` (wait one frame).
- Registers: `leti rN, value` (set), `addi`, `subi`, `let rA, rB`.
- Flags: `gset N` (set flag N), `gclear N`, `gget N, rM` (read flag N into rM, then test rM with jmpi_eq rM, 1, ...).
- Dialogue: `arg_pushl <speaker>` / `arg_pushs "text"` / `message` opens a message window; each further
  `arg_pushs "text"` / `add_msg` continues it; `message_end` closes it. The speaker is the NPC whose **Object number**
  (in the NPC set) equals the number; numbers below 100 are not field objects.
- Music: `arg_pushl <n>` / `set_bgm`.
- Text markup inside strings stays as text: `<name hero>` (the player's name), `<color 4>...<color 0>`.
- Copy patterns from the chapter's existing labels: how a talk label disables movement, turns the player to the NPC,
  shows messages and restores control. A new talk label written like an existing one is safe.

## Rules the assembler enforces
- Unknown instruction names, wrong argument counts or types, and jumps to labels that do not exist are refused, with
  the line number. A label may be defined once. Label numbers go up to 65535; you may add new labels.
- With label: N, the text must keep its `label N:` line (it may define further new labels after it).
- A label's block is the instructions up to the next label. A block that does not end with `ret` or `jmp` runs on into
  the next label: keep that ending as it was unless you mean to change the flow.
- The whole script must still decode after the change.

## Five languages
Each language has its own script file with the same logic and its own strings. So:
- **Dialogue only**: quest_set_dialogue on the language(s) the user plays. Strings have no length limit; keep markup
  and break lines about where the existing lines of that script do (the window does not wrap for you).
- **Logic** (flags, calls, new labels): make the same change in all five files (e, f, g, j, s), or the chapter
  behaves differently in other languages. Get the label from each file, change the same instructions, keep that
  file's strings. If the user only plays one language, say that you changed only that file.
- Japanese scripts are Shift-JIS; other languages take single-byte text (accented letters of that language are fine).

## Safe way to change behaviour
1. quest_get_script(asset_id) for the label index: find the label by its first line or by the NPC it belongs to.
2. quest_get_script(asset_id, label: N) for its text. Follow its calls to understand it.
3. Change the smallest block that does the job; send it with quest_set_script(asset_id, text, label: N).
4. If it adds state, use a free chapter flag (quest_flags: 500-999 Hunters, 1500-1999 Arkz, not used by that
   chapter's script).
5. Tell the user which label and flags changed, so they can test that spot.
"""

PLACEMENTS = """# Placements: NPC sets and object sets

A chapter's city is filled from two files: the NPC set (_e.dat) and the object set (_o.dat). Lobbies and battle
stages have sets too (category Scenes / Quests; kind "NPC placement set" / "Object placement set").
quest_get_placements reads a set; quest_edit_placements changes it.

- **Position** pos [x, y, z] in game units: 10 units = 1 metre; y is up. **facing_degrees** turns around the vertical
  axis. To place something near an existing NPC, read that NPC's position and offset it by 20-40 units.
- **type** is the class to place. Each area has its own list of classes: quest_get_placements(types: true) shows what
  this set's area can place. A type outside that list does not appear in the game.
- **NPCs**: work = [wander distance (move 1) / route 0-1 (move 2-3), show-when-flag, hide-when-flag, Object number,
  Message label]. move (TYPE): 0 stands still, 1 wanders to random points WORK 1 units from its place (0 = does not
  move), 2 / 3 walk one of two built-in routes that fit no Episode III city (do not use). Keep wave 0 (other waves
  are only created by construct_delayed_enemy) and block 1; id and id_num 0.
  - show-when-flag / hide-when-flag: a story flag (0 = none; numbers from 1000 use the second flag set) that makes
    the NPC appear or disappear: this is how the story moves people around between visits.
  - Object number: the number scripts use for this NPC as a speaker (message) and as a target.
  - Message label: the script label that runs when the player talks to the NPC. Give a new NPC its own label, and add
    that label to the script (all languages) with quest_set_script.
  - move (TYPE): movement; 2 and 3 follow path number work[0]. Scientists and aides read angle[0] as a model number.
- **Objects**: scale and work [3 numbers] depend on the class; each row's "fields" names them and "note" says what the
  class does. Warps: map warps (Map Warp, City/Labo Map Warp, Map Warp Ancient, Map Force Warp) move players inside the
  loaded scene with no loading screen to scale [x, y, z] (world position), facing work[0] (65536 = 360 degrees); area
  warps (Area Warp Forest/Quest/Ending, Warp Jung, Goal Warp Ancient) load area work[0] with a loading screen. City
  Main Warp (menu, work[1]: 0 normal, 1 VR, 2 Control Center), Warp Lobby (lobby list), City Area Warp (always the
  lobby) and Warp Boss (stage chosen by the game) pick their own destination. Object work values are unsigned 32-bit
  in the file: write -1 as 4294967295. Shops: work[0] is the shop number.
- **Block / wave**: the spawn group; the game creates a block's records together and a script can create a later
  group (construct_delayed_object). Keep the stock values unless a script spawns the group.
- The safe way to add an NPC is add: [{copy_of: <index of a similar NPC>, pos: [...], work: [...]}]: it keeps the
  fields that class needs.
- A set holds at most 455 NPCs or 481 objects (the game reads 32 KB per file).
- After a delete, indices shift: read the set again before more edits.
- For moving many things visually, export a set for Blender (export_asset format "glb"): the file holds only the
  placements, as arrows, or with placement_models: true each drawn with its NPC or prop model and textures. Import it
  into the Blender file of the set's scene (export_asset of the scene's render file): the positions match. Move,
  turn, duplicate or delete the placements (the arrows, or the objects carrying the placement number, never the model
  inside them; keep their custom properties), and bring the file back with import_placements, which reads the
  placement objects only. The set must not change between that export and the import.
"""

LIMITS = """# Limits: what cannot be done (so you can tell the user early)

## The game's own limits
- **Story chapters**: new chapters only after the last chapter of a side, one number after another, up to 99. No
  inserting before or between existing chapters; no reordering; no removing a disc chapter. Existing chapters can be
  edited freely.
- **Battle maps of a new chapter**: only maps a chapter already uses. New battle maps and their rules, tiles and
  opponents are edited in the Modkit's Battles tab by the user.
- **Cards**: a new card must copy an Item, Creature, Action, Assist or Story Character card and keeps
  that card's type, effects, range and target. Abilities can replace existing slots only. Card ids stay; new cards use
  the free numbers up to 751. A card text line is at most 16 characters (Japanese 9 full-width).
- **Placements**: at most 455 NPCs / 481 objects per set; only the classes of that area.
- **Scripts**: only instructions the game's quest VM has (quest_script_ops); label numbers up to 65535.
- **Flags**: 8,192 flags with fixed ranges (guide("quests")); chapter flags are cleared at every chapter start.
- **Online play**: the story, new cards and new chapters are offline content. Changed card stats or abilities do not
  apply in online battles against players without the mod; Caelum restarts without gameplay mods before going online.
- Mods need Caelum. The original GameCube game does not load them.

## Models and textures (guide("models"))
- **Textures**: a PNG replaces a texture of exactly the same size. Only card artwork takes any size.
- **Characters**: bones, materials and texture sizes stay; a file must come from the project's current state.
- **Model replacement**: field NPCs with their own texture file, chunk-model creatures, GX item models (11,264 bytes
  in game; more only in Caelum), GX props (.gj). The skeleton of a creature, NPC or animated prop is kept.
- **Scenes**: at most 512 textures; no new scenes here (the window's New Scene / New City wizards).
- No new props, no new skeletons, no new animations beyond the motions a model already has.

## What these tools do not cover (the Modkit's windows do)
- Battle maps: tiles, rules, opponents' decks and AI (Battles and Parameters tabs).
- Sound effects, particle effects, interface text, shop and dice text (new music tracks: guide("music")).
- The wizards New Scene, New City, New Lobby, New NPC, and a new card's own sounds.
- Previews: the 3D and 2D views are in the window (show_in_modkit selects an asset there).
- Testing in Caelum (the Test in Caelum button of the Build Modpack window).
For these, give the user the steps from modkit_help(tab), and continue with the tools once they are done.

## Safety
- The disc image is never written. A project's folder is managed by the Modkit: do not edit its files directly.
- Exports refuse to replace existing files without overwrite: true, and may be limited to one folder by the user.
- If a tool says the MCP settings do not allow something, tell the user: only they can change it (File > MCP
  Settings… in the Modkit).
"""


MUSIC = """# Music: the jukebox, new tracks, story city and battle music

Caelum reads the modpack's **caelum_music.txt** (the project's music list; the Modkit writes it). The original
GameCube game ignores it. Tools: music_get, music_new, music_rename, music_remove, jukebox_set, music_set_scene;
import_audio replaces a stock stream's sound under its own name (every scene using it changes).

## Facts from the game
- **Lobby jukebox** (online lobbies): 52 songs, 100 Meseta per pick. The price is the client's: it greys the songs out
  below it and sends it as the spend amount; the server only checks the funds. A modpack sets any price (0-999999)
  and appends songs (song 53 and up), each playing any stock track or a project track, with a menu label (up to 40
  characters; Latin with accents, or Japanese on a Japanese game). A pick is sent to the whole lobby as a song number:
  players with Caelum and the same pack hear an added song, others hear nothing new.
- **Online rule**: caelum_music.txt is gameplay data. Online, Caelum reads it only from a modpack the server provides
  (its mod list); a pack the player installed is switched off online, so the server decides the price.
- **New music** (music_new): a WAV, or an MP3 with FFmpeg, encoded as ADX (1-2 channels, 4-96 kHz; loops whole unless
  the WAV has a loop). It gets a music number 10-73 after the story city's ten (0-9) and a label.
- **Story city**: each chapter's city script picks its music with quest opcode set_bgm <number> (label 0). A chapter can
  play one of the ten story names or a new music number (music_set_scene "story.hero.2"; quest_set_script can also
  write set_bgm <number> in any label). Numbers 10+ need Caelum; the original game plays story track 0 instead.
- **Battles**: music by battle stage (music_set_scene "stage.<id>", 20 stages) or by battle map
  ("map.<number>"; it wins over the stage), any track.
- **Character episodes** name their tracks themselves (Audio tab, Choose Track…).
- Not changeable: menus, title, lobby base and event music, win/lose fanfares, the sound test (fixed in the executable).

## Workflow
1. music_new(audio_path, label, jukebox=true) for each new track; note its number.
2. music_set_scene for the chapters and stages / maps that should play it; jukebox_set(price, songs) for the jukebox.
3. music_get to check; project_save; project_build. The modpack carries caelum_music.txt and the .adx files.
"""

COM_DECKS = """# COM decks: the decks a player picks for a COM seat

Free Battle and online battle tables let a player put a COM in a seat and pick its deck from 180 decks built into the
game (PsoV3.dol), in folders: one folder per Story Character (24), up to 12 decks each. Story battles and download
quests use the decks written in their battle maps instead (Edit Map… → Edit Opponents; map tools). The project's
**caelum_com_decks.txt** (the Modkit writes it) changes stock decks, hides them and adds new decks; Caelum reads it
once its COM deck support is installed (until then the game keeps its own decks). Tools: com_decks_get, com_deck_get,
com_deck_set, com_deck_remove, com_deck_hide, com_deck_restore.

## Facts from the game
- A deck: name, Story Character card, 30 cards, AI personality (an AIPrm.dat personality of the character's side:
  Hunters or Arkz), level (1 in every stock deck; not editable) and an unlock flag (0..179, one per stock deck).
- A deck is listed once its unlock flag is set and the player owns its Story Character. "always" lists it from the
  start; a new deck may share a stock deck's flag.
- The game greys out a deck that breaks the deck rules: 30 cards, at most 3 copies, no creatures in a Hunters deck, no
  items in an Arkz deck, every card usable by the Story Character (class limits). com_deck_get lists the problems.
- With Caelum a folder holds 64 decks and the project's new Story Characters get folders of their own.
- A pick sends the whole deck, so other players need no modpack; the server checks the deck rules like any deck
  (a server must know the pack's new cards). Online, Caelum reads the file only from a modpack the server provides.

## Workflow
1. com_decks_get; com_deck_get <number> for a deck's cards.
2. com_deck_set(number, ...) to change a deck, com_deck_set(copy_from, name, ...) to add one; com_deck_hide /
   com_deck_restore for stock decks; com_deck_remove for added ones.
3. project_save; project_build. The modpack carries caelum_com_decks.txt.
"""

GUIDES = {
    'overview': ('Overview: how the Modkit works and the tool groups (read first)', OVERVIEW),
    'projects': ('Projects, Undo, saving and building the modpack', PROJECTS),
    'assets': ('Finding assets on the disc', ASSETS),
    'exports': ('Exporting assets to folders, formats', EXPORTS),
    'models': ('Models, scenes, animations and textures: bringing files back from Blender and picture editors', MODELS),
    'cards': ('Cards: stats, abilities, text, artwork, new cards', CARDS),
    'quests': ('Quests: story chapters, descriptors, flags, where a new chapter can go', QUESTS),
    'quest_scripts': ('Quest scripts and dialogue: the script language', QUEST_SCRIPTS),
    'placements': ('NPC and object placements', PLACEMENTS),
    'music': ('Music: the lobby jukebox, new music tracks, story city and battle music', MUSIC),
    'com_decks': ('COM decks: the decks a player picks for a COM seat in Free Battle and at battle tables', COM_DECKS),
    'limits': ('Limits: what cannot be done', LIMITS),
}


def text(topic):
    return GUIDES[topic][1]
