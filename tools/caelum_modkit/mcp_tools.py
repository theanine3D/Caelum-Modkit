"""The tools the Modkit's MCP server offers (mcp_server.py): what an AI agent can do in the running Modkit.

Each tool is a function of (ctx, arguments) registered with @tool; it works on the Modkit's own modules (the same
functions the windows call), so an edit made here is an ordinary project edit: one Undo step, shown in the window at
once, written to disk by project_save. A tool is marked
  edit   it changes the project (needs an open project and the setting "allow_edits"),
  files  it writes files outside the project (exports, builds, new projects; setting "allow_files", inside
         "export_root" when that is set),
  worker it may run long: it runs on the request's thread, reading the project like the Modkit's own export threads.
Other tools run on the Modkit's main thread (Host.run), between two events of the window. A worker tool that edits
(the imports from files) reads and checks its file on the request's thread and applies the result on the main thread.

Hosts: GuiHost wraps the running Modkit (gui.Modkit); DirectHost holds a report and a project without a window
(tests).
"""
import json
import queue
import re
import threading
from pathlib import Path, PurePosixPath

from . import VERSION
from .formats import FormatError

TOOLS = {}
MAIN_TIMEOUT = 900        # seconds a tool waits for the Modkit's main thread
PAGE = 200                # default rows of a listing
MAX_PAGE = 2000


class ToolError(Exception):
    """A refusal the agent should read (wrong argument, missing project, a rule of the game)."""


# ---- hosts ----

class DirectHost:
    """A report and a project without a window."""
    def __init__(self, report=None, project=None):
        self._report, self.project = report, project
        self.scanning = False
        self.statuses = []

    @property
    def report(self):
        return self.project.report if self.project is not None else self._report

    def run(self, function):
        return function()

    def changed(self):
        pass

    def set_project(self, project):
        self.project = project

    def status(self, text):
        self.statuses.append(text)

    def select(self, asset_id):
        raise ToolError('This Modkit runs without a window')

    def model_hints(self, asset_id):
        return None, None, False


class GuiHost:
    """The running Modkit. Calls from the server's threads are queued and run by the Tk loop (pump)."""
    def __init__(self, app):
        self.app = app
        self.calls = queue.Queue()
        self.main = threading.get_ident()
        self.closed = False
        self._refresh_due = False
        self._pumping = False
        self.pump()

    @property
    def report(self):
        app = self.app
        return app.project.report if app.project is not None else app.report

    @property
    def project(self):
        return self.app.project

    @property
    def scanning(self):
        return bool(self.app.scanning)

    def pump(self):
        """Run the queued calls on the Tk thread, one at a time (a call that lets Tk handle events, as select() does,
        must not start the next call inside itself)."""
        if self.closed:return
        if not self._pumping:
            self._pumping = True
            try:
                while True:
                    function, box, done = self.calls.get_nowait()
                    try:
                        value = function()
                        if box is not None:box['value'] = value
                    except BaseException as error:
                        if box is not None:box['error'] = error
                    if done is not None:done.set()
            except queue.Empty:
                pass
            finally:
                self._pumping = False
        try:
            self._timer = self.app.root.after(30, self.pump)
        except Exception:
            self.closed = True

    def close(self):
        self.closed = True
        try:   # the pending pump must not fire into a window that is going away
            self.app.root.after_cancel(self._timer)
        except Exception:
            pass

    def run(self, function):
        if threading.get_ident() == self.main:
            return function()
        if self.closed:
            raise ToolError('The Modkit is closing')
        box, done = {}, threading.Event()
        self.calls.put((function, box, done))
        if not done.wait(MAIN_TIMEOUT):
            raise ToolError('The Modkit did not answer in time (a dialog may be waiting for the user)')
        if 'error' in box:
            raise box['error']
        return box.get('value')

    def changed(self):
        """Show the project's new state: title line now, the list once after the tool's edits."""
        app = self.app
        try:
            app.project_changed()
        except Exception:
            pass
        if not self._refresh_due:
            self._refresh_due = True
            app.root.after_idle(self._refresh)

    def _refresh(self):
        self._refresh_due = False
        app = self.app
        try:
            keep = app.tree.selection()[0] if app.tree.selection() else None
            app.refresh()
            if keep and app.tree.exists(keep):
                app.tree.selection_set(keep);app.tree.see(keep);app.selection()
        except Exception:
            pass

    def set_project(self, project):
        from .gui import remember_project
        app = self.app
        app.project = project
        app.accept_report(project.report)
        app.project_changed()
        remember_project(project.root)

    def status(self, text):
        """The Modkit's status line; from a worker thread it is set by the Tk thread (Tk is not thread-safe)."""
        def show():
            try:
                self.app.status.set(text)
            except Exception:
                pass
        if threading.get_ident() == self.main:show()
        elif not self.closed:self.calls.put((show, None, None))

    def select(self, asset_id):
        from .gui import CATEGORIES
        app = self.app
        asset = self.report['assets'][asset_id]
        category = asset.get('category') if asset.get('category') in CATEGORIES else 'Files'
        if asset['depth'] and category == 'Files':
            app.nested.set(True)
        # The tab change refreshes the list through its own event: let Tk handle it before selecting the row.
        app.tabs.select(CATEGORIES.index(category));app.root.update();app.refresh()
        if not app.tree.exists(str(asset_id)):
            app.tabs.select(CATEGORIES.index('Files'));app.nested.set(True);app.root.update();app.refresh()
        if not app.tree.exists(str(asset_id)):
            raise ToolError(f'Asset {asset_id} has no row of its own in the Modkit\'s lists')
        app.tree.selection_set(str(asset_id));app.tree.see(str(asset_id));app.selection()
        return category

    def model_hints(self, asset_id):
        app = self.app
        banks = positional = None
        try:
            if app.card_banks.get(asset_id):
                banks, positional = app.card_banks[asset_id]
            orient = bool(app.is_object_model(asset_id))
        except Exception:
            orient = False
        return banks, positional, orient


class Context:
    def __init__(self, host, settings):
        self.host, self.settings = host, settings
        self.report, self.project = host.report, host.project

    def need_report(self):
        if self.report is None or self.host.scanning:
            raise ToolError('The Modkit has no disc open yet (or is still indexing it). Ask the user to open a PSO Episode III '
                            '(or Episode I&II) disc image in the Modkit (Disc Options… > Open Disc…), or open a project with project_open.')
        return self.report

    def need_project(self):
        self.need_report()
        if self.project is None:
            raise ToolError('This needs an open project. Open one with project_open, or make one with project_new.')
        return self.project

    def asset(self, asset_id):
        report = self.need_report()
        if type(asset_id) is not int or not 0 <= asset_id < len(report['assets']):
            raise ToolError(f'Unknown asset id {asset_id!r}: ids come from list_assets')
        asset = report['assets'][asset_id]
        if asset['locator'][0].get('new') and not (self.project is not None and self.project.new_file_present(asset_id)):
            raise ToolError(f'Asset {asset_id} was added by the project and removed again (Undo)')
        return asset

    def read(self, asset_id):
        """The asset's bytes as the project has them (the disc's without a project)."""
        from .catalog import resolve
        from .scene_import import Reader
        asset = self.asset(asset_id)
        if asset['depth'] == 0 and (asset['locator'][0].get('new') or (self.project is not None and str(asset_id) in self.project.edits)):
            return Reader(self.report, self.project).read(asset_id)
        if self.project is not None:
            return self.project.asset_bytes(asset_id)
        return resolve(self.report, asset_id)

    def changed(self, note=None):
        self.host.changed()
        if note:self.host.status('MCP: ' + note)

    # ---- files the tools write ----
    def out_path(self, path, overwrite=False):
        target = Path(str(path)).expanduser()
        if not target.is_absolute():
            raise ToolError(f'Give a full (absolute) path, not "{path}"')
        target = target.resolve()
        root = self.settings.get('export_root')
        if root and not _inside(target, Path(root).resolve()):
            raise ToolError(f'The Modkit\'s MCP settings only allow writing inside {Path(root).resolve()}')
        if self.report is not None and target == Path(self.report['source']).resolve():
            raise ToolError('That is the disc image itself')
        if self.project is not None and _inside(target, self.project.root):
            raise ToolError('That is inside the project folder; choose a folder outside it')
        if target.exists() and not overwrite:
            raise ToolError(f'{target} already exists (pass overwrite: true to replace it)')
        return target

    def out_folder(self, folder):
        target = self.out_path(folder, overwrite=True)
        if target.exists() and not target.is_dir():
            raise ToolError(f'{target} is a file, not a folder')
        target.mkdir(parents=True, exist_ok=True)
        return target

    def in_file(self, path, limit=64 << 20):
        source = Path(str(path)).expanduser()
        if not source.is_absolute() or not source.is_file():
            raise ToolError(f'File not found (give a full path): {path}')
        if source.stat().st_size > limit:
            raise ToolError(f'{source} is larger than {limit >> 20} MB')
        return source


def _inside(path, folder):
    try:
        path.relative_to(folder);return True
    except ValueError:
        return False


def write_new(path, data, overwrite=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('wb' if overwrite else 'xb') as output:
        output.write(data)


# ---- registry ----

def tool(name, description, properties=None, required=(), *, edit=False, files=False, worker=False, project=None, title=None):
    def register(function):
        TOOLS[name] = {'name': name, 'title': title or name.replace('_', ' ').capitalize(), 'description': description,
                       'schema': {'type': 'object', 'properties': properties or {}, 'required': list(required),
                                  'additionalProperties': False},
                       'edit': edit, 'files': files, 'worker': worker, 'project': edit if project is None else project, 'function': function}
        return function
    return register


def listing():
    return [{'name': t['name'], 'title': t['title'], 'description': t['description'], 'inputSchema': t['schema'],
             'annotations': {'title': t['title'], 'readOnlyHint': not (t['edit'] or t['files']),
                             'destructiveHint': False, 'openWorldHint': False}}
            for t in TOOLS.values()]


TYPE_NAMES = {'integer': int, 'string': str, 'boolean': bool, 'number': (int, float), 'object': dict, 'array': list}


def check_arguments(spec, arguments):
    schema = spec['schema']
    for key in schema['required']:
        if key not in arguments:
            raise ToolError(f'{spec["name"]}: argument "{key}" is required')
    for key, value in arguments.items():
        if key not in schema['properties']:
            raise ToolError(f'{spec["name"]}: unknown argument "{key}" (it takes: {", ".join(schema["properties"]) or "none"})')
        wanted = schema['properties'][key].get('type')
        kinds = TYPE_NAMES.get(wanted) if isinstance(wanted, str) else None
        if kinds and (not isinstance(value, kinds) or (wanted in ('integer', 'number') and isinstance(value, bool))):
            raise ToolError(f'{spec["name"]}: "{key}" must be {"an" if wanted[0] in "aeio" else "a"} {wanted}')
        choices = schema['properties'][key].get('enum')
        if choices and value not in choices:
            raise ToolError(f'{spec["name"]}: "{key}" must be one of {", ".join(map(str, choices))}')


def call(host, settings, name, arguments):
    """Run a tool; the MCP tools/call result (errors as isError results, so the agent reads them)."""
    spec = TOOLS[name]
    try:
        check_arguments(spec, arguments)
        from . import game_profiles
        if not game_profiles.mcp_enabled(getattr(host, 'report', None), name):
            raise ToolError(f'{name} works on PSO Episode III discs only; the open disc is Episode I&II, which the Modkit '
                            'supports in a limited mode (Scenes, Characters, NPCs, Textures, Audio, Quests).')
        if spec['edit'] and not settings.get('allow_edits', True):
            raise ToolError('The Modkit\'s MCP settings do not allow changes to the project (File > MCP Settings…). '
                            'Reading and exporting still work.')
        if spec['files'] and not settings.get('allow_files', True):
            raise ToolError('The Modkit\'s MCP settings do not allow writing files (File > MCP Settings…).')

        def work():
            ctx = Context(host, settings)
            if spec['project']:ctx.need_project()
            return spec['function'](ctx, arguments)
        if spec['worker']:
            ctx = host.run(lambda: Context(host, settings))
            if spec['project']:ctx.need_project()
            result = spec['function'](ctx, arguments)
        else:
            result = host.run(work)
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, separators=(',', ':'))
        return {'content': [{'type': 'text', 'text': text}], 'isError': False}
    except (ToolError, FormatError, ValueError, OSError, KeyError, IndexError, UnicodeError) as error:
        message = str(error) if not isinstance(error, KeyError) else f'Missing field {error}'
        return {'content': [{'type': 'text', 'text': message or type(error).__name__}], 'isError': True}


def page(rows, a):
    offset, limit = max(0, a.get('offset', 0)), min(max(1, a.get('limit', PAGE)), MAX_PAGE)
    out = {'total': len(rows), 'offset': offset, 'rows': rows[offset:offset + limit]}
    if offset + limit < len(rows):out['next_offset'] = offset + limit
    return out


PAGING = {'offset': {'type': 'integer', 'description': 'First row to return (default 0)'},
          'limit': {'type': 'integer', 'description': f'Rows to return (default {PAGE}, at most {MAX_PAGE})'}}


# =====================================================================================================================
# General
# =====================================================================================================================

@tool('modkit_status', 'What the Modkit has open right now: its version, the disc (region, title), the project (name, '
      'folder, unsaved changes, Undo/Redo, number of modified assets), how many assets each tab lists, the story '
      'chapters per side, and what these MCP settings allow. Call this first.')
def modkit_status(ctx, a):
    out = {'modkit_version': VERSION, 'disc': None, 'project': None,
           'permissions': {'change_project': bool(ctx.settings.get('allow_edits', True)),
                           'write_files': bool(ctx.settings.get('allow_files', True)),
                           'write_only_inside': ctx.settings.get('export_root') or None}}
    if ctx.host.scanning:
        out['indexing'] = True
    report = ctx.report
    if report is not None:
        identity = report.get('identity', {})
        counts = {}
        for asset in report['assets']:
            counts[asset.get('category', 'Files')] = counts.get(asset.get('category', 'Files'), 0) + 1
        out['disc'] = {'image': report.get('source'), 'region': identity.get('region'), 'disc_id': identity.get('disc_id'),
                       'title': identity.get('title'), 'assets': len(report['assets']), 'assets_by_category': counts}
        from . import game_profiles
        if game_profiles.is_ep12(report):
            out['disc'].update(game='Episode I&II', build=identity.get('build_label'), build_verified=bool(identity.get('verified')),
                               limited_mode=game_profiles.limited_note(report))
        if not ctx.host.scanning and not game_profiles.is_ep12(report):
            try:
                from . import chapter_creator
                out['story_chapters'] = {chapter_creator.SIDES[side]: len(chapter_creator.chapters(report, ctx.project, side))
                                         for side in chapter_creator.SIDES}
            except Exception:
                pass
    project = ctx.project
    if project is not None:
        out['project'] = {'folder': str(project.root), **{k: project.state['metadata'].get(k) for k in ('name', 'author', 'version')},
                          'unsaved_changes': bool(project.dirty), 'modified_assets': len(project.edits),
                          'can_undo': bool(project.can_undo), 'can_redo': bool(project.can_redo)}
    out['next'] = 'Read guide("overview") for how the Modkit works and what each group of tools does.'
    return out


@tool('guide', 'The Modkit\'s guides for agents: how it works and the rules the game imposes. Topics: overview (read '
      'first), projects, assets, exports, models (bringing scenes, characters, NPC / card / prop models, animations and '
      'textures back from Blender and picture editors), cards, quests (story chapters: files, flags, limits such as '
      'where a new chapter can go), quest_scripts (the script language and dialogue), placements (NPC and object sets), '
      'music (the jukebox, new music tracks, story city / battle music), com_decks (the decks COM players use), limits '
      '(what cannot be done). Read the topic before working in that area.',
      {'topic': {'type': 'string', 'description': 'overview, projects, assets, exports, models, cards, quests, quest_scripts, placements, music, com_decks or limits'}},
      ['topic'])
def guide(ctx, a):
    from . import mcp_guides
    if a['topic'] not in mcp_guides.GUIDES:
        raise ToolError('Topics: ' + ', '.join(mcp_guides.GUIDES))
    return mcp_guides.text(a['topic'])


@tool('modkit_help', 'The Modkit\'s own Help text for one of its tabs (what a user can edit there and the rules), as '
      'the Help button shows it. Tabs: Scenes, Props, Characters, NPCs, Textures, Audio, Quests, Cards, '
      'Creatures, Items, Battles, Parameters, Text, Files, Audit.',
      {'tab': {'type': 'string', 'description': 'The tab\'s name, e.g. Quests'}}, ['tab'])
def modkit_help(ctx, a):
    from .help_text import HELP
    tab = next((name for name in HELP if name.lower() == a['tab'].lower()), None)
    if tab is None:
        raise ToolError('Tabs: ' + ', '.join(HELP))
    from .help_text import PAGES   # the subpages its [[key]] lines link to, appended
    pages = [f'\n\n[[{k}]] {title}\n{text}' for k, (title, text) in PAGES.items() if f'[[{k}]]' in HELP[tab]]
    return HELP[tab] + ''.join(pages)


@tool('show_in_modkit', 'Select an asset in the Modkit\'s window (its tab opens, its row is selected and previewed), so '
      'the user sees what you are working on.', {'asset_id': {'type': 'integer'}}, ['asset_id'])
def show_in_modkit(ctx, a):
    ctx.asset(a['asset_id'])
    return {'shown_in_tab': ctx.host.select(a['asset_id'])}


# =====================================================================================================================
# Assets and exports
# =====================================================================================================================

def export_formats(ctx, asset):
    """The formats export_asset writes for an asset, the default first."""
    from . import adx, musyx, quest_script, quest_sets, chapter_descriptor
    kind = asset['kind']
    if kind == 'GX texture/palette':return ['png', 'raw']
    if kind == 'GVM texture bank':return ['png', 'raw']
    if adx.is_asset(asset):return ['wav', 'raw']
    if kind in ('Ninja model', 'Scene render/set REL'):return ['glb', 'raw']
    if quest_sets.is_set(asset):return ['json', 'glb', 'raw']
    from . import quest_dat
    if quest_dat.is_quest_dat(asset):return ['glb', 'raw']   # an Episode I&II quest file: one placements GLB per section
    if quest_script.is_script(asset):return ['txt', 'raw']
    if chapter_descriptor.is_descriptor(asset):return ['json', 'raw']
    if kind == 'PAE 2D package':return ['png', 'raw']
    if musyx.kind(asset) and ctx.project is not None:return ['wav', 'raw']
    return ['raw']


FORMAT_NOTES = {'png': 'PNG picture (a texture bank or 2D package: a folder of PNGs)', 'wav': 'WAV sound (a sound group: a folder of WAVs)',
                'glb': 'binary glTF for Blender (a scene: geometry, textures, lights, collision; a placement set: arrows on its scene)',
                'json': 'readable JSON (the same fields the quest tools return)', 'txt': 'script text (the form quest_set_script takes)',
                'raw': 'the bytes as the game stores them'}


def import_tools(asset):
    """The tools that bring an edited export of this asset back into the project (asset_info: import_with)."""
    from . import adx, quest_script, quest_sets
    kind = asset['kind']
    if kind == 'GX texture/palette':return 'import_texture (a PNG of the same size)'
    if kind in ('GVM texture bank', 'PAE 2D package'):return 'import_textures (a folder of PNGs, each the size of its texture)'
    if adx.is_asset(asset):return 'import_audio (a WAV)'
    if kind == 'Scene render/set REL':return 'import_scene (the edited GLB of export_asset)'
    if quest_sets.is_set(asset):return 'quest_edit_placements, or import_placements (the edited GLB of export_asset format "glb")'
    from . import quest_dat
    if quest_dat.is_quest_dat(asset):return 'quest_edit_placements (with section), or import_placements (one of the section GLBs export_asset format "glb" wrote)'
    if quest_script.is_script(asset):return 'quest_set_script, quest_set_dialogue'
    if kind == 'Ninja model':
        return ('by what the model is, see guide("models"): a card\'s model card_model_get, a prop prop_list, a character or '
                'NPC character_list (their own export tools write the file their import tools take)')
    return None


def asset_row(ctx, asset):
    row = {'id': asset['id'], 'name': asset['name'], 'kind': asset['kind'], 'category': asset.get('category', 'Files'), 'size': asset['size']}
    if asset['parent'] is not None:row['inside'] = asset['parent']
    if ctx.project is not None:
        try:
            if ctx.project.asset_modified(asset['id']):row['modified'] = True
        except Exception:
            pass
        if asset['locator'][0].get('new'):row['added_by_project'] = True
    return row


def find_assets(ctx, a):
    report = ctx.need_report()
    category, kind = a.get('category'), a.get('kind')
    words = [w.lower() for w in a.get('search', '').split()]
    inside = a.get('inside')
    out = []
    for asset in report['assets']:
        if category and asset.get('category', 'Files').lower() != category.lower():continue
        if kind and asset['kind'].lower() != kind.lower():continue
        if inside is not None and asset['parent'] != inside:continue
        if not a.get('nested', True) and asset['depth']:continue
        if words and not all(w in asset['name'].lower() for w in words):continue
        if asset['locator'][0].get('new') and not (ctx.project is not None and ctx.project.new_file_present(asset['id'])):continue
        if a.get('modified_only'):
            try:
                if ctx.project is None or not ctx.project.asset_modified(asset['id']):continue
            except Exception:
                continue
        out.append(asset)
    return out


FILTER = {'category': {'type': 'string', 'description': 'A tab: Scenes, Characters, Textures, Audio, Quests, Cards, Battles, Parameters, Text or Files (motions are in Files)'},
          'kind': {'type': 'string', 'description': 'An asset kind exactly as list_kinds names it, e.g. "ADX stream" or "Ninja model"'},
          'search': {'type': 'string', 'description': 'Words that must all be in the asset\'s name (case ignored)'},
          'inside': {'type': 'integer', 'description': 'Only the assets directly inside this container asset (archive, texture bank)'},
          'nested': {'type': 'boolean', 'description': 'false: only whole disc files, not the assets inside archives (default true)'},
          'modified_only': {'type': 'boolean', 'description': 'Only assets the project changed'}}


@tool('list_kinds', 'Every kind of asset on the disc with how many there are, the tab that lists it, and the formats '
      'export_asset / export_assets can write for it.')
def list_kinds(ctx, a):
    report = ctx.need_report()
    kinds = {}
    for asset in report['assets']:
        row = kinds.setdefault(asset['kind'], {'kind': asset['kind'], 'count': 0, 'categories': set(), 'sample': asset})
        row['count'] += 1;row['categories'].add(asset.get('category', 'Files'))
    return {'kinds': [{'kind': r['kind'], 'count': r['count'], 'tabs': sorted(r['categories']),
                       'export_formats': export_formats(ctx, r['sample'])} for r in sorted(kinds.values(), key=lambda r: -r['count'])],
            'formats': FORMAT_NOTES,
            'note': 'A few files have more formats than their kind (quest scripts txt, placement sets json/glb, music wav): asset_info lists an asset\'s own.'}


@tool('list_assets', 'Find assets on the disc (and files the project added). Filter by tab (category), kind, words '
      'of the name, container, or only those the project changed. Returns id, name, kind, size; ids are what every '
      'other tool takes. The disc holds over 40,000 assets: always filter.', {**FILTER, **PAGING})
def list_assets(ctx, a):
    return page([asset_row(ctx, asset) for asset in find_assets(ctx, a)], a)


@tool('asset_info', 'Everything the Modkit knows about one asset: what it is, what uses it, how to work with it, where '
      'it is stored, its container and contents, whether the project changed it, and the formats it exports to.',
      {'asset_id': {'type': 'integer'}}, ['asset_id'])
def asset_info(ctx, a):
    from . import asset_info as info
    asset = ctx.asset(a['asset_id'])
    row = asset_row(ctx, asset)
    described = info.describe(asset, ctx.report)
    row.update(type=described['type'], what=described['what'], used_by=described['used'], working_with_it=described['edit'],
               status=asset.get('status'), export_formats=export_formats(ctx, asset))
    back = import_tools(asset)
    if back:row['import_with'] = back
    first = asset['locator'][0]
    row['stored_in'] = 'added by the project' if first.get('new') else first.get('path')
    children = [c for c in ctx.report['assets'][asset['id'] + 1:asset['id'] + 4096] if c['parent'] == asset['id']]
    if children:
        row['contains'] = len(children)
        row['contents_sample'] = [{'id': c['id'], 'name': c['name'], 'kind': c['kind']} for c in children[:12]]
    return row


def _texture_image(ctx, asset):
    from .catalog import resolve
    from . import textures
    report, project = ctx.report, ctx.project
    from . import palettes
    if palettes.is_asset(asset) and project is None:
        return palettes.image(resolve(report, asset['id']))
    if project is not None:
        try:
            bank, index = project.texture_target(asset['id'])
            return textures.image(project.bank_bytes(bank), index)
        except FormatError:
            pass
    parent = report['assets'][asset['parent']] if asset['parent'] is not None else None
    if parent is not None and parent['kind'] == 'GVM texture bank':
        return textures.image(resolve(report, parent['id']), asset['locator'][-1]['ordinal'])
    return textures.image(textures.single_bank(resolve(report, asset['id'])), 0)


def _png_bytes(picture):
    import io
    buffer = io.BytesIO();picture.save(buffer, format='PNG');return buffer.getvalue()


