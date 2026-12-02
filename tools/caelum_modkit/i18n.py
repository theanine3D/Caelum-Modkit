"""The Modkit's interface language (Language menu): English, Japanese, Spanish, German or French.

The language only changes the Modkit's own interface. It has nothing to do with the disc's region or the game's
language: any disc (PAL, USA, Japan) can be edited in any interface language.

Choice: the saved setting (modkit_settings.json beside recent_projects.json), else the operating system's
interface language when it is one of the five (Windows GetUserDefaultUILanguage; elsewhere LC_ALL / LC_MESSAGES /
LANG / LANGUAGE), else English.

Translation happens where text reaches Tk, so the Modkit's modules keep their English source text:
- widget text / menu labels / canvas text (Misc._options), ttk tabs, tree headings, row text and values
  (ttk._format_optdict), window titles, message boxes, file dialog titles and file-type names, list boxes, and
  display variables (Variable.set) - variables bound to entry fields, combo boxes, spin boxes and check / radio
  buttons keep their raw values, because code reads them back;
- menu entries addressed by their English label (entryconfigure, invoke, ...) find the translated entry;
- the details pane and the Help window call tr() themselves (gui.write_details / show_fields, help_text.text_for).
The tables are translations/<language>.json: {"strings": {english: translated}, "templates": {english with {0},
{1}...: translated}}; templates match text built at run time (f-strings), their values translated when they are
themselves table entries. Text without a translation stays English.
"""
import json
import os
import re
import sys
import threading
from pathlib import Path

LANGUAGES = {'en': 'English', 'ja': '日本語', 'es': 'Español', 'de': 'Deutsch', 'fr': 'Français'}
ORDER = ('en', 'ja', 'es', 'de', 'fr')
DEFAULT = 'en'
FOLDER = Path(__file__).with_name('translations')

_lock = threading.Lock()
_state = {'language': DEFAULT, 'strings': {}, 'reverse': {}, 'buckets': {}, 'loose': [], 'cache': {}}
_inputs = set()          # Tcl names of variables bound to editable widgets (never translated)
_installed = False


# ---- which language ----

def system_language():
    """The operating system's interface language when it is one of LANGUAGES, else None."""
    if sys.platform == 'win32':
        try:
            import ctypes
            langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return {0x09: 'en', 0x11: 'ja', 0x0A: 'es', 0x07: 'de', 0x0C: 'fr'}.get(langid & 0x3FF)
        except Exception:
            return None
    for key in ('LC_ALL', 'LC_MESSAGES', 'LANG', 'LANGUAGE'):
        value = os.environ.get(key, '')
        for part in value.split(':'):
            code = part.split('_', 1)[0].split('.', 1)[0].lower()
            if code in LANGUAGES:
                return code
            if part and part not in ('C', 'POSIX'):
                break
    return None


def settings_path():
    from .gui import recent_projects_file
    return recent_projects_file().with_name('modkit_settings.json')


def saved_language():
    try:
        value = json.loads(settings_path().read_text(encoding='utf-8')).get('language')
        return value if value in LANGUAGES else None
    except (OSError, ValueError, AttributeError):
        return None


def save_language(code):
    if code not in LANGUAGES:
        raise ValueError(f'Unknown language {code}')
    path = settings_path()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):data = {}
    except (OSError, ValueError):
        data = {}
    data['language'] = code
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp');tmp.write_text(json.dumps(data, indent=2), encoding='utf-8');os.replace(tmp, path)


def startup_language():
    """CAELUM_MODKIT_LANGUAGE (tests, troubleshooting), the saved choice, the system language, English."""
    forced = os.environ.get('CAELUM_MODKIT_LANGUAGE', '').lower()
    return forced if forced in LANGUAGES else saved_language() or system_language() or DEFAULT


def current():
    return _state['language']


# ---- tables ----

def _compile(template):
    """A regex that matches text built from an English template ({0}, {1}... any text)."""
    pieces = re.split(r'(\{\d+\})', template)
    pattern, names = '', []
    for piece in pieces:
        m = re.fullmatch(r'\{(\d+)\}', piece)
        if m:
            names.append(int(m.group(1)));pattern += '(.+?)'
        else:
            pattern += re.escape(piece.replace('{{', '{').replace('}}', '}'))
    return re.compile(pattern + r'\Z', re.S), names


def table(code):
    """{'strings': {...}, 'templates': {...}} of a language (empty for English or a missing file)."""
    if code == DEFAULT:
        return {'strings': {}, 'templates': {}}
    path = FOLDER / f'{code}.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'strings': {}, 'templates': {}}
    return {'strings': dict(data.get('strings') or {}), 'templates': dict(data.get('templates') or {})}


