"""Export glTF of the tabs with a 3D preview (mixed into gui.Modkit): one model into a file, or every selected model
into a folder.

A list row names what it exports (gltf_target); gltf_job turns that into a job, and the single export (save_gltf) and
the folder export (export_selected) run the same jobs. A job is a dict:
  dialog     title of the single export's window
  name       what is being exported, for the status line and the progress window
  available  the model has animations "Include animations" can add
  note       extra line of the single export's window
  run        run(include) -> (GLB bytes, info), on the worker thread; reads the project, writes nothing
  skinned    skinned(include): the status line names joints and animations (event "character_gltf", else "gltf")
  status     optional status(include) text while it runs

Rows: "npc" / "fld" / "scn" / "nqa" characters (NPCs tab), "crm" / "itm" cards and "e2c" / "e2i" Episode I&II models
(Creatures, Items), "ccr" custom creatures, "prp" props, plain numbers assets (Characters, Scenes). Group rows, and
files that are no model, export nothing and are passed over."""
import re
from pathlib import Path

from . import character_assembly, character_catalog, character_gltf, character_parts, model_export
from .catalog import resolve

EXPORT_KINDS = ('Ninja model', 'Scene render/set REL')
CHARACTER_ROWS = ('npc', 'fld', 'scn', 'nqa')


def file_stem(text, fallback):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in text) or fallback