def _stem(asset):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', PurePosixPath(asset['name']).name.rsplit('.', 1)[0]) or f'asset_{asset["id"]}'


def export_one(ctx, asset, fmt, target_folder, name=None, overwrite=False, placement_models=False):
    """Write one asset into target_folder; the paths written."""
    from .catalog import resolve
    report, project = ctx.report, ctx.project
    formats = export_formats(ctx, asset)
    fmt = formats[0] if fmt in (None, 'auto') else fmt
    if fmt not in formats:
        raise ToolError(f'{asset["name"]} ({asset["kind"]}) exports as {", ".join(formats)}, not {fmt}')
    stem = name or _stem(asset)
    kind = asset['kind']

    def out(suffix, data):
        path = target_folder / (stem + suffix)
        if path.exists() and not overwrite:
            raise ToolError(f'{path} already exists (pass overwrite: true to replace it)')
        write_new(path, data, overwrite=True)
        return str(path)
    if fmt == 'raw':
        suffix = PurePosixPath(asset['name']).suffix or '.bin'
        return [out(suffix, ctx.read(asset['id']))]
    if fmt == 'png':
        if kind == 'GX texture/palette':
            return [out('.png', _png_bytes(_texture_image(ctx, asset)))]
        if kind == 'PAE 2D package':
            from . import pae
            folder = target_folder / stem;folder.mkdir(parents=True, exist_ok=True)
            return [str(p) for p in pae.export_pictures(report, project, asset['id'], folder)]
        folder = target_folder / stem;folder.mkdir(parents=True, exist_ok=True)   # a texture bank: one PNG per texture
        written = []
        for child in report['assets'][asset['id'] + 1:asset['id'] + 4096]:
            if child['parent'] != asset['id'] or child['kind'] != 'GX texture/palette':continue
            path = folder / (_stem(child) + '.png')
            if path.exists() and not overwrite:raise ToolError(f'{path} already exists (pass overwrite: true to replace it)')
            write_new(path, _png_bytes(_texture_image(ctx, child)), overwrite=True);written.append(str(path))
        if not written:raise ToolError(f'{asset["name"]} holds no textures')
        return written
    if fmt == 'wav':
        from . import adx, musyx
        if adx.is_asset(asset):
            return [out('.wav', project.export_audio(asset['id']) if project is not None else adx.to_wav(resolve(report, asset['id'])))]
        folder = target_folder / stem;folder.mkdir(parents=True, exist_ok=True)   # a sound group: one WAV per sample
        written = []
        for row in project.sound_samples(asset['id']):
            path = folder / f'sample_{row["index"] if "index" in row else row["id"]:03d}.wav'
            if path.exists() and not overwrite:raise ToolError(f'{path} already exists (pass overwrite: true to replace it)')
            write_new(path, project.export_sound(asset['id'], row.get('index', row['id'])), overwrite=True);written.append(str(path))
        return written
    if fmt == 'glb':
        from . import quest_sets
        if kind == 'Scene render/set REL':
            from . import scene_roundtrip
            return [out('.glb', scene_roundtrip.export(report, asset, project)[0])]
        if quest_sets.is_set(asset):
            return [out('_placements.glb', quest_sets.export_glb(report, asset, project, meshes=placement_models)[0])]
        from . import quest_dat
        if quest_dat.is_quest_dat(asset):   # an Episode I&II quest file: one GLB per object / enemy section
            from .scene_import import Reader
            written = []
            for row in quest_dat.editable_sections(Reader(report, project).read(asset['id'])):
                suffix = f"_s{row[0]:02d}_{'objects' if row[1] == 1 else 'enemies'}_floor{row[2]}_placements.glb"
                written.append(out(suffix, quest_sets.export_glb(report, asset, project, meshes=placement_models, section=row[0])[0]))
            return written
        from . import scene_sky
        if scene_sky.is_sky(report, asset):   # a scene sky on its skeleton with its motion, for import_scene (scene_sky)
            from . import model_motions
            return [out('.glb', model_motions.export_glb(report, project, asset, asset['name'])[0])]
        from . import character_parts
        if character_parts.is_part(report, asset):   # a Characters tab part: with provenance for character_part_import
            return [out('.glb', character_parts.export(report, project, asset)[0])]
        from . import model_export
        banks, positional = model_export.candidate_banks(report['assets'], asset)
        hint_banks, hint_positional, orient = ctx.host.model_hints(asset['id'])
        if hint_banks:
            banks, positional = [report['assets'][b] for b in hint_banks], hint_positional
        sources = []
        for bank in banks:
            edit = project.edits.get(str(bank['id'])) if project is not None else None
            sources.append((bank['name'], project.object(edit) if edit else resolve(report, bank['id'])))
        edit = project.edits.get(str(asset['id'])) if project is not None else None
        data = project.object(edit) if edit else resolve(report, asset['id'])
        glb, _ = model_export.export(data, stem, sources, positional, **({'orient': True} if orient else {}))
        return [out('.glb', glb)]
    if fmt == 'txt':
        from . import quest_script
        from .game_profiles import game as game_of_report
        script = quest_script.Script(ctx.read(asset['id']), asset['name'], game_of_report(ctx.report))
        return [out('.txt', quest_script.to_text(script).encode('utf-8'))]
    if fmt == 'json':
        from . import quest_sets
        value = placements_value(ctx, asset) if quest_sets.is_set(asset) else descriptor_value(ctx, asset)
        return [out('.json', json.dumps(value, ensure_ascii=False, indent=1).encode('utf-8'))]
    raise ToolError(f'Unknown format {fmt}')


EXPORT_ARGS = {'format': {'type': 'string', 'description': 'auto (the asset\'s first format: asset_info / list_kinds), png, wav, glb, json, txt or raw'},
               'overwrite': {'type': 'boolean', 'description': 'Replace files that already exist (default false)'}}


@tool('export_asset', 'Export one asset to a folder, as the project has it (its edits included; the disc\'s without a '
      'project). Format auto picks the useful one: textures PNG, music WAV, models and scenes GLB for Blender, quest '
      'scripts text, placement sets and chapter descriptors JSON, anything else its raw bytes. Returns the files written.',
      {'asset_id': {'type': 'integer'}, 'folder': {'type': 'string', 'description': 'Full path of the folder to write into (made when missing)'},
       'file_name': {'type': 'string', 'description': 'File name without extension (default: the asset\'s name)'},
       'placement_models': {'type': 'boolean', 'description': 'Placement set as GLB only: draw each placement with its NPC or '
                            'prop model and textures ("Meshes + Textures") instead of an arrow ("Arrows Only", default)'}, **EXPORT_ARGS},
      ['asset_id', 'folder'], files=True, worker=True)
def export_asset(ctx, a):
    asset = ctx.asset(a['asset_id'])
    folder = ctx.out_folder(a['folder'])
    name = a.get('file_name')
    if name is not None and (not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)):
        raise ToolError('file_name is a plain file name without folders')
    written = export_one(ctx, asset, a.get('format', 'auto'), folder, name, a.get('overwrite', False), bool(a.get('placement_models', False)))
    ctx.host.status(f'MCP: exported {asset["name"]}')
    return {'written': written}


@tool('export_assets', 'Export every asset that matches a filter (the same filter as list_assets: tab, kind, words, '
      'container) or a list of ids into a folder: for example all textures of a model\'s bank, every quest script, all '
      'music. Files keep the disc\'s folder structure (archives become folders) unless flat is true. At most `limit` '
      'assets per call: when the result has next_offset, call again with it as offset. Failures are listed, not fatal.',
      {**FILTER, 'asset_ids': {'type': 'array', 'items': {'type': 'integer'}, 'description': 'Export exactly these assets instead of a filter'},
       'folder': {'type': 'string', 'description': 'Full path of the folder to write into'},
       'flat': {'type': 'boolean', 'description': 'All files in one folder, named <id>_<name> (default false)'},
       'offset': {'type': 'integer', 'description': 'First matching asset to export (default 0)'},
       'limit': {'type': 'integer', 'description': 'Assets to export in this call (default 500, at most 5000)'}, **EXPORT_ARGS},
      ['folder'], files=True, worker=True)
def export_assets(ctx, a):
    report = ctx.need_report()
    if a.get('asset_ids') is not None:
        assets = [ctx.asset(i) for i in a['asset_ids']]
    else:
        if not any(a.get(k) is not None for k in ('category', 'kind', 'search', 'inside', 'modified_only')):
            raise ToolError('Give a filter (category, kind, search, inside, modified_only) or asset_ids: the whole disc is not exported at once')
        assets = find_assets(ctx, a)
    folder = ctx.out_folder(a['folder'])
    offset, limit = max(0, a.get('offset', 0)), min(max(1, a.get('limit', 500)), 5000)
    fmt, overwrite, flat = a.get('format', 'auto'), a.get('overwrite', False), a.get('flat', False)
    written, failed, skipped = 0, [], 0
    batch = assets[offset:offset + limit]
    for number, asset in enumerate(batch):
        if number % 25 == 0:ctx.host.status(f'MCP: exporting {offset + number + 1} of {len(assets)}…')
        try:
            if fmt not in (None, 'auto') and fmt not in export_formats(ctx, asset):
                skipped += 1;continue
            if flat:
                target, name = folder, f'{asset["id"]}_{_stem(asset)}'
            else:
                parts, node = [], asset
                while node['parent'] is not None:
                    node = report['assets'][node['parent']];parts.append(node['name'])
                chain = [p for name in reversed(parts) for p in PurePosixPath(name).parts] + list(PurePosixPath(asset['name']).parts[:-1])
                target = folder.joinpath(*[re.sub(r'[<>:"|?*\x00-\x1f]', '_', p) for p in chain if p not in ('', '.', '..')])
                target.mkdir(parents=True, exist_ok=True);name = None
            written += len(export_one(ctx, asset, fmt, target, name, overwrite))
        except Exception as error:
            failed.append({'id': asset['id'], 'name': asset['name'], 'error': str(error)[:200]})
    out = {'matching_assets': len(assets), 'exported_in_this_call': len(batch) - len(failed) - skipped, 'files_written': written,
           'folder': str(folder)}
    if skipped:out['skipped_no_such_format'] = skipped
    if failed:out['failed'] = failed[:40];out['failed_count'] = len(failed)
    if offset + limit < len(assets):out['next_offset'] = offset + limit
    ctx.host.status(f'MCP: exported {written} files to {folder}')
    return out


@tool('batch_export', 'The Modkit\'s Batch Export (Files tab): card_art writes every card\'s picture at its largest size '
      'as PNG, named after the card (placeholders and duplicates left out; about 2.5 minutes); music writes every '
      'music track and jingle as WAV (about 2 GB); textures writes every texture of the disc as PNG under the texture-'
      'pack name Caelum and Dolphin match it by (tex1_<w>x<h>_<hash>[_<palette hash>]_<format>.png, one subfolder per '
      'disc file, each texture once; PAL Episode III: about 13,400 files, 350 MB, one minute or more): edit or '
      'upscale a file, keep its name, and put it in a modpack\'s texturepack/ folder. card_art and music need an '
      'Episode III disc; textures works on Episode I&II discs too. Existing files of the same name are replaced.',
      {'kind': {'type': 'string', 'enum': ['card_art', 'music', 'textures']}, 'folder': {'type': 'string', 'description': 'Full path of the folder to write into'}},
      ['kind', 'folder'], files=True, worker=True)
def batch_export_tool(ctx, a):
    from . import batch_export, game_profiles
    ctx.need_report()
    kind = {'card_art': batch_export.CARDS, 'music': batch_export.MUSIC, 'textures': batch_export.TEXTURES}[a['kind']]
    if not game_profiles.batch_enabled(ctx.report, batch_export.TITLES[kind]):
        raise ToolError(f'{a["kind"]} needs an Episode III disc (Episode I&II: kind "textures" only)')
    folder = ctx.out_folder(a['folder'])
    result = batch_export.export(kind, ctx.report, ctx.project, folder,
                                 lambda done, total, name: done % 20 == 0 and ctx.host.status(f'MCP: batch export {done} of {total}…'))
    ctx.host.status(f'MCP: batch export wrote {result["written"]} files')
    out = {'written': result['written'], 'candidates': result['total'], 'duplicates_left_out': result['duplicates'],
           'failed': [{'name': n, 'error': e} for n, e in result['failed'][:40]], 'folder': str(folder)}
    if kind == batch_export.TEXTURES:
        out.update(texture_files_read=result['total'], textures_seen=result['textures'],
                   without_palette_left_out=result['unnamed'])
    else:
        out['placeholders_left_out'] = result['placeholders']
    return out


@tool('import_texture', 'Replace one texture with a PNG of the same size (one Undo step; the window\'s Import > PNG…). '
      'The asset is a single texture (kind "GX texture/palette") inside a texture bank or a texture archive. A whole '
      'bank from a folder of PNGs: import_textures. Card artwork (any size): card_set_art.',
      {'asset_id': {'type': 'integer'}, 'png_path': {'type': 'string', 'description': 'Full path of the PNG'}}, ['asset_id', 'png_path'], edit=True)
def import_texture(ctx, a):
    asset = ctx.asset(a['asset_id'])
    ctx.project.import_texture(a['asset_id'], str(ctx.in_file(a['png_path'])))
    ctx.changed(f'texture {asset["name"]} replaced')
    return {'replaced': asset['name'], 'modified': bool(ctx.project.asset_modified(a['asset_id']))}


@tool('import_audio', 'Replace a music track or jingle with a WAV (16-bit PCM; it becomes the game\'s ADX format, same '
      'channel count; one Undo step). loop_start (seconds or m:ss.mmm) sets where the loop begins, when the track loops.',
      {'asset_id': {'type': 'integer'}, 'wav_path': {'type': 'string'}, 'loop_start': {'type': 'string', 'description': 'Optional loop start time, e.g. "12.5" or "0:12.500"'}},
      ['asset_id', 'wav_path'], edit=True)
def import_audio(ctx, a):
    asset = ctx.asset(a['asset_id'])
    changed = ctx.project.import_audio(a['asset_id'], ctx.in_file(a['wav_path'], 512 << 20).read_bytes())
    if a.get('loop_start'):
        ctx.project.set_audio_loop(a['asset_id'], a['loop_start'])
    ctx.changed(f'audio {asset["name"]} replaced')
    return {'replaced': asset['name'], 'changed': bool(changed), 'note': ctx.project.import_note or ''}


# =====================================================================================================================
# Music: the jukebox, new music tracks, story city / battle stage / battle map music (music_list.py, caelum_music.txt)
# =====================================================================================================================

def _music_value(ctx):
    from . import music_catalog as mc, music_list as ml
    music = ml.load(ctx.project)
    cat = mc.catalog(ctx.report, ctx.project)
    story = [{'chapter': s['key'].split('.', 1)[1], 'title': s['title'], 'value': s.get('value'), 'file': s['file']}
             for s in cat['scenes'] if s['group'] == 'Story city' and s.get('remap') == 'story']
    stages = [{'stage': s['stage'], 'title': s['title'], 'file': s['file'], 'stock_file': s['stock_file']}
              for s in cat['scenes'] if s.get('remap') == 'stage']
    return {'price': music['price'] if music['price'] is not None else ml.STOCK_PRICE, 'price_is_stock': music['price'] is None,
            'jukebox': [{'song': ml.STOCK_SONGS + 1 + k, 'file': f, 'label': l, 'shown_label': ml.song_label(music, f, l)}
                        for k, (f, l) in enumerate(music['jukebox'])],
            'music': [{'number': n, 'file': f, 'label': l, 'used_by': ml.users(ctx.project, f)} for n, (f, l) in sorted(music['music'].items())],
            'maps': [{'map': m, 'file': f} for m, f in sorted(music['maps'].items())],
            'story_city': story, 'stages': stages, 'story_names': cat['story'],
            'stock_jukebox': [{'song': n, 'file': f, 'label': l} for n, f, l in ml.stock_songs(ctx.report, ctx.project)],
            'tracks': [{'file': f, 'what': w} for f, w in ml.choices(ctx.report, ctx.project)]}


@tool('music_get', 'The project\'s music list (guide("music")): the jukebox price and added songs, the new music tracks '
      '(number, file, label, where they play), battle map music, every story chapter\'s city music and every battle '
      'stage\'s music, the 52 stock jukebox songs and every track a song or scene can play.', {}, [], project=True)
def music_get(ctx, a):
    return _music_value(ctx)


@tool('music_new', 'Add a new music track (one Undo step): a WAV, or an MP3 when FFmpeg is installed, encoded as ADX '
      'under file_name with the next free music number (10-73) and a label (the jukebox menu text). jukebox true also '
      'appends it to the lobby jukebox. Quest scripts play it with set_bgm <number>; music_set_scene assigns it.',
      {'audio_path': {'type': 'string', 'description': 'Full path of a .wav or .mp3 file'},
       'file_name': {'type': 'string', 'description': '1-27 letters, digits or _ then .adx (default: from the audio file name)'},
       'label': {'type': 'string', 'description': 'Up to 40 characters, Latin (accents allowed) or Japanese'},
       'jukebox': {'type': 'boolean', 'description': 'Also add it as a jukebox song (default false)'}},
      ['audio_path', 'label'], edit=True)
def music_new(ctx, a):
    from . import music_list as ml
    path = ctx.in_file(a['audio_path'], 512 << 20)
    try:
        wav = ml.read_audio(path)
        name = a.get('file_name') or ml.suggest_name(ctx.project, Path(path).stem)
        number, asset_id, note = ml.new_music(ctx.project, name, wav, a['label'], jukebox=bool(a.get('jukebox')))
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'new music {number} {name}')
    return {'number': number, 'file': name, 'asset_id': asset_id, 'note': note or '', 'set_bgm': number}


@tool('music_rename', 'Change the label of a new music track (one Undo step).',
      {'number': {'type': 'integer'}, 'label': {'type': 'string'}}, ['number', 'label'], edit=True)
def music_rename(ctx, a):
    from . import music_list as ml
    try:
        ml.rename_music(ctx.project, a['number'], a['label'])
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'music {a["number"]} renamed')
    return _music_value(ctx)['music']


@tool('music_remove', 'Remove a new music track (one Undo step): its file, label, jukebox song and battle uses. Refused '
      'while a story chapter\'s city plays it (music_set_scene that chapter first).',
      {'number': {'type': 'integer'}}, ['number'], edit=True)
def music_remove(ctx, a):
    from . import music_list as ml
    try:
        ml.remove_music(ctx.project, a['number'])
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'music {a["number"]} removed')
    return {'removed': a['number']}


@tool('jukebox_set', 'Set the online lobby jukebox (one Undo step): price per song in Meseta (0-999999; the game\'s is 100) '
      'and the songs added after the 52 stock ones, in order. Each song: {"file": any stock .adx or a project track, '
      '"label": menu text or "" for the track\'s own label}. Omitted fields keep their current value.',
      {'price': {'type': 'integer'}, 'songs': {'type': 'array', 'items': {'type': 'object'}, 'description': 'At most 64'}},
      [], edit=True)
def jukebox_set(ctx, a):
    from . import music_list as ml
    music = ml.load(ctx.project)
    price = a.get('price', music['price'])
    songs = music['jukebox']
    if 'songs' in a:
        songs = []
        for song in a['songs']:
            if not isinstance(song, dict) or not isinstance(song.get('file'), str) or not isinstance(song.get('label', ''), str):
                raise ToolError('Each song is {"file": "name.adx", "label": "text"}')
            songs.append((song['file'], song.get('label', '')))
    try:
        ml.set_jukebox(ctx.project, price, songs)
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed('jukebox edited')
    value = _music_value(ctx)
    return {'price': value['price'], 'jukebox': value['jukebox']}


@tool('music_set_scene', 'Choose the music of a story chapter\'s city, a battle stage or a battle map (one Undo step). '
      'scene: "story.hero.<n>" / "story.dark.<n>" (one of the ten story names or a new music track: the chapter\'s '
      'city script, every language), "stage.<0-19>" or "map.<map number>" (any track; Caelum). file: the .adx, or "" '
      'to give a stage or map its own track back.',
      {'scene': {'type': 'string'}, 'file': {'type': 'string'}}, ['scene', 'file'], edit=True)
def music_set_scene(ctx, a):
    from . import music_catalog as mc, music_list as ml
    scene, file = a['scene'], a['file'].strip()
    try:
        if scene.startswith('map.'):
            ml.set_map_music(ctx.project, int(scene[4:]), file or None)
        else:
            cat = mc.catalog(ctx.report, ctx.project)
            row = next((s for s in cat['scenes'] if s['key'] == scene and s.get('remap') in ('story', 'stage')), None)
            if row is None:
                raise ToolError(f'Unknown scene {scene!r}: use story.hero.<n>, story.dark.<n>, stage.<0-19> or map.<number> (music_get)')
            if not file:
                if row['remap'] != 'stage':
                    raise ToolError('A story chapter always plays a track: name one')
                mc.restore_scene(ctx.project, row)
            else:
                mc.set_scene_track(ctx.project, row, file, cat['story'])
    except (FormatError, ValueError) as error:
        raise ToolError(str(error))
    ctx.changed(f'music of {scene}')
    return {'scene': scene, 'file': file or '(own track)'}


# =====================================================================================================================
# COM decks: the decks a player picks for a COM seat (com_decks.py, caelum_com_decks.txt)
# =====================================================================================================================

def _com_row(row, records, allowed, full=False, check=True):
    from . import com_decks as cd
    out = {'number': row['number'], 'name': row['name'], 'sc': row['sc'], 'ai': row['ai'], 'unlock': row['unlock'],
           'state': 'hidden' if row['hidden'] else 'new' if row['new'] else 'edited' if row['edited'] else 'stock'}
    if full:
        out['cards'] = [{'id': c, 'name': cd.card_name(records[c]) if c in records else '?'} for c in row['cards']]
        out['problems'] = [{'fatal': f, 'text': t} for f, t in cd.problems(row, records, allowed, check)]
    return out


@tool('com_decks_get', 'The COM decks (guide("com_decks")): every Story Character folder with its decks (number, name, '
      'AI personality, unlock, state stock / edited / new / hidden), the Story Characters a deck may lead, the AI '
      'personalities per side and the folder capacity. com_deck_get shows one deck\'s cards and rule problems.',
      {}, [], project=True)
def com_decks_get(ctx, a):
    from . import com_decks as cd
    records = cd.card_table(ctx.report, ctx.project)
    chars = cd.characters(ctx.report, ctx.project, records)
    allowed = {sc for sc, _, _ in chars}
    folders = cd.folders(cd.decks(ctx.report, ctx.project))
    rows = cd.decks(ctx.report, ctx.project)
    return {'folder_capacity': cd.FOLDER_CAP, 'game_folder_capacity': cd.GAME_FOLDER_CAP,
            'characters': [{'sc': sc, 'name': n, 'side': 'Hunters' if s == cd.HUNTERS else 'Arkz', 'listed': len(folders.get(sc, []))}
                           for sc, n, s in chars],
            'personalities': [{'index': i, 'side': 'Hunters' if s == cd.HUNTERS else 'Arkz', 'name': n} for i, s, n in cd.personalities()],
            'decks': [_com_row(r, records, allowed, check=cd.deck_check(ctx.project)) for r in rows]}


@tool('com_deck_get', 'One COM deck in full: its 30 cards (id, name) and what breaks the deck rules (fatal problems '
      'make the game grey the deck out).', {'number': {'type': 'integer'}}, ['number'], project=True)
def com_deck_get(ctx, a):
    from . import com_decks as cd
    records = cd.card_table(ctx.report, ctx.project)
    allowed = {sc for sc, _, _ in cd.characters(ctx.report, ctx.project, records)}
    row = next((r for r in cd.decks(ctx.report, ctx.project) if r['number'] == a['number']), None)
    if row is None:
        raise ToolError(f'There is no COM deck {a["number"]}')
    return _com_row(row, records, allowed, full=True, check=cd.deck_check(ctx.project))


@tool('com_deck_set', 'Change a COM deck, or add one when number is omitted (one Undo step). Fields not given keep the '
      'deck\'s value (a new deck starts as a copy of copy_from, default deck 0). A stock deck set back to its own values '
      'drops its line. unlock: "always" or a stock unlock flag 0..179 (each stock deck has its own; com_decks_get shows '
      'them). cards: exactly 30 card ids the Story Character can use.',
      {'number': {'type': 'integer', 'description': 'Deck to change; omit to add a deck'},
       'copy_from': {'type': 'integer', 'description': 'New deck only: the deck it starts from'},
       'name': {'type': 'string', 'description': 'Up to 24 bytes (Latin letters with accents, or 12 Japanese characters)'},
       'sc': {'type': 'integer'}, 'ai': {'type': 'integer'},
       'unlock': {'description': '"always" or a flag number 0..179'},
       'cards': {'type': 'array', 'items': {'type': 'integer'}}},
      [], edit=True)
def com_deck_set(ctx, a):
    from . import com_decks as cd
    rows = {r['number']: r for r in cd.decks(ctx.report, ctx.project)}
    adding = a.get('number') is None
    base = rows.get(a.get('copy_from', 0) if adding else a['number'])
    if base is None:
        raise ToolError(f'There is no COM deck {a.get("copy_from", 0) if adding else a["number"]}')
    deck = {'sc': a.get('sc', base['sc']), 'ai': a.get('ai', base['ai']), 'cards': a.get('cards', base['cards']),
            'unlock': a.get('unlock', 'always' if adding else base['unlock']), 'name': a.get('name', base['name'])}
    try:
        number = cd.add_deck(ctx.project, deck) if adding else (cd.set_deck(ctx.project, a['number'], deck) or a['number'])
    except (FormatError, ValueError, TypeError) as error:
        raise ToolError(str(error))
    ctx.changed(f'COM deck {number}')
    return com_deck_get(ctx, {'number': number})


