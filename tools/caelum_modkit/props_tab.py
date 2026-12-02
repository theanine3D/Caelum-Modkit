"""Props tab of the Modkit window (mixed into gui.Modkit): the props of the city, the lobby and the battle stages
(props.py / props.json), with the lobby decorations.

Rows are model members (iid "prp<model asset id>") under group rows ("prg<n>"); selecting one makes the model
asset the selection, so Preview 3D, Export glTF…, Import Model GLB… and the texture tools act on it.
The texture list each prop draws with (its own GVM member, a GVM its loader opens, or the shared
obj_lobby_main.GVM) is handed to the preview and export through card_banks, as for the card models."""
from pathlib import Path
from tkinter import messagebox


class PropsTab:
    props = None
    props_building = None
    props_error = None

    # ---- catalog (built once per report in the worker) ----
    def props_catalog(self):
        if self.props is not None and self.props.get('report') is self.report:
            return self.props
        if self.props_error and self.props_error[0] is self.report:
            return None
        if self.props_building is not self.report:
            report = self.props_building = self.report
            project = self.project
            from . import props
            def work():
                try:
                    catalog = props.catalog(report, project);catalog['report'] = report
                    self.events.put(('props', self.generation, (report, catalog)))
                except Exception as error:
                    self.events.put(('props_error', self.generation, (report, str(error))))
            self.preview_pool.submit(work)
        return None

    def props_event(self, kind, value):
        """Poll loop hook for the worker's result."""
        report, payload = value
        if report is not self.report:
            return
        self.props_building = None
        if kind == 'props':
            self.props = payload;self.props_error = None
            self.action_tabs_for = None   # the Props tab gets the actions its models allow
            self.status.set(f"{len(payload['rows'])} prop models ready (from the game's own load lists and object tables)")
        else:
            self.props_error = (report, payload)
            self.status.set('Props unavailable: ' + payload)
        if self.category() == 'Props':
            self.refresh()

    def prop_row(self, asset_id):
        catalog = self.props if self.props is not None and self.props.get('report') is self.report else None
        return (catalog or {}).get('rows', {}).get(asset_id) if catalog else None

    def prop_models(self):
        catalog = self.props if self.props is not None and self.props.get('report') is self.report else None
        return list((catalog or {}).get('rows', {}))

    def prop_bank(self, asset_id):
        """(bank asset id, users) for Replace Prop Model when the prop draws with a shared or loader-opened list,
        else (None, ())."""
        row = self.prop_row(asset_id)
        if not row or row.get('bank_kind') not in ('shared', 'loaded'):
            return None, ()
        assets = self.report['assets']
        users = sorted({assets[r['model']]['name'] for r in self.props['rows'].values() if r.get('bank') == row['bank'] and r['model'] != asset_id})
        return row['bank'], users

    # ---- list and details ----
    def list_props(self, query):
        catalog = self.props_catalog()
        if catalog is None:
            self.count.set('')
            error = self.props_error[1] if self.props_error and self.props_error[0] is self.report else None
            self.write_details(f'Props unavailable: {error}' if error else
                               "Working out the props from the game's own load lists and object tables…")
            return
        from . import props
        assets = self.report['assets'];shown = 0
        query = (query or '').lower()
        for gi, group in enumerate(catalog['groups']):
            rows = [r for r in catalog['rows'].values() if r['group'] == group]
            rows = [r for r in rows if not query or query in (props.title(self.report, r) + ' ' + props.class_summary(r) + ' ' + group +
                                                               ' ' + (props.event_label(r['events']) if r.get('events') is not None else '')).lower()]
            if not rows:
                continue
            gid = f'prg{gi}'
            self.tree.insert('', 'end', iid=gid, text=f'{group} ({len(rows)})', open=group != 'Battle: every stage',
                             values=(self.props_group_note(group), '', ''))
            for row in rows:
                asset = assets[row['model']]
                kind = 'animated prop' if row.get('motion') is not None or row.get('paths') else 'prop'
                what = props.class_summary(row)
                if row.get('events') is not None:
                    what = props.event_label(row['events']) + (' · ' + what if what else '')
                offer = 'Modified' if self.asset_modified(row['model']) else self.can_do(asset)
                self.tree.insert(gid, 'end', iid=f"prp{row['model']}", text=props.title(self.report, row),
                                 values=(f'{kind} · {what}' if what else kind, f"{asset['size']:,}", offer))
                shown += 1
        self.count.set(f'{shown:,} prop models')
        if props.is_ep12(self.report):
            self.write_details(
                "Props (Episode I&II): the object models of Pioneer 2, the fields, the Lab, the lobby and the battle areas (the "
                "loose bm_obj_* / bm_fs_* / fs_obj_* / bm_o_* files), linked to the object types whose code names them (each "
                "area's object table, from the game's executable). A class draws its listed parts (a warp: its base and its beam); "
                "the file's other models are listed too, and prop files no object type names are under 'Other prop files'. "
                "Select a prop to preview it; Export glTF… writes it with its textures; Related opens its files, its texture "
                "file and the object sets that place it. Export Placements GLB… (Quests tab) draws these models with "
                "\"Meshes + Textures\". Replacing prop models is Episode III only.")
            return
        self.write_details(
            "Props: the models the city, the lobby and the battle stages place, from the game's own load lists (one per "
            "area, run as the game runs them) and object tables. Lobby decorations are the props the server's lobby event "
            "turns on (Halloween pumpkins, Christmas tree, ...). Select a prop to preview it; Export glTF… and "
            "Import → Model GLB… work as for scenes; Related opens its files, its texture file and the object "
            "sets that place it.")

    @staticmethod
    def props_group_note(group):
        if group == 'City':return 'city objects (doors, warps, labo, ...)'
        if group == 'Lobby':return 'CARD lobby objects'
        if group == 'Lobby decorations':return 'shown by the lobby event'
        if group == 'Battle: every stage':return 'battle board grid'
        if group.startswith('Battle: '):return 'battle stage props'
        from . import props
        if group == props.OTHER_GROUP:return 'drawn by scenes, bosses or events'
        if group == 'Shared by several areas':return 'object types of several areas'
        return 'Episode I&II objects'

    def show_prop(self, model_id):
        from . import props
        row = self.prop_row(model_id)
        self.related_list.delete(0, 'end');self.related_targets = []
        if row is None:
            self.write_details('No prop information for this model.');return
        assets = self.report['assets']
        asset, parent = assets[model_id], assets[row['file']]
        fields = [('Prop', props.title(self.report, row)), ('Area', row['group'])]
        if row['classes']:
            fields.append(('Object classes', ', '.join(f"{props.friendly(a, t)} (type {t}, {props.area_label(a)})"
                                                        for a, t in row['classes'][:24]) + (' …' if len(row['classes']) > 24 else '')))
            if len(row['classes']) > 1 and parent['kind'] == 'BML archive':
                fields.append(('Note', 'these classes pick one of this file\'s models each; editing the model changes every class '
                                       'that draws it'))
        if row.get('events') is not None:
            names = ', '.join(f'"{props.SERVER_NAMES.get(e, e)}"' for e in row['events']) if isinstance(row['events'], list) else ''
            fields.append(('Shown', props.event_label(row['events']) +
                           (f' (lobby event; server command $event {names})' if names and row['events'] != [0] else '')))
            for _, t in row['classes']:
                rule = props.decoration_rule(t)
                if rule:fields.append(('Event rule', rule['rule']))
        bank = row.get('bank')
        if bank is not None:
            how = {'own': 'its own texture member', 'loaded': 'opened by its loader', 'shared': 'shared list bound by its draw code'}[row['bank_kind']]
            fields.append(('Textures', f"{assets[bank]['name']} ({how})"))
            self.card_banks[model_id] = ([bank], True)
        else:
            fields.append(('Textures', 'not worked out (several texture files load with this stage; the preview matches by name)'))
            self.card_banks.pop(model_id, None)
        if props.is_ep12(self.report):
            fields.append(('Linked by', row['how']))
        else:
            fields.append(('Loaded by', f"{row['load'].replace('PSO3_', '')}: {row['how']}"))
        if row.get('paths'):
            fields.append(('Flight paths', ', '.join(assets[p['motion']]['name'] for p in row['paths']) +
                           ' (path object: Export glTF… writes each path as an animation of the node prop_path; Import Model GLB… '
                           'writes edited paths back; the game turns and banks the prop along the path itself)'))
        if row.get('motion') is not None:
            _, decodes, reason = self.prop_motion_state(model_id)
            fields.append(('Animation', assets[row['motion']]['name'] + (
                ' (Export glTF… writes it with the model on its node skeleton; Import Model GLB… brings an edited one back)'
                if decodes else f' (Export glTF… writes the node skeleton; the motion itself is not read yet: {reason})')))
        sets = props.placed(self.props, row)
        if sets:
            total = sum(n for _, n in sets)
            fields.append(('Placed', f"{total} time(s) in {len(sets)} object set(s): " + ', '.join(
                f"{assets[s]['name'].rsplit('/', 1)[-1]} ×{n}" for s, n in sets[:6]) + (' …' if len(sets) > 6 else '')))
        elif row['classes']:
            fields.append(('Placed', 'by no object set of the disc (the game may spawn it from code, e.g. the city\'s flying mekas)'
                           if not props.is_ep12(self.report) else 'by no area object set of the disc (quest files and code may place it)'))
        ok, reason = props.replace_supported(self.report, row)
        fields.append(('Working with it', 'Preview 3D, Export glTF…, Import → Model GLB… (new topology, materials and '
                       'textures; ' + ('new textures are added to the shared texture file, every other user keeps its own' if row['bank_kind'] == 'shared'
                                       else 'its texture file grows with it') + (
                           '; a model skinned to the exported skeleton keeps its parts moving with the motion' if row.get('motion') is not None else '')
                       + '). Textures alone: open the texture file in Related.'
                       if ok else 'Preview 3D, Export glTF…; ' + reason))
        self.related_list.insert('end', f"File:  {parent['name']}");self.related_targets.append(parent['id'])
        if bank is not None:
            self.related_list.insert('end', f"Textures:  {assets[bank]['name']}");self.related_targets.append(bank)
        if row.get('motion') is not None:
            self.related_list.insert('end', f"Animation:  {assets[row['motion']]['name']}");self.related_targets.append(row['motion'])
        for path in row.get('paths') or ():
            self.related_list.insert('end', f"Flight path:  {assets[path['motion']]['name']}");self.related_targets.append(path['motion'])
        for s, n in sets[:20]:
            self.related_list.insert('end', f"Placed in:  {assets[s]['name']} ×{n}");self.related_targets.append(s)
        for other in self.props['files'].get(row['file'], [])[:24]:
            if other != model_id:
                self.related_list.insert('end', f"Same file:  {assets[other]['name']}");self.related_targets.append(('prop', other))
        self.show_fields(fields)
        self.selected = model_id;self.selected_prop = model_id
        self.update_controls()
        self.schedule_auto_preview(self.preview)

    # ---- animated props (prop_rig): skeleton export, motion import ----
    def prop_motion_state(self, model_id):
        """(row, motion decodes, reason) for a prop model with a motion, else (row or None, False, '')."""
        row = self.prop_row(model_id)
        if row is not None:   # with every motion that fits its skeleton (model_motions), as the 3D preview plays them
            from . import model_motions
            try:
                row = model_motions.prop_row(self.report, self.report['assets'][model_id], row)
            except Exception:
                pass
        if row is None or (row.get('motion') is None and not row.get('paths') and not row.get('motion_members')):
            return row, False, ''
        cache = self.__dict__.setdefault('prop_motion_cache', {})
        key = (id(self.report), model_id)
        if key not in cache:
            from . import prop_rig
            try:
                readable, reason = prop_rig.animation_state(self.report, row)
                cache[key] = (prop_rig.animated(self.report, row), reason)
            except Exception as error:
                cache[key] = (False, str(error))
        return (row,) + cache[key]

    def prop_animated(self, asset):
        """Import Model GLB… applies to a chunk (.nj) prop: a Props-tab model whose motion the Modkit reads and writes."""
        if self.prop_row(asset['id']) is None:
            return False
        return self.prop_motion_state(asset['id'])[1]

    def export_prop_gltf(self, row):
        """An animated prop on its node skeleton (prop_rig), with its motion when "Include animations" is ticked."""
        from . import gltf_dialog, props, prop_rig
        _, decodes, reason = self.prop_motion_state(row['model'])
        title = props.title(self.report, row)
        stem = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in self.report['assets'][row['model']]['name'].rsplit('.', 1)[0])
        folder = Path(getattr(self, 'gltf_folder', None) or Path.home())
        note = ('Exported on its node skeleton (bones model_000, …) in metres. With the box ticked its motion comes too, after a '
                '"Rest pose" animation; model on the skeleton to replace it, and bring both back with Import → Model GLB….' if decodes else
                f'Exported on its node skeleton in metres; its motion cannot be read yet ({reason}), so the file holds the rest pose.')
        answer = gltf_dialog.ask(self.root, 'Export prop as glTF', 'save', str(folder / (stem + '.glb')),
                                 include=getattr(self, 'include_animations', True) and decodes, available=decodes, note=note)
        if not answer:
            return
        path, include = answer
        if decodes:
            self.include_animations = include
        self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        self.status.set(f'Exporting {title}…')
        def work():
            try:
                glb, info = prop_rig.export(report, project, row, title, motions=include)
                Path(path).write_bytes(glb)
                self.events.put(('character_gltf', self.generation, (path, info)))
            except Exception as error:
                self.events.put(('gltf_error', self.generation, str(error)))
        self.preview_pool.submit(work)

    def import_prop_motions(self):
        """Import Model GLB… on a chunk (.nj) prop, or a GX prop whose model is unchanged: the edited motion of an animated
        prop back into its motion member (one Undo step)."""
        if self.selected is None or not self.project:
            return
        row, decodes, reason = self.prop_motion_state(self.selected)
        if row is None or not decodes:
            return
        from . import gltf_dialog, props, prop_rig
        title = props.title(self.report, row)
        answer = gltf_dialog.ask(self.root, 'Import Model GLB', 'open', str(Path(getattr(self, 'gltf_folder', None) or Path.home())) + '/',
                                 include=getattr(self, 'include_animations', True),
                                 note='Brings back the prop\'s animation (exported with Export glTF…). The model of this prop (a chunk '
                                      'model) is not rebuilt.')
        if not answer:
            return
        path, include = answer
        self.include_animations = include;self.gltf_folder = str(Path(path).parent)
        if not include:
            messagebox.showinfo('Import Model GLB', '"Include animations" is off, so nothing is imported: this import only brings back '
                                'animations. Nothing was changed.')
            return
        report, project, events, generation = self.report, self.project, self.events, self.generation
        self.status.set(f'Reading the animation of {title}…')
        def work():
            try:
                plan = prop_rig.plan_motions(report, row, Path(path).read_bytes(), project, title)
                plan['model'] = row['model']
                events.put(('prop_motions', generation, (project, report, plan)))
            except Exception as error:
                events.put(('prop_motions_error', generation, (project, str(error))))
        self.preview_pool.submit(work)

    def confirm_prop_motions(self, plan):
        from . import prop_rig
        title = 'Import Model GLB'
        if plan['refusals']:
            messagebox.showerror(title, 'These animations cannot be written:\n\n' + '\n'.join('• ' + r for r in plan['refusals'][:10]))
            return
        if not plan['files']:
            messagebox.showinfo(title, ('No animations in this file: export with "Include animations" ticked. ' if not plan['animations'] else
                                        f"No changes: the file's animation matches the game's motion. ") + 'Nothing was changed.')
            return
        lines = [f"Write the edited animation of {plan['title']}:", '']
        lines += [f'• {name}: {joints} bone(s) changed, {frames} frames' if not name.startswith('Path #') else f'• {name}: new path, {frames} frames'
                  for _, name, joints, frames in plan['rows'][:16]]
        if plan.get('notes'):lines += [''] + ['• ' + n for n in plan['notes'][:6]]
        lines += ['', 'File: ' + ', '.join(f['asset_name'] for f in plan['files'][:6]), '',
                  'Bones you did not change keep the game\'s keys exactly; ' + (
                      'every model that loads these motion files plays the new motions. ' if plan.get('kind') == 'model_motions'
                      else 'every placement of the prop plays the new motion. ') + 'One Undo step. Apply?']
        if not messagebox.askyesno(title, '\n'.join(lines)):
            return
        try:
            prop_rig.apply_motions(self.project, plan)
            self.project_changed();self.refresh()
            if self.category() == 'Props':self.go_to_prop(plan['model'])
            self.status.set(f"Wrote {len(plan['files'])} edited motion file(s) of {plan['title']}. Save the project and build the modpack.")
        except Exception as error:
            messagebox.showerror(title, str(error))

    def go_to_prop(self, model_id):
        """Show a prop in the Props tab. The catalog is worked out in the background the first time, so the row may
        appear a few seconds later: wait for it (up to 20 s; the Placements window's Show in Props Tab)."""
        self.tabs.select(self.categories().index('Props'));self.root.update()
        if self.search.get():
            self.search.set('')
        self.refresh()
        iid = f'prp{model_id}'
        def pick(tries=200, refreshed=False):
            if self.category() != 'Props':
                return                                      # the user went elsewhere meanwhile
            if self.tree.exists(iid):
                self.tree.selection_set(iid);self.tree.see(iid);self.selection()
            elif tries > 0:
                ready = self.props_catalog() is not None
                if ready and not refreshed:
                    self.refresh()                          # the catalog arrived: list it
                self.root.after(100, lambda: pick(tries - 1, refreshed or ready))
        pick()

    def categories(self):
        from .gui import CATEGORIES
        return CATEGORIES