class GltfExports:
    multi_selected = False   # more than one row is selected
    multi_targets = ()       # what the selected rows export (gltf_target), group rows left out
    export_window = None

    # ---- what a row exports ----
    def gltf_target(self, iid):
        """('custom', card), ('character', kind, index) or ('asset', asset id, card row, texture banks); None for a row
        without a model. Cheap: runs for every selected row."""
        kind, rest = iid[:3], iid[3:]
        if iid.isdigit():
            asset_id = int(iid)
            return ('asset', asset_id, None, None) if self.report['assets'][asset_id]['kind'] in EXPORT_KINDS else None
        if not rest.isdigit():
            return None
        index = int(rest)
        if kind == 'ccr':
            return ('custom', index) if self.project is not None else None
        if kind in CHARACTER_ROWS:
            return ('character', kind, index) if self.characters is not None else None
        if kind == 'prp':
            bank = (self.prop_row(index) or {}).get('bank')
            return ('asset', index, None, ([bank], True) if bank is not None else None)
        if kind in ('crm', 'itm', 'e2c', 'e2i'):
            tab = 'Creatures' if kind in ('crm', 'e2c') else 'Items'
            if kind in ('crm', 'itm'):
                card, row = index, self.card_model_row(tab, index)
            else:
                catalog = self.ep12_models()
                card, row = iid, catalog and catalog['creatures' if tab == 'Creatures' else 'items'][index]
            if not row or row.get('model') is None:
                return None
            return ('asset', row['model'], (tab, card), self.card_row_banks(tab, row))
        return None

    def card_row_banks(self, tab, row):
        """([texture bank], bound by position) a card row's model draws with, or None: the banks beside the model."""
        if tab == 'Items':
            return ([row['texture']], True) if row.get('texture') is not None else None
        if row.get('textures') is not None and isinstance(row['textures'], int):   # a bank the figure class loads by name (R boss)
            assets = self.report['assets']
            if not model_export.candidate_banks(assets, assets[row['model']])[0]:
                return ([row['textures']], True)
        return None

    def gltf_names(self, target):
        """(file name stem, title) of a target."""
        if target[0] == 'custom':
            from . import custom_cards
            name = custom_cards.card(self.project, target[1]).get('name_en', '')
            return file_stem(name, f'card{target[1]}'), name
        if target[0] == 'character':
            name = self.npc_record(target[1], target[2])['name']
            return file_stem(name, 'character'), name
        asset = self.report['assets'][target[1]]
        found = self.card_of_model(asset['id'], target[2])
        creature = self.gltf_creature(asset, found)
        if creature or found and found[0] == 'Items':
            from . import card_models
            tab, card = creature or found
            title = card_models.title(self.card_models['names'], card)
            # "090 · Barbarous Wolf" without its number; Episode I&II: "Rag Rappy · Ultimate" as Rag_Rappy_Ultimate
            return file_stem(re.sub(r'^\d+ · ', '', title).replace(' · ', '_'), 'creature' if tab == 'Creatures' else 'item'), title
        return asset['name'].rsplit('/', 1)[-1].rsplit('.', 1)[0], asset['name']

    def gltf_creature(self, asset, found):
        """(tab, card) of the creature whose skinned export this model gets, else None."""
        if asset['kind'] != 'Ninja model' or self.card_models is None or self.card_model_of(asset, 'Creatures') is None \
                or self.model_import_owner(asset) != 'creature':
            return None
        if found and found[0] == 'Creatures':
            return found
        return next((user for user in self.card_models['by_model'][asset['id']] if user[0] == 'Creatures'), None)

    # ---- jobs ----
    def gltf_job(self, target):
        if target[0] == 'custom':
            return self.gltf_custom_job(target[1])
        if target[0] == 'character':
            return self.gltf_character_job(target[1], target[2])
        asset, banks = self.report['assets'][target[1]], target[3]
        if asset['kind'] == 'Scene render/set REL':
            return self.gltf_scene_job(asset)
        found = self.card_of_model(asset['id'], target[2])
        creature = self.gltf_creature(asset, found)
        if creature:
            return self.gltf_card_job(*creature)
        if character_parts.is_part(self.report, asset):   # a Characters tab part: with provenance for Import glTF…
            return self.gltf_part_job(asset)
        if found and found[0] == 'Items':   # an item card's model: with its textures, its animation when it has one
            return self.gltf_card_job(*found)
        row = self.prop_motion_state(asset['id'])[0]
        if row is not None and (row.get('motion') is not None or row.get('paths') or row.get('motion_members')):
            return self.gltf_prop_job(row)   # an animated prop: on its node skeleton (prop_rig), with every motion
        return self.gltf_model_job(asset, banks)

    def gltf_custom_job(self, card):
        from . import custom_cards
        project = self.project
        return {'dialog': 'Export creature as skinned glTF', 'name': custom_cards.card(project, card).get('name_en', ''), 'available': True,
                'note': '', 'skinned': lambda include: True,
                'run': lambda include: custom_cards.export_glb(project, card, motions=include)}

    def gltf_card_job(self, tab, card):
        """A creature on its skeleton, or an item card's model (only the four animated items have an animation)."""
        from . import card_models, card_replacement
        report, project, row = self.report, self.project, self.card_model_row(tab, card)
        title = card_models.title(self.card_models['names'], card)
        if tab == 'Creatures':
            return {'dialog': 'Export creature as skinned glTF', 'name': title, 'available': True, 'note': '',
                    'skinned': lambda include: True,
                    'run': lambda include: card_replacement.export_creature(report, project, row, title, motions=include)}
        animated = self.item_is_animated(report['assets'][row['model']])
        return {'dialog': 'Export item as glTF', 'name': title, 'available': animated,
                'note': '' if animated else 'This item has no animations in the game files: the file holds its model and textures.',
                'skinned': lambda include: include,
                'run': lambda include: card_replacement.export_item(report, project, row, title, motions=include)}

    def gltf_prop_job(self, row):
        """An animated prop on its node skeleton (prop_rig), with its motion when "Include animations" is ticked."""
        from . import props, prop_rig
        report, project = self.report, self.project
        _, decodes, reason = self.prop_motion_state(row['model'])
        title = props.title(report, row)
        return {'dialog': 'Export prop as glTF', 'name': title, 'available': decodes,
                'note': ('Exported on its node skeleton (bones model_000, …) in metres. With the box ticked its motion comes too, after a '
                         '"Rest pose" animation; model on the skeleton to replace it, and bring both back with Import → Model GLB….' if decodes else
                         f'Exported on its node skeleton in metres; its motion cannot be read yet ({reason}), so the file holds the rest pose.'),
                'skinned': lambda include: True,
                'run': lambda include: prop_rig.export(report, project, row, title, motions=include)}

    def gltf_part_job(self, asset):
        """Characters tab: the part file as a one-part character GLB (character_parts.export) that Import glTF… takes
        back; the project's edits to the part included."""
        report, project, motions = self.report, self.project, bool(self.anim_motions(asset))
        return {'dialog': 'Export character part as glTF', 'name': asset['name'], 'available': motions,
                'note': "Edit positions, normals, UVs or vertex colours and keep the topology; Import glTF… "
                        "writes the part file back. The part's textures come from the character wearing it."
                        + (" With the box ticked, the motions the 3D preview plays on it come too; edited ones "
                           "are written back by Import glTF…." if motions else ""),
                'skinned': lambda include: True,
                'run': lambda include: character_parts.export(report, project, asset, motions=include)}

    def gltf_scene_job(self, asset):
        """The whole scene as one GLB for Blender (scene_roundtrip.export): geometry with re-import identities,
        textures, texture animation, sun/ambient/fog and the collision group."""
        report, project = self.report, self.project
        def run(include):
            from . import scene_roundtrip
            glb, info = scene_roundtrip.export(report, asset, project)
            info['textures_embedded'] = info.get('textures_embedded', [])
            return glb, info
        return {'dialog': 'Export scene as glTF', 'name': asset['name'], 'available': False,
                'note': "The scene's texture animations, sun, ambient light, fog and collision are included.",
                'skinned': lambda include: False, 'run': run,
                'status': lambda include: f"Exporting the whole scene {asset['name']}…"}

    def gltf_model_job(self, asset, card_banks=None):
        """Any other model. With motions (the animation picker's): on its skeleton with every motion the 3D preview plays
        (model_motions.export_glb). Without them, or with "Include animations" off: the plain model."""
        report, project = self.report, self.project
        motions = self.anim_motions(asset)
        prop = self.prop_row(asset['id'])
        turned = self.is_object_model(asset['id']) and not motions   # faces turned to their normals (card models, props; read_model)
        def run(include):
            if include:
                from . import model_motions
                return model_motions.export_glb(report, project, asset, asset['name'], row=prop)
            # Read-only on this thread: edited files come from project objects, stock from the disc.
            def data(asset_id):
                edit = project.edits.get(str(asset_id)) if project else None
                return project.object(edit) if edit else resolve(report, asset_id)
            banks, positional = model_export.candidate_banks(report['assets'], asset)
            if card_banks and not motions:   # a card's or prop's texture bank (an item's ItemTexture.afs member)
                banks, positional = [report['assets'][b] for b in card_banks[0]], card_banks[1]
            stem = asset['name'].rsplit('/', 1)[-1].rsplit('.', 1)[0]
            return model_export.export(data(asset['id']), stem, [(b['name'], data(b['id'])) for b in banks], positional,
                                       **({'orient': True} if turned else {}))
        return {'dialog': 'Export model as glTF', 'name': asset['name'], 'available': bool(motions),
                'note': (f"With the box ticked, its {len(motions)} motion(s) come too (the ones the 3D preview plays, wherever the game keeps "
                         "them), after a \"Rest pose\" animation, on the model's skeleton; Import → Animations glTF… writes edited ones "
                         "back into their own files." if motions else ''),
                'skinned': lambda include: include, 'run': run}

    def gltf_character_job(self, kind, index):
        """A character of the NPCs tab, assembled and skinned (character_gltf), with the motions it plays."""
        from . import motion_catalog, story_chars
        report, project, entry = self.report, self.project, self.npc_record(kind, index)
        # A Story Character with a custom model (a new card's own model too): the export is that model, the one the
        # preview shows and Caelum draws; edited, it imports back as the character's model (story_chars.export_model).
        custom = story_chars.model_of(project, entry) if kind != 'fld' and project else None
        own_bml = kind == 'fld' and entry.get('cls') in motion_catalog.OWN_BML

        def player_motions(include):   # the motions the character plays: animations after a "Rest pose" one
            library = self.motion_library() if include else None
            if library is None:
                return None
            from . import character_motion
            return motion_catalog.export_motions(report, library, entry.get('class_index'), character_motion.decode)

        def field_motions(include):
            if not include:
                return None
            from . import character_motion
            town = self.town_motions() if self.town_plays(entry) else None
            if town is not None:   # the town NPC motions its class plays (motion_catalog)
                return motion_catalog.export_town_motions(report, town, character_motion.decode)
            if own_bml:            # the walking mekas: the motions in their own BML
                return motion_catalog.export_own_motions(report, entry, character_motion.decode_nmdm)
            if entry.get('model_asset') is not None:
                # the motions of BML files the 3D preview plays on its model (model_motions)
                from . import model_motions
                members = model_motions.merged_members(report, report['assets'][entry['model_asset']])
                return model_motions.export_entries(report, project, members) or None
            return None

        def run(include):
            if custom:
                return story_chars.export_model(report, project, custom, entry['name'], motions=player_motions(include))
            # The character as the project has it (its edited parts, shapes and textures); the file records
            # which edits, and its import compares against that state (character_import.plan).
            edits = (character_assembly.npc_project_overrides(report, project, entry) if kind == 'fld'
                     else character_assembly.project_overrides(report, project, entry))
            with character_assembly.baseline(edits):
                if kind == 'fld':
                    assembly = character_catalog.npc_assembly(report, entry)
                    glb, info = character_gltf.export(assembly, report, motions=field_motions(include))
                else:
                    # Named characters: native shape 0 as the mesh, proportion shapes 1-6 as shape keys valued
                    # with this character's weights (character_shapes), so edits to the morph come back.
                    assembly = character_assembly.assemble(report, entry)
                    shapes, weights = character_gltf.shape_keys(report, entry)
                    glb, info = character_gltf.export(assembly, report, shapes=shapes, shape_weights=weights, motions=player_motions(include))
                    info['shape_keys'] = {character_gltf.SHAPE_KEY.format(s): round(w, 3) for s, w in enumerate(weights) if s and w}
            if edits:
                info['project_edits'] = len(edits)
            return glb, info

        def status(include):
            library = include and kind != 'fld' and self.motion_library()
            town = include and kind == 'fld' and self.town_plays(entry) and self.town_motions()
            return f"Exporting {entry['name']}" + (" with its motions (about 15 s)…" if library else " with the town NPC motions…" if town else "…")
        return {'dialog': 'Export character as skinned glTF', 'name': entry['name'], 'available': True, 'note': '',
                'skinned': lambda include: True, 'run': run, 'status': status}

    # ---- one model into a file ----
    def save_gltf(self, target):
        """Ask for the file, then export the target in the worker."""
        from . import gltf_dialog
        from .scene_parts import atomic_bytes
        job, stem = self.gltf_job(target), self.gltf_names(target)[0]
        folder = Path(getattr(self, 'gltf_folder', None) or Path.home())
        answer = gltf_dialog.ask(self.root, job['dialog'], 'save', str(folder / (stem + '.glb')),
                                 include=job['available'] and getattr(self, 'include_animations', True),
                                 available=job['available'], note=job['note'])
        if not answer:
            return
        path, include = answer[0], bool(answer[1] and job['available'])
        if job['available']:
            self.include_animations = include
        self.gltf_folder = str(Path(path).parent)
        self.status.set(job['status'](include) if job.get('status') else f"Exporting {job['name']}…")
        def work():
            try:
                glb, info = job['run'](include)
                atomic_bytes(path, glb)
                self.events.put(('character_gltf' if job['skinned'](include) else 'gltf', self.generation, (path, info)))
            except Exception as error:
                self.events.put(('gltf_error', self.generation, str(error)))
        self.preview_pool.submit(work)

    def export_character(self):
        if self.selected_npc is not None and self.characters is not None and self.npc_record(*self.selected_npc) is not None:
            self.save_gltf(('character',) + tuple(self.selected_npc))

    def export_creature(self):
        """The selected creature, or the selected custom creature card's."""
        custom = self.custom_row(('creature',))
        if custom is not None:
            self.save_gltf(('custom', custom[1]))
        elif self.selected is not None and self.gltf_creature(self.report['assets'][self.selected], self.card_of_model(self.selected)):
            self.export_gltf()

    def export_gltf(self):
        if self.selected is not None and self.report['assets'][self.selected]['kind'] in EXPORT_KINDS:
            self.save_gltf(('asset', self.selected, getattr(self, 'selected_card', None), self.card_banks.get(self.selected)))

    # ---- every selected model into a folder ----
    def gltf_files(self, targets):
        """[(target, title, file name)], every name used once: a second model of a name gets its archive's name, then a
        number."""
        from .batch_export import Names
        names, out = Names(), []
        for target in targets:
            stem, title = self.gltf_names(target)
            label = 2
            if target[0] == 'asset':
                parent = self.report['assets'][target[1]].get('parent')
                if parent is not None:
                    label = self.report['assets'][parent]['name'].rsplit('/', 1)[-1].rsplit('.', 1)[0]
            out.append((target, title, names.take(stem, label, '.glb')))
        return out

    def export_selected(self):
        """Every selected model into one folder (batch_export.BatchWindow: progress, Cancel, then what was written)."""
        from . import batch_export, game_profiles, gltf_dialog
        from .scene_parts import atomic_bytes
        if not self.multi_targets or self.scanning:
            return None
        if self.export_window is not None and self.export_window.window.winfo_exists():
            self.export_window.window.lift()
            return self.export_window
        if game_profiles.is_ep12(self.report):
            self.card_model_catalog()   # the worker makes it before the first model when it is not there yet
        files = self.gltf_files(self.multi_targets)
        animated = any(t[0] != 'asset' or self.report['assets'][t[1]]['kind'] == 'Ninja model' for t, _, _ in files)
        answer = gltf_dialog.ask_folder(self.root, 'Export selected models as glTF', [name for _, _, name in files],
                                        getattr(self, 'gltf_folder', None) or '',
                                        include=animated and getattr(self, 'include_animations', True), available=animated)
        if not answer:
            return None
        folder, include = Path(answer[0]), answer[1]
        if animated:
            self.include_animations = include
        self.gltf_folder = str(folder)
        report, project = self.report, self.project
        if include and any(t[0] == 'character' for t, _, _ in files):   # built once, on this thread
            self.motion_library();self.town_motions()

        def run(progress, cancel):
            result = {'written': 0, 'total': len(files), 'failed': [], 'cancelled': False}
            folder.mkdir(exist_ok=True)
            for index, (target, title, name) in enumerate(files):
                if self.report is not report or self.project is not project:   # another disc or project was opened
                    cancel.set()
                if cancel.is_set():
                    result['cancelled'] = True;break
                progress(index, len(files), title)
                def one(target=target, name=name):
                    job = self.gltf_job(target)
                    atomic_bytes(folder / name, job['run'](include and job['available'])[0])
                try:   # one at a time in the preview worker, so previews still get their turn in between
                    self.preview_pool.submit(one).result()
                    result['written'] += 1
                except Exception as error:
                    result['failed'].append((title, str(error)))
            return result

        def closed(result):
            self.export_window = None
            if result and 'written' in result:
                self.status.set(f"Exported {result['written']} models to {folder}")
        self.export_window = batch_export.BatchWindow(self.root, batch_export.MODELS, report, project, folder, on_close=closed, run=run)
        return self.export_window

    # ---- the selection ----
    def pick_row(self, rows, event):
        """The one row of the selection the preview, details and buttons follow, or None when it is shown already.
        A row just added becomes it; otherwise the shown row stays while it is selected."""
        from .gui import MODEL_TABS
        before, shown = getattr(self, 'selected_rows', ()), getattr(self, 'shown_row', None)
        was_multi, self.selected_rows = self.multi_selected, rows
        self.multi_selected = len(rows) > 1 and self.category() in MODEL_TABS
        self.multi_targets = tuple(t for t in map(self.gltf_target, rows) if t) if self.multi_selected else ()
        added = [r for r in rows if r not in set(before)] if self.multi_selected else []
        row = added[0] if len(added) == 1 and before else shown if shown in rows else rows[0]
        self.shown_row = row
        if self.multi_selected:
            if len(added) == 1:
                self.tree.focus(row)   # Shift+click then goes on from it
            self.status.set(f'{len(self.multi_targets)} models selected: Export writes them all into one folder')
        if event is not None and row == shown and (self.multi_selected or was_multi):
            return None
        return row

    def select_all_models(self, _=None):
        """Ctrl+A on a tab with a 3D preview: every model row in the open groups."""
        if str(self.tree.cget('selectmode')) != 'extended' or not self.report:
            return None
        rows, stack = [], list(reversed(self.tree.get_children('')))
        while stack:
            iid = stack.pop()
            if self.gltf_target(iid):
                rows.append(iid)
            if self.tree.tk.getboolean(self.tree.item(iid, 'open')):
                stack.extend(reversed(self.tree.get_children(iid)))
        if rows:
            self.tree.selection_set(rows)
        return 'break'