@tool('com_deck_remove', 'Remove a COM deck this project added (one Undo step); stock decks are hidden instead.',
      {'number': {'type': 'integer'}}, ['number'], edit=True)
def com_deck_remove(ctx, a):
    from . import com_decks as cd
    try:
        cd.remove_deck(ctx.project, a['number'])
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'COM deck {a["number"]} removed')
    return {'removed': a['number']}


@tool('com_deck_hide', 'Hide a stock COM deck (the game does not list it) or show it again (one Undo step).',
      {'number': {'type': 'integer'}, 'hidden': {'type': 'boolean'}}, ['number', 'hidden'], edit=True)
def com_deck_hide(ctx, a):
    from . import com_decks as cd
    try:
        cd.set_hidden(ctx.project, a['number'], bool(a['hidden']))
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'COM deck {a["number"]} {"hidden" if a["hidden"] else "shown"}')
    return {'number': a['number'], 'hidden': bool(a['hidden'])}


@tool('com_deck_restore', 'A stock COM deck as the game has it again: its changes and its hiding dropped (one Undo step).',
      {'number': {'type': 'integer'}}, ['number'], edit=True)
def com_deck_restore(ctx, a):
    from . import com_decks as cd
    try:
        cd.restore(ctx.project, a['number'])
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'COM deck {a["number"]} restored')
    return com_deck_get(ctx, {'number': a['number']})


# =====================================================================================================================
# Story Character weapons (sc_weapons.py, caelum_sc_weapons.txt)
# =====================================================================================================================

def _sc_weapon_row(row):
    from . import sc_weapons as sw
    out = {'card': row['card'], 'name': row['name'], 'side': row['side'],
           'game_weapon': {'code': f"0x{row['stock']:X}", 'item_name': row['stock_name']} if row['stock'] else None,
           'weapon': {'code': f"0x{row['code']:X}", 'item_name': row['weapon_name']} if row['code'] else None,
           'state': 'changed' if row['weapon_changed'] else 'from its base card' if row['value'] is None and row['inherited'] is not None else 'stock'}
    if row['side'] == 'Arkz':
        out['look'] = 'real materials' if row['solid'] else 'hologram'
    if row['value'] is not None:
        out['line'] = sw.line_text(row['value'])
    return out


@tool('sc_weapons_get', 'The weapon each Story Character holds from the start of a battle (guide("cards"), Story '
      'Character weapons): per character its side, the game\'s weapon and the weapon with this project (code and the '
      'item card sharing it), plus the weapon item cards a character can be given (card, name, code).',
      {}, [], project=True)
def sc_weapons_get(ctx, a):
    from . import sc_weapons as sw
    from . import com_decks as cd
    records = cd.card_table(ctx.report, ctx.project)
    try:
        rows = sw.characters(ctx.report, ctx.project, records)
        weapons = sw.weapons(ctx.report, ctx.project, records)
    except FormatError as error:
        raise ToolError(str(error))
    return {'characters': [_sc_weapon_row(r) for r in rows],
            'weapon_cards': [{'card': c, 'name': n, 'code': f"0x{code:X}"} for c, n, code in weapons]}


@tool('sc_weapon_set', 'Give a Story Character another weapon (one Undo step): weapon = a weapon item card number '
      '(its weapon; sc_weapons_get lists them), "none", or "code=<hex>" for a raw item code. A value equal to the '
      'game\'s weapon drops the line. Caelum reads caelum_sc_weapons.txt from the modpack.',
      {'card': {'type': 'integer', 'description': 'Story Character card number'},
       'weapon': {'type': 'string', 'description': 'item card number, "none" or "code=<hex>"'}}, ['card', 'weapon'], edit=True)
def sc_weapon_set(ctx, a):
    from . import sc_weapons as sw
    try:
        sw.set_weapon(ctx.project, int(a['card']), a['weapon'])
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'Story Character {a["card"]} weapon')
    return next(_sc_weapon_row(r) for r in sw.characters(ctx.report, ctx.project) if r['card'] == int(a['card']))


@tool('sc_weapon_set_look', 'Turn the hologram look of an Arkz Story Character\'s items on or off (one Undo step): in '
      'battle the game projects a hologram pattern onto the weapon and other items of Arkz characters (Hunters '
      'characters\' items show their own textures). real_materials true draws them with their own textures; false '
      'gives the game\'s look back. The weapon stays as it is. Written as "solid" on the card\'s line of '
      'caelum_sc_weapons.txt; cosmetic only.',
      {'card': {'type': 'integer', 'description': 'Arkz Story Character card number'},
       'real_materials': {'type': 'boolean'}}, ['card', 'real_materials'], edit=True)
def sc_weapon_set_look(ctx, a):
    from . import sc_weapons as sw
    try:
        sw.set_solid(ctx.project, int(a['card']), bool(a['real_materials']))
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'Story Character {a["card"]} item look')
    return next(_sc_weapon_row(r) for r in sw.characters(ctx.report, ctx.project) if r['card'] == int(a['card']))


@tool('sc_weapon_restore', 'A Story Character holds the game\'s weapon again (its line dropped; one Undo step).',
      {'card': {'type': 'integer'}}, ['card'], edit=True)
def sc_weapon_restore(ctx, a):
    from . import sc_weapons as sw
    try:
        sw.restore(ctx.project, int(a['card']))
    except FormatError as error:
        raise ToolError(str(error))
    ctx.changed(f'Story Character {a["card"]} weapon restored')
    return next((_sc_weapon_row(r) for r in sw.characters(ctx.report, ctx.project) if r['card'] == int(a['card'])), {'card': a['card']})


# =====================================================================================================================
# Project
# =====================================================================================================================

def project_state(project):
    return {'folder': str(project.root), 'name': project.state['metadata'].get('name'), 'unsaved_changes': bool(project.dirty),
            'modified_assets': len(project.edits), 'can_undo': bool(project.can_undo), 'can_redo': bool(project.can_redo)}


def _leave(ctx):
    if ctx.project is not None and ctx.project.dirty:
        raise ToolError('The open project has unsaved changes. Call project_save first (or project_undo them).')


@tool('project_open', 'Open an existing Modkit project (the folder that holds project.caelum-modkit.json). It brings '
      'its own disc. The open project must have no unsaved changes.',
      {'folder': {'type': 'string', 'description': 'Full path of the project folder'}}, ['folder'], edit=True, project=False)
def project_open(ctx, a):
    from .project import Project
    _leave(ctx)
    folder = Path(a['folder']).expanduser()
    if folder.name == 'project.caelum-modkit.json':folder = folder.parent
    if not (folder / 'project.caelum-modkit.json').is_file():
        raise ToolError(f'{folder} is not a Modkit project (no project.caelum-modkit.json)')
    project = Project(folder)
    if not Path(project.report['source']).is_file():
        raise ToolError(f'The project\'s disc image is missing: {project.report["source"]} (the user can rebind it: Disc Options… > Rebind Disc…)')
    ctx.host.set_project(project)
    ctx.host.status(f'MCP: opened project {project.root}')
    return project_state(project)


@tool('project_new', 'Make a new project for the open disc in a NEW folder and open it. A project holds every edit, '
      'copies of the changed original files and the Undo history; the disc image is never changed.',
      {'folder': {'type': 'string', 'description': 'Full path of a folder that does not exist yet'},
       'name': {'type': 'string', 'description': 'The mod\'s name (shown in Caelum\'s mod list)'},
       'author': {'type': 'string'}, 'version': {'type': 'string', 'description': 'e.g. 1.0'}}, ['folder', 'name'], edit=True, files=True, project=False)
def project_new(ctx, a):
    from .project import Project
    report = ctx.need_report()
    _leave(ctx)
    folder = ctx.out_path(a['folder'])
    project = Project.create(folder, _disc_report(ctx, report), name=a['name'], author=a.get('author', 'Mod Author'),
                             version=a.get('version', '1.0'))
    ctx.host.set_project(project)
    ctx.host.status(f'MCP: new project {project.root}')
    return project_state(project)


def _disc_report(ctx, report):
    """The disc's own catalog (without the files an open project added)."""
    if ctx.project is None:return report
    count = ctx.project.disc_count
    clean = dict(report);clean['assets'] = report['assets'][:count];clean['assets_count'] = count
    return clean


@tool('project_save', 'Write the project to disk (edits and Undo history). Needed before project_build.', edit=True)
def project_save(ctx, a):
    ctx.project.save()
    ctx.changed('project saved')
    return project_state(ctx.project)


@tool('project_undo', 'Undo the last edit of the project (every tool edit is one step). steps: how many (default 1).',
      {'steps': {'type': 'integer'}}, edit=True)
def project_undo(ctx, a):
    done = 0
    for _ in range(max(1, a.get('steps', 1))):
        if not ctx.project.can_undo:break
        ctx.project.undo();done += 1
    ctx.changed(f'undo x{done}')
    return {'undone': done, **project_state(ctx.project)}


@tool('project_redo', 'Redo edits that were undone. steps: how many (default 1).', {'steps': {'type': 'integer'}}, edit=True)
def project_redo(ctx, a):
    done = 0
    for _ in range(max(1, a.get('steps', 1))):
        if not ctx.project.can_redo:break
        ctx.project.redo();done += 1
    ctx.changed(f'redo x{done}')
    return {'redone': done, **project_state(ctx.project)}


@tool('project_changes', 'What the project changes: every modified asset and every file it adds (new chapters, new '
      'cards, new scenes), plus the modpack settings.')
def project_changes(ctx, a):
    project = ctx.need_project()
    assets = project.report['assets']
    rows = []
    for key in sorted(project.edits, key=int):
        asset = assets[int(key)]
        rows.append({'id': asset['id'], 'name': asset['name'], 'kind': asset['kind'], 'category': asset.get('category', 'Files'),
                     **({'added_by_project': True} if asset['locator'][0].get('new') else {})})
    return {**project_state(project), 'metadata': project.state['metadata'], 'changes': rows}


@tool('project_restore_asset', 'Put one asset back to the disc\'s original (drops the project\'s edit of it; one Undo step).',
      {'asset_id': {'type': 'integer'}}, ['asset_id'], edit=True)
def project_restore_asset(ctx, a):
    asset = ctx.asset(a['asset_id'])
    if asset['locator'][0].get('new'):
        raise ToolError('This file was added by the project: remove it with project_undo (or the wizard that made it)')
    if not ctx.project.asset_modified(a['asset_id']):
        return {'restored': False, 'note': 'The project does not change this asset'}
    if str(a['asset_id']) in ctx.project.edits and asset['depth'] == 0 and asset['kind'] not in ('GVM texture bank', 'Card text'):
        changes = dict(ctx.project.edits);changes.pop(str(a['asset_id']));ctx.project.change(changes)
    else:
        ctx.project.revert(a['asset_id'])
    ctx.changed(f'{asset["name"]} restored')
    return {'restored': True, **project_state(ctx.project)}


@tool('project_set_metadata', 'Set the modpack\'s settings: name, author, version (a number such as 1.0), website (shown in '
      'Caelum\'s mod list), auto_version (Auto-increment version: each Build Modpack adds 0.1).',
      {'name': {'type': 'string'}, 'author': {'type': 'string'}, 'version': {'type': 'string', 'description': 'a number, e.g. 1.0 (no letters)'},
       'website': {'type': 'string'}, 'auto_version': {'type': 'boolean'}}, edit=True)
def project_set_metadata(ctx, a):
    from .project import Project
    meta = dict(ctx.project.state['metadata'])
    if a.get('version') is not None and a['version'].strip() != meta.get('version'):
        meta['version_edited'] = True   # set by hand: the next build uses it as given
    meta.update({k: v.strip() if k == 'version' else v for k, v in a.items() if v is not None})
    Project.metadata(meta['name'], meta['author'], meta['version'], meta['region'], meta.get('website', ''),
                     meta.get('pack_region', ''), meta.get('server_keys', ''))
    ctx.project.state['metadata'] = meta
    ctx.changed('modpack settings changed')
    return {'metadata': meta, **project_state(ctx.project)}


@tool('project_build', 'Build the modpack: a ZIP the user installs in Caelum (Mods page) to play the mod. The project '
      'must be saved first. An existing ZIP (an older build) is replaced only with overwrite: true. Can take a minute.',
      {'zip_path': {'type': 'string', 'description': 'Full path of the ZIP to write'},
       'overwrite': {'type': 'boolean', 'description': 'Replace an existing ZIP of that name (default false)'}},
      ['zip_path'], edit=True, files=True, worker=True)
def project_build(ctx, a):
    project = ctx.project
    target = ctx.out_path(a['zip_path'], a.get('overwrite', False))
    if target.suffix.lower() != '.zip':
        raise ToolError('The modpack is a .zip file')
    manifest = project.build(target, progress=lambda fraction, message: ctx.host.status(f'MCP build: {message}'))
    ctx.host.status(f'MCP: modpack built: {target}')
    return {'zip': str(target), 'size': target.stat().st_size, 'files_in_pack': len(manifest) if isinstance(manifest, list) else None,
            'install': 'In Caelum: launcher > Mods > install this ZIP, then turn the mod on.'}


@tool('project_build_changed_files', 'Episode I&II projects: write the changed files into a NEW folder '
      '<project>_changed_files inside parent_folder: files/ (every changed disc file in disc layout, every copy of an '
      'edited file the game may read), Load/Textures/<disc ID>/ (a Dolphin texture pack for texture edits) and '
      'changed_files.txt (path, size, SHA-256, stock SHA-256). The project must be saved first. Can take a minute.',
      {'parent_folder': {'type': 'string', 'description': 'Folder in which the new changed-files folder is made'}},
      ['parent_folder'], edit=True, files=True, worker=True)
def project_build_changed_files(ctx, a):
    from . import changed_files
    project = ctx.project
    parent = Path(str(a['parent_folder'])).expanduser()
    if not parent.is_absolute():
        raise ToolError(f'Give a full (absolute) path, not "{a["parent_folder"]}"')
    # the new folder itself goes through the usual output checks (export root, not the project / disc, new)
    target = ctx.out_path(changed_files.output_folder(parent.resolve(), project.state['metadata'].get('name') or project.root.name))
    result = changed_files.build(project, target, progress=lambda fraction, message: ctx.host.status(f'MCP build: {message}'))
    ctx.host.status(f'MCP: changed files written: {target}')
    return {'folder': result['folder'], 'files': sorted(result['files']), 'textures': sorted(result['textures']),
            'notes': result['notes'], 'manifest': str(Path(result['folder']) / changed_files.TEXT_NAME)}


# =====================================================================================================================
# Cards
# =====================================================================================================================

STAT_MODES = {0: 'none', 1: 'absolute', 2: 'bonus', 3: 'negative', 4: 'special'}
CARD_LANGUAGES = ('E', 'F', 'G', 'J', 'S')


class CardData:
    """The card table and texts as the project has them (the disc's without a project)."""
    def __init__(self, ctx):
        from . import cards, new_cards
        from .catalog import resolve
        self.ctx = ctx
        report, project = ctx.need_report(), ctx.project
        self.asset = new_cards.table_asset(report)
        self.table = project.card_bytes(self.asset['id']) if project is not None else resolve(report, self.asset['id'])
        self.records = {int.from_bytes(r[:4], 'big'): r for r in cards.records(self.table)}
        self.new = {}
        if project is not None:
            stock = new_cards.stock_table(project)
            for card in new_cards.load(project):
                self.new[card['id']] = card
                self.records[card['id']] = new_cards.make_record(stock, card)
        self.texts = {}

    def record(self, card):
        if type(card) is not int or card not in self.records:
            raise ToolError(f'Unknown card {card!r}: card ids come from card_list')
        return self.records[card]

    def text_asset(self, lang):
        from . import card_text, new_cards
        lang = lang.upper()
        if lang not in CARD_LANGUAGES:
            raise ToolError('Card text languages: E (English), F (French), G (German), J (Japanese), S (Spanish)')
        asset = next((x for x in new_cards.text_assets(self.ctx.report) if card_text.language(x) == lang), None)
        if asset is None:raise ToolError(f'This disc has no card text for language {lang}')
        return asset

    def text(self, lang):
        """[(id, header, pages)] of a language's TextCard file."""
        from . import card_text
        from .catalog import resolve
        lang = lang.upper()
        if lang not in self.texts:
            asset = self.text_asset(lang)
            raw = self.ctx.project.text_bytes(asset['id']) if self.ctx.project is not None else resolve(self.ctx.report, asset['id'])
            self.texts[lang] = (raw, {r[0]: r[2] for r in card_text.records(raw)})
        return self.texts[lang]

    def pages(self, card, lang):
        """The card's text pages in the editor's display form."""
        from . import card_text, new_cards
        lang = lang.upper()
        raw, by_id = self.text(lang)
        if card in self.new:
            new = self.new[card]
            written = new.get('text', {}).get(lang)
            return list(written) if written is not None else new_cards.default_pages(
                raw, lang, new['base'], new.get('name_jp' if lang == 'J' else 'name_en') or new.get('name_en', ''),
                new, new_cards.stock_table(self.ctx.project))
        out = []
        for page in by_id.get(card, []):
            try:out.append(card_text.display(page, lang))
            except FormatError:out.append(page.decode(card_text.encoding(lang), 'replace'))
        return out


def _stat(packed):
    mode, value = divmod(packed, 1000)
    return {'mode': STAT_MODES.get(mode, mode), 'value': 'variable' if value == 999 else value} if mode else {'mode': 'none'}


def _pack_stat(key, given):
    """A stat argument as the table's packed number: an integer is an absolute value; {"mode", "value"} names the mode."""
    if key == 'cost':
        if type(given) is not int:raise ToolError('cost is a number 0-7')
        return given
    if type(given) is int:
        if key == 'mv':return 1000 + given if given else 0
        return 1000 + given
    if isinstance(given, dict):
        modes = {v: k for k, v in STAT_MODES.items()}
        mode = given.get('mode', 'absolute')
        if mode not in modes:raise ToolError(f'{key}: mode is one of {", ".join(modes)}')
        if modes[mode] == 0:return 0
        value = given.get('value')
        value = 999 if value == 'variable' else value
        if type(value) is not int:raise ToolError(f'{key}: value is a number 0-127 or "variable"')
        return modes[mode] * 1000 + value
    raise ToolError(f'{key}: give a number, or {{"mode": "absolute|bonus|negative|special|none", "value": 0-127 or "variable"}}')


def card_value(data, card, lang='E', full=True):
    from . import cards, card_abilities, card_art, card_text, new_cards
    record = data.record(card)
    names = cards.names(record)
    out = {'id': card, 'name': cards.name(record), 'type': cards.TYPES[record[0x44]] if record[0x44] < len(cards.TYPES) else str(record[0x44])}
    if card in data.new:
        out['new_card'] = True;out['base_card'] = data.new[card]['base']
        left_out = data.new[card].get(new_cards.DROPPED)
        if left_out:out['base_abilities_left_out'] = [i + 1 for i in left_out]
    if not full:
        out['cost'] = cards.values(record)['cost']
        return out
    values = cards.values(record)
    out.update(names=names, cost=values['cost'], hp=_stat(values['hp']), ap=_stat(values['ap']), tp=_stat(values['tp']),
               mv=_stat(values['mv']), rarity=record[new_cards.RARITY_AT])
    if record[0x44] == 2:
        out['usable_by'] = {'code': cards.usable(record), 'meaning': cards.class_limit_text(cards.usable(record), {i: cards.name(r) for i, r in data.records.items()})}
    pages = data.pages(card, lang)
    raw_pages = [card_text.encode_display(p, lang.upper()) for p in pages] if card in data.new else data.text(lang)[1].get(card, [])
    slot_names = card_abilities.slot_names(record, raw_pages[0] if raw_pages else None, lang.upper())
    descriptions = card_abilities.ability_descriptions(raw_pages, lang.upper()) if raw_pages else {}
    abilities = []
    for index, slot in enumerate(cards.effect_slots(record)):
        if not cards.active_effect(slot):continue
        magnitude = cards.magnitude(slot)
        row = {'slot': index + 1, 'effect_number': slot[1], 'magnitude': magnitude}
        if index in slot_names:
            row['name'] = slot_names[index]
            if descriptions.get(slot_names[index]):row['description'] = descriptions[slot_names[index]]
        if magnitude and not re.fullmatch(r'-?\d+', magnitude):
            row['magnitude_means'] = card_abilities.explain_magnitude(magnitude)
        abilities.append(row)
    out['abilities'] = abilities
    out['text_language'] = lang.upper();out['text_pages'] = pages
    report, project = data.ctx.report, data.ctx.project
    try:
        versions = card_art.versions(report, card)
        out['art'] = {'versions': [card_art.LABEL[v] for v in versions],
                      'largest_shown_size': list(card_art.PICTURE[versions[0]]) if versions else None,
                      'edited_versions': [card_art.LABEL[v] for v in card_art.edited_versions(project, card)] if project is not None else []}
    except Exception:
        pass
    try:   # a Story Character card (one of the 24, or a new one of the project): its deck editor artwork and model
        from . import story_chars
        new_story = story_chars.is_new_story(project, card)
        if card in card_art.SC_LARGE or new_story:
            info = {'strip_icon_edited': bool(story_chars.strip_edited(project, card)),
                    'deck_image': ('own' if story_chars.deck_edited(project, card) else
                                   'made from the card picture' if story_chars.deck_from_card(project, card) is not None else
                                   'the base character\'s') if new_story else 'the game\'s',
                    'custom_model': (story_chars.load(project).get(card) or {}).get('bml')}
            if new_story:
                info['auto_unlock'] = bool(data.new[card]['story'].get('unlock', True))
                look = data.new[card]['story'].get('appearance')
                info['appearance_of'] = look['name'] if look else 'the base character'

                info['large_portrait_set'] = card_art.new_story_large_image(project, card) is not None
            else:
                info['large_portrait_edited'] = card_art.LARGE in card_art.edited_versions(project, card)
            out['story_character'] = info
    except Exception:
        pass
    return out


@tool('card_list', 'The cards of the game (and the project\'s new cards): id, name, type, cost. Filter by words of the '
      'name or by type (Hunter SC, Arkz SC, Item, Creature, Action, Assist).',
      {'search': {'type': 'string'}, 'type': {'type': 'string'}, 'new_only': {'type': 'boolean', 'description': 'Only the project\'s new cards'}, **PAGING})
def card_list(ctx, a):
    data = CardData(ctx)
    words = [w.lower() for w in a.get('search', '').split()]
    rows = []
    for card in sorted(data.records):
        if a.get('new_only') and card not in data.new:continue
        row = card_value(data, card, full=False)
        if a.get('type') and row['type'].lower() != a['type'].lower():continue
        if words and not all(w in row['name'].lower() for w in words):continue
        rows.append(row)
    return page(rows, a)


@tool('card_get', 'One card in full: names (English, Japanese, short), type, cost, HP / AP / TP / movement with their '
      'modes, rarity, who may use it (item cards), its abilities (slot, name, description, strength and what the '
      'strength formula means), its text pages in one language, and its artwork versions.',
      {'card_id': {'type': 'integer'}, 'language': {'type': 'string', 'description': 'Text language: E (default), F, G, J or S'}}, ['card_id'])
def card_get(ctx, a):
    return card_value(CardData(ctx), a['card_id'], a.get('language', 'E'))


STAT_SCHEMA = {'description': 'A number (absolute value 0-127), or {"mode": "absolute|bonus|negative|special|none", "value": 0-127 or "variable"}'}
DROP_SCHEMA = {'type': 'array', 'items': {'type': 'integer'},
               'description': 'New cards: ability slots (1-3) of the BASE card to leave out; the kept abilities move up to fill the slots'}


def _drop_positions(slots):
    if any(type(s) is not int or not 1 <= s <= 3 for s in slots) or len(set(slots)) != len(slots):
        raise ToolError('drop_abilities lists ability slots 1-3 of the base card, each once')
    return sorted(s - 1 for s in slots)


@tool('card_set', 'Change a card\'s stats and names (one Undo step): cost 0-7; hp, ap, tp (0-127 or "variable", with a '
      'mode); mv movement 0-9; name_en (19 characters), short_en (7), name_jp, short_jp; usable_by (item cards: class '
      'limit code, see guide("cards")); rarity (new cards only, 1-11); drop_abilities (new cards only: the base card\'s '
      'ability slots 1-3 to leave out, [] keeps all). Works for stock cards and the project\'s new cards. The card\'s '
      'rules text is separate: card_set_text.',
      {'card_id': {'type': 'integer'}, 'cost': {'type': 'integer'}, 'hp': STAT_SCHEMA, 'ap': STAT_SCHEMA, 'tp': STAT_SCHEMA,
       'mv': {'description': 'Movement 0-9 (0 = not applicable)'}, 'name_en': {'type': 'string'}, 'short_en': {'type': 'string'},
       'name_jp': {'type': 'string'}, 'short_jp': {'type': 'string'}, 'usable_by': {'type': 'integer'}, 'rarity': {'type': 'integer'},
       'drop_abilities': DROP_SCHEMA},
      ['card_id'], edit=True)