def set_language(code):
    """Use a language from now on (text already shown keeps its language until it is shown again)."""
    if code not in LANGUAGES:
        code = DEFAULT
    data = table(code)
    # Pieces with surrounding spaces or line breaks are joined with other text at run time: file them stripped too.
    for kind in ('strings', 'templates'):
        for english, translated in list(data[kind].items()):
            key = english.strip()
            if translated and key and key != english and key not in data[kind]:
                data[kind][key] = translated.strip()
    buckets, loose = {}, []
    for english, translated in data['templates'].items():
        if not translated or '{' not in english:
            continue
        regex, names = _compile(english)
        literal = ' '.join(re.split(r'\{\d+\}', english)).replace('{{', '{').replace('}}', '}')
        words = [w for w in re.findall(r'[^\W\d_]{3,}', literal)]
        entry = (regex, names, translated)
        if words:   # under its longest literal word: a text can only match when it contains that word
            buckets.setdefault(max(words, key=len).lower(), []).append(entry)
        else:
            loose.append(entry)
    with _lock:
        _state.update(language=code, strings=data['strings'],
                      reverse={v: k for k, v in data['strings'].items() if v}, buckets=buckets, loose=loose, cache={})
    return code


def _format(translated, values):
    try:
        return re.sub(r'\{(\d+)\}', lambda m: values[int(m.group(1))] if int(m.group(1)) < len(values) else m.group(0),
                      translated).replace('{{', '{').replace('}}', '}')
    except Exception:
        return None


def tr(text):
    """The current language's text for an English string (unchanged when there is no translation)."""
    if _state['language'] == DEFAULT or not isinstance(text, str) or not text:
        return text
    strings = _state['strings']
    found = strings.get(text)
    if found:
        return found
    cache = _state['cache']
    if text in cache:
        return cache[text]
    result = text
    stripped = text.strip()
    if stripped != text and strings.get(stripped):
        result = text.replace(stripped, strings[stripped])
    elif stripped.endswith(':') and strings.get(stripped[:-1]):   # "View:" from "View"
        result = text.replace(stripped, strings[stripped[:-1]] + ('：' if _state['language'] == 'ja' else ':'))
    else:
        candidates = []
        for word in set(re.findall(r'[^\W\d_]{3,}', text)):
            candidates += _state['buckets'].get(word.lower(), [])
        candidates.sort(key=lambda entry: -len(entry[0].pattern))   # the most specific template first
        for regex, names, translated in candidates + _state['loose']:
            m = regex.match(text)
            if m:
                values = [None] * (max(names) + 1 if names else 0)
                for name, value in zip(names, m.groups()):
                    values[name] = strings.get(value) or (tr(value) if len(value) < len(text) else value)
                formatted = _format(translated, values)
                if formatted:
                    result = formatted;break
        if result == text:
            result = _pieces(text)
    if len(cache) > 20000:
        cache.clear()
    cache[text] = result
    return result


def _pieces(text):
    """A text the tables do not hold whole, built from pieces they do: "A · B" parts, "Label (12)" and
    "Import, Export, View". Unknown pieces stay English; the text is unchanged when no piece is known."""
    strings = _state['strings']
    if ' · ' in text:
        parts = text.split(' · ')
        done = [tr(part) for part in parts]
        if done != parts:
            return ' · '.join(done)
    m = re.fullmatch(r'(.*[^\W\d_].*?) \(([\d,.]+)\)', text, re.S)
    if m and tr(m.group(1)) != m.group(1):
        return '%s (%s)' % (tr(m.group(1)), m.group(2))
    if ', ' in text:
        parts = text.split(', ')
        if all(strings.get(part) for part in parts):
            return ('、' if _state['language'] == 'ja' else ', ').join(strings[part] for part in parts)
    return text

