"""Plain-language asset types: what a file is, what uses it, and how to work with it in the Modkit.

`describe(asset)` -> {'type', 'what', 'used', 'edit'} from the scanner's kind plus file-name families.
Sources: the scanner's format readers, the ported loaders and ANALYSIS_PROGRESS (blocks 104, 111, 151,
184, 238 and the scene/lighting/quest docs). Where the layout is not decoded the text says so instead of
guessing. Internal kinds are unchanged (code depends on them); this is presentation only.
"""
import functools
import json
import re
from pathlib import Path

# (kind or None for any, base-name regex, type, what it is, what uses it, how to work with it)
FAMILIES = (
    (None, r'lightentry\.bin', 'Scene light table', '768 light records (direction, colour, ambient) for maps and battle stages.',
     'Applied when a scene starts; the record is chosen per map area or battle stage.', 'Edit through a scene: Export glTF… / Import → Scene GLB… on its render REL (the sun).'),
    (None, r'fogentry(_a|_card)?\.dat', 'Scene fog table', '128 fog records (colour, near, far): fogentry = field maps, _card = battle stages, _a = alternate asset set.',
     'Chosen per map or battle stage when a scene starts.', 'Edit through a scene: Export glTF… / Import → Scene GLB… (the "Caelum fog" empty).'),
    (None, r'particleentry.*\.dat', 'Particle effect table', 'Parameters of the particle effects (sparks, smoke, magic) for one area or mode.',
     'particleentry.dat (ids 0x000-0x1FF) is loaded at start-up for every scene; particleentryaNN.dat / particleentryacard.dat (ids 0x200-0x23F) with the area or battle stage. Effects refer to entries by id.', 'Edit → Particles… (a project is needed): emission, size, motion, lifetime and fade, colour, texture, mode and flags of each effect.'),
    (None, r'(hero|dark)_\d+\.bin', 'Story chapter descriptor', 'One story chapter (Hunters "hero" / Arkz "dark"): its script and placement files, the battle maps offered at the Entry Counter, the story characters decks may use, and what each battle outcome does (next chapter, ending, chained battle, character episode, CPU chat).',
     'Read when the chapter starts and when a story battle ends.', 'View → Chapter… shows it; with a project open everything there is editable.'),
    (None, r'map_city_scenario_[hd]_\d+_e\.dat', 'Story chapter NPC set', 'Which NPCs stand where in the city for this chapter: class, position, facing, show/hide flags, object number and the script label they run when talked to.',
     'Loaded with the chapter script of the same name (story mode, offline).', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'map_city_scenario_[hd]_\d+_o\.dat', 'Story chapter object set', 'Objects of this chapter: doors, warps, shop counters, player start points, quest triggers and decorations, with positions.',
     'Loaded with the chapter script of the same name (story mode, offline).', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'map_city_(on|off)_battle_[eo]\.dat', 'Free-battle city placements', 'NPCs (e) or objects (o) of the city outside story mode; "on" while a card battle is running.',
     'Loaded by the city when the game is not in story mode.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'map_(card)?lobby_?\d+o\.dat', 'Lobby object set', 'Objects placed in this lobby (counters, terminals, decorations).',
     'Loaded with the lobby map.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'[nr]_map_\d+d\.dat', 'Battle stage object set', 'Objects placed on this battle stage (0x44-byte object records).',
     'Loaded with the battle stage of the same name.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'(map_\w+|[nr]_map_\d+)i\.bin', 'Scene special-texture table', '"ind0" table: which scene textures get a special texture effect (water/heat-haze style indirect textures).',
     'Loaded with the scene of the same name.', 'Not editable yet.'),
    (None, r'tutal_.*\.bin', 'Tutorial script', 'Event script and text of a tutorial step, one file per language (e/f/g/j/s).',
     'Run by the tutorial event-script runner.', 'Not editable yet.'),
    (None, r'(kranz|silfer|inolis|lura|endu|break)\d+_[efgjs]\.bin', 'Character episode text', 'Script and text of a character episode cutscene, one file per language; the pictures are in the .pae of the same name.',
     'Played from the story menus.', 'Not editable yet.'),
    (None, r'(kranz|silfer|inolis|lura|endu|break)\d+\.pae', 'Character episode cutscene', '2D animated cutscene (portraits, backgrounds, layered animation) of a character episode; its text is in the per-language .bin files.',
     'Played from the story menus.', 'Its manga pictures are listed under it in the Quests tab: select one for the 2D view and Export / Import PNG…, or use Export Pictures… / Import Pictures… on the package (same sizes); the animation (where and when each piece shows) is not edited.'),
    (None, r'(challenge|battle)_mlt_stg\d+_j\.dat|challenge_stg\d+_j\.dat', 'Battle / Challenge mode stage data (Episode I/II)', 'Stage data of the Episode I/II Battle and Challenge modes (multiplayer), which Episode III does not have; the layout is not decoded.',
     'Not established.', 'Export raw only.'),
    (None, r'battleparamentry.*\.dat', 'Enemy parameter table (Episode I/II)', 'Episode I/II enemy attack/resist/movement tables kept on the disc.',
     'Not used by Episode III battles.', 'Export raw only.'),
    (None, r'npc\w*_data\.rel', 'NPC model REL', 'A field NPC model with its node tree, loaded as a REL.', 'Field NPC objects in the city and lobbies.', 'NPCs tab: preview, export and import.'),
    (None, r'(bo\d+(op|en)cam|cam_\w+|commoncam)\.rel', 'Battle camera script', 'Camera moves for a battle stage, boss opening/ending or the shared battle camera.',
     'Chosen per battle stage (stage camera table).', 'Not editable yet.'),
    (None, r'cardstagecommon\.rel', 'Battle stage components', 'Shared components of card-battle stages.', 'Every card battle.', 'Not editable yet.'),
    (None, r'qtoff.*\.rel', 'Unused Episode I/II quest list', 'Episode I/II leftover: the offline quest list (titles, clients, rewards, quest file names) or the Challenge Mode stage list of the Episode I & II engine Episode III is built on.', 'Nothing: no Episode III executable (PsoV3/boot/switcher/iwanaga, all regions) names or builds these file names, and no recorded run reads them.', 'Export raw only; editing it would not change the game.'),
    (None, r'vssver\.scc', 'Developer leftover', 'Visual SourceSafe bookkeeping file left on the disc by the developers.', 'Nothing in the game.', 'Ignore.'),
    (None, r'(help|manual|menu|op)\w*\.html?', 'Help page (HTML)', 'Page of the built-in HTML help/manual (network setup and online help).', 'The in-game help browser.', 'Export raw only.'),
    (None, r'.*\.(png|bmp|gif|jpe?g)', 'Help page image', 'Picture used by the built-in HTML help/manual pages.', 'The in-game help browser.', 'Export raw only.'),
    (None, r'ws_data_\w+\.bin', 'Chat word filter', 'Words the game filters out of names and chat, one file per language (_old = previous list).', 'Name entry and online chat.', 'Not editable yet.'),
    (None, r'aiprm\.dat', 'CPU opponent AI parameters', 'Score, strategy and probability parameters of the CPU opponents.', 'Every CPU opponent in battle.', 'Edit → AI….'),
    (None, r'aichaindat\.bin', 'CPU opponent combo chains', 'Card combination recipes the CPU opponents try to play.', 'CPU opponents in battle.', 'Not editable yet.'),
    (None, r'aitalk\.bin', 'CPU opponent chat lines', 'Lines CPU opponents say during battles.', 'CPU opponents in battle.', 'Not editable yet.'),
    (None, r'map_city\d+d\.dat', 'City object set', 'Objects placed in a city map (0x44-byte object records).', 'Loaded with the city map.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'map_lobby_soccer\d+o\.dat', 'Lobby object set', 'Objects placed in a soccer lobby.', 'Loaded with the lobby map.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    (None, r'(itemmagedit\.(prs|bin)|itemmagmotion\.dat|itemshieldentry\.dat|item(pt|rt)\.gsl)', 'Item table (Episode I/II)', 'Episode I/II item, mag or drop table the engine still carries (mag editor and motions, shields, drop tables).', 'Leftover Episode I/II item code; not established for Episode III.', 'Export raw only.'),
    (None, r'(weaponrandom\w*|armorrandom|toolrandom|judgeitem|technic)\.rel', 'Item / technique table (Episode I/II)', 'Episode I/II random weapon / armor / tool drops, item judging or technique parameters.', 'Leftover Episode I/II code paths; not established for Episode III.', 'Export raw only.'),
    (None, r'setdatatable\w*\.rel', 'Map-name table (Episode I/II)', 'Map names of the Episode I/II adventure areas (offline, online, Ultimate and event-demo variants).', 'Not named by the Episode III code.', 'Export raw only.'),
    (None, r'itempmt\.prs', 'Item parameter table (Episode I/II)', 'Episode I/II item parameters kept on the disc.', 'Leftover item code paths.', 'Export raw only.'),
    (None, r'.*\.gba', 'Game Boy Advance program', 'A program the game can send to a connected Game Boy Advance.', 'GBA link features.', 'Export raw only.'),
    (None, r'vms_icon\d*\.tp', 'Memory card icon', 'Icon shown for the save file in the memory card screen.', 'Memory card manager.', 'Export raw only.'),
    (None, r'opening\.bnr', 'Disc banner', 'Banner picture and title shown in the GameCube menu.', 'The console menu.', 'Export raw only.'),
    (None, r'iwanagad?\.dol', 'Developer executable', 'An extra executable left on the disc by the developers (not the game itself).', 'Not run by the game.', 'Export raw only.'),
    (None, r'(net(banner|icon))\.tpl', 'Network screen picture', 'Banner/icon picture for the network screens.', 'Network screens.', 'Export raw only.'),
    (None, r'adending\.rel', 'Ending data module', 'Data module used by the ending sequence.', 'The ending.', 'Export raw only.'),
    (None, r'ae_.*\.pae', 'Menu screen animation', '2D animated menu/results screen package (layers, frames, textures), often one per language.',
     'Menus, results screens, deck and auction screens.', 'Textures inside can be exported/replaced; animation editing is not supported.'),
)

KINDS = {
    'Player motion library (RelChunk)': ('Player animations', 'Every animation of the player characters (walking, running, card moves, emotes), in one file.', 'Read by the game for every player character, in the city, lobbies and battles.', "Character imports with animations write it back; see the Files tab's motion list."),
    'Unused motion REL': ('Unused animation file', 'An animation file left on the disc that no game code opens (the town NPCs read their animations from PlyMotionNpcTown.cpt).', 'Nothing: the game never loads it.', 'Export raw only. Changing it has no effect in game.'),
    'Unused player motion REL': ('Unused player animation file', 'An older copy of the player animations that no game code opens (the game reads PlyMotionData.rlc).', 'Nothing: the game never loads it.', 'Export raw only. Edit the player animations in PlyMotionData.rlc instead.'),
    'GSL archive': ('Archive (GSL)', 'An Episode I&II archive of several files: area maps, placement sets and quest scripts.', 'Opened by the game when the area or quest that needs it loads.', 'Edit the placement sets and scripts listed inside it; the archive is rebuilt around them.'),
    'GX texture/palette': ('Texture', 'One texture image inside a texture bank.', 'Drawn by the models of the bank that holds it.', 'Export/Import → PNG… (same size).'),
    'GVM texture bank': ('Texture bank', 'A set of textures for a model, scene or menu (GVM).', 'Bound by position to the texture list of its model or scene.', 'Select a texture inside to export or replace it; scene replacements can add textures.'),
    'Ninja model': ('3D model', 'A Ninja/GameCube 3D model (.nj / .gj) with its node tree.', 'Props, characters, effects, depending on the file.', 'Preview 3D, Export → glTF…; GX models and props: Import → Model GLB….'),
    'Ninja motion': ('Animation', 'A Ninja motion (.njm): keyframes for a model\'s nodes.', 'Played on the model with the matching node tree.', 'Not editable yet.'),
    'BML archive': ('Model bundle (BML)', 'A bundle of models, their textures and motions.', 'Loaded whole by the object or character that needs it.', 'Edit the models and textures listed inside it.'),
    'Battle map/index': ('Battle map', 'A card-battle map (grid, rules, starts, opponents) or a language index of maps.', 'Free battles, story battles and online battles.', 'Edit → Map….'),
    'Quest bytecode': ('Quest / story script', 'A quest-VM script with its dialogue, one file per language (e/f/g/j/s): labels the NPCs run when talked to, cutscenes, flags and quest unlocks.', 'Runs the story chapter, quest or event.', 'Edit → Dialogue / Script… reads labels, who starts them and the dialogue; with a project open it edits the dialogue and the instructions.'),
    'ADX stream': ('Music or voice (ADX)', 'A CRI ADX audio stream: music, jingles or voice.', 'Played by the game\'s sound system.', 'Export/Import → WAV….'),
    'ACX stream collection': ('Audio collection (ACX)', 'Several ADX streams in one file.', 'Played by the game\'s sound system.', 'Select a stream inside.'),
    'Sofdec movie': ('Movie (Sofdec)', 'A full-motion video cutscene.', 'Played between scenes.', 'Export raw only.'),
    'MusyX pool': ('Sound effect bank: pool', 'MusyX sound-effect data (pool part).', 'Sound effects.', 'Edit → Sound Effects… on the bank.'),
    'MusyX project': ('Sound effect bank: project', 'MusyX sound-effect data (project part).', 'Sound effects.', 'Edit → Sound Effects… on the bank.'),
    'MusyX samples': ('Sound effect bank: samples', 'MusyX sound-effect sample data.', 'Sound effects.', 'Edit → Sound Effects… on the bank.'),
    'MusyX sample directory': ('Sound effect bank: directory', 'MusyX sample directory.', 'Sound effects.', 'Edit → Sound Effects… on the bank.'),
    'Text/font archive': ('Text or font archive', 'Game text tables or font data.', 'Menus and messages.', 'Edit → UI Text… where available.'),
    'Text table REL': ('Text table', 'A table of game text (menus, shops, dice/status).', 'Menus and messages.', 'Edit → UI/Shop/Dice Text… where available.'),
    'Card text': ('Card text', 'Card names and descriptions for one language.', 'Card lists, deck editor and battles.', 'Edit → Card Text….'),
    'Card definitions': ('Card definitions', 'Every card\'s stats and abilities.', 'Deck editor and battles.', 'Edit → Card Stats….'),
    'Scene render/set REL': ('Scene (render)', 'The 3D scene of a map or battle stage: sections, models and textures list.', 'Loaded when the map or stage starts.', 'Export glTF… writes the whole scene (with light, fog and collision); Import → Scene GLB… brings it back.'),
    'Scene collision REL': ('Scene collision', 'The walkable floors and walls of a map.', 'Player and object movement, floor heights.', 'Edited inside its scene: the "Caelum collision" group of the scene GLB.'),
    'Texture animation': ('Scene texture animation', 'Scrolling-UV and flipbook settings for a scene (.tam).', 'The scene of the same name.', 'Edited through scene exports/replacements (material properties).'),
    'AFS archive': ('Archive (AFS)', 'A CRI AFS archive holding many files.', 'Whatever its members are.', 'Edit the members listed inside it.'),
    'PRS wrapper': ('Compressed file (PRS)', 'A PRS-compressed file; its contents are listed inside once decoded.', 'Whatever its contents are.', 'Edit the contents listed inside it.'),
    'PAE 2D package': ('2D animation package', 'A layered 2D animation package with its own textures.', 'Menus and cutscenes.', 'Textures inside can be exported/replaced.'),
    'Unused Episode I/II quest list': ('Unused Episode I/II quest list', 'Episode I/II leftover: the offline quest list (titles, clients, rewards, quest file names) or the Challenge Mode stage list of the Episode I & II engine Episode III is built on.', 'Nothing: no Episode III executable (PsoV3/boot/switcher/iwanaga, all regions) names or builds these file names, and no recorded run reads them.', 'Export raw only; editing it would not change the game.'),
    'Character appearance catalog': ('Character appearance table', 'Appearance records (class, colours, proportions) of story characters and NPCs.', 'Character and NPC creation.', 'NPCs tab.'),
    'Executable REL (not a model)': ('Code module (REL)', 'A relocatable code module.', 'Loaded by the game as code.', 'Export raw only.'),
    'Data REL (variant unresolved)': ('Data module (REL)', 'A relocatable data module whose purpose is not identified yet.', 'Not established.', 'Export raw only.'),
    'AI parameters': ('CPU opponent AI parameters', 'How each CPU opponent plays: card priorities and behaviour settings.', 'CPU opponents in battle.', 'Edit → AI….'),
    'NPC placement set': ('NPC placement set', 'Which NPCs stand where, and what they do when talked to.', 'Loaded with its map.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    'Object placement set': ('Object placement set', 'Objects placed on a map (doors, warps, counters, triggers, decorations).', 'Loaded with its map.', 'Edit → Placements… (table), or Export → Placements GLB… / Import → Placements GLB… to move, turn, duplicate or delete them in Blender.'),
    'Character episode script': ('Character episode (manga cutscene)', 'One language of a character episode: the manga scene\'s text (pages of speech), and the commands that show pictures, play music and wait.',
                                 'Played in the story when its episode is reached; the pictures are the episode\'s .pae package.',
                                 'Edit → Episode Text… changes its messages (one language file); the music cues are chosen in the Audio tab.'),
    'Download quest': ('Download quest (battle map for the server)', 'A battle map this project adds for the server (New Quest… > Free Battle quest): one language of a free battle or a quest with CPU opponents, in the disc\'s map format.',
                       'Teaserv / newserv offer it in Download quests (and its online battle list) and send it to the client; the client needs no modpack. Build Modpack leaves it out.',
                       'Edit → Download Quest… (name, location, description, kind, stage); Edit → Map… (grid, starts, rules, CPU decks, map AI, dialogue, rewards, unavailable characters); Export → Download Quest (.mnm)… writes the files for the server\'s system/ep3/maps folder.'),
    'Story chapter descriptor': ('Story chapter descriptor', 'One story chapter: maps, allowed story characters and battle outcomes.', 'Read when the chapter starts.', 'View → Chapter….'),
    'Data (schema unresolved)': ('Game data (not decoded)', 'Game data whose layout is not decoded yet.', 'Not established.', 'Export raw only.'),
    'Unknown': ('Other file', 'A file the scanner does not recognise.', 'Not established.', 'Export raw only.'),
}


# Files of an archive: (parent base-name regex, type, what, used, edit)
PARENTS = (
    (r'cardtex_full\.afs', 'Card picture', 'Full-size picture of one card (texture), by card number.', 'Card lists, deck editor and battles.', 'Export raw for now; picture editing for card art is not wired up yet.'),
    (r'cardtex\.afs', 'Card picture (small)', 'Smaller card picture (texture) used by set/list screens.', 'Card lists.', 'Export raw for now; picture editing for card art is not wired up yet.'),
    (r'cardplayertex\.afs', 'Story character texture', "Texture of a story character's 3D model.", 'Story characters in the city and battles.', 'Export/Import → PNG…; NPCs tab for the model.'),
    (r'fe_obj_hira_kage\.bml', 'BML member (little-endian archive)', 'A model or texture bank inside the one little-endian BML on the disc; the scanner lists it but does not decode it.', 'Stage objects that load this archive.', 'Export raw only.'),
    (r'ws_data_\w+\.bin', 'Chat word filter part', 'Part of a word filter list.', 'Name entry and online chat.', 'Not editable yet.'),
)
# Everything under these disc folders belongs to one subsystem.
FOLDERS = (
    (r'browser/', 'Network setup browser file', 'Page, setting, picture or sound of the built-in web browser used for network setup and online help.', 'The network setup and help screens.', 'Export raw only.'),
)


def base(asset):
    return asset['name'].replace('\\', '/').rsplit('/', 1)[-1].lower()


VIA_CHARACTER = ("Not edited in this tab: animations go out and come back with a model that plays them. Export the model "
                 "with its animations from {where} (Export Character glTF…, \"Include animations\" ticked), edit the motion in "
                 "Blender, and import the file back there; the changed bones are written into this file.")


def motion_edit(asset, report):
    """(type, what, used, edit) for a motion file: how it is edited (through which tab), or None."""
    from . import motion_catalog as mc
    name = base(asset).lower()
    if asset['kind'] == 'Player motion library (RelChunk)' or name == 'plymotiondata.rlc':
        return ('Player motion library', 'Every player and story-character motion (one chunk per motion; the rows below list them).',
                'Players and story characters in lobbies, fields and battles.',
                VIA_CHARACTER.format(where='the Characters or NPCs tab (a named character)'))
    if mc.is_town(asset) or name in (mc.TOWN.lower(), mc.TOWN.lower() + '.decoded'):
        return ('Town NPC motions', 'The four motions every town NPC plays (idle, walk and talk poses).', 'Town NPCs in every city.',
                VIA_CHARACTER.format(where='the NPCs tab (any field NPC except the walking mekas)'))
    if asset['kind'] in ('Unused motion REL', 'Unused player motion REL') or name in ('plymotiondata.rel', 'plymotionnpctown.rel', 'plyendingmotiondata.rel'):
        return ('Unused motion file', 'A motion file no code of this game names.', 'Nothing: the game never loads it.',
                'Not edited: changing it would have no effect in game (the game reads PlyMotionData.rlc).')
    if asset['kind'] == 'Ninja motion':
        parent = report['assets'][asset['parent']] if report is not None and asset.get('parent') is not None else None
        container = base(parent).lower() if parent else ''
        if container in tuple(n.lower() for n in mc.OWN_BML_FILES):
            return ('Walking meka motion', 'One of the walking meka\'s own motions (stop or walk), inside its BML.', 'The walking meka NPCs.',
                    VIA_CHARACTER.format(where='the NPCs tab (Walking meka)'))
        if container.startswith(('bm_ene_', 'cardene_')):
            return ('Creature motion', 'A motion of a creature or boss figure, inside its BML.', 'That creature in card battles.',
                    'Not edited in this tab: Export Creature glTF… (Creatures tab) carries the creature\'s motions to Blender for '
                    'reference; bringing edited creature motions back is not supported yet.')
        return ('Animation', 'A Ninja motion (.njm): keyframes for a model\'s nodes.', 'Played on the model with the matching node tree.',
                'Not edited in this tab, and no tab exports this motion with its model yet.')
    return None


# Parameters tab subcategories: (key, title, Type-column note, open at start, details when the group is selected).
PARAMETER_GROUPS = (
    ("particles", "Particle effects", "Edit → Particles…", True,
     "Particle effect tables: particleentry.dat (effects 0x000-0x1FF, every scene) and one table per area or for the "
     "battle stages (effects 0x200-0x23F). Select one and press Edit → Particles… (a project is needed). Particle "
     "edits are kept online too: they only change how effects look."),
    ("other", "Other game data", "", False,
     "Game data whose layout is not decoded yet (item model table, start-up data, a symbol chat collision table, the "
     "effect module). Export only."),
    ("episode12", "Episode I/II leftovers", "Not used by Episode III gameplay", False,
     "Tables from PSO Episode I & II that the shared engine still carries on the disc: enemy stats, item drops, "
     "techniques, mags, shields, the adventure areas' map names and the stages of the Battle and Challenge modes. Episode III's card battles and lobbies are not "
     "known to use them, so they can be ignored when modding. Export only."),
)


# Characters tab subcategories: (key, title, Type-column note, open at start, details when the group is selected).
# "unused" holds the disc files no code or data names (unused_characters.json, tools/build_modkit_unused_characters.py),
# split by what they were in Episode I/II (UNUSED_CHARACTER_GROUPS); members of a file follow their file.
CHARACTER_GROUPS = (
    ("custom", "Custom Characters", "Added by this project (New Character…)", True,
     "Character files this project adds with New Character…: each is a copy of one of the game's character files "
     "under a name of your own. Preview, export and import them like any other character; the original stays as it "
     "is.\n\n"
     "The game does not show a custom character by itself. A server can: a Teaserv concert names the file as its "
     "performer (setting \"model\"), with one of the file's animations (setting \"motion\"). Build the modpack and put "
     "it in the server's mod list so every player has the file.\n\n"
     "To remove one, open New Character… and use Remove selected on its first page."),
    ("players", "Players", "", True,
     "Player character parts: bodies, heads, hair, caps and the character-creation motions (pl*.nj / .gj)."),
    ("creatures", "Creatures and bosses", "", False,
     "Battle figures of creature and boss cards, and their effects. The Creatures tab lists them per card."),
    ("npcs", "NPCs and story characters", "", False,
     "Town NPCs, story characters and the card players' parts. The NPCs tab lists them per NPC."),
    ("objects", "Objects and scenery", "", False,
     "City, lobby and stage objects, battle-stage parts and other scenery loaded by name. The Props tab lists the "
     "props per scene."),
    ("effects", "Effects and markers", "", False,
     "Technique and battle effects, cursors, warp markers and figure effects."),
    ("unused", "Unused (never loaded)", "No code or data names these files", False,
     "Files no code and no data on the disc names, so the game never loads them: mostly Episode I/II leftovers "
     "(the Dragon, De Rol Le, Vol Opt, Gryphon, Dark Falz, Episode I/II enemies, NPCs and field objects). Checked by "
     "searching every file name in the game code (DOL), every other disc file and every compressed payload, and "
     "against the code's file-name patterns (tools/build_modkit_unused_characters.py).\n\n"
     "Editing one of these files changes nothing in game. They are free content, not free slots: to show one, export "
     "it (Export glTF…) and import it over something the game does load (an NPC slot, a creature or item card's "
     "model, a prop). The 35 unused NPC models can also start a new NPC (NPCs tab → New NPC…)."),
)
SCENE_GROUPS = (
    ("city", "City scenes", "", True,
     "The city (Morgue / Pioneer 2 town) scenes: map_city00_00 to map_city02_00 (area 0, one per variant of the "
     "town) and map_acity00_00 (the alternate asset set). Light record 0, field fog 33 / 35 / 36.\n\n"
     "Custom cities lists the city scenes this project adds (New City…): a chapter loads one in place of its own city "
     "when its Chapter window chooses it."),
    ("lobby", "Lobby scenes", "", True,
     "The online lobbies (area 15 of the game's scene list, map numbers 0-19): lobbies 01-10 (map_lobby_*), the three "
     "event lobbies (red / yellow / green), the two soccer fields (map_soccer11 / 12, object sets map_lobby_soccer01 / "
     "02) and the Episode III card lobbies 01-05 (map_cardlobby*). The server picks the lobby: its join packet "
     "carries the map number. Light record 15; field fog 34, the card lobbies 37.\n\n"
     "Custom Lobbies lists the lobbies this project adds after them (New Lobby…)."),
    ("battle", "Battle scenes", "", True,
     "The card-battle stages (area 1 of the scene list): n_map_* and r_map_*, and the project's new stages MapMan "
     "(stage 10) and n_map_13 (stage 16) from New Scene…. Stages… lists every stage with its files, light, fog, "
     "music, camera and battles."),
    ("other", "Other scene files", "", False,
     "Scene tables and files that belong to no single scene (fog and light tables, indirect-texture tables)."),
)


# Episode I&II Scenes subcategories: the game's areas, in the order of its area ids. Each floor is one row of the
# game's scene tables (pso-decomp src/pso/map/FloorWaveEvents.cpp: normal_floor_scene_table and, for Ultimate,
# ult_floor_scene_table, indexed by the area ids of include/pso/map/FloorArea.h): (group key, area id, floor name,
# normal map, Ultimate map). A floor's files are Scene/<map>... of both maps.
EP12_SCENE_FLOORS = (
    ("pioneer2", 0x00, "Pioneer 2", "map_city00", "map_acity00"),
    ("forest", 0x01, "Forest 1", "map_forest01", "map_aforest01"),
    ("forest", 0x02, "Forest 2", "map_forest02", "map_aforest02"),
    ("caves", 0x03, "Cave 1", "map_cave01", "map_acave01"),
    ("caves", 0x04, "Cave 2", "map_cave02", "map_acave02"),
    ("caves", 0x05, "Cave 3", "map_cave03", "map_acave03"),
    ("mines", 0x06, "Mine 1", "map_machine01", "map_amachine01"),
    ("mines", 0x07, "Mine 2", "map_machine02", "map_amachine02"),
    ("ruins", 0x08, "Ruins 1", "map_ancient01", "map_aancient01"),
    ("ruins", 0x09, "Ruins 2", "map_ancient02", "map_aancient02"),
    ("ruins", 0x0A, "Ruins 3", "map_ancient03", "map_aancient03"),
    ("bosses1", 0x0B, "Dragon", "map_boss01", "map_aboss01"),
    ("bosses1", 0x0C, "De Rol Le", "map_boss02", "map_aboss02"),
    ("bosses1", 0x0D, "Vol Opt", "map_boss03", "map_aboss03"),
    ("bosses1", 0x0E, "Dark Falz", "map_darkfalz00", None),
    ("pioneer2", 0x12, "Lab", "map_labo00", None),
    ("vrtemple", 0x13, "VR Temple Alpha", "map_ruins01", None),
    ("vrtemple", 0x14, "VR Temple Beta", "map_ruins02", None),
    ("vrspaceship", 0x15, "VR Spaceship Alpha", "map_space01", None),
    ("vrspaceship", 0x16, "VR Spaceship Beta", "map_space02", None),
    ("cca", 0x17, "Central Control Area", "map_jungle01", None),
    ("cca", 0x18, "Jungle North", "map_jungle02", None),
    ("cca", 0x19, "Jungle East", "map_jungle03", None),
    ("cca", 0x1A, "Mountain", "map_jungle04", None),
    ("cca", 0x1B, "Seaside", "map_jungle05", None),
    ("cca", 0x22, "Seaside at Night", "map_jungle06", None),
    ("tower", 0x23, "Control Tower", "map_jungle07", None),
    ("seabed", 0x1C, "Seabed Upper", "map_seabed01", None),
    ("seabed", 0x1D, "Seabed Lower", "map_seabed02", None),
    ("bosses2", 0x1E, "Gal Gryphon", "map_boss05", None),
    ("bosses2", 0x1F, "Olga Flow", "map_boss06", None),
    ("bosses2", 0x20, "Barba Ray", "map_boss07", None),
    ("bosses2", 0x21, "Gol Dragon", "map_boss08", None),
    ("battle", 0x10, "Spaceship", "map_vs01", None),
    ("battle", 0x11, "Palace", "map_vs02", None),
)
EP12_SCENE_GROUPS = (
    ("pioneer2", "Pioneer 2 and Lab", "Episode I / Episode II town", True,
     "The towns: Pioneer 2 (area 0, map_city00; Ultimate map_acity00) and the Lab of Episode II (area 18, map_labo00)."),
    ("forest", "Forest", "Episode I", False,
     "Forest 1 and 2 (areas 1-2): map_forest01 / 02, Ultimate map_aforest01 / 02."),
    ("caves", "Caves", "Episode I", False,
     "Cave 1-3 (areas 3-5): map_cave01-03, one set of files per layout variant (_00, _01, ...); Ultimate map_acave01-03."),
    ("mines", "Mines", "Episode I", False,
     "Mine 1 and 2 (areas 6-7): map_machine01 / 02 with their variants; Ultimate map_amachine01 / 02."),
    ("ruins", "Ruins", "Episode I", False,
     "Ruins 1-3 (areas 8-10): map_ancient01-03 with their variants; Ultimate map_aancient01-03."),
    ("bosses1", "Episode I bosses", "Episode I", False,
     "The boss arenas of Episode I: Dragon (map_boss01), De Rol Le (map_boss02), Vol Opt (map_boss03), Ultimate "
     "map_aboss01-03, and Dark Falz (map_darkfalz00)."),
    ("vrtemple", "VR Temple", "Episode II", False,
     "VR Temple Alpha and Beta (areas 19-20): map_ruins01 / 02 with their variants."),
    ("vrspaceship", "VR Spaceship", "Episode II", False,
     "VR Spaceship Alpha and Beta (areas 21-22): map_space01 / 02 with their variants."),
    ("cca", "Central Control Area", "Episode II", False,
     "Gal Da Val Island: the Central Control Area (map_jungle01), Jungle North and East (map_jungle02 / 03), the Mountain "
     "(map_jungle04, three variants), the Seaside (map_jungle05) and the Seaside at Night (map_jungle06)."),
    ("tower", "Control Tower", "Episode II", False,
     "The Control Tower (area 35): map_jungle07 with its five variants."),
    ("seabed", "Seabed", "Episode II", False,
     "Seabed Upper and Lower (areas 28-29): map_seabed01 / 02 with their variants."),
    ("bosses2", "Episode II bosses", "Episode II", False,
     "The boss arenas of Episode II: Gal Gryphon (map_boss05), Olga Flow (map_boss06), Barba Ray (map_boss07) and Gol "
     "Dragon (map_boss08)."),
    ("lobby", "Lobby scenes", "", False,
     "The online lobbies (area 15): lobbies 01-10 (map_lobby_*), the event lobbies (red, yellow, green) and the soccer "
     "fields (map_soccer11 / 12)."),
    ("battle", "Battle mode stages", "", False,
     "The Battle mode stages: Spaceship (area 16, map_vs01) and Palace (area 17, map_vs02), with their variants."),
    ("other", "Scene tables", "", False,
     "Tables shared by every scene: fog (fogentry.dat, Ultimate fogentry_a.dat), lights (lightentry.bin) and indirect "
     "textures (indinfo.dat)."),
)
EP12_FLOOR_BY_MAP = {m: floor for floor in EP12_SCENE_FLOORS for m in floor[3:] if m}


def ep12_scene_floor(asset):
    """The EP12_SCENE_FLOORS row of an Episode I&II scene file (Scene/<map>... of its normal or Ultimate map), or
    None."""
    n = asset['locator'][0]['path'].lower().rsplit('/', 1)[-1]
    m = re.match(r'(map_[a-z]+\d\d)', n)
    return EP12_FLOOR_BY_MAP.get(m.group(1)) if m else None


def scene_group(asset, game=None):
    """Scenes subcategory key of a Scenes-tab asset, from its file name ("custom" for a new lobby's file). On an
    Episode I&II disc (game "ep12") the key of its area (EP12_SCENE_GROUPS)."""
    n = asset['locator'][0]['path'].lower().rsplit('/', 1)[-1]
    if game == 'ep12':
        floor = ep12_scene_floor(asset)
        if floor:
            return floor[0]
        return 'lobby' if re.match(r'map_(lobby|soccer)', n) else 'other'
    m = re.match(r'map_cardlobby(\d{2})', n)
    if m and int(m.group(1)) >= 6 or n == 'caelum_lobbies.txt':
        return 'custom'
    m = re.match(r'map_city(\d{2})', n)
    if m and int(m.group(1)) >= 3 or n == 'caelum_cities.txt':   # a project's city scene (new_cities.py)
        return 'citycustom'
    if re.match(r'map_a?city', n):
        return 'city'
    if re.match(r'map_(lobby|cardlobby|soccer)', n):
        return 'lobby'
    if re.match(r'([nr]_map_\d|mapman)', n) or n == 'caelum_new_scenes.json':
        return 'battle'
    return 'other'


UNUSED_CHARACTER_GROUPS = (
    ("bosses", "Bosses"), ("creatures", "Creatures"), ("npcs", "NPCs"), ("players", "Player parts"),
    ("objects", "Objects and scenery"), ("effects", "Effects"),
)


@functools.lru_cache(None)
def unused_characters():
    """{disc path: unused family} from unused_characters.json (empty when the file is missing)."""
    try:
        return json.loads(Path(__file__).with_name('unused_characters.json').read_text(encoding='utf-8'))['files']
    except (OSError, ValueError, KeyError):
        return {}


@functools.lru_cache(None)
def _same_skeleton():
    try:
        return json.loads(Path(__file__).with_name('unused_characters.json').read_text(encoding='utf-8')).get('same_skeleton', {})
    except (OSError, ValueError):
        return {}


def unused_note(asset):
    """("Used by", "Working with it") texts for an asset of a never-loaded Characters-tab file, else None."""
    path = asset['locator'][0]['path']
    if path not in unused_characters():
        return None
    used = (f"Nothing: no code or data names {path}, so the game never loads it (an Episode I/II leftover). "
            "Changes to it have no effect in game.")
    fits = _same_skeleton().get(path, [])
    edit = ("Use it as free content: Export glTF… it and import it over a model the game loads (a creature or item "
            "card, an NPC, a prop).")
    if fits:
        shown = ", ".join(fits[:6]) + (f" and {len(fits) - 6} more" if len(fits) > 6 else "")
        edit += (f" A model in it has the same node tree as a model in {shown}: that model's animations play on it "
                 "unchanged, so it can replace it without new animations.")
    else:
        edit += " No loaded model has its node tree, so a replacement needs its own rig in Blender (or plays without animation)."
    return used, edit


def character_group(asset, game="ep3"):
    """(Characters subcategory key, unused family or None) of a Characters-tab asset, from its disc file's name."""
    # The never-loaded list was made from Episode III discs; Episode I&II (game "ep12") loads those files.
    if asset.get('clone_root') is not None:   # a custom character's file or one of its members (new_characters.py)
        return 'custom', None
    path = asset['locator'][0]['path']
    family = unused_characters().get(path) if game == "ep3" else None
    if family:
        return 'unused', family
    n = path.lower().rsplit('/', 1)[-1]
    if re.match(r'pl[a-z]{2}\w*\.(nj|gj)$', n) or n.startswith('charamakingmot'):
        return 'players', None
    if re.match(r'(bm_eff|bm_tec|bm_technic|figure\w*eff|bm_ply_|bm_player_eff|mahoujin|warp_[a-z]\.|biri_ball|new_marker|'
                r'map_eff|re_b_mark)', n):
        return 'effects', None
    # bm<digit>... (bm1_s_wala_body, bm4_ps_ma_body.bml, bm7_hidoom.GVM, bm2f_, bm1tl_ ...): Episode I/II enemy files
    # (user 2026-11-29: an NPC file never has a digit right after "bm")
    if re.match(r'(bm_ene_|bm\d|cardene_|hboss|r_boss|r_guard|enemy_|boss|obj_f_enemy)', n):
        return 'creatures', None
    if re.match(r'(bm_n_|bm_nc|bm_npc|npc_|bm_cardplayer|bm_[dh]hosa|bm_[dh]kenk|bm_hikari|rico|\w*char\.dat)', n):
        return 'npcs', None
    return 'objects', None


# Episode I&II Parameters subcategories (key, title, Type-column note, open at start, details), from the loaders in
# pso-decomp: TItemDrop (ItemPT.gsl / ItemRT.gsl drop tables), TSetManager (map d.dat / Ultimate ad.dat), TScene
# load_floor_bin_file (b.bin, split-screen bm.bin), TQuestListChallenge (the challenge stage tables).
EP12_PARAMETER_GROUPS = (
    ("particles", "Particle effects", "Edit → Particles…", True,
     "Particle effect tables: particleentry.dat and one table per area (particleentrya*.dat). Export only on Episode I&II."),
    ("enemies", "Enemy parameters", "", False,
     "Enemy stats per difficulty: BattleParamEntry.dat (offline Episode I), _on (online), _lab / _lab_on (Episode II). "
     "Export only."),
    ("items", "Item and technique tables", "", False,
     "ItemPMT (weapons, armour, mags), ItemShieldEntry, ItemMagEdit / ItemMagMotion, the shop and box random tables "
     "(WeaponRandom*, ArmorRandom, ToolRandom), the tekker's appraisal (JudgeItem, JudgeMes* texts) and the "
     "techniques (technic.rel). Export only."),
    ("drops", "Item drop tables", "", False,
     "Enemy and box drop tables per Section ID and difficulty: the ItemPT*.rel members of ItemPT.gsl and ItemRT*.rel "
     "members of ItemRT.gsl (TItemDrop), one set per mode (normal, Episode II, challenge). Export only."),
    ("maps", "Map data", "", False,
     "Per-floor map files, grouped by area: placement rows (map_*d.dat, Ultimate ad.dat; the Quests tab edits the "
     "placement sets), floor data (b.bin, split-screen bm.bin) and im.bin; and the map-name tables of the quest "
     "modes (SetDataTable*.rel). Export only."),
    ("modes", "Battle and Challenge modes", "", False,
     "Stage data of the Battle mode (battle_mlt_stg*) and the Challenge mode of Episode I (challenge_mlt_stg*) and "
     "Episode II (challenge2_mlt_stg*). Export only."),
    ("other", "Other game data", "", False,
     "Game data whose layout is not decoded yet (the effect module, the symbol chat collision table, De Rol Le's "
     "tunnel screen, sound.bin members). Export only."),
)


def ep12_parameter_group(asset):
    """EP12_PARAMETER_GROUPS key of an Episode I&II Parameters-tab asset, from its file name."""
    from .particle_tables import is_asset as is_particle_table
    if is_particle_table(asset):
        return "particles"
    n = asset['name'].replace('\\', '/').rsplit('/', 1)[-1].lower()
    if n.startswith('battleparamentry'):
        return "enemies"
    if re.match(r'item(pt|rt)', n):
        return "drops"
    if re.match(r'(itempmt|itemshield|itemmag|weaponrandom|armorrandom|toolrandom|judge|technic)', n):
        return "items"
    if re.match(r'(map_|setdatatable)', n):
        return "maps"
    if re.match(r'(battle|challenge2?)_mlt_stg', n):
        return "modes"
    return "other"


def parameter_group(asset, type_name):
    """The Parameters subcategory key of an asset (its Type column text decides the Episode I/II group)."""
    from .particle_tables import is_asset as is_particle_table
    if is_particle_table(asset):
        return "particles"
    if "(Episode I/II)" in type_name:
        return "episode12"
    return "other"


# Episode I&II (game "ep12"): the game data the Episode III table above lists as Episode I/II leftovers is this
# game's own (loaders in pso-decomp: BattleParamTables, item_pmt.cpp ItemPMT.prs, TItemMagSub ItemMagEdit.prs /
# itemmagmotion.dat, TItemProShield ItemShieldEntry.dat, TItemDrop ItemPT.gsl / ItemRT.gsl, ShopWeaponStock
# WeaponRandom<difficulty>.rel, ShopArmorStock ArmorRandom.rel, ShopToolStock ToolRandom.rel, the city's JudgeItem,
# FloorWaveEvents SetDataTable*.rel). describe() looks here first on such a disc.
EP12_FAMILIES = [
    (None, r'(challenge|battle)_mlt_stg\d+_j\.dat|challenge_stg\d+_j\.dat', 'Battle / Challenge mode stage data',
     'Stage data of the Battle mode and of the Challenge mode (Episode I: challenge_*, Episode II: challenge2_*).',
     'The Battle and Challenge modes.', 'Export raw only.'),
    (None, r'battleparamentry.*\.dat', 'Enemy parameter table',
     'Enemy stats, attacks, resistances and movement per difficulty: BattleParamEntry.dat (offline Episode I), _on '
     '(online), _lab / _lab_on (Episode II).', 'Every enemy, per episode and mode.', 'Export raw only.'),
    (None, r'(itemmagedit\.(prs|bin)|itemmagmotion\.dat|itemshieldentry\.dat|item(pt|rt)\.gsl)', 'Item table',
     'The mag editor data and mag motions, the shield entries, or the enemy and box drop tables per Section ID and '
     'difficulty (ItemPT.gsl, ItemRT.gsl).', 'Mags, shields and item drops.', 'Export raw only.'),
    (None, r'(weaponrandom\w*|armorrandom|toolrandom|judgeitem|technic)\.rel', 'Item / technique table',
     'The shops\' random weapon (per difficulty), armour and tool stock, the tekker\'s appraisal (JudgeItem) or the '
     'technique parameters (technic.rel).', 'Shops, the tekker and techniques.', 'Export raw only.'),
    (None, r'setdatatable\w*\.rel', 'Map-name table',
     'Map file names of the adventure areas per quest mode (offline, online, Ultimate and the event-demo variant).',
     'Loading the floors of a quest.', 'Export raw only.'),
    (None, r'itempmt\.prs', 'Item parameter table',
     'Weapon, armour, shield, unit, mag and tool parameters (ItemPMT).', 'Every item.', 'Export raw only.'),
    (None, r'qtoff.*\.rel', 'Unused quest list',
     'An offline quest list (titles, clients, rewards, quest file names) or Challenge mode stage list that no code '
     'of this game names (neither PsoV3.dol nor the decompiled source loads it).', 'Nothing in this game.',
     'Export raw only.'),
]


def describe(asset, report=None):
    from . import palettes
    if palettes.is_asset(asset):
        return {'type': 'Colour palette',
                'what': 'A list of colours used by textures, rather than a complete picture.',
                'used': 'Textures that use this palette share its colours.',
                'edit': 'Export PNG, edit the colours, then Import PNG at the same size. Each pixel is one colour, read left to right, row by row. Keep the colours in the same order. Empty pixels at the end are ignored. Colours are rounded to the nearest colour the game supports.'}
    name = base(asset);path = asset['name'].replace(chr(92), '/').lower()
    motion = motion_edit(asset, report)
    if motion is not None:
        return dict(zip(('type', 'what', 'used', 'edit'), motion))
    for pattern, title, what, used, edit in FOLDERS:
        if path.startswith(pattern):
            return {'type': title, 'what': what, 'used': used, 'edit': edit}
    from .game_profiles import is_ep12
    families = EP12_FAMILIES + list(FAMILIES) if report is not None and is_ep12(report) else FAMILIES
    for kind, pattern, title, what, used, edit in families:
        if (kind is None or kind == asset['kind']) and re.fullmatch(pattern, name):
            return {'type': title, 'what': what, 'used': used, 'edit': edit}
    if report is not None and asset.get('parent') is not None and asset['kind'] in ('Data (schema unresolved)', 'Unknown', 'GX texture/palette'):
        parent = base(report['assets'][asset['parent']])
        for pattern, title, what, used, edit in PARENTS:
            if re.fullmatch(pattern, parent):
                return {'type': title, 'what': what, 'used': used, 'edit': edit}
    title, what, used, edit = KINDS.get(asset['kind'], (asset['kind'], 'No description yet.', 'Not established.', 'Export raw only.'))
    return {'type': title, 'what': what, 'used': used, 'edit': edit}


def text(asset, actions=(), report=None):
    """The readable head of the details panel."""
    d = describe(asset, report)
    lines = [asset['name'], f'Type: {d["type"]}', '', d['what'], f'Used by: {d["used"]}', f'Working with it: {d["edit"]}']
    if actions:
        lines += ['', 'Available here: ' + ' · '.join(actions)]
    return '\n'.join(lines)