def card_set(ctx, a):
    from . import new_cards
    data = CardData(ctx)
    card = a['card_id'];data.record(card)
    changes = {}
    for key in ('cost', 'hp', 'ap', 'tp', 'mv'):
        if a.get(key) is not None:changes[key] = _pack_stat(key, a[key])
    if a.get('usable_by') is not None:changes['usable'] = a['usable_by']
    names = {key: a[key] for key in ('name_en', 'short_en', 'name_jp', 'short_jp') if a.get(key) is not None}
    if not changes and not names and a.get('rarity') is None and a.get('drop_abilities') is None:
        raise ToolError('Nothing to change: give at least one field')
    if card in data.new:
        new = dict(data.new[card]);new['stats'] = {**new.get('stats', {}), **changes};new.update(names)
        if a.get('rarity') is not None:new['rarity'] = a['rarity']
        if a.get('drop_abilities') is not None:
            positions = _drop_positions(a['drop_abilities'])
            if positions:new[new_cards.DROPPED] = positions
            else:new.pop(new_cards.DROPPED, None)
            effects = {k: v for k, v in (new.get('effects') or {}).items() if int(k) not in positions}
            if effects:new['effects'] = effects
            else:new.pop('effects', None)
        new_cards.add(ctx.project, new)
    else:
        if a.get('rarity') is not None or a.get('drop_abilities') is not None:
            raise ToolError('Rarity and drop_abilities can be set for the project\'s new cards only')
        ctx.project.edit_card(data.asset['id'], card, {**changes, **names})
    ctx.changed(f'card {card} changed')
    return card_value(CardData(ctx), card)


@tool('card_restore', 'Put a stock card back to the disc\'s values (stats, names, abilities; one Undo step). Its text and '
      'artwork have their own restore tools.', {'card_id': {'type': 'integer'}}, ['card_id'], edit=True)
def card_restore(ctx, a):
    data = CardData(ctx)
    if a['card_id'] in data.new:
        raise ToolError('A new card has no disc values: change it with card_set, or remove it with card_remove_new')
    data.record(a['card_id'])
    ctx.project.restore_card(data.asset['id'], a['card_id'])
    ctx.changed(f'card {a["card_id"]} restored')
    return card_value(CardData(ctx), a['card_id'])


@tool('card_ability_catalog', 'The abilities that exist on stock cards: each can replace an ability slot of another card '
      '(card_set_ability). Rows: the card and slot that carry it (the "template"), its name and description from that '
      'card\'s text, its strength formula. Search by words of the ability or card name. glossary: true also explains '
      'the names used in strength formulas (rdm, hp, ...).',
      {'search': {'type': 'string'}, 'glossary': {'type': 'boolean'}, **PAGING})
def card_ability_catalog(ctx, a):
    from . import cards, card_abilities
    data = CardData(ctx)
    words = [w.lower() for w in a.get('search', '').split()]
    _, pages = data.text('E')
    rows = []
    for card, slot_index, card_name, slot in cards.effect_templates(data.table):
        raw = pages.get(card) or []
        names = card_abilities.slot_names(data.records[card], raw[0] if raw else None)
        name = names.get(slot_index, '')
        text = f'{name} {card_name}'.lower()
        if words and not all(w in text for w in words):continue
        row = {'template_card': card, 'template_slot': slot_index + 1, 'card_name': card_name, 'ability': name or f'effect {slot[1]}',
               'effect_number': slot[1], 'magnitude': cards.magnitude(slot)}
        description = card_abilities.ability_descriptions(raw).get(name) if raw and name else None
        if description:row['description'] = description
        rows.append(row)
    out = page(rows, a)
    if a.get('glossary'):out['glossary'] = card_abilities.glossary()
    return out


@tool('card_set_ability', 'Change one ability slot of a card (one Undo step): replace it with an ability that exists on a '
      'stock card (template_card + template_slot from card_ability_catalog) and/or set its strength to a number from '
      '-127 to 127. Only slots that already hold an ability can change (card_get lists them); the card\'s text is not '
      'updated (card_set_text).',
      {'card_id': {'type': 'integer'}, 'slot': {'type': 'integer', 'description': 'Ability slot 1-3'},
       'template_card': {'type': 'integer'}, 'template_slot': {'type': 'integer', 'description': '1-3'},
       'magnitude': {'type': 'integer', 'description': 'New strength -127..127 (omit to keep the ability\'s own formula)'}},
      ['card_id', 'slot'], edit=True)
def card_set_ability(ctx, a):
    from . import new_cards
    data = CardData(ctx)
    card = a['card_id'];data.record(card)
    template = None
    if a.get('template_card') is not None:
        template = (a['template_card'], a.get('template_slot', 1) - 1)
    expression = str(a['magnitude']) if a.get('magnitude') is not None else None
    if template is None and expression is None:
        raise ToolError('Give template_card (+ template_slot) and/or magnitude')
    if card in data.new:
        new_cards.edit_effect(ctx.project, card, a['slot'] - 1, template=template, expression=expression)
    else:
        ctx.project.edit_card_effect(data.asset['id'], card, a['slot'] - 1, template=template, expression=expression)
    ctx.changed(f'card {card} ability {a["slot"]} changed')
    out = card_value(CardData(ctx), card)
    out['note'] = ('Ability names and descriptions are read from the card\'s text, which this did not change: update the '
                   'text pages (card_set_text) so the card describes its new ability.')
    return out


@tool('card_restore_ability', 'Put one ability slot back (a stock card: the disc\'s; a new card: its base card\'s).',
      {'card_id': {'type': 'integer'}, 'slot': {'type': 'integer'}}, ['card_id', 'slot'], edit=True)
def card_restore_ability(ctx, a):
    from . import new_cards
    data = CardData(ctx)
    card = a['card_id'];data.record(card)
    if card in data.new:new_cards.restore_effect(ctx.project, card, a['slot'] - 1)
    else:ctx.project.restore_card_effect(data.asset['id'], card, a['slot'] - 1)
    ctx.changed(f'card {card} ability {a["slot"]} restored')
    return card_value(CardData(ctx), card)


@tool('card_set_text', 'Change one page of a card\'s text in one language (one Undo step). Page 1 is the card face '
      '(name, a "-----" line, abilities); later pages describe abilities. STOCK CARDS keep each page\'s shape: the same '
      'control codes (written \\t..., see card_get) and line breaks in the same order, and each piece of text between '
      'them no longer than the original piece (shorter is fine); only characters the game\'s font has. NEW CARDS: pages '
      'replaces all pages of that language freely; a line holds at most 16 characters (Japanese: 9 full-width).',
      {'card_id': {'type': 'integer'}, 'language': {'type': 'string', 'description': 'E, F, G, J or S'},
       'page': {'type': 'integer', 'description': 'Page number from 1 (stock cards)'}, 'text': {'type': 'string'},
       'pages': {'type': 'array', 'items': {'type': 'string'}, 'description': 'New cards: every page of this language'}},
      ['card_id', 'language'], edit=True)
def card_set_text(ctx, a):
    from . import new_cards
    data = CardData(ctx)
    card = a['card_id'];data.record(card)
    lang = a['language'].upper()
    asset = data.text_asset(lang)
    if card in data.new:
        pages = a.get('pages')
        if pages is None:
            if a.get('text') is None or a.get('page') is None:raise ToolError('Give pages (all pages), or page + text')
            pages = data.pages(card, lang)
            if not 1 <= a['page'] <= len(pages):raise ToolError(f'This card has pages 1-{len(pages)}')
            pages[a['page'] - 1] = a['text']
        new = dict(data.new[card]);new['text'] = {**new.get('text', {}), lang: list(pages)}
        new_cards.add(ctx.project, new)
    else:
        if a.get('text') is None or a.get('page') is None:raise ToolError('Give page and text')
        ctx.project.edit_card_text(asset['id'], card, a['page'] - 1, a['text'])
    ctx.changed(f'card {card} text changed')
    return {'card_id': card, 'language': lang, 'text_pages': CardData(ctx).pages(card, lang)}


@tool('card_restore_text', 'Put a stock card\'s text back to the disc\'s in one language (one Undo step).',
      {'card_id': {'type': 'integer'}, 'language': {'type': 'string'}}, ['card_id', 'language'], edit=True)
def card_restore_text(ctx, a):
    data = CardData(ctx)
    if a['card_id'] in data.new:
        raise ToolError('A new card\'s text is set with card_set_text')
    asset = data.text_asset(a['language'])
    ctx.project.restore_card_text(asset['id'], a['card_id'])
    ctx.changed(f'card {a["card_id"]} text restored')
    return {'card_id': a['card_id'], 'text_pages': CardData(ctx).pages(a['card_id'], a['language'])}


@tool('card_set_art', 'Give a card new artwork from a PNG (one Undo step). Best size: the card\'s largest shown size '
      '(card_get art.largest_shown_size: 512x400 big art, or 184x145 for Story Characters), or 2x of it for sharper '
      'art; every smaller version is made from it. Other sizes are stretched to fit. version limits it to one of '
      '"big art", "full art", "thumbnail". A Story Character card (one of the 24, or a new one) has two more pictures, '
      'both of the deck editor\'s character select screen, chosen with artwork: "large portrait" (the full-body picture, '
      '512x512 with a transparent background) and "strip icon" (the face strip of its list row, 190x64). Any size is '
      'fitted; neither is made from the card picture. A NEW Story Character also has "deck image" (the face on the '
      'tiles of its decks in the deck list, 131x93); without one it is made from the top of its card picture.',
      {'card_id': {'type': 'integer'}, 'png_path': {'type': 'string'}, 'version': {'type': 'string', 'enum': ['big art', 'full art', 'thumbnail']},
       'artwork': {'type': 'string', 'enum': ['card', 'large portrait', 'strip icon', 'deck image'], 'description': 'Default "card": the picture on the card'}},
      ['card_id', 'png_path'], edit=True)
def card_set_art(ctx, a):
    from PIL import Image
    from . import card_art
    data = CardData(ctx);data.record(a['card_id'])
    picture = Image.open(ctx.in_file(a['png_path'])).convert('RGBA')
    report, project = ctx.report, ctx.project
    if a.get('artwork', 'card') != 'card':
        from . import story_chars
        card = a['card_id'];new_story = story_chars.is_new_story(project, card)
        if card not in card_art.SC_LARGE and not new_story:
            raise ToolError(f'Card {card} is not a Story Character card: only those have a {a["artwork"]}')
        if a['artwork'] == 'strip icon':
            changed = story_chars.strip_apply(project, card, picture)
        elif a['artwork'] == 'deck image':
            try:
                changed = story_chars.deck_apply(project, card, picture)
            except FormatError as error:
                raise ToolError(str(error))
        else:
            card_art.apply(project, card_art.new_story_large(card, picture) if new_story else
                           card_art.plan(report, project, card, picture, [card_art.LARGE]))
            changed = True
        if changed:ctx.changed(f'card {card} {a["artwork"]} replaced')
        return {'card_id': card, 'artwork': a['artwork'], 'picture_size': list(picture.size), 'changed': bool(changed)}
    available = card_art.versions(report, a['card_id'])
    if a.get('version'):
        versions = [v for v in card_art.VERSIONS if card_art.LABEL[v] == a['version']]
    else:
        versions = card_art.versions_for(picture.size, available)
        if versions and any(v not in available for v in versions):
            versions = None   # the size of a version this card lacks (big art on a card without one): fit every version
    pngs = card_art.plan(report, project, a['card_id'], picture, list(versions) if versions else None)
    card_art.apply(project, pngs)
    ctx.changed(f'card {a["card_id"]} artwork replaced')
    return {'card_id': a['card_id'], 'picture_size': list(picture.size),
            'edited_versions': [card_art.LABEL[v] for v in card_art.edited_versions(project, a['card_id'])]}


@tool('card_restore_art', 'Put every version of a card\'s artwork back to the disc\'s (one Undo step; a Story Character\'s '
      'large portrait too, and its strip icon and deck image as further steps).',
      {'card_id': {'type': 'integer'}}, ['card_id'], edit=True)
def card_restore_art(ctx, a):
    from . import card_art
    restored = card_art.restore(ctx.project, a['card_id'])
    from . import story_chars
    strip = story_chars.strip_restore(ctx.project, a['card_id'])   # a Story Character's Strip Icon (its own Undo step)
    deck = story_chars.deck_restore(ctx.project, a['card_id'])     # ... and a new one's Deck Image
    ctx.changed(f'card {a["card_id"]} artwork restored')
    return {'restored': bool(restored or strip or deck)}


@tool('card_export_art', 'Save a card\'s artwork as PNGs, as the project has it, cropped to the part the game shows: '
      '<name>.png (full art 184x145), <name>_thumb.png (58x43) and <name>_big.png (512x400) when the card has one. A '
      'Story Character card also writes <name>_large.png (its large portrait), <name>_strip.png (its strip icon) and '
      '<name>_deck.png (its deck image, 131x93).',
      {'card_id': {'type': 'integer'}, 'folder': {'type': 'string'}, 'overwrite': {'type': 'boolean'}}, ['card_id', 'folder'], files=True, worker=True)
def card_export_art(ctx, a):
    from . import batch_export, card_art
    data = CardData(ctx)
    record = data.record(a['card_id'])
    from . import cards
    folder = ctx.out_folder(a['folder'])
    stem = batch_export.safe_name(batch_export._card_name(cards.name(record), a['card_id']))
    written = []
    for version, suffix in ((card_art.FULL, ''), (card_art.THUMB, '_thumb'), (card_art.BIG, '_big')):
        if not card_art.has_version(ctx.report, a['card_id'], version):continue
        picture, _, _ = card_art.current_image(ctx.report, ctx.project, a['card_id'], version)
        picture = card_art.cropped(picture, version)
        path = folder / (stem + suffix + '.png')
        if path.exists() and not a.get('overwrite'):raise ToolError(f'{path} already exists (pass overwrite: true to replace it)')
        picture.save(path);written.append({'file': str(path), 'size': list(picture.size)})
    from . import story_chars
    card = a['card_id'];new_story = story_chars.is_new_story(ctx.project, card)
    if card in card_art.SC_LARGE or new_story:
        large = card_art.new_story_large_image(ctx.project, card) if new_story else \
            card_art.current_image(ctx.report, ctx.project, card, card_art.LARGE)[0]
        for picture, suffix in ((large, '_large'), (story_chars.strip_image(ctx.report, ctx.project, card), '_strip'),
                                (story_chars.deck_image(ctx.report, ctx.project, card), '_deck')):
            if picture is None:continue   # (a new Story Character without a large portrait)
            path = folder / (stem + suffix + '.png')
            if path.exists() and not a.get('overwrite'):raise ToolError(f'{path} already exists (pass overwrite: true to replace it)')
            picture.save(path);written.append({'file': str(path), 'size': list(picture.size)})
    return {'written': written}


@tool('card_new_options', 'What a new card can be: the free card numbers, and (with search) the stock cards it can start '
      'from. A new card copies a stock item, creature, action or assist card: it plays like it (same effects, range, '
      '3D model) with its own number, names, stats, rarity, text and artwork. A new card that starts from one of the 24 '
      'Story Character cards (type "Story Character (Hunters)" / "Story Character (Arkz)") is a new Story Character: '
      'Caelum gives it its own row in the deck editor\'s character list.',
      {'search': {'type': 'string', 'description': 'Words of the base card\'s name'},
       'type': {'type': 'string', 'description': 'Item, Creature, Action, Assist, or "Story Character" (both sides) / its full type'}, **PAGING})
def card_new_options(ctx, a):
    from . import new_cards
    project = ctx.need_project()
    words = [w.lower() for w in a.get('search', '').split()]
    wanted = a.get('type', '').lower()
    bases = [{'id': i, 'name': name, 'type': kind} for i, name, kind in new_cards.base_cards(project) + new_cards.story_bases(project)
             if (not wanted or kind.lower() == wanted or (wanted == 'story character' and kind.lower().startswith(wanted)))
             and all(w in name.lower() for w in words)]
    return {'free_card_numbers': new_cards.free_ids(project), 'new_cards_in_project': [c['id'] for c in new_cards.load(project)],
            'base_cards': page(bases, a)}


@tool('card_new', 'Add a new card to the project (one Undo step): a copy of stock card base_card with its own number '
      '(card_new_options; omit for the first free one), names, stats and rarity. Its text starts as the base card\'s '
      'with the new name; its abilities are the base card\'s (card_set_ability), less the ones drop_abilities leaves out '
      '(its text then starts without them too). art_png gives it its own picture. Offline content; needs Caelum, not '
      'the original game. With a Story Character base_card the card is a new Story Character: auto_unlock (default '
      'true) has Caelum give the player one copy when the deck editor\'s character list opens (no stock quest rewards '
      'a new card; pass false when a quest of the pack gives it); large_portrait_png, strip_icon_png and deck_image_png '
      'are its deck editor pictures (else a placeholder, the base character\'s strip and a deck image made from the '
      'card picture); story_character_set_model gives it '
      'a model of its own.',
      {'base_card': {'type': 'integer'}, 'card_id': {'type': 'integer'}, 'name_en': {'type': 'string', 'description': 'At most 19 characters'},
       'short_en': {'type': 'string', 'description': 'At most 7 characters (default: the start of the name)'},
       'name_jp': {'type': 'string'}, 'short_jp': {'type': 'string'}, 'cost': {'type': 'integer'}, 'hp': STAT_SCHEMA, 'ap': STAT_SCHEMA,
       'tp': STAT_SCHEMA, 'mv': {'description': 'Movement 0-9'}, 'rarity': {'type': 'integer', 'description': '1-11 (default: the base card\'s)'},
       'drop_abilities': DROP_SCHEMA,
       'art_png': {'type': 'string', 'description': 'Full path of a picture (fitted to the card\'s art versions; 184x145 or 2x / 4x of it is exact)'},
       'auto_unlock': {'type': 'boolean', 'description': 'New Story Character only (default true)'},
       'large_portrait_png': {'type': 'string', 'description': 'New Story Character only: full path of its large portrait (512x512, transparent background)'},
       'strip_icon_png': {'type': 'string', 'description': 'New Story Character only: full path of its strip icon (190x64)'},
       'deck_image_png': {'type': 'string', 'description': 'New Story Character only: full path of its deck image (131x93: the face on its decks\' tiles)'},
       'appearance_of': {'type': 'string', 'description': 'New Story Character only: a named character id from character_list ("npc<N>") '
                         'whose appearance record it takes (class, so battle motions and voice; parts, colours, proportions) instead of its base character\'s'}},
      ['base_card', 'name_en'], edit=True)
def card_new(ctx, a):
    from . import new_cards
    project = ctx.project
    free = new_cards.free_ids(project)
    card_id = a.get('card_id', free[0] if free else None)
    if card_id is None:raise ToolError('No free card number is left')
    card = {'id': card_id, 'base': a['base_card'], 'name_en': a['name_en'], 'stats': {}}
    for key in ('short_en', 'name_jp', 'short_jp', 'rarity'):
        if a.get(key) is not None:card[key] = a[key]
    for key in ('cost', 'hp', 'ap', 'tp', 'mv'):
        if a.get(key) is not None:card['stats'][key] = _pack_stat(key, a[key])
    if a.get('drop_abilities'):card[new_cards.DROPPED] = _drop_positions(a['drop_abilities'])
    story = a['base_card'] in {i for i, _, _ in new_cards.story_bases(project)}
    if story:
        card['story'] = {'unlock': bool(a.get('auto_unlock', True))}
        if a.get('appearance_of'):card['story']['appearance'] = _appearance_of(ctx, a['appearance_of'])
    elif any(a.get(k) is not None for k in ('auto_unlock', 'large_portrait_png', 'strip_icon_png', 'deck_image_png', 'appearance_of')):
        raise ToolError('auto_unlock, large_portrait_png, strip_icon_png, deck_image_png and appearance_of are for a new Story Character: base_card '
                        'must be one of the 24 Story Character cards (card_new_options type "Story Character")')
    picture = None
    if a.get('art_png'):
        from PIL import Image
        picture = Image.open(ctx.in_file(a['art_png'])).convert('RGBA')
    extra = {}
    for key in ('large_portrait_png', 'strip_icon_png', 'deck_image_png'):
        if a.get(key):
            from PIL import Image
            extra[key] = Image.open(ctx.in_file(a[key])).convert('RGBA')
    new_cards.add(project, card)
    story_art = {}
    for key, picture2 in extra.items():
        from . import card_art, story_chars
        try:
            if key == 'strip_icon_png':story_chars.strip_apply(project, card_id, picture2)
            elif key == 'deck_image_png':story_chars.deck_apply(project, card_id, picture2)
            else:card_art.apply(project, card_art.new_story_large(card_id, picture2))
            story_art[key] = 'set (its own Undo step)'
        except Exception as error:
            story_art[key] = f'not set: {error}'
    art = None
    if picture is not None:
        from . import card_art
        try:
            card_art.apply(project, card_art.plan(ctx.report, project, card_id, picture))
            art = 'set (a second Undo step)'
        except Exception as error:
            art = f'not set: {error}'
    ctx.changed(f'new card {card_id} {a["name_en"]}')
    out = card_value(CardData(ctx), card_id)
    if art:out['artwork'] = art
    if story_art:out['story_artwork'] = story_art
    return out


@tool('card_set_auto_unlock', 'Turn "Auto-unlock new character" of one of the project\'s NEW Story Character cards on or off '
      '(one Undo step). On: Caelum gives the player one copy of the card when the deck editor\'s character list opens, so '
      'the character can be chosen for a deck. Off: a quest of the pack has to give the card.',
      {'card_id': {'type': 'integer'}, 'auto_unlock': {'type': 'boolean'}}, ['card_id', 'auto_unlock'], edit=True)
def card_set_auto_unlock(ctx, a):
    from . import new_cards
    card = next((c for c in new_cards.load(ctx.project) if c['id'] == a['card_id'] and new_cards.is_story(c)), None)
    if card is None:raise ToolError(f'Card {a["card_id"]} is not a new Story Character card of this project')
    if bool(card['story'].get('unlock', True)) != bool(a['auto_unlock']):
        new_cards.add(ctx.project, {**card, 'story': {**card['story'], 'unlock': bool(a['auto_unlock'])}})
        ctx.changed(f'card {a["card_id"]} auto-unlock {"on" if a["auto_unlock"] else "off"}')
    return {'card_id': a['card_id'], 'auto_unlock': bool(a['auto_unlock'])}


def _appearance_of(ctx, ident):
    from . import story_chars
    kind, _, entry = _character(ctx, ident)
    if kind != 'npc':raise ToolError('appearance_of takes a named character ("npc<N>" from character_list), not a field NPC')
    return story_chars.appearance_source(entry)


@tool('story_character_set_appearance', 'Choose whose appearance record a NEW Story Character card of the project uses (one '
      'Undo step): character = a named character id from character_list ("npc<N>"), or omit it for the base '
      'character\'s again. The record gives the class (so the battle motions and the voice), the body parts, colours '
      'and proportions; the card (type, stats, abilities) stays its base card\'s. A custom model made for the other '
      'look should be imported again (story_character_set_model builds on the chosen character).',
      {'card_id': {'type': 'integer'}, 'character': {'type': 'string'}}, ['card_id'], edit=True)
def story_character_set_appearance(ctx, a):
    from . import new_cards
    card = next((c for c in new_cards.load(ctx.project) if c['id'] == a['card_id'] and new_cards.is_story(c)), None)
    if card is None:raise ToolError(f'Card {a["card_id"]} is not a new Story Character card of this project')
    story = {k: v for k, v in card['story'].items() if k != 'appearance'}
    if a.get('character'):story['appearance'] = _appearance_of(ctx, a['character'])
    if story != card['story']:
        new_cards.add(ctx.project, {**card, 'story': story})
        ctx.changed(f'card {a["card_id"]} appearance set')
    return {'card_id': a['card_id'], 'appearance_of': story['appearance']['name'] if story.get('appearance') else 'the base character'}


@tool('story_character_set_model', 'Give a Story Character card ONE custom model for its whole body (the window\'s Import > '
      'Character glTF… with a Story Character selected, and the New Card wizard\'s Model page; one Undo step). card_id: '
      'one of the 24 Story Character cards (1-8, 272-287) or a new Story Character card of the project. The GLB is the '
      'character exported with character_export (a new card: its base character) and edited in Blender on the same '
      '64-bone skeleton; head, hair and cap geometry is folded onto the body. Nothing shared is written: the model is a '
      'new file of the pack, listed in caelum_story_chars.txt, and Caelum draws it for this card in battle. Returns the '
      'triangle and texture counts and notes. A refusal says why. Instead of a GLB, disc_model names one of the unused '
      'NPC models of the disc that fit the players\' skeleton (rico_body.bml, ...): it is drawn straight from the disc, '
      'nothing is copied into the pack; call without glb_path and disc_model to get the list.',
      {'card_id': {'type': 'integer'}, 'glb_path': {'type': 'string', 'description': 'Full path of the .glb file (binary glTF, as Blender exports it)'},
       'disc_model': {'type': 'string', 'description': 'An unused NPC model of the disc (e.g. rico_body.bml) instead of glb_path'},
       'dry_run': {'type': 'boolean', 'description': 'true: check the file and return what would change, without changing the project'}},
      ['card_id'], edit=True, worker=True)
