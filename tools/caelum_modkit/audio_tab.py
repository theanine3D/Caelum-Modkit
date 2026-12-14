"""Audio tab of the Modkit window (mixed into gui.Modkit): subcategories, music by scene, free slots, new tracks.

List rows:
  "grpaud<n>" group rows (Music, By scene, Tracks, the scene groups, Free slots, Jingles, Sound effects, ...);
  "<id>"     catalog assets (the streams under Music > Tracks, jingles, sound banks, movies): the existing
             Export/Import WAV, Loop start, Edit Sound Effects and Restore Asset act on them;
  "msc<n>"   scenes (music_catalog.catalog()['scenes'][n]): the track they play is the selection, so the player and
             the WAV buttons act on it; Choose Track… re-points story-city and episode scenes;
  "slt<n>"   free slots: names the game asks for that the disc lacks; Fill Slot… adds a stream under that name.
The music catalog is built in the worker (props_tab does the same) and again after each project change."""

from .scroll_frame import add_scrollbars
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import adx, music_catalog as mc

MUSIC_ACTIONS = ("Choose Track…", "Restore Track Choice", "Add Track…", "Fill Slot…")


class AudioTab:
    music = None
    music_key = None
    music_building = None
    music_error = None
    selected_music = None
    audio_groups = None

    # ---- catalog ----
    def music_state_key(self):
        edits = tuple(sorted(self.project.edits.items())) if self.project else ()
        return (id(self.report), id(self.project), edits)

    def music_catalog(self):
        key = self.music_state_key()
        if self.music is not None and self.music_key == key:
            return self.music
        if self.music_error and self.music_error[0] == key:
            return None
        if self.music_building != key:
            self.music_building = key
            report, project = self.report, self.project
            def work():
                try:
                    self.events.put(("music", self.generation, (key, mc.catalog(report, project))))
                except Exception as error:
                    self.events.put(("music_error", self.generation, (key, str(error))))
            self.preview_pool.submit(work)
        return self.music if self.music is not None and self.music_key and self.music_key[:2] == key[:2] else None

    def music_event(self, kind, value):
        key, payload = value
        if key != self.music_state_key():
            if self.music_building == key:
                self.music_building = None
            if self.category() == "Audio":
                self.music_catalog()
            return
        self.music_building = None
        if kind == "music":
            self.music, self.music_key, self.music_error = payload, key, None
            if payload["missing_tables"]:
                self.status.set("Music: tables not found in this disc's executable: " + ", ".join(payload["missing_tables"]))
        else:
            self.music_error = (key, payload)
            self.status.set("Music by scene unavailable: " + payload)
        if self.category() == "Audio":
            keep = self.tree.selection()[0] if self.tree.selection() else None
            self.refresh()
            if keep and self.tree.exists(keep):
                self.tree.selection_set(keep);self.tree.see(keep);self.selection()

    # ---- list ----
    sound_search = ""

    def list_ep12_sounds(self, group, asset_row, query):
        """Episode I&II Sound effects: the 38 banks of sound.bin, one row each labelled by what it holds
        (musyx.EP12_BANK_LABELS), its four files under it. The search matches a bank's name, its label and the game
        functions the hints say request its sounds (sound_names_ep12.json), so a function name finds its bank; Edit
        Sound Effects… then opens with that search. Other sound files (browser/sound) follow under Other files."""
        from . import musyx
        assets = self.report["assets"]
        banks = {}
        for asset in assets:
            kind = asset["depth"] == 1 and asset["locator"][0].get("path", "").lower() == "sound.bin"
            if kind:
                banks.setdefault(asset["name"].rpartition(".")[0], []).append(asset)
        others = [a for a in assets if a["depth"] == 0 and a["category"] == "Audio"
                  and a["kind"] in ("MusyX samples", "MusyX sample directory", "MusyX pool", "MusyX project")
                  and (not query or query in a["name"].lower())]
        matched = []
        for bank in musyx.EP12_BANKS:
            if bank not in banks:
                continue
            label = musyx.EP12_BANK_LABELS.get(bank, "")
            hints = musyx.names(bank, ep12=True)
            hits = 0
            if query and query not in f"{bank} {label} sound effects sound.bin".lower():
                hits = sum(1 for row in hints.values() if any(query in c.lower() for c in row["callers"]))
                if not hits:
                    continue
            matched.append((bank, label, hints, hits))
        if not matched and not others:
            return 0 if query else None
        parent = group("", f"Sound effects ({len(matched)} banks)", self.audio_group_note("Sound effects"), bool(query),
                       "Sound effects")
        shown = 0
        self.sound_search = query if query and any(hits for *_, hits in matched) else ""
        for bank, label, hints, hits in matched:
            named = sum(1 for row in hints.values() if row["callers"])
            text = (f"{bank} ({hits} samples match)" if hits != 1 else f"{bank} ({hits} sample match)") if hits else bank
            sub = group(parent, text, f"{label} · {len(hints)} samples, {named} with hints", bool(query), "Sound effects")
            for asset in sorted(banks[bank], key=lambda a: a["locator"][1].get("ordinal", 0)):
                asset_row(sub, asset);shown += 1
        if others:
            sub = group(parent, f"Other files ({len(others)})", "sound banks outside sound.bin", False, "Sound effects")
            for asset in others:
                asset_row(sub, asset);shown += 1
        return shown

    def list_audio(self, query, rows, types):
        """Fill the tree with the Audio subcategories. rows: the tab's catalog assets (already filtered by query)."""
        query = (query or "").lower()
        assets = self.report["assets"]
        from . import game_profiles
        ep12 = game_profiles.is_ep12(self.report)   # no music map yet: it reads Episode III executable tables
        catalog = None if ep12 else self.music_catalog()
        self.audio_groups = {}
        counter = [0]

        def group(parent, text, note="", open_=False, key=None):
            iid = f"grpaud{counter[0]}";counter[0] += 1
            self.tree.insert(parent, "end", iid=iid, text=text, values=(note, "", ""), open=open_)
            self.audio_groups[iid] = key or text
            return iid

        def asset_row(parent, asset):
            modified = self.project and self.asset_modified(asset["id"])
            what = types[asset["id"]] + (" · added by this project" if asset["locator"][0].get("new") else "")
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=adx.track_label(asset),
                             values=(what, f"{asset['size']:,}" if asset["size"] else "", "Modified" if modified else self.can_do(asset)))

        by_group = {g: [] for g in mc.GROUPS}
        for asset in rows:
            by_group[mc.group_of(self.report, asset)].append(asset)
        shown = 0
        music = by_group["Music"]
        scenes = catalog["scenes"] if catalog else []
        scene_rows = [(n, s) for n, s in enumerate(scenes)
                      if not query or query in (s["title"] + " " + s["file"] + " " + s["group"]).lower()]
        top = group("", f"Music ({len(music)} tracks)", "background music streams", True, "Music")
        scene_root = None if ep12 else group(top, f"By scene ({len(scene_rows)})" if catalog else "By scene (working…)",
                                             "which track each scene plays", bool(query), "By scene")
        for name in mc.SCENE_GROUPS:
            members = [(n, s) for n, s in scene_rows if s["group"] == name]
            if not members:
                continue
            parent = group(scene_root, f"{name} ({len(members)})", self.music_group_note(name), bool(query), name)
            for n, scene in members:
                modified = mc.scene_modified(self.project, scene) or (scene["track"] is not None and self.project and self.asset_modified(scene["track"]))
                how = {"story": "quest script", "episode": "episode script", "jukebox": "music list (Caelum)",
                       "stage": "music list (Caelum)" if scene["source"] == "music list" else "executable; Caelum music list"
                       }.get(scene["remap"], "fixed in the executable")
                missing = "" if scene["track"] is not None else " · missing on this disc"
                # You can: Choose Track (Edit) on every scene, Add Track / Import WAV (Import); the Type column says how
                self.tree.insert(parent, "end", iid=f"msc{n}", text=scene["title"],
                                 values=(f"{scene['file']}{missing} · {how}", "", "Modified" if modified else "Edit, Import"))
                shown += 1
        tracks = group(top, f"Tracks ({len(music)})", "each stream once", bool(query), "Tracks")
        for asset in music:
            asset_row(tracks, asset);shown += 1
        slots = (catalog or {}).get("slots", [])
        slot_rows = [(n, s) for n, s in enumerate(slots) if not query or query in (s["name"] + " " + s["where"]).lower()]
        if slot_rows:
            parent = group("", f"Free slots ({len(slot_rows)})", "names the game asks for that the disc lacks", True, "Free slots")
            for n, slot in slot_rows:
                state = "Modified" if slot["track"] is not None else "Import"   # Fill Slot… / Add Track…
                where = slot["where"] if slot["reached"] else slot["where"] + " (reach not traced)"
                self.tree.insert(parent, "end", iid=f"slt{n}", text=slot["name"], values=(where, "", state))
                shown += 1
        # Battle announcer: the voice that calls each battle phase (announcer.py), samples of sound.bin's system group.
        from . import announcer
        try:
            self.announcer_lines = announcer.lines(self.report)
        except Exception as error:   # shown in the group's note instead of breaking the tab
            self.announcer_lines, self.announcer_error = [], str(error)
        lines = [(n, line) for n, line in enumerate(self.announcer_lines)
                 if not query or query in (line["label"] + " announcer voice battle phase").lower()]
        if lines:
            parent = group("", f"Battle announcer ({len(lines)})", self.audio_group_note("Battle announcer"), bool(query),
                           "Battle announcer")
            samp = self.report["assets"][self.announcer_lines[0]["samp"]]
            modified = bool(self.project and self.asset_modified(samp["id"]))
            for n, line in lines:
                self.tree.insert(parent, "end", iid=f"anc{n}", text=line["label"],
                                 values=(f"announcer voice · system sample {line['sample_id']} (FX {line['fx']})", "",
                                         "Modified" if modified else "Edit its contents"))   # Edit Sound Effects…
                shown += 1
        # Custom Sounds: the sounds of this project's new creature cards (custom_cards), one row per sound of the base figure
        from . import custom_cards
        custom = []
        for record in ([] if ep12 else custom_cards.creature_cards(self.project)):
            try:
                rows_of = custom_cards.sounds(self.project, record)
            except Exception:
                continue
            title = f"#{record['id']:03d} {record.get('name_en', '')}"
            rows_of = [s for s in rows_of if not query or query in (title + f" 0x{s['id']:x} {s['function']} "
                                                                     + custom_cards.sound_text(s["replace"]) + " custom sounds").lower()]
            if rows_of:custom.append((record, title, rows_of))
        if custom:
            parent = group("", f"Custom Sounds ({sum(len(r) for _, _, r in custom)})", self.audio_group_note("Custom Sounds"), True,
                           "Custom Sounds")
            for record, title, rows_of in custom:
                sub = group(parent, f"{title} ({len(rows_of)})", "new creature card", True, "Custom Sounds")
                for s in rows_of:
                    self.tree.insert(sub, "end", iid=f"csd{record['id']}_{s['id']}", text=f"0x{s['id']:X}",
                                     values=(f"{s['function']} · plays {custom_cards.sound_text(s['replace'])}", "",
                                             "Modified" if s["replace"] else "Import, Export"))
                    shown += 1
        hint_banks = self.list_ep12_sounds(group, asset_row, query) if ep12 else None
        if hint_banks is not None:
            shown += hint_banks
        for name in mc.GROUPS[2:]:
            members = by_group[name]
            if not members or (ep12 and name == "Sound effects"):
                continue
            parent = group("", f"{name} ({len(members)})", self.audio_group_note(name), False, name)
            if name == "Area music":   # one subgroup per slbgm_<area>.afs bank, tracks by member number
                banks = {}
                for asset in members:
                    banks.setdefault(asset["locator"][0]["path"], []).append(asset)
                for bank, tracks in sorted(banks.items()):
                    sub = group(parent, f"{bank} ({len(tracks)})", "AFS bank: tracks by number", bool(query), "Area music")
                    for asset in sorted(tracks, key=lambda a: a["locator"][1].get("ordinal", 0)):
                        asset_row(sub, asset);shown += 1
                continue
            for asset in members:
                asset_row(parent, asset);shown += 1
        self.count.set(f"{shown:,} rows")
        if ep12:
            self.write_details(
                "Audio (Episode I&II disc): Music lists every background stream, Area music the tracks of the area music banks "
                "(slbgm_<area>.afs, by track number); Sound effects the 38 banks of sound.bin by floor or use (search a "
                "game function name to find the bank that plays it); Jingles and Movies and unused hold the other audio "
                "files. Export WAV… and Import WAV… work on each stream; Edit Sound Effects… plays, exports and replaces "
                "the samples of a bank. Which scene plays "
                "which track is not known yet for Episode I&II (it is a table in the game's executable).")
            return
        self.write_details(
            "Audio: Music lists every background stream, By scene shows which track each scene plays, and Free slots are "
            "names the game asks for that this disc lacks. Story-city and character-episode scenes can be pointed at "
            "another track (Choose Track…); the other scenes are fixed in the game's executable, so Import WAV… on their "
            "stream changes them (and every scene sharing that file). Add Track… brings a new stream into the project. "
            "Jingles, Sound effects and Movies and unused hold the other audio files." +
            ("" if catalog else "\n\nWorking out the scenes from the game's executable and scripts…" if not self.music_error else
             f"\n\nMusic by scene unavailable: {self.music_error[1]}"))

    @staticmethod
    def music_group_note(name):
        return {"Battle stages": "table in the executable", "Story city": "quest script set_bgm, 10 names",
                "Character episodes": "episode script, any name", "Lobby and events": "server event number",
                "Menus and screens": "fixed in the executable", "Jukebox": "lobby jukebox (6xBF)",
                "Sound test": "options sound test"}.get(name, "")

    @staticmethod
    def audio_group_note(name):
        return {"Jingles": "loading stings (.acx)", "Sound effects": "sound.bin banks", "Custom Sounds": "this project's new creature cards",
                "Battle announcer": "the voice calling each battle phase",
                "Movies and unused": "movie audio, unused archives", "Area music": "Episode I&II area music banks (slbgm)",
                "Other audio": ""}.get(name, "")

    # ---- selection ----
    def audio_group_of(self, iid):
        """Top-level group row of a tree row."""
        while iid and self.tree.parent(iid):
            iid = self.tree.parent(iid)
        return iid

    def music_scene(self):
        if not self.selected_music or self.selected_music[0] != "msc" or not self.music:
            return None
        return self.music["scenes"][self.selected_music[1]]

    def music_slot(self):
        if not self.selected_music or self.selected_music[0] != "slt" or not self.music:
            return None
        return self.music["slots"][self.selected_music[1]]

    def select_audio_row(self, iid):
        """Selection of a group, scene or slot row (asset rows take the normal path)."""
        self.selected_npc = None
        self.orbit.load({})
        self.related_list.delete(0, "end");self.related_targets = []
        if iid.startswith("grpaud"):
            self.selected = None;self.selected_music = ("aug", iid)
            name = (self.audio_groups or {}).get(iid, "")
            self.write_details(self.group_help(name))
            self.update_controls()
            return
        if iid.startswith("csd"):   # a sound of a new creature card (custom_cards)
            from . import custom_cards, new_cards
            card, sound = (int(x) for x in iid[3:].split("_"))
            self.selected_music = None
            try:
                record = custom_cards.card(self.project, card)
            except FormatError as error:
                self.write_details(str(error));self.update_controls();return
            row = next((s for s in custom_cards.sounds(self.project, record) if s["id"] == sound), None)
            spec = new_cards.spec_asset(self.project)
            self.selected = spec["id"] if spec is not None else None
            self.show_fields([
                ("Card", f"#{card:03d} {record.get('name_en', '')} (new: added by this project)"),
                ("Sound", f"0x{sound:X}, played by {row['function'] if row else '?'} of the base creature's figure"),
                ("Plays", custom_cards.sound_text(row["replace"] if row else None)),
                ("Working with it", "Play / Stop plays it; Export WAV… saves it; Import WAV… gives this card a WAV of its "
                                    "own for it (it goes into the pack; the base creature keeps its sound); Use Base Sound "
                                    "goes back to the base creature's. Caelum plays the change (caelum_card_sound.txt)."),
            ])
            self.related_list.insert("end", f"Card:  #{card:03d} {record.get('name_en', '')}");self.related_targets.append(("card", card))
            self.related_list.insert("end", "Model:  Custom Creatures");self.related_targets.append(("custom_creature", card))
            self.update_controls()
            return
        index = int(iid[3:]);self.selected_music = (iid[:3], index)
        if iid.startswith("anc"):   # a battle announcer line: its sample in sound.bin's system group
            line = self.announcer_lines[index]
            self.selected = line["samp"]
            assets = self.report["assets"]
            self.show_fields([
                ("Line", line["label"]),
                ("When the game plays it", "as the battle's phase banner comes up (PSO3_TCAeFrmPhase_Update: phase "
                                           f"{line['phase']} of its sound table at {line['table']:08X})"),
                ("Sound", f"sound.bin, system group: FX {line['fx']}, sample {line['sample_id']}"),
                ("Working with it", "Edit Sound Effects… opens the system sound group on this line: Play, Export WAV… "
                                    "and Import WAV… (any length; it is converted to the sample's rate, mono). Every "
                                    "battle uses it, in every language."),
            ])
            for asset_id in (line["samp"], line["sdir"]):
                self.related_list.insert("end", f"Sound bank:  {assets[asset_id]['name']}");self.related_targets.append(asset_id)
            self.update_controls()
            return
        if iid.startswith("msc"):
            scene = self.music["scenes"][index]
            self.selected = scene["track"]
            self.show_fields(self.scene_fields(scene))
            if scene["track"] is not None:
                self.related_list.insert("end", f"Track:  {scene['file']}");self.related_targets.append(scene["track"])
            for asset_id in scene.get("files", [])[:8]:
                self.related_list.insert("end", f"Script:  {self.report['assets'][asset_id]['name']}");self.related_targets.append(asset_id)
        else:
            slot = self.music["slots"][index]
            self.selected = slot["track"]
            self.show_fields([("Name", slot["name"]), ("Plays", slot["where"]),
                              ("Now", "this project adds it" if slot["track"] is not None else "missing on this disc: silence"),
                              ("Working with it", "Fill Slot… adds a stream under this name to the project; Caelum finds pack files "
                                                  "by name before the disc's, so it plays there with no other change.")])
            if slot["track"] is not None:
                self.related_list.insert("end", f"Track:  {slot['name']}");self.related_targets.append(slot["track"])
        self.update_controls()
        if self.selected is not None:
            self.show_loop()

    def scene_fields(self, scene):
        others = [t for t in self.music["used"].get(scene["file"].lower(), []) if t != scene["title"]]
        fields = [("Scene", scene["title"]), ("Plays", scene["file"] + ("" if scene["track"] is not None else
                                                                       " (not on this disc: silence unless a pack adds it)")),
                  ("Chosen by", f"{scene['source']}: {scene['where']}")]
        if scene["remap"] == "story":
            fields.append(("Working with it", "Choose Track… picks one of the ten story names (" + ", ".join(self.music["story"]) +
                           ") or a new music track of this project (New Music…, music numbers 10 and up, played by Caelum); "
                           "the chapter's city script is changed in every language. Import WAV… replaces the stream itself."))
        elif scene["remap"] == "stage":
            fields.append(("Working with it", "Choose Track… picks any track, including new music (New Music…), for every "
                           "battle on this stage. Caelum plays it from the modpack's caelum_music.txt; the original game keeps "
                           f"{scene['stock_file']}. Restore Track Choice gives the stage its own track back."))
        elif scene["remap"] == "jukebox":
            fields.append(("Working with it", "A song this project adds to the lobby jukebox (Edit Jukebox…: price, labels, "
                           "order, removal). Choose Track… changes the track it plays. Online it needs the server to provide the modpack."))
        elif scene["remap"] == "episode":
            fields.append(("Working with it", "Choose Track… picks any stream, including tracks added with Add Track… (name up to "
                           "15 characters before .adx); the episode is changed in every language. Import WAV… replaces the stream itself."))
        else:
            fields.append(("Working with it", mc.FIXED_REASON))
        if others:
            fields.append(("Warnings", f"{scene['file']} also plays in {len(others)} other scene(s): " + ", ".join(others[:8]) +
                           (" …" if len(others) > 8 else "") + ". Import WAV… changes all of them."))
        return fields

    @staticmethod
    def group_help(name):
        return {
            "Music": "Every background music stream. By scene: what each scene plays; Tracks: each stream once. Add Track… "
                     "brings a new stream into the project.",
            "By scene": "Which track each scene plays and what chooses it: the game's executable (fixed), a quest script "
                        "(story city, one of ten names) or an episode script (any name).",
            "Tracks": "Each stream once. Select one to play it, export or import a WAV, or set its loop; the details list "
                      "every scene that uses it.",
            "Free slots": "Names the game asks for that this disc does not have; those places are silent. Fill Slot… adds a "
                          "stream under that name.",
            "Jingles": "The four loading stings (bass, map1, map2, quest .acx).",
            "Sound effects": "sound.bin's sound banks: select a .samp or .sdir and use Edit Sound Effects…. On an Episode "
                             "I&II disc each bank is labelled by the floors or use it serves, and the search also finds "
                             "the game functions that play its sounds (hints from pso-decomp).",
            "Battle announcer": "The voice that calls each battle phase as its banner comes up (Dice, Set, Move, Action, "
                                "Draw, Defense). Each line is a sample of sound.bin's system sound group: select one and "
                                "press Edit Sound Effects… to play, export or replace it.",
            "Movies and unused": "Movie audio (inside the .sfd movies, not editable) and archives the game does not play.",
        }.get(name, "")

    # ---- actions ----
    def music_relevant(self, name):
        if self.category() != "Audio" or not self.report:
            return False
        scene, slot = self.music_scene(), self.music_slot()
        if name == "Choose Track…":
            return scene is not None
        if name == "Restore Track Choice":
            return scene is not None and scene["remap"] != "jukebox" and mc.scene_modified(self.project, scene)
        if name == "Fill Slot…":
            return slot is not None and slot["track"] is None
        if name == "Add Track…":
            sel = self.tree.selection()
            return bool(sel) and self.audio_groups is not None and self.audio_groups.get(self.audio_group_of(sel[0])) in ("Music", "Free slots")
        return False

    def choose_track(self):
        scene = self.music_scene()
        if scene is None:
            return
        if scene["remap"] is None:
            if scene["track"] is None:
                messagebox.showinfo("Choose Track", f"{scene['title']} plays {scene['file']}, which this disc does not have. "
                                    "Use Fill Slot… under Free slots to add it.")
                return
            if messagebox.askyesno("Choose Track", f"{scene['title']} plays {scene['file']}.\n\n{mc.FIXED_REASON}\n\n"
                                   "Import a WAV into this stream now?"):
                self.import_wav()
            return
        if scene["remap"] == "story":
            from . import music_list
            names = list(self.music["story"]) + [f for _, (f, _) in sorted(music_list.load(self.project)["music"].items())]
        elif scene["remap"] in ("stage", "jukebox"):
            from . import music_list
            names = [f for f, _ in music_list.choices(self.report, self.project)]
        else:
            names = sorted({Path(self.report["assets"][i]["name"]).name for i in self.music["tracks"].values()
                            if mc.TRACK_STEM.fullmatch(Path(self.report["assets"][i]["name"]).stem)}, key=str.lower)
        choice = self.pick_track_dialog(scene, names)
        if choice is None or choice.lower() == scene["file"].lower():
            return
        def action():
            changed = mc.set_scene_track(self.project, scene, choice, self.music["story"])
            self.status.set(f"{scene['title']} now plays {choice} · Undo is available; changes are not saved yet." if changed else "Nothing changed.")
        self.project_action(action)

    def pick_track_dialog(self, scene, names):
        """Modal list of track names; returns the chosen one or None."""
        window = tk.Toplevel(self.root)
        window.title("Choose Track")
        window.transient(self.root)
        ttk.Label(window, text=f"{scene['title']} plays {scene['file']}. Choose its new track:", wraplength=420).pack(anchor="w", padx=10, pady=(10, 4))
        frame = ttk.Frame(window);frame.pack(fill="both", expand=True, padx=10)
        box = tk.Listbox(frame, height=min(18, max(6, len(names))), exportselection=False)
        bar = ttk.Scrollbar(frame, orient="vertical", command=box.yview);box.configure(yscrollcommand=bar.set)
        box.pack(side="left", fill="both", expand=True);bar.pack(side="right", fill="y")
        add_scrollbars(box, vertical=bar)
        for name in names:
            users = self.music["used"].get(name.lower(), [])
            box.insert("end", name + (f"   ({len(users)} scene{'s' if len(users) != 1 else ''})" if users else "   (added / unused)"))
        if scene["file"].lower() in [n.lower() for n in names]:
            at = [n.lower() for n in names].index(scene["file"].lower());box.selection_set(at);box.see(at)
        result = [None]
        def ok(_=None):
            sel = box.curselection()
            if sel:
                result[0] = names[sel[0]]
            window.destroy()
        buttons = ttk.Frame(window);buttons.pack(fill="x", padx=10, pady=10)
        ttk.Button(buttons, text="OK", command=ok).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side="right", padx=6)
        box.bind("<Double-Button-1>", ok)
        window.grab_set();self.root.wait_window(window)
        return result[0]

    def restore_track_choice(self):
        scene = self.music_scene()
        if scene is None:
            return
        def action():
            mc.restore_scene(self.project, scene)
            self.status.set(f"{scene['title']} plays its original track again · Undo is available; changes are not saved yet.")
        self.project_action(action)

    def add_track(self, name=None):
        path = filedialog.askopenfilename(title="Add Track: choose a WAV", filetypes=[("WAV", "*.wav")])
        if not path:
            return
        if name is None:
            stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(path).stem)[:15] or "new_track"
            name = simpledialog.askstring("Add Track", "File name of the new stream (1 to 15 letters, digits or _; episodes can "
                                          "play names up to 15 characters):", initialvalue=stem, parent=self.root)
            if not name:
                return
            name = name.strip()
            if not name.lower().endswith(".adx"):
                name += ".adx"
        def action():
            asset_id, note = mc.add_track(self.project, name, Path(path).read_bytes())
            self.status.set(f"Added {name}" + (f" ({note})" if note else "") + " · Undo removes it; changes are not saved yet.")
            return asset_id
        asset_id = self.project_action(action)
        if asset_id is not None and self.tree.exists(str(asset_id)):
            self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()

    def fill_slot(self):
        slot = self.music_slot()
        if slot is None or slot["track"] is not None:
            return
        self.add_track(slot["name"])

    # ---- player ----
    def audio_player_tracks(self):
        """Streams of the subcategory holding the selection (Music by default), in list order, without repeats."""
        assets = self.report["assets"]
        sel = self.tree.selection()
        top = self.audio_group_of(sel[0]) if sel else None
        if top is None or not self.tree.exists(top):
            top = next((g for g in self.tree.get_children("") if (self.audio_groups or {}).get(g) == "Music"), None)
        out, seen, stack = [], set(), [top] if top else []
        while stack:
            iid = stack.pop(0)
            children = list(self.tree.get_children(iid))
            if children:
                stack[0:0] = children
                continue
            track = None
            if iid.isdigit():
                track = int(iid)
            elif iid.startswith(("msc", "slt")) and self.music:
                row = self.music["scenes" if iid.startswith("msc") else "slots"][int(iid[3:])]
                track = row["track"]
            if track is not None and track not in seen and adx.is_asset(assets[track]):
                seen.add(track);out.append(track)
        return out

    def audio_player_select(self, asset_id):
        """Select the row of a stream in the current subcategory (a scene row there, else the stream's own row)."""
        sel = self.tree.selection()
        top = self.audio_group_of(sel[0]) if sel else None
        if top is not None and self.music:
            stack = [top]
            while stack:
                iid = stack.pop(0)
                children = list(self.tree.get_children(iid))
                if children:
                    stack[0:0] = children;continue
                if iid.startswith("msc") and self.music["scenes"][int(iid[3:])]["track"] == asset_id or \
                        iid.startswith("slt") and self.music["slots"][int(iid[3:])]["track"] == asset_id:
                    self.tree.selection_set(iid);self.tree.see(iid);self.selection();return
        if self.tree.exists(str(asset_id)):
            self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()