_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=[A-Z"(•])')


def tr_text(text):
    """A longer text built from known pieces: the whole text, else each paragraph, else each line, else each
    sentence of a line translated (texts joined at run time from separately translated sentences)."""
    if _state['language'] == DEFAULT or not isinstance(text, str) or not text:
        return text
    whole = tr(text)
    if whole != text:
        return whole
    def sentences(line):
        out = tr(line)
        if out != line:
            return out
        parts = _SENTENCE.split(line)
        if len(parts) < 2:
            return line
        done = [tr(part) for part in parts]
        if done == parts:
            return line
        out = done[0]
        for i in range(1, len(done)):   # Japanese joins translated sentences directly, English ones with a space
            joined = _state['language'] == 'ja' and done[i - 1] != parts[i - 1] and done[i] != parts[i]
            out += ('' if joined else ' ') + done[i]
        return out
    def lines(paragraph):
        out = tr(paragraph)
        return out if out != paragraph else '\n'.join(sentences(line) for line in paragraph.split('\n'))
    return '\n\n'.join(lines(p) for p in text.split('\n\n'))


def source(text):
    """The English text of a translated string (itself when it is not a translation)."""
    return _state['reverse'].get(text, text) if isinstance(text, str) else text


# ---- Tk boundary ----

_INPUT_WIDGETS = {'entry', 'ttk::entry', 'ttk::combobox', 'spinbox', 'ttk::spinbox', 'checkbutton', 'radiobutton',
                  'ttk::checkbutton', 'ttk::radiobutton', 'scale', 'ttk::scale'}


def _tr_value(value):
    if isinstance(value, str):
        return tr(value)
    if isinstance(value, (tuple, list)):
        return type(value)(tr(v) if isinstance(v, str) else v for v in value)
    return value


def install():
    """Patch tkinter once so text reaching Tk is translated (see the module text)."""
    global _installed
    if _installed:
        return
    _installed = True
    import tkinter as tk
    from tkinter import ttk, messagebox, commondialog

    original_options = tk.Misc._options
    def _options(self, cnf, kw=None):
        def fix(d):
            if not isinstance(d, dict):
                return d
            if any(k in d for k in ('text', 'label')):
                d = dict(d)
                for key in ('text', 'label'):
                    if isinstance(d.get(key), str):d[key] = tr(d[key])
            for key in ('textvariable', 'variable'):
                var = d.get(key)
                if var is not None and getattr(self, 'widgetName', '') in _INPUT_WIDGETS:
                    name = str(var)
                    _inputs.add(name)
                    original = getattr(var, '_i18n_source', None)
                    if original is not None:   # an input variable got a translated value before it was bound: undo
                        try:original_set(var, original)
                        except Exception:pass
            return d
        return original_options(self, fix(cnf), fix(kw) if kw else kw)
    tk.Misc._options = _options

    original_format = ttk._format_optdict
    def _format_optdict(optdict, script=False, ignore=None):
        if isinstance(optdict, dict) and any(k in optdict for k in ('text', 'values')):
            optdict = dict(optdict)
            if isinstance(optdict.get('text'), str):optdict['text'] = tr(optdict['text'])
            if isinstance(optdict.get('values'), (tuple, list)):optdict['values'] = _tr_value(optdict['values'])
        return original_format(optdict, script, ignore)
    ttk._format_optdict = _format_optdict

    original_title = tk.Wm.wm_title
    def wm_title(self, string=None):
        return original_title(self, tr(string) if isinstance(string, str) else string)
    tk.Wm.wm_title = tk.Wm.title = wm_title

    original_show = messagebox._show
    def _show(title=None, message=None, _icon=None, _type=None, **options):
        if 'detail' in options and isinstance(options['detail'], str):options['detail'] = tr(options['detail'])
        # tr_text: a message built from several texts (lines joined at run time) is translated paragraph by
        # paragraph, else line by line, when the whole is not in the tables.
        return original_show(tr(title), tr_text(message), _icon, _type, **options)
    messagebox._show = _show

    original_dialog = commondialog.Dialog.show
    def show(self, **options):
        if isinstance(self.options.get('title'), str):self.options['title'] = tr(self.options['title'])
        if isinstance(options.get('title'), str):options['title'] = tr(options['title'])
        for holder in (self.options, options):
            types = holder.get('filetypes')
            if types:
                holder['filetypes'] = [(tr(a), b) if isinstance(a, str) else (a, b) for a, b in types]
        return original_dialog(self, **options)
    commondialog.Dialog.show = show

    original_set = tk.Variable.set
    def var_set(self, value):
        if isinstance(value, str) and str(self) not in _inputs and _state['language'] != DEFAULT:
            translated = tr(value)
            if translated != value:
                self._i18n_source = value
                return original_set(self, translated)
        self._i18n_source = None
        return original_set(self, value)
    tk.Variable.set = var_set
    tk.Variable.initialize = var_set

    original_listbox_insert = tk.Listbox.insert
    def listbox_insert(self, index, *elements):
        return original_listbox_insert(self, index, *[tr(e) if isinstance(e, str) else e for e in elements])
    tk.Listbox.insert = listbox_insert

    def _index_fix(method):
        original = getattr(tk.Menu, method)
        def wrapped(self, index, *args, **kw):
            if isinstance(index, str):
                translated = tr(index)
                if translated != index:
                    index = translated
            return original(self, index, *args, **kw)
        wrapped.__name__ = method
        setattr(tk.Menu, method, wrapped)
    for method in ('entryconfigure', 'entrycget', 'index', 'invoke', 'type', 'delete', 'entryconfig'):
        _index_fix(method)