def story_character_set_model(ctx, a):
    from . import new_cards, story_chars
    project, card = ctx.project, a['card_id']
    characters = host_catalog(ctx, 'characters')
    new = next((c for c in new_cards.load(project) if c['id'] == card and new_cards.is_story(c)), None)
    if new is None and card not in story_chars.VARIANT_OF_CARD:
        raise ToolError(f'Card {card} is not a Story Character card (the 24 stock ones or a new one of this project)')
    look = new['story'].get('appearance') if new else None
    if look:   # the chosen appearance: the model is built on that character's body
        entry = next((e for e in characters['records'] if (e.get('table'), e.get('index')) == (look['table'], look['index'])), None)
    else:
        entry = story_chars.entry_of_card(characters, new['base'] if new else card)
    if entry is None:raise ToolError('The character\'s appearance record was not found on this disc')
    if bool(a.get('glb_path')) == bool(a.get('disc_model')):
        names = [n for n, _ in story_chars.disc_models(ctx.report, characters)]
        raise ToolError('Give glb_path (a model of your own) or disc_model (an unused NPC model of the disc: ' + ', '.join(names) + ')')
    if a.get('disc_model'):
        plan = _review(story_chars.plan_disc, ctx.report, characters, entry, a['disc_model'], new_card=card if new else None)
    else:
        plan = _review(story_chars.plan, ctx.report, characters, entry, _model_file(ctx, a['glb_path']), new_card=card if new else None)
    out = {'card_id': card, 'character': entry['name'], 'model_file': plan['bml'], 'bytes': plan['bytes'], 'triangles': plan['triangles'],
           'stock_triangles': plan.get('stock_triangles'), 'textures': plan['textures'], 'notes': plan['notes'],
           'from_disc': bool(plan.get('disc')),
           'replaces_custom_model': (story_chars.load(project).get(card) or {}).get('bml')}
    return _apply(ctx, a, out, lambda: story_chars.apply(project, plan), f'story character card {card} model imported')


@tool('story_character_remove_model', 'Take a Story Character card\'s custom model out of the project (one Undo step): a '
      'stock character is drawn from its stock parts again, a new one looks like its base character.',
      {'card_id': {'type': 'integer'}}, ['card_id'], edit=True)
def story_character_remove_model(ctx, a):
    from . import story_chars
    removed = story_chars.remove_card(ctx.project, a['card_id'])
    if removed:ctx.changed(f'story character card {a["card_id"]} custom model removed')
    return {'card_id': a['card_id'], 'removed': bool(removed)}


@tool('card_remove_new', 'Remove one of the project\'s new cards (one Undo step; a new Story Character\'s pictures and model go '
      'with it).', {'card_id': {'type': 'integer'}}, ['card_id'], edit=True)
def card_remove_new(ctx, a):
    from . import new_cards
    new_cards.remove(ctx.project, a['card_id'])
    ctx.changed(f'new card {a["card_id"]} removed')
    return {'removed': a['card_id'], 'new_cards_in_project': [c['id'] for c in new_cards.load(ctx.project)]}


# =====================================================================================================================
# Quests: story chapters, scripts, dialogue, placements, flags
# =====================================================================================================================

SIDE_NAMES = {'hunters': 'hero', 'hero': 'hero', 'h': 'hero', 'arkz': 'dark', 'dark': 'dark', 'd': 'dark', 'a': 'dark'}
SIDE = {'type': 'string', 'description': 'hunters or arkz'}


def side_of(text):
    side = SIDE_NAMES.get(str(text).lower())
    if side is None:raise ToolError('side is "hunters" or "arkz"')
    return side


def chapter_of(ctx, side, number):
    from . import chapter_creator
    for chapter in chapter_creator.chapters(ctx.need_report(), ctx.project, side):
        if chapter['number'] == number:return chapter
    raise ToolError(f'{chapter_creator.SIDES[side]} has no chapter {number} (quest_list_chapters lists them)')


def battle_value(index, b):
    from . import chapter_descriptor as cd
    row = {'index': index, 'type': cd.TYPES.get(b['type'], b['type']), 'map': b['map'], 'opponent': cd.character(b['opponent']),
           'result': {0: 'NONE', 1: 'NEXT', 2: 'END', 3: 'CHAIN'}.get(b['result'], b['result']),
           'won_flag': None if b['flag'] == cd.NO_FLAG else b['flag']}
    if b['result'] == 3:row['chain_to_battle'] = b['chain']
    for key in cd.STRING_FIELDS:
        if b[key]:row[key] = b[key]
    if b['options']:row['options'] = b['options']
    return row


def descriptor_dict(d, hero):
    from . import chapter_descriptor as cd
    out = {'chapter': d['chapter'], 'script': d['script'], 'object_set': d['objects'], 'npc_set': d['npcs'],
           'maps': [{'map': m['map'], 'kept_by_reward': m['reward'], **({'bit30': True} if m.get('bit30') else {})} for m in d['maps']],
           'deck_characters': [{'character': cd.character(c['character']), 'kept_by_reward': c['reward']} for c in d['characters']],
           'battles': [battle_value(i, b) for i, b in enumerate(d['battles'])]}
    if hero:out['city'] = 'alternate (map_city02)' if d['flags'] & 0x10000 else 'normal (map_city00)'
    else:out['city'] = 'map_city01 (Arkz)'
    return out


def descriptor_value(ctx, asset):
    from . import chapter_descriptor as cd
    return descriptor_dict(cd.parse(ctx.read(asset['id'])), '/hero_' in asset['name'].lower() or 'snr_hero' in asset['name'].lower())


def map_titles(ctx):
    try:
        from . import stages
        return stages.map_places(ctx.report, ctx.project)
    except Exception:
        return {}


@tool('quest_list_chapters', 'The story chapters of both sides (Hunters, Arkz), in the order the game plays them: number, '
      'battle maps with their titles, opponents, how battles end the chapter (NEXT / END / CHAIN), and the ids of each '
      'chapter\'s files (descriptor, the five language scripts, NPC set, object set). Chapters the project added are marked.',
      {'side': SIDE})
def quest_list_chapters(ctx, a):
    from . import chapter_creator, chapter_descriptor as cd
    report = ctx.need_report()
    titles = map_titles(ctx)
    out = {}
    for side in ([side_of(a['side'])] if a.get('side') else list(chapter_creator.SIDES)):
        rows = []
        for chapter in chapter_creator.chapters(report, ctx.project, side):
            d, files = chapter['descriptor'], chapter['files']
            row = {'number': chapter['number'], 'summary': chapter_creator.summary(chapter),
                   'maps': [{'map': m['map'], 'title': titles.get(m['map'], '')} for m in d.get('maps', [])],
                   'files': {'descriptor': files['descriptor']['id'], 'npc_set': files.get('npcs', {}).get('id'),
                             'object_set': files.get('objects', {}).get('id'),
                             'scripts': {lang: asset['id'] for lang, asset in sorted(files['scripts'].items())}}}
            if chapter['added']:row['added_by_project'] = True
            if chapter.get('title'):row['title'] = chapter['title']
            rows.append(row)
        out[chapter_creator.SIDES[side]] = rows
    out['note'] = ('The game plays a side\'s chapters by number, one after another. A new chapter can only be added after the '
                   'last one (quest_new_chapter); existing chapters can be edited in place. See guide("quests").')
    return out


@tool('quest_get_chapter', 'One story chapter in full: its descriptor (battle maps, deck characters, battles with opponent, '
      'result, won flag, event files; city), who offers each map in the script, the game-wide flags its script uses, and '
      'its file ids.', {'side': SIDE, 'number': {'type': 'integer'}}, ['side', 'number'])
def quest_get_chapter(ctx, a):
    from . import chapter_creator, story_graph
    from .scene_import import Reader
    side = side_of(a['side'])
    chapter = chapter_of(ctx, side, a['number'])
    if 'error' in chapter['descriptor']:raise ToolError(chapter['descriptor']['error'])
    files = chapter['files']
    out = {'side': chapter_creator.SIDES[side], **descriptor_dict(chapter['descriptor'], side == 'hero'),
           'files': {'descriptor': files['descriptor']['id'], 'npc_set': files.get('npcs', {}).get('id'),
                     'object_set': files.get('objects', {}).get('id'),
                     'scripts': {lang: asset['id'] for lang, asset in sorted(files['scripts'].items())}}}
    titles = map_titles(ctx)
    for m in out['maps']:m['title'] = titles.get(m['map'], '')
    try:
        graph = story_graph.build(ctx.report, Reader(ctx.report, ctx.project))
        node = next(c for c in graph[chapter_creator.SIDES[side]] if c['number'] == a['number'])
        out['story'] = story_graph.describe(node)
    except Exception:
        pass
    if chapter['added']:out['added_by_project'] = True
    return out


BATTLE_SCHEMA = {'type': 'array', 'description': 'Every battle outcome of the chapter, in order (replaces the list). Each: {type: "MATCH"|"COUNT", '
                 'map, opponent (story character name or "ALL"), result: "NONE"|"NEXT"|"END"|"CHAIN", chain_to_battle (for CHAIN), '
                 'won_flag (0-8191 or null), event_a, event_b, ai_talk (file names, optional), options}', 'items': {'type': 'object'}}


def _character_index(name):
    from . import chapter_descriptor as cd
    if type(name) is int:return name
    text = str(name).upper()
    if text == 'ALL':return cd.ALL
    if text in cd.CHARACTERS:return cd.CHARACTERS.index(text)
    raise ToolError(f'Unknown story character "{name}". Names: {", ".join(cd.CHARACTERS)} (or ALL for a battle\'s opponent)')


@tool('quest_set_chapter', 'Change a chapter\'s descriptor (one Undo step). Give only what changes: maps (the battle maps '
      'offered at the Entry Counter: [{map, kept_by_reward}]), deck_characters (story characters decks may use: '
      '[{character, kept_by_reward}]), battles (the whole list), alternate_city (Hunters only: true = map_city02). '
      '"kept_by_reward" is the value the map/character flag gets when the chapter reward is granted. Read '
      'guide("quests") first: results NEXT / END decide where the story goes.',
      {'side': SIDE, 'number': {'type': 'integer'},
       'maps': {'type': 'array', 'items': {'type': 'object'}}, 'deck_characters': {'type': 'array', 'items': {'type': 'object'}},
       'battles': BATTLE_SCHEMA, 'alternate_city': {'type': 'boolean'}}, ['side', 'number'], edit=True)
def quest_set_chapter(ctx, a):
    from . import chapter_descriptor as cd
    side = side_of(a['side'])
    chapter = chapter_of(ctx, side, a['number'])
    if 'error' in chapter['descriptor']:raise ToolError(chapter['descriptor']['error'])
    d = {k: (list(v) if isinstance(v, list) else v) for k, v in chapter['descriptor'].items()}
    if a.get('maps') is not None:
        old = {m['map']: m for m in d['maps']}
        d['maps'] = [{'map': m['map'], 'reward': bool(m.get('kept_by_reward', old.get(m['map'], {}).get('reward', False))),
                      'bit30': bool(m.get('bit30', old.get(m['map'], {}).get('bit30', False)))} for m in a['maps']]
    if a.get('deck_characters') is not None:
        d['characters'] = [{'character': _character_index(c['character']), 'reward': bool(c.get('kept_by_reward', False))}
                           for c in a['deck_characters']]
    if a.get('battles') is not None:
        types = {v: k for k, v in cd.TYPES.items()}
        results = {'NONE': 0, 'NEXT': 1, 'END': 2, 'CHAIN': 3}
        battles = []
        for b in a['battles']:
            kind, result = str(b.get('type', 'MATCH')).upper(), str(b.get('result', 'NONE')).upper()
            if kind not in types or result not in results:
                raise ToolError('A battle\'s type is MATCH or COUNT; its result NONE, NEXT, END or CHAIN')
            flag = b.get('won_flag')
            battles.append({'type': types[kind], 'result': results[result], 'flag': cd.NO_FLAG if flag is None else flag,
                            'chain': b.get('chain_to_battle', 0), 'options': b.get('options', 0), 'event_a': b.get('event_a', ''),
                            'ai_talk': b.get('ai_talk', ''), 'event_b': b.get('event_b', ''), 'map': b['map'],
                            'opponent': _character_index(b.get('opponent', 'ALL'))})
        d['battles'] = battles
    if a.get('alternate_city') is not None:
        if side != 'hero':raise ToolError('Arkz chapters always use map_city01')
        d['flags'] = (d['flags'] | 0x10000) if a['alternate_city'] else (d['flags'] & ~0x10000)
    cd.apply(ctx.project, chapter['files']['descriptor']['id'], cd.build(d))
    ctx.changed(f'chapter {side} {a["number"]} descriptor changed')
    return quest_get_chapter(Context(ctx.host, ctx.settings), {'side': a['side'], 'number': a['number']})


@tool('quest_new_chapter', 'Make a new story chapter from an existing one (the template): its own number and files '
      '(descriptor, five scripts, NPC set, object set), added to the project as one Undo step. The game plays chapters '
      'by number, so the new chapter is ALWAYS the next number after the side\'s last chapter: nothing can be inserted '
      'before or between existing chapters. dry_run: true shows what would be made without making it. Options: title; '
      'map_mapping {"template map": new map} to play other battle maps (maps a chapter of the disc uses); opponents '
      '{"battle index": character}; deck_characters [names]; link (default true): the previous last chapter\'s story-'
      'ending battles lead here; ends_story (default true): this chapter\'s NEXT battles end the story; '
      'reset_map_flags (default true). Afterwards edit it like any chapter.',
      {'side': SIDE, 'template': {'type': 'integer', 'description': 'Chapter number to copy'}, 'title': {'type': 'string'},
       'map_mapping': {'type': 'object'}, 'opponents': {'type': 'object'}, 'deck_characters': {'type': 'array', 'items': {}},
       'link': {'type': 'boolean'}, 'link_battles': {'type': 'array', 'items': {'type': 'integer'}}, 'ends_story': {'type': 'boolean'},
       'reset_map_flags': {'type': 'boolean'}, 'dry_run': {'type': 'boolean'}}, ['side', 'template'], edit=True)
def quest_new_chapter(ctx, a):
    from . import chapter_creator
    side = side_of(a['side'])
    try:
        mapping = {int(k): int(v) for k, v in (a.get('map_mapping') or {}).items()}
        opponents = {int(k): _character_index(v) for k, v in (a.get('opponents') or {}).items()}
    except (TypeError, ValueError):
        raise ToolError('map_mapping and opponents use numbers as keys, e.g. {"201": 105}')
    characters = [_character_index(c) for c in a['deck_characters']] if a.get('deck_characters') is not None else None
    plan = chapter_creator.plan(ctx.report, ctx.project, side, a['template'], title=a.get('title', ''), map_mapping=mapping or None,
                                opponents=opponents or None, characters=characters, link=a.get('link', True),
                                link_battles=a.get('link_battles'), ends_story=a.get('ends_story', True),
                                reset_map_flags=a.get('reset_map_flags', True))
    out = {'side': chapter_creator.SIDES[side], 'number': plan['number'], 'plan': plan['lines']}
    if a.get('dry_run'):
        out['dry_run'] = True
        return out
    chapter_creator.create(ctx.project, plan)
    ctx.changed(f'new {chapter_creator.SIDES[side]} chapter {plan["number"]}')
    files = chapter_creator.chapter_files(ctx.project.report, side, plan['number'])
    out['files'] = {'descriptor': files['descriptor']['id'], 'npc_set': files['npcs']['id'], 'object_set': files['objects']['id'],
                    'scripts': {lang: asset['id'] for lang, asset in sorted(files['scripts'].items())}}
    out['next'] = 'Edit it with quest_set_chapter, quest_get_script / quest_set_script, quest_set_dialogue and quest_edit_placements. Undo removes it.'
    return out


def _download_maps(ctx, number):
    from . import download_quests as dq
    files = dq.project_maps(ctx.project).get(number)
    if not files:raise ToolError(f'No download quest {number} in this project (quest_list_download_quests)')
    return {lang: dq.current(ctx.project, a['id']) for lang, a in files.items()}, files


@tool('quest_list_download_quests', 'Free Battle quests for the server (download quests): the ones this project adds '
      '(number, texts, kind, files) and, with templates: true, the disc battle maps usable as templates. A download '
      'quest is a battle map (free battle or quest with CPU opponents) that Teaserv / newserv offer under Download '
      'quests without a client modpack. See guide("quests").',
      {'templates': {'type': 'boolean'}, 'language': {'type': 'string', 'enum': ['e', 'f', 'g', 'j', 's']}})
def quest_list_download_quests(ctx, a):
    from . import download_quests as dq
    lang = a.get('language', 'e')
    out = {'project': []}
    if ctx.project is not None:
        for number, files in sorted(dq.project_maps(ctx.project).items()):
            use = lang if lang in files else sorted(files)[0]
            out['project'].append({**dq.info(dq.current(ctx.project, files[use]['id']), use),
                                   'files': {l: f['id'] for l, f in sorted(files.items())}})
    if a.get('templates'):
        out['templates'] = [{'map': source[1], 'label': label} for label, source in dq.templates(ctx.report, None, lang)]
    return out


@tool('quest_new_download_quest', 'Make a Free Battle quest for the server from a disc battle map (template_map) or from '
      'server map files (template_files: full paths of .mnm / .mnmd / .bin files, one per language, e.g. Teaserv '
      'system/ep3/maps/download-final/e901-gc3-e.mnm; one file brings its other language files beside it), with its own map number (not a disc map; 1000 and up avoid '
      'Teaserv\'s shipped maps). texts {"e": {"name", "location", "quest_name", "description"}, "j": {...}}: an "e" text '
      'also serves French / German / Spanish without their own. kind: free (255) or quest (0-2, keeps the template\'s '
      'when it is a quest); stage 0-18. languages: which template languages to keep (default: every one the server '
      'accepts together). One Undo step. dry_run shows the result.',
      {'template_map': {'type': 'integer'}, 'template_files': {'type': 'array', 'items': {'type': 'string'}},
       'number': {'type': 'integer'}, 'texts': {'type': 'object'}, 'kind': {'type': 'string', 'enum': ['free', 'quest']},
       'stage': {'type': 'integer'}, 'languages': {'type': 'array', 'items': {'type': 'string'}}, 'dry_run': {'type': 'boolean'}},
      ['number'], edit=True)
def quest_new_download_quest(ctx, a):
    from . import download_quests as dq
    if (a.get('template_map') is None) == (not a.get('template_files')):
        raise ToolError('Give template_map (a disc battle map number) or template_files (server map files)')
    if a.get('template_map') is not None:
        maps = dq.disc_languages(ctx.report, a['template_map'])
        if not maps:raise ToolError(f'The disc has no battle map {a["template_map"]} (quest_list_download_quests templates: true)')
    else:
        paths = [ctx.in_file(p) for p in a['template_files']]
        maps = dq.read_files(dq.siblings(paths[0]) if len(paths) == 1 else paths)   # one file brings its other languages
    keep = a.get('languages') or dq.compatible(maps)
    maps = {l: d for l, d in maps.items() if l in keep}
    if not maps:raise ToolError('No template language is left')
    first = maps['e' if 'e' in maps else sorted(maps)[0]]
    category = None
    if a.get('kind') == 'free':category = dq.FREE_CATEGORY
    elif a.get('kind') == 'quest':category = first[dq.CATEGORY] if first[dq.CATEGORY] <= 2 else 2
    if a['number'] in dq.disc_numbers(ctx.report):raise ToolError(f'Map {a["number"]} is a disc battle map; choose another number')
    made = dq.make(maps, a['number'], a.get('texts'), category, a.get('stage'))
    out = {'number': a['number'], 'languages': sorted(made), 'info': dq.info(made[sorted(made)[0]], sorted(made)[0]),
           'files': [dq.path(a['number'], l) for l in sorted(made)]}
    if a.get('dry_run'):
        return dict(out, dry_run=True)
    ids = dq.add(ctx.project, made)
    ctx.changed(f'new download quest {a["number"]}')
    out['asset_ids'] = ids
    out['next'] = 'quest_edit_download_quest changes texts / kind / stage; quest_export_download_quest writes the .mnm files.'
    return out


@tool('quest_edit_download_quest', 'Change a project download quest\'s texts {"e": {"name", ...}}, kind (free / quest) '
      'and stage, and its reward cards (up to 16 card ids given on a win), drop levels (win_level / loss_level: -1 = the '
      'player\'s level, else 0-99) and unavailable Story Characters (character names or indices 0-41 that cannot lead the '
      'player\'s deck), in every language (one Undo step each).',
      {'number': {'type': 'integer'}, 'texts': {'type': 'object'}, 'kind': {'type': 'string', 'enum': ['free', 'quest']},
       'stage': {'type': 'integer'}, 'rewards': {'type': 'array', 'items': {'type': 'integer'}},
       'unavailable_characters': {'type': 'array', 'items': {}}, 'win_level': {'type': 'integer'}, 'loss_level': {'type': 'integer'}},
      ['number'], edit=True)
def quest_edit_download_quest(ctx, a):
    from . import download_quests as dq
    maps, _ = _download_maps(ctx, a['number'])
    first = maps['e' if 'e' in maps else sorted(maps)[0]]
    category = None
    if a.get('kind') == 'free':category = dq.FREE_CATEGORY
    elif a.get('kind') == 'quest':category = first[dq.CATEGORY] if first[dq.CATEGORY] <= 2 else 2
    changed = dq.edit(ctx.project, a['number'], texts=a.get('texts'), category=category, stage=a.get('stage'))
    extra = {k: a[k] for k in ('rewards', 'win_level', 'loss_level') if a.get(k) is not None}
    if a.get('unavailable_characters') is not None:
        extra['unavailable'] = [_character_index(c) if not isinstance(c, int) else c for c in a['unavailable_characters']]
    if extra:
        _, files = _download_maps(ctx, a['number'])
        before = {l: dq.current(ctx.project, f['id']) for l, f in files.items()}
        ctx.project.edit_map_rewards(files[sorted(files)[0]]['id'], **extra)
        changed = sorted(set(changed) | {f['id'] for l, f in files.items() if dq.current(ctx.project, f['id']) != before[l]})
    if changed:ctx.changed(f'download quest {a["number"]} edited')
    maps, _ = _download_maps(ctx, a['number'])
    from . import map_rewards, chapter_descriptor as cd
    first = maps[sorted(maps)[0]]
    state = map_rewards.parse(first)
    return {'changed_files': changed, 'info': dq.info(first, sorted(maps)[0]),
            'rewards': state['rewards'], 'win_level': state['win_level'], 'loss_level': state['loss_level'],
            'unavailable_characters': [cd.character(i) for i in state['unavailable']]}


@tool('quest_export_download_quest', 'Write a project download quest for the server: e<number>-gc3-<lang>.mnm per language '
      'into folder (a category folder of Teaserv / newserv system/ep3/maps; a category.json with VisibilityFlags 15 and '
      'the folder\'s name is written when it has none). Restart the server to list it.',
      {'number': {'type': 'integer'}, 'folder': {'type': 'string', 'description': 'Full path of the category folder'}},
      ['number', 'folder'], files=True)
def quest_export_download_quest(ctx, a):
    from . import download_quests as dq
    maps, _ = _download_maps(ctx, a['number'])
    folder = ctx.out_folder(a['folder'])
    return {'written': [str(p) for p in dq.export(maps, folder, category_name=folder.name)]}


def _download_file(ctx, number, language):
    from . import download_quests as dq
    _, files = _download_maps(ctx, number)
    if language not in files:raise ToolError(f'Download quest {number} has no {language!r} file (languages: {", ".join(sorted(files))})')
    return files[language]['id']


@tool('quest_get_download_dialogue', 'A download quest\'s messages (before the battle, after it, when choosing a deck) and '
      'each CPU deck\'s battle lines per situation 0-12 (situation names, chance %, up to 4 lines; the game picks one '
      'before the first empty line or one starting with ^), for one language file.',
      {'number': {'type': 'integer'}, 'language': {'type': 'string', 'enum': ['e', 'f', 'g', 'j', 's']}}, ['number'])
def quest_get_download_dialogue(ctx, a):
    from . import map_dialogue as md
    lang = a.get('language', 'e');asset_id = _download_file(ctx, a['number'], lang)
    d = md.parse(ctx.project.map_bytes(asset_id), lang)
    return {'number': a['number'], 'language': lang, 'messages': d['messages'],
            'cpus': [{'deck': g + 1, 'lines': [dict(r, name=md.SITUATIONS[r['situation']]) for r in rows]} for g, rows in enumerate(d['groups'])],
            'situations': md.SITUATIONS}


@tool('quest_set_download_dialogue', 'Change a download quest\'s dialogue in one language file (one Undo step): messages '
      '{"before"|"after"|"dispatch": text} and cpus {"1": {"6": {"chance": 50, "lines": ["Ouch!"]}, "8": null}} (deck 1-3, '
      'situation 0-12; null turns a situation off). Lines at most 63 bytes, messages 399.',
      {'number': {'type': 'integer'}, 'language': {'type': 'string', 'enum': ['e', 'f', 'g', 'j', 's']},
       'messages': {'type': 'object'}, 'cpus': {'type': 'object'}}, ['number'], edit=True)
def quest_set_download_dialogue(ctx, a):
    lang = a.get('language', 'e');asset_id = _download_file(ctx, a['number'], lang)
    try:
        groups = {int(deck) - 1: {int(s): v for s, v in (rows or {}).items()} for deck, rows in (a.get('cpus') or {}).items()}
    except (TypeError, ValueError):
        raise ToolError('cpus uses deck numbers 1-3 and situations 0-12 as keys')
    ctx.project.edit_map_dialogue(asset_id, {'messages': a.get('messages') or {}, 'groups': groups})
    ctx.changed(f'download quest {a["number"]} dialogue ({lang})')
    return quest_get_download_dialogue(Context(ctx.host, ctx.settings), {'number': a['number'], 'language': lang})


@tool('quest_get_episode_text', 'The text of a character episode (the manga cutscenes, Scenario/<character>NN_<lang>.bin): '
      'its messages in order, as the editor shows them ({page} starts a speech page, {wait} waits for the button, \\n '
      'breaks a line, \\t starts a colour code; message 0 is an unused placeholder). Without asset_id: the episodes and '
      'their files.',
      {'asset_id': {'type': 'integer', 'description': 'An episode file (list without asset_id)'}})
def quest_get_episode_text(ctx, a):
    from . import episode_text as et
    if a.get('asset_id') is None:
        files = {}
        for asset in ctx.report['assets']:
            if et.is_episode(asset):
                files.setdefault(et.NAME.fullmatch(asset['name']).group(1).lower() + et.NAME.fullmatch(asset['name']).group(2),
                                 {})[et.language(asset['name'])] = asset['id']
        return {'episodes': files}
    asset = ctx.asset(a['asset_id'])
    if not et.is_episode(asset):raise ToolError(f'{asset["name"]} is not a character episode script')
    lang = et.language(asset['name'])
    texts = et.texts(et.current(ctx.report, ctx.project, asset['id']), lang)
    return {'name': asset['name'], 'language': lang, 'messages': [{'index': i, 'text': t} for i, t in enumerate(texts)],
            'note': 'Send changed messages back with quest_set_episode_text {index: text}; keep {page} / {wait} where pages start and end.'}


@tool('quest_set_episode_text', 'Change messages of a character episode file (one language; one Undo step): messages '
      '{"3": "text"} in the quest_get_episode_text form. The number of messages and the scene commands stay.',
      {'asset_id': {'type': 'integer'}, 'messages': {'type': 'object'}}, ['asset_id', 'messages'], edit=True)
def quest_set_episode_text(ctx, a):
    from . import episode_text as et
    asset = ctx.asset(a['asset_id'])
    try:
        changes = {int(k): v for k, v in a['messages'].items()}
    except (TypeError, ValueError):
        raise ToolError('messages uses message numbers as keys, e.g. {"3": "{page}Hello{wait}"}')
    changed = et.save(ctx.project, asset['id'], changes)
    if changed:ctx.changed(f'episode text {asset["name"]}')
    out = quest_get_episode_text(Context(ctx.host, ctx.settings), {'asset_id': asset['id']})
    out['changed'] = changed
    return out


def script_of(ctx, asset_id):
    from . import quest_script
    asset = ctx.asset(asset_id)
    if not quest_script.is_script(asset):
        raise ToolError(f'{asset["name"]} is not a quest / story script (kind "Quest bytecode"; quest_list_chapters gives the ids)')
    from .game_profiles import game
    return asset, quest_script.Script(ctx.read(asset_id), asset['name'], game(ctx.report))


@tool('quest_get_script', 'A story / quest script as text. Without label: an index of its labels (who starts each one: '
      'the NPC whose Message label it is or the labels that call it, and its first line), which is the way into a large '
      'script. With label: that label\'s instructions as text you can edit and send back with quest_set_script. '
      'whole: true returns the complete script text (large). Flags are annotated with their names as # comments.',
      {'asset_id': {'type': 'integer', 'description': 'A script file (quest_list_chapters: files.scripts.e for English)'},
       'label': {'type': 'integer'}, 'whole': {'type': 'boolean'}}, ['asset_id'])
def quest_get_script(ctx, a):
    from . import quest_script, quest_flags
    asset, script = script_of(ctx, a['asset_id'])
    language = quest_script.LANGUAGES.get(quest_script.language(asset['name']), '')
    if a.get('whole'):
        return {'name': asset['name'], 'language': language, 'text': quest_flags.annotate(quest_script.to_text(script), ctx.project)}
    if a.get('label') is not None:
        if a['label'] not in script.used_labels():raise ToolError(f'This script has no label {a["label"]}')
        start, end, items = quest_script.label_block(script, a['label'])
        return {'name': asset['name'], 'language': language, 'label': a['label'],
                'text': quest_flags.annotate(quest_script.to_text(script, items[start:end]), ctx.project),
                'note': 'Send the edited text back with quest_set_script (same label). It must keep its "label N:" line.'}
    dialogue = script.dialogue()
    callers = script.jumps_to()
    npcs = {}
    files = quest_script.chapter_files(ctx.report, asset['name'])
    if files.get('npcs'):
        from . import quest_sets
        try:
            for record in quest_sets.parse(ctx.read(files['npcs']['id']), quest_sets.NPC):
                label = int(record['work'][4])
                if label:npcs.setdefault(label, []).append(record['index'])
        except Exception:
            pass
    rows = []
    for label in script.used_labels():
        row = {'label': label, 'first_line': script.summary(label, dialogue)}
        if label in npcs:row['message_label_of_npc_placements'] = npcs[label]
        called = sorted({c for c in callers.get(label, []) if c is not None and c != label})
        if called:row['called_from_labels'] = called[:12]
        rows.append(row)
    return {'name': asset['name'], 'language': language, 'title': script.title(), 'instructions': len(script.instructions),
            'labels': rows, 'note': 'Label 0 runs when the chapter\'s city loads. Use label: N for a label\'s instructions.'}


@tool('quest_set_script', 'Replace a script\'s instructions (one Undo step). With label: text replaces that label\'s block '
      '(it must keep its "label N:" line and may define new labels). Without label: text is the whole script. The text '
      'is assembled and checked: unknown instructions, wrong arguments and jumps to missing labels are refused with the '
      'line number. Each language is its own file: a change of logic must be made in all five scripts of the chapter '
      '(e, f, g, j, s), keeping each file\'s own dialogue strings. Read guide("quest_scripts") first.',
      {'asset_id': {'type': 'integer'}, 'text': {'type': 'string'}, 'label': {'type': 'integer'}}, ['asset_id', 'text'], edit=True)
def quest_set_script(ctx, a):
    from . import quest_script
    asset, script = script_of(ctx, a['asset_id'])
    if a.get('label') is not None:
        if a['label'] not in script.used_labels():raise ToolError(f'This script has no label {a["label"]}')
        data = quest_script.replace_block(script, a['label'], a['text'])
    else:
        data = quest_script.assemble(script, quest_script.parse_text(a['text'], asset['name']))
    quest_script.apply(ctx.project, a['asset_id'], data)
    ctx.changed(f'script {asset["name"]} changed')
    new = quest_script.Script(data, asset['name'], script.game)
    return {'name': asset['name'], 'instructions': len(new.instructions), 'labels': len(new.used_labels()), 'bytes': len(data),
            'modified': str(a['asset_id']) in ctx.project.edits}


@tool('quest_get_dialogue', 'Every text line of a script, in order: its string number (the key for quest_set_dialogue), the '
      'label it belongs to, the instruction that shows it (message, add_msg, ...), the speaker (the NPC whose Object '
      'number it is; below 100: not a field object) and the text. Filter by label or words.',
      {'asset_id': {'type': 'integer'}, 'label': {'type': 'integer'}, 'search': {'type': 'string'}, **PAGING}, ['asset_id'])
def quest_get_dialogue(ctx, a):
    asset, script = script_of(ctx, a['asset_id'])
    words = [w.lower() for w in a.get('search', '').split()]
    rows = [{'string': d['string'], 'label': d['label'], 'op': d['op'], 'speaker': d['speaker'], 'text': d['text']}
            for d in script.dialogue()
            if (a.get('label') is None or d['label'] == a['label']) and all(w in d['text'].lower() for w in words)]
    return {'name': asset['name'], **page(rows, a)}


@tool('quest_set_dialogue', 'Change text lines of a script (one Undo step for all of them): lines is [{string, text}] with '
      'string numbers from quest_get_dialogue. Text has no length limit; keep markup such as <color 4>...<color 0> and '
      '<name hero>; line breaks are real line breaks. Each language is its own file.',
      {'asset_id': {'type': 'integer'}, 'lines': {'type': 'array', 'items': {'type': 'object'}}}, ['asset_id', 'lines'], edit=True)
def quest_set_dialogue(ctx, a):
    from . import quest_script
    asset, script = script_of(ctx, a['asset_id'])
    count = len(script.dialogue())
    texts = {}
    for line in a['lines']:
        if type(line.get('string')) is not int or not isinstance(line.get('text'), str):
            raise ToolError('Each line is {"string": number, "text": "new text"}')
        if not 0 <= line['string'] < count:raise ToolError(f'This script has strings 0-{count - 1}')
        texts[line['string']] = line['text']
    data = script.rebuild(texts)
    quest_script.apply(ctx.project, a['asset_id'], data)
    ctx.changed(f'dialogue of {asset["name"]} changed')
    return {'name': asset['name'], 'lines_changed': len(texts), 'modified': str(a['asset_id']) in ctx.project.edits}


@tool('quest_script_ops', 'The script instructions the game\'s quest VM knows: name, opcode and argument layout (b = '
      'register rN or byte, h = number or label, w = integer or float, s = "text", L = label list, R = register list). '
      'Search by words of the name (e.g. "msg", "flag", "jmp").', {'search': {'type': 'string'}, **PAGING})
def quest_script_ops(ctx, a):
    from . import quest_script
    table = quest_script.table()
    words = [w.lower() for w in a.get('search', '').split()]
    rows = []
    for code, (name, decoder) in sorted(quest_script.ops().items()):
        if words and not all(w in name.lower() for w in words):continue
        row = {'name': name, 'opcode': f'{code:04X}', 'arguments': ''.join(table['signatures'][decoder])}
        if decoder == table['arglist_decoder']:row['arguments'] = 'takes the arg_push... lines before it'
        rows.append(row)
    return page(rows, a)


def placement_source(ctx, asset, section=None):
    """(kind, records, area, store) of a placement set, or of one section of an Episode I&II quest file (quest_dat):
    store(data) writes the set (or the section into its file) as one Undo step."""
    from . import quest_sets, quest_dat
    data = ctx.read(asset['id'])
    if quest_dat.is_quest_dat(asset):
        rows = quest_dat.editable_sections(data)
        if section is None:
            raise ToolError('This quest file has several sections; give section: ' +
                            '; '.join(f'{r[0]} = {r[4]}' for r in rows))
        if section not in [r[0] for r in rows]:
            raise ToolError('section must be one of ' + ', '.join(str(r[0]) for r in rows))
        sections = quest_dat.parse(data)
        s = sections[section]
        kind = quest_dat.SECTION_KINDS[s['type']]
        area = quest_dat.area_key(quest_dat.episode(sections), s['floor'])
        store = lambda body: quest_dat.apply(ctx.project, asset['id'], quest_dat.with_section(ctx.read(asset['id']), section, body))
        return kind, quest_sets.parse(s['body'], kind), area, store
    kind = quest_sets.kind_of(asset['name'])
    records = quest_sets.parse(data, kind)
    area = quest_sets.area_of(asset['name'], kind, {r['type'] for r in records}, ctx.report)
    return kind, records, area, lambda body: quest_sets.apply(ctx.project, asset['id'], body)


def placements_value(ctx, asset, section=None):
    from . import quest_sets
    kind, records, area, _ = placement_source(ctx, asset, section)
    rows = []
    for record in records:
        row = {'index': record['index'], 'type': record['type'], 'class': quest_sets.friendly(quest_sets.class_of(kind, area, record['type']), record['type']),
               'pos': [round(v, 3) for v in record['pos']], 'facing_degrees': quest_sets.facing_degrees(record),
               'angle': record['angle'], 'block': record['block'], 'wave': record['wave'], 'work': [round(float(v), 3) for v in record['work']]}
        if kind == quest_sets.NPC:
            row.update(id_num=record['id_num'], move=record['move'], ident=record['ident'])
        else:
            row['scale'] = [round(v, 3) for v in record['scale']]
        named = {k: v for k, v in quest_sets.describe(record, kind, area).items() if k not in ('class', 'name')}
        if named:row['fields'] = named
        note = quest_sets.class_note(quest_sets.class_of(kind, area, record['type']))
        if note:row['note'] = note   # what the class does (warps: same scene or loading, where the destination comes from)
        rows.append(row)
    return {'name': asset['name'], 'section': section, 'kind': 'NPC set' if kind == quest_sets.NPC else 'object set', 'area': area,
            'limit': min(quest_sets.MAX_RECORDS, quest_sets.MAX_BYTES // quest_sets.SIZE[kind]), 'placements': rows}


def set_of(ctx, asset_id):
    from . import quest_sets, quest_dat
    asset = ctx.asset(asset_id)
    if not (quest_sets.is_set(asset) or quest_dat.is_quest_dat(asset)):
        raise ToolError(f'{asset["name"]} is not a placement set (NPC set _e.dat / object set _o.dat, or an Episode I&II quest file questNN_j.dat)')
    return asset


@tool('quest_get_placements', 'What a placement set puts where: the NPCs (an NPC set, _e.dat) or objects (an object set, '
      '_o.dat) of a chapter\'s city, a lobby or a stage. Each row: class, position (game units, 10 = 1 m), facing, WORK '
      'values and their meaning for that class (an NPC: show/hide flags, Object number, Message label = the script '
      'label that runs when it is talked to). types: true also lists the classes this area can place. An Episode I&II '
      'quest file (questNN_j.dat) holds one object and one enemy section per floor: give section (the error lists them).',
      {'asset_id': {'type': 'integer'}, 'types': {'type': 'boolean'}, 'section': {'type': 'integer'}}, ['asset_id'])
def quest_get_placements(ctx, a):
    from . import quest_sets
    asset = set_of(ctx, a['asset_id'])
    out = placements_value(ctx, asset, a.get('section'))
    if a.get('types'):
        kind = placement_source(ctx, asset, a.get('section'))[0]
        out['placeable_types'] = [{'type': t, 'class': name} for t, name in quest_sets.type_choices(kind, out['area'])]
    return out


PLACEMENT_FIELDS = ('type', 'pos', 'angle', 'block', 'wave', 'work', 'id_num', 'move', 'ident', 'scale')


def _apply_fields(record, fields, kind):
    from . import quest_sets
    for key, value in fields.items():
        if key in ('index', 'class', 'fields'):continue
        if key == 'facing_degrees':
            angle = list(record['angle']);angle[1] = int(round(float(value) % 360 * quest_sets.ANGLE_UNITS / 360)) % quest_sets.ANGLE_UNITS
            record['angle'] = angle;continue
        if key not in PLACEMENT_FIELDS or key not in record:
            raise ToolError(f'Unknown placement field "{key}" for this set. Fields: facing_degrees, ' + ', '.join(k for k in PLACEMENT_FIELDS if k in record))
        old = record[key]
        if isinstance(old, list):
            if not isinstance(value, list) or len(value) != len(old):raise ToolError(f'{key} is a list of {len(old)} numbers')
            record[key] = [float(v) if isinstance(o, float) else int(v) for v, o in zip(value, old)]
        else:
            record[key] = int(value)


@tool('quest_edit_placements', 'Change a placement set (one Undo step for the whole call): update [{index, fields...}] '
      'changes existing placements, add [{fields...}] appends new ones (copy_of: index starts from an existing one, '
      'which is the safe way to add an NPC), delete [indices] removes. Fields: type, pos [x,y,z], facing_degrees, angle '
      '[x,y,z], block, wave, work [5 numbers for NPCs, 3 for objects], and for NPCs id_num, move, ident; for objects '
      'scale [x,y,z]. For an NPC, work is [path, show-when-flag, hide-when-flag, Object number, Message label]. '
      'A set holds at most 455 NPCs or 481 objects. An Episode I&II quest file (questNN_j.dat): give section.',
      {'asset_id': {'type': 'integer'}, 'section': {'type': 'integer'}, 'update': {'type': 'array', 'items': {'type': 'object'}},
       'add': {'type': 'array', 'items': {'type': 'object'}}, 'delete': {'type': 'array', 'items': {'type': 'integer'}}}, ['asset_id'], edit=True)
def quest_edit_placements(ctx, a):
    from . import quest_sets
    asset = set_of(ctx, a['asset_id'])
    kind, records, _, store = placement_source(ctx, asset, a.get('section'))
    records = [dict(r) for r in records]
    if not any(a.get(k) for k in ('update', 'add', 'delete')):
        raise ToolError('Give update, add or delete')
    for change in a.get('update') or []:
        index = change.get('index')
        if type(index) is not int or not 0 <= index < len(records):raise ToolError(f'update: index must be 0-{len(records) - 1}')
        _apply_fields(records[index], change, kind)
    added = []
    for new in a.get('add') or []:
        new = dict(new)
        source = new.pop('copy_of', None)
        if source is not None:
            if type(source) is not int or not 0 <= source < len(records):raise ToolError(f'add: copy_of must be 0-{len(records) - 1}')
            record = dict(records[source])
        else:
            if 'type' not in new or 'pos' not in new:raise ToolError('add: give copy_of, or at least type and pos')
            record = {'raw': None}
            for key, _, fmt, _, _ in quest_sets.FIELDS[kind]:
                count = int(fmt[1]) if fmt[1].isdigit() else 1
                zero = 0.0 if 'f' in fmt else 0
                record[key] = [zero] * count if count > 1 else zero
            if kind == quest_sets.OBJECT:record['scale'] = [1.0, 1.0, 1.0]
        _apply_fields(record, new, kind)
        added.append(record)
    drop = set(a.get('delete') or [])
    if any(type(i) is not int or not 0 <= i < len(records) for i in drop):raise ToolError(f'delete: indices are 0-{len(records) - 1}')
    records = [r for i, r in enumerate(records) if i not in drop] + added
    store(quest_sets.build(records, kind))
    ctx.changed(f'placements of {asset["name"]} changed')
    out = placements_value(Context(ctx.host, ctx.settings), asset, a.get('section'))
    return {'name': asset['name'], 'count': len(out['placements']), 'new_indices': list(range(len(records) - len(added), len(records))),
            'note': 'Indices changed after a delete: read the set again before further edits.' if drop else ''}


@tool('quest_flags', 'The story flags (0-8191): what the game does with a flag or its range (map offered / played / won, '
      'chapter flags cleared at each chapter start, story progress, ...) and where the English scripts set, clear or '
      'test it. Give flag for one flag, or first/last for a range; names the user gave are included.',
      {'flag': {'type': 'integer'}, 'first': {'type': 'integer'}, 'last': {'type': 'integer'},
       'used_only': {'type': 'boolean', 'description': 'Only flags some script uses (default true for ranges)'}})
def quest_flags_tool(ctx, a):
    from . import quest_flags
    from .scene_import import Reader
    report = ctx.need_report()
    usage = quest_flags.usage(report, Reader(report, ctx.project))
    names = quest_flags.names(ctx.project)
    assets = report['assets']

    def row(n, full):
        name, meaning = quest_flags.engine(n)[:2]
        out = {'flag': n, 'name': name}
        if n in names:out['user_name'] = names[n]
        if full:out['meaning'] = meaning
        uses = usage.get(n, [])
        if uses:
            if full:
                out['uses'] = [{'script': quest_flags.chapter_name(assets[i]['name']), 'asset_id': i, 'label': label, 'action': action}
                               for i, label, action in uses[:60]]
            else:
                out['used_in'] = sorted({quest_flags.chapter_name(assets[i]['name']) for i, _, _ in uses})[:8]
        return out
    if a.get('flag') is not None:
        if not 0 <= a['flag'] < 8192:raise ToolError('Flags are 0-8191')
        return row(a['flag'], True)
    first, last = a.get('first', 0), a.get('last', 8191)
    if not 0 <= first <= last < 8192:raise ToolError('Flags are 0-8191')
    if last - first > 600 and not a.get('used_only', True):
        raise ToolError('Ask for at most 600 flags at a time, or leave used_only true')
    rows = [row(n, False) for n in range(first, last + 1) if not a.get('used_only', True) or n in usage or n in names]
    return {'flags': rows, 'ranges': 'Hunters: 50-499 story, 500-999 chapter (cleared at each chapter start). Arkz: 1050-1499 story, '
            '1500-1999 chapter. 2000+map offered, 3000+map played, 4000+map won. 6000+n story character n allowed in decks. '
            '8004/8005 chapter won, 8000/8001 story cleared. Full table: guide("quests").'}


@tool('quest_name_flag', 'Give a story flag your own name in the project (shown in the Flags window and as a comment in '
      'script text; empty name removes it). Saved with the project.',
      {'flag': {'type': 'integer'}, 'name': {'type': 'string'}}, ['flag', 'name'], edit=True)
def quest_name_flag(ctx, a):
    from . import quest_flags
    quest_flags.set_name(ctx.project, a['flag'], a['name'])
    ctx.changed(f'flag {a["flag"]} named')
    return {'flag': a['flag'], 'name': quest_flags.label(a['flag'], ctx.project)}


@tool('quest_story_graph', 'Both story campaigns as a readable outline: per chapter its battle maps, who offers them, and '
      'every battle outcome (NEXT chapter, END of story, CHAIN, character episodes), with the project\'s edits. '
      'format "dot" returns Graphviz text.', {'side': SIDE, 'format': {'type': 'string', 'enum': ['text', 'dot']}})
def quest_story_graph(ctx, a):
    from . import story_graph, chapter_creator
    from .scene_import import Reader
    report = ctx.need_report()
    graph = story_graph.build(report, Reader(report, ctx.project))
    if a.get('format') == 'dot':
        return story_graph.to_dot(graph)
    sides = [chapter_creator.SIDES[side_of(a['side'])]] if a.get('side') else list(graph)
    return '\n\n'.join('\n'.join(story_graph.describe(chapter)) for side in sides for chapter in graph[side])


# =====================================================================================================================
# Models, scenes, animations and texture folders from files (the window's Import / Replace buttons)
# =====================================================================================================================
# Each tool runs the function its window button runs: the module's plan (its checks and refusals, and the review the
# window shows before Apply), then the module's apply on the Modkit's main thread, as one Undo step. dry_run returns
# the review without applying. A refusal is the tool's error text; warnings and "also changes" lists are in the result.

MODEL_FILE_LIMIT = 128 << 20   # scene_import.MAX_FILE: the window's limit for a GLB
_catalog_lock = threading.Lock()

GLB_ARG = {'type': 'string', 'description': 'Full path of the .glb file (binary glTF, as Blender exports it)'}
DRY_RUN = {'type': 'boolean', 'description': 'true: check the file and return what would change, without changing the project'}
GLB_OUT = {'folder': {'type': 'string', 'description': 'Full path of the folder to write into (made when missing)'},
           'file_name': {'type': 'string', 'description': 'File name without extension (default: the model\'s name)'},
           'overwrite': {'type': 'boolean', 'description': 'Replace a file that already exists (default false)'}}


def host_catalog(ctx, name):
    """A catalog of the open disc that the model tools need, built once per disc and kept by the host (the window
    builds its own the same way, in its worker): 'characters' character_catalog.build, 'card_models'
    card_models.catalog, 'props' props.catalog, 'motions' motion_catalog.build, 'town' motion_catalog.town_library."""
    report = ctx.need_report()
    cache = ctx.host.__dict__.setdefault('_catalogs', {})
    with _catalog_lock:
        kept = cache.get(name)
        if kept is not None and kept[0] is report:
            return kept[1]
        if name == 'characters':
            from . import character_catalog
            value = character_catalog.build(report)
        elif name == 'card_models':
            from . import card_models
            value = card_models.catalog(report)
        elif name == 'props':
            from . import props
            value = props.catalog(report, ctx.project)
        elif name == 'motions':
            from . import motion_catalog
            value = motion_catalog.build(report)
        else:
            from . import motion_catalog
            value = motion_catalog.town_library(report)
        cache[name] = (report, value)
        return value


def _review(function, *args, **kwargs):
    """Run a module's plan as the window's worker does: whatever it raises is the refusal the window shows."""
    try:
        return function(*args, **kwargs)
    except (ToolError, FormatError):
        raise
    except Exception as error:
        raise ToolError(str(error) or type(error).__name__) from None


def _model_file(ctx, path):
    return ctx.in_file(path, MODEL_FILE_LIMIT).read_bytes()


def _reader(ctx):
    """A snapshot of the project's files for a plan, taken on the Modkit's main thread (as the window takes it)."""
    from .scene_import import Reader
    return ctx.host.run(lambda: Reader(ctx.report, ctx.project))


def _asset_now(ctx, asset_id):
    """An asset's bytes as the project has them, read without touching the project."""
    from .catalog import resolve
    project = ctx.project
    if project is not None and str(asset_id) in project.edits:
        return project.object(project.edits[str(asset_id)])
    return resolve(ctx.report, asset_id)


def _apply(ctx, a, out, apply, note):
    """Finish an import tool: with dry_run the review alone; else `apply` on the Modkit's main thread, its history
    points folded into one Undo step (a character import stores its model files, then each texture). Adds applied,
    undo_steps and changed_assets to the result."""
    import copy
    if a.get('dry_run'):
        out.update(applied=False, dry_run=True)
        return out
    project = ctx.project

    def work():
        if ctx.host.project is not project:
            raise ToolError('The Modkit opened another project while the file was read: import again')
        cursor, before, saved = project.state['cursor'], dict(project.edits), copy.deepcopy(project.state)
        try:
            apply()
        except Exception:
            project.state = saved   # all or nothing, as the modules' own apply functions keep it
            raise
        state = project.state
        if state['cursor'] > cursor + 1:
            state['history'] = state['history'][:cursor + 1] + [state['history'][state['cursor']]]
            state['cursor'] = cursor + 1
        after = project.edits
        changed = sorted(int(k) for k in set(before) | set(after) if before.get(k) != after.get(k))
        ctx.changed(note)
        return state['cursor'] - cursor, changed
    steps, changed = ctx.host.run(lambda: _review(work))
    assets = ctx.report['assets']
    out.update(applied=bool(steps), undo_steps=steps, changed_assets=[{'id': i, 'name': assets[i]['name']} for i in changed])
    if not steps:
        out['note'] = 'The project already holds exactly this: nothing was recorded.'
    return out


def _write_glb(ctx, a, stem, data):
    folder = ctx.out_folder(a['folder'])
    name = a.get('file_name') or stem
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise ToolError('file_name is a plain file name without folders')
    path = folder / (name + '.glb')
    if path.exists() and not a.get('overwrite'):
        raise ToolError(f'{path} already exists (pass overwrite: true to replace it)')
    write_new(path, data, overwrite=True)
    return str(path)


def _safe(name, fallback):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in name) or fallback


def _motion_rows(rows):
    return [{'animation': name, 'bones_changed': joints, 'frames': frames} for _, name, joints, frames in rows]


# ---- scenes and placement sets ----

@tool('import_scene', 'Bring an edited scene back from Blender (the window\'s Import > Scene GLB…; one Undo step). The '
      'file is the GLB that export_asset wrote for this scene (kind "Scene render/set REL"), edited: objects that kept '
      'their shape take UV, vertex colour, position and normal edits in place; reshaped, moved and new objects are '
      'compiled (new textures go into the scene\'s texture file); deleted objects are hidden; sun, ambient light, fog, '
      'texture animation and the collision group are rebuilt. Returns what changed, which other scenes share the '
      'changed files, and conversion notes. A file without changes changes nothing. A sky GLB (export_asset of a scene '
      'sky model <stem>s.gj, on its skeleton with its animation; any scene\'s sky) goes into this scene\'s sky files '
      '(<stem>s.gj, s.gvm, s.njm): the source sky\'s skeleton, textures and motion come with it, Blender edits of the '
      'model and the animation are written; asset_id may also be the sky model itself.',
      {'asset_id': {'type': 'integer', 'description': 'The scene (kind "Scene render/set REL"), or its sky model (…s.gj) for a sky GLB'}, 'glb_path': GLB_ARG, 'dry_run': DRY_RUN},
      ['asset_id', 'glb_path'], edit=True, worker=True)
def import_scene(ctx, a):
    from . import scene_lighting, scene_roundtrip, scene_sky
    asset = ctx.asset(a['asset_id'])
    sky = scene_sky.is_sky(ctx.report, asset)
    if asset['kind'] != 'Scene render/set REL' and not sky:
        raise ToolError(f'{asset["name"]} is a {asset["kind"]}, not a scene (kind "Scene render/set REL") or a scene sky (…s.gj)')
    data = _model_file(ctx, a['glb_path'])
    if sky or scene_sky.is_model_glb(data):
        plan = _review(scene_sky.plan, ctx.report, ctx.project, asset['id'], data)
        out = {'target': plan['target'], 'sky': plan['sky'], 'source': plan['source'], 'changes': scene_sky.summary(plan)}
        if plan['notes']:out['notes'] = plan['notes']
        if not plan['files']:
            out.update(applied=False, note='Nothing changed: the file matches the sky as the project has it.')
            return out
        return _apply(ctx, a, out, lambda: scene_sky.apply(ctx.project, plan), f'sky of {plan["target"]} imported')
    plan = _review(scene_roundtrip.plan, ctx.report, asset['id'], data, _reader(ctx))
    changes = scene_roundtrip.summary(plan)
    out = {'target': plan['target'], 'changes': changes}
    if not changes:
        out.update(applied=False, note='Nothing changed: the file matches the scene as the project has it.')
        return out
    if plan['shared_users']:
        out['shared_geometry_also_changes'] = plan['shared_users']
    if plan['lighting']:
        binding = scene_lighting.binding(plan['target'])
        if binding and binding.get('lobby') is not None:
            out['light_and_fog'] = ("this lobby's own (caelum_lobby_lights.bin, lobby list position %d): no other lobby "
                                    "changes; only Caelum players see it" % binding['lobby'])
        elif binding:out['light_and_fog_records_shared_with'] = scene_lighting.users(light=binding['light'])
    if plan['notes']:out['notes'] = plan['notes']
    return _apply(ctx, a, out, lambda: scene_roundtrip.apply(ctx.project, plan), f'scene {plan["target"]} imported')


@tool('import_placements', 'Bring a placement set back from Blender (the window\'s Import > Placements GLB…; one Undo '
      'step): the GLB that export_asset (format "glb") wrote for an NPC set or object set, with arrows moved, turned, '
      'duplicated or deleted and their custom properties edited. Returns the changes and notes. A file whose changes are '
      'already in the set changes nothing (a note says so); a file exported before the set last changed replaces all of '
      'the set\'s placements (the first change line says so: use dry_run first). An Episode I&II quest file (questNN_j.dat) exports one GLB per section; the GLB says '
      'its section. For edits by number, quest_edit_placements needs no file.',
      {'asset_id': {'type': 'integer', 'description': 'The placement set (_e.dat / _o.dat) or quest file (questNN_j.dat)'}, 'glb_path': GLB_ARG, 'dry_run': DRY_RUN},
      ['asset_id', 'glb_path'], edit=True, worker=True)
def import_placements(ctx, a):
    from . import quest_sets
    from . import quest_dat
    asset = ctx.asset(a['asset_id'])
    if not (quest_sets.is_set(asset) or quest_dat.is_quest_dat(asset)):
        raise ToolError(f'{asset["name"]} is not a placement set (_e.dat / _o.dat) or a quest file (questNN_j.dat)')
    new, lines, notes = _review(quest_sets.plan_glb, ctx.report, asset['id'], _model_file(ctx, a['glb_path']), _reader(ctx))
    out = {'target': asset['name'], 'changes': lines}
    if notes:out['notes'] = notes
    if not lines:
        out.update(applied=False, note='Nothing changed: the file matches the set as the project has it.')
        return out
    return _apply(ctx, a, out, lambda: quest_sets.apply_placements(ctx.project, asset['id'], new), f'placements of {asset["name"]} imported')


# ---- characters and NPCs (the NPCs tab) ----

def _character(ctx, ident):
    """(kind, index, entry) of a character id from character_list: "npc<N>" a named appearance, "fld<N>" a field NPC."""
    characters = host_catalog(ctx, 'characters')
    found = re.fullmatch(r'(npc|fld)(\d+)', str(ident))
    rows = characters['records' if found and found.group(1) == 'npc' else 'field_npcs'] if found else []
    if not found or int(found.group(2)) >= len(rows):
        raise ToolError(f'Unknown character {ident!r}: ids such as "npc12" or "fld3" come from character_list')
    return found.group(1), int(found.group(2)), rows[int(found.group(2))]


def _replaceable_npc(entry):
    """Why Replace NPC Model does not apply to a field NPC ('' when it does): the window's rule (gui.replaceable_npc)."""
    if entry.get('unused'):return 'the game never loads this model'
    if entry.get('kind') not in ('bml', 'rel'):return 'model replacement supports NPCs whose model is a BML member or a model REL'
    if entry.get('texture_asset') is None:return 'this NPC model has no texture file of its own'
    return ''


@tool('character_list', 'The characters of the NPCs tab: named appearances (story characters and other people assembled '
      'from body, head, hair and cap parts; ids "npc<N>") and field NPC classes (one model each; ids "fld<N>"). Each row '
      'names the model tools that apply: character_export, character_import, npc_replace_model. Filter by words of '
      'the name, class or model file.',
      {'search': {'type': 'string'}, 'group': {'type': 'string', 'enum': ['named', 'field', 'unused'], 'description': 'named appearances, field NPC classes, or unused NPC models'}, **PAGING},
      worker=True)
def character_list(ctx, a):
    from . import npc_pool
    characters = host_catalog(ctx, 'characters')
    words = [w.lower() for w in a.get('search', '').split()]
    group = a.get('group')
    try:
        named = npc_pool.names(ctx.project, characters)
        slots = {s['entry']: s['type'] for s in npc_pool.slots(characters)}
    except Exception:
        named, slots = {}, {}
    rows = []
    for i, r in enumerate(characters['records']):
        if group not in (None, 'named'):break
        text = (r['name'] + ' ' + r['table'] + ' ' + ' '.join(p['requested_name'] for p in r['parts'].values())).lower()
        if all(w in text for w in words):
            rows.append({'character': f'npc{i}', 'name': r['name'] or f"({r['table']} #{r['index']})", 'group': 'named appearance',
                         'record': f"{r['table']} #{r['index']}", 'parts': sorted(r['parts']),
                         'tools': ['character_export', 'character_import']})
    for i, n in enumerate(characters.get('field_npcs', [])):
        kind = 'unused' if n.get('unused') else 'field'
        if group not in (None, kind):continue
        text = (n['name'] + ' ' + n['cls'] + ' ' + n['model_name'] + ' ' + (n['container'] or '')).lower()
        if not all(w in text for w in words):continue
        row = {'character': f'fld{i}', 'name': n['name'], 'group': 'unused NPC model (never loaded by the game)' if n.get('unused') else 'field NPC class',
               'class': n['cls'], 'model': n['model_name'], 'model_asset': n['model_asset'], 'file': n['container'] or n['model_name'],
               'texture_asset': n.get('texture_asset'), 'tools': ['character_export', 'character_import']}
        if i in slots and slots[i] in named:row['new_npc_of_project'] = named[slots[i]].get('name')
        elif i in slots:row['free_slot'] = True
        reason = _replaceable_npc(n)
        if reason:row['npc_replace_model'] = 'no: ' + reason
        else:row['tools'].append('npc_replace_model')
        rows.append(row)
    return page(rows, a)


def _export_character(ctx, kind, entry, animations):
    """(GLB, info) of a character as the window's Export Character glTF… writes it (gui.Modkit.export_character): the
    project's edits included, named characters with their proportion shape keys, the motions the character plays."""
    from . import character_assembly, character_catalog, character_gltf, character_motion, motion_catalog
    report, project = ctx.report, ctx.project
    library = town = None
    own = False
    if animations:
        try:
            if kind != 'fld':library = host_catalog(ctx, 'motions')
            elif motion_catalog.town_group(entry.get('cls')) is not None:town = host_catalog(ctx, 'town')
            own = kind == 'fld' and entry.get('cls') in motion_catalog.OWN_BML
        except Exception:
            library = town = None   # as the window: without the motion library the character exports in its rest pose
    edits = (character_assembly.npc_project_overrides(report, project, entry) if kind == 'fld'
             else character_assembly.project_overrides(report, project, entry))
    with character_assembly.baseline(edits):
        if kind == 'fld':
            assembly = character_catalog.npc_assembly(report, entry)
            motions = None
            if town is not None:
                motions = motion_catalog.export_town_motions(report, town, character_motion.decode)
            elif own:
                motions = motion_catalog.export_own_motions(report, entry, character_motion.decode_nmdm)
            glb, info = character_gltf.export(assembly, report, motions=motions)
        else:
            assembly = character_assembly.assemble(report, entry)
            shapes, weights = character_gltf.shape_keys(report, entry)
            motions = None
            if library is not None:
                motions = motion_catalog.export_motions(report, library, entry.get('class_index'), character_motion.decode)
            glb, info = character_gltf.export(assembly, report, shapes=shapes, shape_weights=weights, motions=motions)
            info['shape_keys'] = {character_gltf.SHAPE_KEY.format(s): round(w, 3) for s, w in enumerate(weights) if s and w}
    if edits:
        info['project_edits'] = len(edits)
    return glb, info


@tool('character_export', 'Export a character for Blender (the window\'s Export > Character glTF…): one skinned GLB in '
      'its rest pose on the game\'s skeleton, with its textures, as the project has it. Named appearances carry their '
      'proportion shape keys; with include_animations the motions the character plays come too (a named character: '
      'about 260 motions, 15 seconds). This is the file character_import and npc_replace_model take back.',
      {'character': {'type': 'string', 'description': 'A character id from character_list, e.g. "npc12" or "fld3"'},
       'include_animations': {'type': 'boolean', 'description': 'Also write the character\'s motions (default true)'}, **GLB_OUT},
      ['character', 'folder'], files=True, worker=True)
def character_export(ctx, a):
    kind, index, entry = _character(ctx, a['character'])
    ctx.host.status(f'MCP: exporting {entry["name"]}…')
    glb, info = _review(_export_character, ctx, kind, entry, a.get('include_animations', True))
    path = _write_glb(ctx, a, _safe(entry['name'], 'character'), glb)
    ctx.host.status(f'MCP: exported {entry["name"]}')
    out = {'written': path, 'character': a['character'], 'name': entry['name'], 'triangles': info.get('triangles'),
           'joints': info.get('joints'), 'textures': info.get('textures'), 'animations': info.get('animations') or 0}
    if info.get('shape_keys'):out['shape_keys'] = info['shape_keys']
    if info.get('project_edits'):out['project_edits_included'] = info['project_edits']
    return out


@tool('character_import', 'Bring an edited character back from Blender (the window\'s Import > Character glTF…; one Undo '
      'step). The file is a GLB from character_export, edited: repainted textures (same size), moved vertices and UVs, '
      'added or removed faces, proportion shape keys of named characters and, with include_animations, edited '
      'animations. The file names its character (keep Custom Properties on in Blender\'s glTF export); `character` is '
      'only needed for a file without them. Bones, materials and texture sizes must stay. Returns each texture and '
      'file that changes and every other character or player class that changes with it. A refusal lists every reason.',
      {'glb_path': GLB_ARG, 'character': {'type': 'string', 'description': 'Only for a file without Caelum provenance: the id from character_list'},
       'include_animations': {'type': 'boolean', 'description': 'Write the file\'s edited animations into the motion files (default true)'},
       'dry_run': DRY_RUN}, ['glb_path'], edit=True, worker=True)
def character_import_tool(ctx, a):
    from . import character_import
    characters = host_catalog(ctx, 'characters')
    selected = _character(ctx, a['character'])[:2] if a.get('character') else None
    animations = a.get('include_animations', True)
    plan = _review(character_import.plan, ctx.report, characters, _model_file(ctx, a['glb_path']), selected, ctx.project,
                   animations=animations)
    target, files = plan['target'], plan.get('files', [])
    out = {'target': target, 'character': f'{plan["kind"]}{plan["index"]}', 'identified_by': plan['routed_by'], 'textures': [], 'files': []}
    for c in plan['changes']:
        out['textures'].append({'texture': c['texture'], 'material': c['material'], 'asset_id': c['asset'],
                                'also_changes': [u for u in c['users'] if u != target] + list(c.get('players', []))})
    for f in files:
        row = {'file': f['asset_name'], 'asset_id': f['asset'], 'part': f['part'],
               'also_changes': [u for u in f['users'] if u != target] + list(f.get('players', []))}
        if f.get('moved'):row['moved_vertices'] = f['moved']
        if f.get('uvs'):row['changed_uvs'] = f['uvs']
        if f.get('motions'):row['motions_rewritten'] = _motion_rows(f['motions'])
        out['files'].append(row)
    if not plan['changes'] and not files:
        out.update(applied=False, note=f'No changes found for {target} ({plan["unchanged_textures"]} textures identical). Nothing was imported.')
        return out
    notes = []
    if plan.get('shapes_moved'):
        notes.append('Proportion shape keys: the class\'s shared shapes in plZsmpnj.afs change, so every character and player of '
                     'this class (and head) is drawn from the edited shapes, each with its own proportions.')
    if any(f.get('motions') for f in files):
        notes.append('Motions: the player motion library is shared: every player and story character of the class group (or '
                     'every player, for lobby and battle motions) moves with the edited motions. Animations the file does not '
                     'have were left as they are.')
    elif plan.get('animations_considered') is False:
        notes.append('Animations were not read (include_animations was false): the motions are unchanged.')
    notes.append('Textures are replaced by content in the built pack; model files are replaced whole. Every character using one '
                 'changes with it. The edited files were read back and checked.')
    out['notes'] = notes
    return _apply(ctx, a, out, lambda: character_import.apply(ctx.project, plan), f'character {target} imported')


@tool('character_part_import', 'Bring a character part back from Blender (the Characters tab\'s Import > glTF…; one Undo '
      'step): a .nj part or a model inside a character BML, exported with export_asset (format glb) and edited: moved '
      'vertices, normals, UVs and vertex colours, same topology. The part file is rewritten whole; every character using it '
      'changes too (listed). A whole character exported with character_export is accepted as well. Keep Custom '
      'Properties on in Blender\'s glTF export.',
      {'glb_path': GLB_ARG, 'dry_run': DRY_RUN}, ['glb_path'], edit=True, worker=True)
def character_part_import(ctx, a):
    from . import character_import, character_parts
    plan = _review(character_parts.plan, ctx.report, ctx.project, _model_file(ctx, a['glb_path']))
    target, files = plan['target'], plan.get('files', [])
    out = {'target': target, 'textures': [], 'files': []}
    for c in plan['changes']:
        out['textures'].append({'texture': c['texture'], 'material': c['material'], 'asset_id': c['asset'],
                                'also_changes': [u for u in c['users'] if u != target] + list(c.get('players', []))})
    for f in files:
        row = {'file': f['asset_name'], 'asset_id': f['asset'], 'part': f['part'],
               'also_changes': [u for u in f['users'] if u != target] + list(f.get('players', []))}
        if f.get('moved'):row['moved_vertices'] = f['moved']
        if f.get('uvs'):row['changed_uvs'] = f['uvs']
        out['files'].append(row)
    if not plan['changes'] and not files:
        out.update(applied=False, note=f'No changes found for {target}. Nothing was imported.')
        return out
    out['notes'] = ['Model files are replaced whole; every character using one changes with it. The edited files were read '
                    'back and checked.']
    return _apply(ctx, a, out, lambda: character_import.apply(ctx.project, plan), f'character part {target} imported')


@tool('npc_replace_model', 'Replace a field NPC\'s model with any Blender model (the window\'s Replace > NPC Model from '
      'GLB…; one Undo step): new topology, materials and textures, skinned to the skeleton of the NPC\'s own '
      'character_export file (keep its armature and bone names; weight the new mesh to them), so its animations still '
      'play. Every material needs an image; new images are added to the NPC\'s texture file. Only for rows of '
      'character_list that list this tool. The model is rebuilt even from an unedited export. Returns triangle and '
      'texture counts, the other NPCs that share the model file, and conversion notes.',
      {'character': {'type': 'string', 'description': 'A field NPC id from character_list, e.g. "fld3"'}, 'glb_path': GLB_ARG, 'dry_run': DRY_RUN},
      ['character', 'glb_path'], edit=True, worker=True)
def npc_replace_model(ctx, a):
    from . import npc_replacement
    kind, index, entry = _character(ctx, a['character'])
    if kind != 'fld':
        raise ToolError('Model replacement is for field NPCs ("fld<N>"). A named appearance is edited with character_import '
                        '(its parts keep their layout for the proportion shapes).')
    reason = _replaceable_npc(entry)
    if reason:
        raise ToolError(f'The model of {entry["name"]} cannot be replaced: {reason}')
    characters = host_catalog(ctx, 'characters')
    plan = _review(npc_replacement.plan, ctx.report, characters, entry, _model_file(ctx, a['glb_path']), _reader(ctx))
    out = {'npc': plan['npc'],
           'model': {'file': plan['model_name'], 'triangles': plan['triangles'], 'stock_triangles': plan['stock_triangles'], 'materials': plan['materials']},
           'textures': {'file': plan['bank_name'], 'new_textures': plan['textures_added']},
           'also_changes': [n['name'] for n in characters['field_npcs'] if n['model_asset'] == plan['model'] and n['name'] != plan['npc']],
           'notes': list(plan['notes']) + ['The model keeps the NPC\'s skeleton, so its animations still play.']}
    return _apply(ctx, a, out, lambda: npc_replacement.apply(ctx.project, plan), f'model of {plan["npc"]} replaced')


# ---- card models (the Creatures and Items tabs, the New Card wizard's Model page) ----

def _card_model(ctx, card_id):
    """What a card draws: its name, the project's new-card entry (or None), the card whose model it uses (itself, or a
    new card's base), and that card's row of card_models ('Creatures' / 'Items'; None for a card without a model)."""
    from . import cards
    data = CardData(ctx)
    record = data.record(card_id)
    catalog = host_catalog(ctx, 'card_models')
    new = data.new.get(card_id)
    base = new['base'] if new else card_id
    tab = 'Creatures' if base in catalog['creatures'] else 'Items' if base in catalog['items'] else None
    row = catalog['creatures' if tab == 'Creatures' else 'items'].get(base) if tab else None
    return {'card': card_id, 'name': cards.name(record), 'title': f'{card_id:03d} · {cards.name(record)}', 'new': new, 'base': base,
            'tab': tab, 'row': row, 'catalog': catalog, 'records': data.records}


def _stock_card_model(ctx, card_id, tool_name):
    info = _card_model(ctx, card_id)
    if info['new'] is not None:
        raise ToolError(f'Card {card_id} is one of the project\'s new cards: it draws the model of its base card {info["base"]}, or '
                        f'its own (card_set_model). {tool_name} works on stock creature and item cards.')
    if info['row'] is None or info['row'].get('model') is None:
        raise ToolError(f'Card {info["title"]} has no 3D model of its own: only creature and item cards have one')
    return info


def _card_actions(ctx, info):
    """{tool: True or the reason it does not apply} for a stock card's model, by the window's rules (gui.build_actions)."""
    from . import card_replacement
    row, creature = info['row'], info['tab'] == 'Creatures'
    if creature:
        replace = True if row.get('format') == 'nj' else 'this creature uses a GX model; its replacement is not supported yet'
        animations = True
    else:
        replace = (True if row.get('format') == 'gj' and row.get('texture') is not None else
                   'this item uses a card texture, not its own texture file' if row.get('texture') is None else
                   'item replacement takes GX item models; this one is a chunk model (its animation can be edited)')
        try:animated = card_replacement.item_animated(ctx.report, row, ctx.project)
        except Exception:animated = False
        animations = True if animated else 'this item has no animation in the game files'
    return {'card_export_model': True, 'card_import_animations': animations, 'card_replace_model': replace}


def _skin_text(ctx, skin):
    """A new card's model in words (the wizard's summary line)."""
    if not skin:return "the base card's model"
    if skin.get('files'):
        return f"an imported model ({skin.get('title', 'model')}; new files in the pack: {', '.join(skin['files'])})"
    if 'item' in skin:return f"the item model of card {skin['item']} (copied into the pack)"
    return f"{skin['bml']} model {skin['model']}"


@tool('card_model_get', 'The 3D model of a creature or item card: its model file and texture file (asset ids), format, '
      'animations, the other cards that draw the same model, and which model tools apply (card_export_model, '
      'card_import_animations, card_replace_model) or why not. For one of the project\'s new cards: the model it '
      'draws now and model_options, the disc models card_set_model can give it.',
      {'card_id': {'type': 'integer'}}, ['card_id'], worker=True)
def card_model_get(ctx, a):
    from . import card_replacement, figure_skins
    info = _card_model(ctx, a['card_id'])
    report, assets = ctx.report, ctx.report['assets']
    out = {'card_id': info['card'], 'name': info['name']}
    row = info['row']
    if info['new'] is not None:
        out.update(new_card=True, base_card=info['base'], kind='item' if info['tab'] == 'Items' else 'creature' if info['tab'] else None,
                   model=_skin_text(ctx, info['new'].get('skin')))
        try:
            options = figure_skins.options(report, info['base'])
            out['model_options'] = [{'option': i, 'label': o['label']} for i, o in enumerate(options)]
        except FormatError as error:
            out['model_options'] = [];out['model_options_note'] = f'{error}. The new card shows its base card\'s model.'
        out['tools'] = {'card_export_model': 'the base card\'s model, the start for a model of its own',
                        'card_set_model': 'a GLB of its own, one of model_options, or the base card\'s model again'}
        return out
    if row is None or row.get('model') is None:
        raise ToolError(f'Card {info["title"]} has no 3D model of its own: only creature and item cards have one')
    creature = info['tab'] == 'Creatures'
    model = assets[row['model']]
    out.update(kind='creature' if creature else 'item',
               model={'asset_id': model['id'], 'name': model['name'],
                      'format': {'nj': 'Ninja chunk model (skinned)', 'gj': 'GX model'}.get(row.get('format'), 'unknown')})
    if creature:
        out['figure_class'] = row.get('class')
        try:
            target = card_replacement.creature_target(report, row, info['title'])
            out['texture_file'] = {'asset_id': target['texture_asset'], 'name': target['texture_name']}
            out['other_files_loading_the_same_textures'] = card_replacement.creature_users(report, target)
        except FormatError as error:
            out['texture_file'] = None;out['texture_note'] = str(error)
        out['animations'] = [m['name'] for m in card_replacement.motion_members(report, row)]
    else:
        out['item_kind'] = row.get('kind')
        out['texture_file'] = ({'asset_id': row['texture'], 'name': assets[row['texture']]['name']} if row.get('texture') is not None else None)
    out['same_model_cards'] = [c for _, c in info['catalog']['by_model'].get(row['model'], []) if c != info['card']]
    out['tools'] = _card_actions(ctx, info)
    return out


@tool('card_export_model', 'Export a card\'s 3D model for Blender (the window\'s Export > Creature glTF… / glTF… on the '
      'Creatures and Items tabs): a creature as a skinned GLB on its skeleton, with its motions when '
      'include_animations is true; an item as its textured model (the four animated items with their animation). As '
      'the project has it. For one of the project\'s new cards it writes the base card\'s model (the wizard\'s Export '
      'the Base Creature / Item), the start for card_set_model. This is the file card_import_animations and '
      'card_replace_model take back.',
      {'card_id': {'type': 'integer'}, 'include_animations': {'type': 'boolean', 'description': 'Also write the motions (default true)'}, **GLB_OUT},
      ['card_id', 'folder'], files=True, worker=True)
def card_export_model(ctx, a):
    from . import card_replacement, figure_skins
    info = _card_model(ctx, a['card_id'])
    report, project = ctx.report, ctx.project
    include = a.get('include_animations', True)
    ctx.host.status(f'MCP: exporting the model of {info["title"]}…')
    if info['new'] is not None:
        glb, details = _review(figure_skins.export_base, report, project, info['base']), {}
        stem = f'base_card_{info["base"]}'
    else:
        _stock_card_model(ctx, a['card_id'], 'card_export_model')
        row = info['row']
        if info['tab'] == 'Creatures':
            glb, details = _review(card_replacement.export_creature, report, project, row, info['title'], motions=include)
        else:
            animated = _review(card_replacement.item_animated, report, row, project)
            glb, details = _review(card_replacement.export_item, report, project, row, info['title'], motions=include and animated)
        stem = _safe(info['name'], 'card')
    path = _write_glb(ctx, a, stem, glb)
    ctx.host.status(f'MCP: exported the model of {info["title"]}')
    out = {'written': path, 'card_id': info['card']}
    for key in ('triangles', 'joints', 'animations'):
        if details.get(key) is not None:out[key] = details[key]
    if info['new'] is not None:out['note'] = f'This is the model of the base card {info["base"]}.'
    return out


@tool('card_import_animations', 'Bring edited animations of a creature or animated item back from Blender (the window\'s '
      'Import > Creature glTF… / Item glTF…; one Undo step). The file is the GLB from card_export_model (with '
      'animations), with animations edited: they are written into the creature\'s motion files or the item model. '
      'Bones you did not change keep the game\'s keys exactly. The model itself is not read: card_replace_model '
      'changes it. A file whose animations match the game\'s changes nothing.',
      {'card_id': {'type': 'integer'}, 'glb_path': GLB_ARG, 'dry_run': DRY_RUN}, ['card_id', 'glb_path'], edit=True, worker=True)
def card_import_animations(ctx, a):
    from . import card_replacement
    info = _stock_card_model(ctx, a['card_id'], 'card_import_animations')
    row, report, project = info['row'], ctx.report, ctx.project
    allowed = _card_actions(ctx, info)['card_import_animations']
    if allowed is not True:
        raise ToolError(f'{info["title"]}: {allowed}')
    data = _model_file(ctx, a['glb_path'])
    plan = _review(card_replacement.plan_creature_motions if info['tab'] == 'Creatures' else card_replacement.plan_item_motions,
                   report, row, data, project, info['title'])
    if plan['refusals']:
        raise ToolError('These animations cannot be written:\n- ' + '\n- '.join(plan['refusals'][:20]))
    out = {'card_id': info['card'], 'card': info['title'], 'animations_in_file': plan['animations'],
           'animations_written': _motion_rows(plan['rows']), 'files': [f['asset_name'] for f in plan['files']]}
    if not plan['files']:
        out.update(applied=False, note=('No animations in this file: export with include_animations true. ' if not plan['animations'] else
                                        f"No changes: the file's {plan['animations']} animation(s) match the game's motions. ") + 'Nothing was changed.')
        return out
    out['notes'] = ['Bones you did not change keep the game\'s keys exactly.']
    return _apply(ctx, a, out, lambda: card_replacement.apply(project, plan), f'animations of {info["title"]} imported')


@tool('card_replace_model', 'Replace the 3D model of a stock creature or item card with any Blender model (the window\'s '
      'Import > Creature GLB… / Replace > Item Model from GLB…; one Undo step). A creature: new topology, materials '
      'and textures skinned to the skeleton of its card_export_model file, so its motions still play; with '
      'include_animations the animations edited in the same file are written too. An item: any static model with its '
      'textures, small enough for the game\'s item model slot. Every card that draws the same model changes. The model '
      'is rebuilt even from an unedited export. Not for the project\'s new cards (card_set_model). Returns counts, '
      'size in the item slot, what else changes, and conversion notes.',
      {'card_id': {'type': 'integer'}, 'glb_path': GLB_ARG,
       'include_animations': {'type': 'boolean', 'description': 'Creatures: also write the file\'s edited animations (default false)'},
       'dry_run': DRY_RUN}, ['card_id', 'glb_path'], edit=True, worker=True)
def card_replace_model(ctx, a):
    from . import card_replacement
    info = _stock_card_model(ctx, a['card_id'], 'card_replace_model')
    row, report, project = info['row'], ctx.report, ctx.project
    allowed = _card_actions(ctx, info)['card_replace_model']
    if allowed is not True:
        raise ToolError(f'{info["title"]}: {allowed}')
    creature = info['tab'] == 'Creatures'
    include = bool(a.get('include_animations')) and creature
    data, reader = _model_file(ctx, a['glb_path']), _reader(ctx)
    if creature:
        plan = _review(card_replacement.plan_creature, report, row, data, reader, info['title'], animations=include, project=project)
    else:
        plan = _review(card_replacement.plan_item, report, row, data, reader, info['title'])
    if plan.get('motion_refusals'):
        raise ToolError('These animations cannot be written (fix them, or pass include_animations: false):\n- '
                        + '\n- '.join(plan['motion_refusals'][:20]))
    out = {'card_id': info['card'], 'card': info['title'],
           'model': {'file': plan['model_name'], 'triangles': plan['triangles'], 'stock_triangles': plan['stock_triangles'], 'materials': plan['materials']},
           'textures': {'file': plan['bank_name'], 'new_textures': plan['textures_added']},
           'same_model_cards_also_change': [c for _, c in info['catalog']['by_model'].get(plan['model'], []) if c != info['card']]}
    notes = list(plan['notes'])
    if plan['kind'] == 'item':
        limit = card_replacement.ITEM_SLOT if plan['slot_bytes'] <= card_replacement.ITEM_SLOT else card_replacement.CAELUM_ITEM_SLOT
        out['item_slot'] = {'bytes_used': plan['slot_bytes'], 'limit': limit, 'caelum_larger_limits': limit != card_replacement.ITEM_SLOT}
        if plan.get('kept_models'):notes.append(f'Its other {plan["kept_models"]} model part(s) (blade, effects) stay as they are.')
    else:
        notes.append('The model keeps the creature\'s skeleton, so its motions still play.')
    if plan.get('users'):out['other_files_loading_the_same_textures'] = plan['users']
    if plan.get('motion_rows'):out['animations_written'] = _motion_rows(plan['motion_rows'])
    out['notes'] = notes
    return _apply(ctx, a, out, lambda: card_replacement.apply(project, plan), f'model of {info["title"]} replaced')


@tool('card_set_model', 'Give one of the project\'s NEW cards a 3D model of its own (the New Card wizard\'s Model page; one '
      'Undo step). Give exactly one of: glb_path, a model made in Blender from the base card\'s card_export_model file '
      '(a creature: on the same skeleton, bones kept; an item: a small static model), stored in the project and '
      'shipped as new files in the pack; option, a number from card_model_get model_options (a disc model with the '
      'same skeleton, or another item\'s model); base_model true, the base card\'s model again. Nothing on the disc '
      'changes and the base card keeps its model. Needs Caelum.',
      {'card_id': {'type': 'integer'}, 'glb_path': GLB_ARG,
       'option': {'type': 'integer', 'description': 'A model_options number from card_model_get'},
       'base_model': {'type': 'boolean', 'description': 'true: draw the base card\'s model again'}}, ['card_id'], edit=True, worker=True)
def card_set_model(ctx, a):
    from . import figure_skins, new_cards
    given = [k for k in ('glb_path', 'option') if a.get(k) is not None] + (['base_model'] if a.get('base_model') else [])
    if len(given) != 1:
        raise ToolError('Give exactly one of glb_path, option or base_model: true')
    info = _card_model(ctx, a['card_id'])
    if info['new'] is None:
        raise ToolError(f'Card {info["title"]} is a stock card: card_replace_model replaces its model. card_set_model is for the '
                        'project\'s new cards (card_new).')
    project, base = ctx.project, info['base']
    if given[0] == 'glb_path':
        source = ctx.in_file(a['glb_path'], MODEL_FILE_LIMIT)
        try:
            skin = _review(figure_skins.import_model, project, base, source.read_bytes(), source.name)
        except (ToolError, FormatError) as error:
            raise ToolError(f'The model could not be imported: {error}') from None
    elif given[0] == 'option':
        options = figure_skins.options(ctx.report, base)
        if not 0 <= a['option'] < len(options):
            raise ToolError(f'option is a model_options number from card_model_get (0-{len(options) - 1})' if options else
                            'No disc model fits this card: give a glb_path')
        chosen = options[a['option']]
        skin = chosen['skin'] if 'skin' in chosen else {'bml': chosen['bml'], 'model': chosen['model']}
    else:
        skin = None
    def apply():
        card = next((dict(c) for c in new_cards.load(project) if c['id'] == info['card']), None)   # the card as it is now
        if card is None:raise ToolError(f'New card {info["card"]} is no longer in the project')
        if skin:card['skin'] = dict(skin)
        else:card.pop('skin', None)
        new_cards.add(project, card)
    out = _apply(ctx, a, {'card_id': info['card'], 'base_card': base}, apply, f'model of new card {info["card"]} set')
    stored = next((c for c in new_cards.load(project) if c['id'] == info['card']), {})
    out['model'] = _skin_text(ctx, stored.get('skin'))
    return out


# ---- props (the Props tab) ----

def _prop(ctx, asset_id, need_row=False):
    """(asset, Props-tab row or None) of a prop model."""
    asset = ctx.asset(asset_id)
    if asset['kind'] != 'Ninja model':
        raise ToolError(f'{asset["name"]} is a {asset["kind"]}, not a model: prop models come from prop_list')
    row = host_catalog(ctx, 'props').get('rows', {}).get(asset_id)
    if row is None and need_row:
        raise ToolError(f'{asset["name"]} is not a prop of the Props tab (prop_list)')
    return asset, row


def _prop_decodes(ctx, row):
    """(animated: its animations are ones the Modkit reads and writes, reason when not)."""
    from . import prop_rig
    if row is None or (row.get('motion') is None and not row.get('paths')):
        return False, ''
    try:
        _, reason = prop_rig.animation_state(ctx.report, row)
        return bool(prop_rig.animated(ctx.report, row)), reason
    except Exception as error:
        return False, str(error)


@tool('prop_list', 'The props of the Props tab: the models the city, the lobby (with its event decorations) and the battle '
      'stages place. Each row: the model\'s asset id (what the prop tools take), its file and texture file, whether it '
      'is animated, and whether prop_replace_model applies. Filter by words or by group (City, Lobby, Lobby '
      'decorations, or a battle stage group).',
      {'search': {'type': 'string'}, 'group': {'type': 'string'}, **PAGING}, worker=True)
def prop_list(ctx, a):
    from . import props
    catalog = host_catalog(ctx, 'props')
    report, assets = ctx.report, ctx.report['assets']
    words = [w.lower() for w in a.get('search', '').split()]
    rows = []
    for row in catalog['rows'].values():
        name = props.title(report, row)
        if a.get('group') and row['group'].lower() != a['group'].lower():continue
        if not all(w in (name + ' ' + row['group'] + ' ' + props.class_summary(row)).lower() for w in words):continue
        out = {'asset_id': row['model'], 'name': name, 'group': row['group'], 'file': assets[row['file']]['name'],
               'texture_file': ({'asset_id': row['bank'], 'name': assets[row['bank']]['name'], 'shared': row.get('bank_kind') == 'shared'}
                                if row.get('bank') is not None else None)}
        if row.get('motion') is not None or row.get('paths'):
            decodes, reason = _prop_decodes(ctx, row)
            out['animated'] = True
            out['prop_import_animation'] = True if decodes else f'no: {reason or "its motion is not one the Modkit writes"}'
        ok, reason = props.replace_supported(report, row)
        out['prop_replace_model'] = True if ok else 'no: ' + reason
        rows.append(out)
    return {'groups': list(catalog['groups']), **page(rows, a)}


@tool('prop_export', 'Export a prop of the Props tab for Blender (the window\'s Export > glTF… there): an animated prop on '
      'its node skeleton (bones model_000, …) in metres, with its motion and flight paths when include_animations is '
      'true; a static prop as its textured model with the texture file the game draws it with. As the project has '
      'it. This is the file prop_import_animation and prop_replace_model take back.',
      {'asset_id': {'type': 'integer', 'description': 'A prop model from prop_list'},
       'include_animations': {'type': 'boolean', 'description': 'Animated props: also write the motion (default true)'}, **GLB_OUT},
      ['asset_id', 'folder'], files=True, worker=True)
def prop_export(ctx, a):
    from . import model_export, prop_rig, props
    asset, row = _prop(ctx, a['asset_id'], need_row=True)
    report, project = ctx.report, ctx.project
    title = props.title(report, row)
    stem = _safe(asset['name'].rsplit('.', 1)[0], 'prop')
    out = {'asset_id': asset['id'], 'prop': title}
    if row.get('motion') is not None or row.get('paths'):
        decodes, reason = _prop_decodes(ctx, row)
        glb, info = _review(prop_rig.export, report, project, row, title, motions=a.get('include_animations', True) and decodes)
        out.update(skeleton=True, joints=info.get('joints'), animations=info.get('animations') or 0)
        if not decodes:out['note'] = f'Its motion cannot be read ({reason}): the file holds the rest pose.'
    else:
        banks, positional = (([report['assets'][row['bank']]], True) if row.get('bank') is not None
                             else model_export.candidate_banks(report['assets'], asset))
        sources = [(bank['name'], _asset_now(ctx, bank['id'])) for bank in banks]
        glb, info = _review(model_export.export, _asset_now(ctx, asset['id']), stem, sources, positional, orient=True)
        out.update(skeleton=False, textures=len(info.get('textures_embedded', [])))
    out['triangles'] = info.get('triangles')
    out['written'] = _write_glb(ctx, a, stem, glb)
    ctx.host.status(f'MCP: exported {title}')
    return out


@tool('prop_import_animation', 'Bring the edited animation of an animated prop back from Blender (in the window, part of '
      'Import > Model GLB…; one Undo step): the GLB from prop_export (with animations), with its motion or flight paths edited. '
      'Bones you did not change keep the game\'s keys exactly; every placement of the prop plays the new motion. The '
      'model itself is not read: prop_replace_model changes it. An unedited file changes nothing.',
      {'asset_id': {'type': 'integer', 'description': 'A prop model from prop_list'}, 'glb_path': GLB_ARG, 'dry_run': DRY_RUN},
      ['asset_id', 'glb_path'], edit=True, worker=True)
def prop_import_animation(ctx, a):
    from . import prop_rig, props
    asset, row = _prop(ctx, a['asset_id'], need_row=True)
    decodes, reason = _prop_decodes(ctx, row)
    if not decodes:
        raise ToolError(f'{asset["name"]} has no animation the Modkit writes' + (f' ({reason})' if reason else ''))
    project = ctx.project
    plan = _review(prop_rig.plan_motions, ctx.report, row, _model_file(ctx, a['glb_path']), project, props.title(ctx.report, row))
    if plan['refusals']:
        raise ToolError('These animations cannot be written:\n- ' + '\n- '.join(plan['refusals'][:20]))
    out = {'asset_id': asset['id'], 'prop': plan['title'], 'animations_in_file': plan['animations'],
           'animations_written': [{'animation': name, 'new_path': True, 'frames': frames} if name.startswith('Path #') else
                                  {'animation': name, 'bones_changed': joints, 'frames': frames} for _, name, joints, frames in plan['rows']],
           'files': [f['asset_name'] for f in plan['files']]}
    if plan.get('notes'):out['notes'] = list(plan['notes'])
    if not plan['files']:
        out.update(applied=False, note=('No animations in this file: export with include_animations true. ' if not plan['animations'] else
                                        "No changes: the file's animation matches the game's motion. ") + 'Nothing was changed.')
        return out
    return _apply(ctx, a, out, lambda: prop_rig.apply_motions(project, plan), f'animation of {plan["title"]} imported')


@tool('prop_replace_model', 'Replace a GX prop model (.gj) with any Blender model and its textures (in the window, part of '
      'Import > Model GLB…; one Undo step): a prop of prop_list, or any .gj model file or BML model member with its '
      'own texture file. New textures are added to the texture file the prop draws with. An animated prop: skin the '
      'model to the skeleton of its prop_export file to keep its parts moving (an unskinned model is drawn by the root '
      'node alone); with include_animations the animation edited in the same file is written too. The model is rebuilt '
      'even from an unedited export. Returns counts, what else uses the texture file, and conversion notes.',
      {'asset_id': {'type': 'integer', 'description': 'The prop model (prop_list), kind "Ninja model", a .gj'}, 'glb_path': GLB_ARG,
       'include_animations': {'type': 'boolean', 'description': 'Animated props, skinned model: also write the edited animation (default false)'},
       'dry_run': DRY_RUN}, ['asset_id', 'glb_path'], edit=True, worker=True)
def prop_replace_model(ctx, a):
    from . import prop_replacement, prop_rig
    asset, row = _prop(ctx, a['asset_id'])
    if not (asset['name'].lower().endswith('.gj') and (asset['depth'] == 0 or asset['locator'][-1].get('op') == 'bml')):
        raise ToolError(f'{asset["name"]}: prop replacement takes GX models (.gj): a model file or a BML model member')
    report, project = ctx.report, ctx.project
    bank_id, users = None, ()
    if row is not None and row.get('bank_kind') in ('shared', 'loaded'):   # a shared or loader-opened texture list (props_tab.prop_bank)
        rows = host_catalog(ctx, 'props')['rows'].values()
        bank_id = row['bank']
        users = sorted({report['assets'][r['model']]['name'] for r in rows if r.get('bank') == row['bank'] and r['model'] != asset['id']})
    moving = row is not None and row.get('motion') is not None
    data, reader = _model_file(ctx, a['glb_path']), _reader(ctx)

    def build():
        rig = moving and prop_rig.is_skinned(data)
        plan = prop_replacement.plan(report, asset['id'], data, reader, bank_id=bank_id, users=users, rig=rig)
        plan['notes'] = list(plan['notes'])
        if moving and not rig:
            plan['notes'].append('This GLB has no skin: the whole model is drawn by the root node, so only the root\'s part of the '
                                 'motion moves it. Model on the skeleton of prop_export to keep the parts moving.')
        plan['motion_files'], plan['motion_rows'] = [], []
        if a.get('include_animations') and rig and _prop_decodes(ctx, row)[0]:
            motions = prop_rig.plan_motions(report, row, data, project)
            if motions['refusals']:
                raise FormatError('Some animations cannot be written: ' + '; '.join(motions['refusals'][:4]))
            plan['motion_files'], plan['motion_rows'] = motions['files'], motions['rows']
        return plan
    plan = _review(build)
    rig = plan.get('rig')
    out = {'asset_id': asset['id'], 'target': plan['target'],
           'model': {'triangles': plan['triangles'], 'draw_lists': plan['meshes'], 'materials': plan['materials'],
                     'drawn_by': (f'{rig["nodes_drawn"]} node(s) of the stock {plan["nodes"]}-node tree, each part following its bone' if rig
                                  else f'the root of the stock {plan["nodes"]}-node tree')},
           'textures': {'file': plan['bank_name'], 'new_textures': plan['textures']}}
    if users:out['other_props_drawing_with_the_same_texture_file'] = list(users)
    notes = list(plan['notes'])
    if rig and rig.get('mixed_triangles'):
        notes.append(f'{rig["mixed_triangles"]:,} triangle(s) have corners on different bones; each follows the bone most of its '
                     'corners use (GX props move whole triangles with one node).')
    if plan['motion_rows']:out['animations_written'] = _motion_rows(plan['motion_rows'])
    out['notes'] = notes
    return _apply(ctx, a, out, lambda: prop_replacement.apply(project, plan), f'prop {plan["target"]} replaced')


# ---- a folder of PNGs into a texture file ----

@tool('import_textures', 'Replace the textures of one container from a folder of PNGs (one Undo step for all of them): the '
      'counterpart of exporting a texture bank. asset_id is a texture bank (kind "GVM texture bank"), an archive of '
      'loose textures (the character texture archives), or a 2D picture package (.pae, the window\'s Import > '
      'Pictures…). Each PNG is named as the export names it: <texture name>.png (or <id>_<name>.png, the flat export). '
      'Every PNG must have the size of the texture it replaces; textures without a file, and PNGs equal to the current '
      'texture, stay as they are. One wrong file refuses the whole call. Returns the textures replaced.',
      {'asset_id': {'type': 'integer', 'description': 'The texture bank, texture archive or 2D package'},
       'folder': {'type': 'string', 'description': 'Full path of the folder holding the PNGs'}, 'dry_run': DRY_RUN},
      ['asset_id', 'folder'], edit=True, worker=True)
def import_textures(ctx, a):
    from PIL import Image
    from . import pae, textures
    asset = ctx.asset(a['asset_id'])
    folder = Path(str(a['folder'])).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ToolError(f'Folder not found (give a full path): {a["folder"]}')
    report, project = ctx.report, ctx.project
    package = asset['kind'] == 'PAE 2D package'
    if package:
        children = pae.picture_assets(report, asset['id'])
        names = pae.names_of(report, project, asset['id'])
    else:
        children = [c for c in report['assets'][asset['id'] + 1:asset['id'] + 4096] if c['parent'] == asset['id'] and c['kind'] == 'GX texture/palette']
        names = [_stem(c) for c in children]
    if not children:
        raise ToolError(f'{asset["name"]} ({asset["kind"]}) holds no textures: give a texture bank (kind "GVM texture bank"), an '
                        'archive of loose textures or a 2D package (.pae). One texture: import_texture.')
    uses = {}
    for name in names:uses[name.lower()] = uses.get(name.lower(), 0) + 1
    banks, rows, refused, same, missing, ambiguous = {}, [], [], 0, 0, []
    for name, child in zip(names, children):
        candidates = [] if package else [folder / f'{child["id"]}_{name}.png']
        if uses[name.lower()] == 1:candidates.append(folder / f'{name}.png')
        elif (folder / f'{name}.png').is_file() and name not in ambiguous:ambiguous.append(name)
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            missing += 1;continue
        try:
            bank_id, index = project.texture_target(child['id'])
            if bank_id not in banks:
                data = _asset_now(ctx, bank_id)
                banks[bank_id] = data if data[:4] == b'GVMH' else textures.single_bank(data)
            reference = textures.image(banks[bank_id], index)
            with Image.open(path) as source:
                if source.format != 'PNG':
                    refused.append(f'{path.name}: not a PNG file');continue
                if source.size != reference.size:
                    refused.append(f'{path.name}: {source.width}x{source.height}, but the texture is {reference.width}x{reference.height} '
                                   '(a PNG must have the size of the texture it replaces)');continue
                if source.convert('RGBA').tobytes() == reference.tobytes():
                    same += 1;continue
        except (FormatError, OSError, ValueError) as error:
            refused.append(f'{path.name}: {error}');continue
        rows.append((name, bank_id, index, path))
    if refused:
        raise ToolError('These files cannot be imported (nothing was changed):\n- ' + '\n- '.join(refused[:40]))
    out = {'target': asset['name'], 'textures_in_it': len(children), 'replaced': [row[0] for row in rows],
           'identical_to_current': same, 'without_a_file': missing}
    if ambiguous:
        out['notes'] = [f'{len(ambiguous)} texture name(s) occur more than once in this container ({", ".join(ambiguous[:6])}): name '
                        'those files <id>_<name>.png with the texture\'s asset id (export_assets with flat: true writes them so).']
    if not rows:
        out.update(applied=False, note='No texture changed: the folder has no PNG that differs from the current textures.')
        return out

    def apply():
        if package:   # the window's Import > Pictures…
            pae.import_pictures(project, asset['id'], folder)
            return
        updated, changes = {}, dict(project.edits)
        for name, bank_id, index, path in rows:   # each as the window's Import > PNG… stores it, in one history point
            if bank_id not in updated:
                project.baseline(bank_id)
                updated[bank_id] = project.bank_bytes(bank_id)
            try:
                updated[bank_id] = textures.import_png(updated[bank_id], index, str(path))
            except FormatError as error:
                raise FormatError(f'{path.name}: {error}') from None
        for bank_id, data in updated.items():
            if data != project.bank_bytes(bank_id):changes[str(bank_id)] = project.store(data)
        project.change(changes)
    return _apply(ctx, a, out, apply, f'{len(rows)} texture(s) of {asset["name"]} replaced')
