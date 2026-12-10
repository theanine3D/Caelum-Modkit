"""Story chapter and quest scripts (quest-VM bytecode): labels, readable listing, dialogue, and dialogue edits.

File layout (little-endian): u32 code offset, u32 label-table offset, u32 file size, u32 0xFFFFFFFF, then the
quest name strings; code runs to the label table, whose u32 entries are label offsets relative to the code
(0xFFFFFFFF = unused). Every disc script has code at 0x1D4 and the table running to the end of the file.

Instruction decoding follows the game: the VM (``PSO3_QuestVM_Run`` 0x8010A404, dispatch table 0x80453614 of
{argument decoder, handler}) reads each opcode's inline arguments with that opcode's decoder, so the decoder
fixes the byte layout (quest_ops.json, generated from tools/questvm_table.json / questdis.py; names from
newserv's decoder-verified table). Branches, calls and threads name LABEL NUMBERS, never code offsets, so
changing the length of a string only moves code: rebuilding the label table is enough (``rebuild``).

Dialogue: ``arg_pushs`` (``PSO3_QOp_4E_arg_pushs`` 0x800FF910) pushes a pointer to a string inside the script;
``message`` (``PSO3_QOp_50_message`` 0x801090E4) shows (speaker, text): speakers below 100 are not field
objects, otherwise the field object whose number (NPC OBJECT NUMBER, set WORK 4) equals the speaker says it;
``add_msg`` (0x80108D2C) continues the open message window. The VM measures each string with strlen and
parses its markup (``PSO3_TextMarkup_MeasureAndParse`` 0x8010A1D4): no fixed length limit. Text is Shift-JIS
in Japanese scripts (``_j``) and single-byte elsewhere; markup such as <color 4> and <name hero> is kept as text.
"""
import json, re, struct
from functools import lru_cache
from pathlib import Path

from .formats import FormatError

MESSAGE_OPS = ('message', 'add_msg', 'window_msg', 'mesend', 'message_end')
# Opcodes after which the VM never falls through to the next byte (PSO3_QuestVM_Run 0x8010A404 runs one opcode after
# another from the label it was started at; these end the path or move it to a label).
FLOW_END = {'ret', 'exit', 'jmp', 'switch_jmp'}
# Opcodes the Episode I&II VM does not run with Episode III's arguments (their dispatch tables: USA 0x804C1F58, Europe
# 0x804C6E78, USA Plus 0x804C69D8, Japan Plus 0x804C7100; every other opcode has the same argument decoder as
# 0x80453614): F94D is undefined on the original releases and an argument-list opcode on Plus. Refused in their scripts.
EP3_ONLY_OPS = {0xF94D}
DATA = 'data'   # pseudo-instruction: bytes inside the code area that no path from a label reaches (kept as they are)
PUSH = {'arg_pushr', 'arg_pushl', 'arg_pushb', 'arg_pushw', 'arg_pusha', 'arg_pusho', 'arg_pushs'}
LANGUAGES = {'e': 'English', 'f': 'French', 'g': 'German', 'j': 'Japanese', 's': 'Spanish'}


@lru_cache(None)
def table():
    return json.loads(Path(__file__).with_name('quest_ops.json').read_text(encoding='utf-8'))


@lru_cache(None)
def ops():
    """{opcode: (name, decoder)}, built once (read-only: callers must not change it)."""
    t = table();return {int(k, 16): (v[0], v[1]) for k, v in t['ops'].items()}


def is_script(asset):
    """A quest script file on the disc, or (Episode I&II) a member of a GSL archive (area scripts in gsl_a*.gsl)."""
    steps = asset.get('locator') or [{}]
    member = asset.get('depth', 0) == 1 and len(steps) == 2 and steps[1].get('container') == 'gsl'
    return asset.get('kind') == 'Quest bytecode' and (asset.get('depth', 0) == 0 or member)


def language(name):
    m = re.search(r'_([efgjs])(?:_u)?\.bin$', name.lower())   # _u: Episode I&II Ultimate-mode area scripts
    return m.group(1) if m else 'e'


def encoding(name):
    return 'shift_jis' if language(name) == 'j' else 'latin-1'


class Instruction:
    __slots__ = ('pc', 'op', 'name', 'decoder', 'args', 'end')

    def __init__(self, pc, op, name, decoder, args, end):
        self.pc, self.op, self.name, self.decoder, self.args, self.end = pc, op, name, decoder, args, end


class Script:
    """A decoded script; ``strings`` holds the raw bytes of every string argument (editable)."""

    def __init__(self, data, name='script.bin', game='ep3'):
        if len(data) < 0x20:raise FormatError('Script too small')
        self.data, self.name, self.game = bytes(data), name, game
        self.code_off, self.lab_off, self.size, marker = struct.unpack_from('<IIII', data, 0)
        if marker != 0xFFFFFFFF or not 0x10 <= self.code_off <= self.lab_off <= len(data) or self.size != len(data) or (len(data) - self.lab_off) % 4:
            raise FormatError('Not a quest script (header bounds)')
        self.code = data[self.code_off:self.lab_off]
        self.labels = list(struct.unpack_from('<%dI' % ((len(data) - self.lab_off) // 4), data, self.lab_off))
        try:
            self.instructions = self._decode()
            self.flow = False;self.data_labels = []
            starts = {i.pc for i in self.instructions}
            for number, offset in enumerate(self.labels):   # a linear walk through data can succeed by chance
                if offset != 0xFFFFFFFF and offset not in starts and offset != len(self.code):
                    raise FormatError(f'Label {number} does not start an instruction')
        except FormatError as linear:
            if game != 'ep12':raise   # Episode III scripts all decode linearly: anything else is a broken script
            # Some Episode I&II scripts keep bytes the game never runs between a ret and the next label (e.g.
            # battle_mlt_stg7_e.bin 0x26-0x65); a linear walk misreads them. Decode what the VM can reach instead.
            self.instructions = self._decode_flow(linear)
            self.flow = True
        starts = {i.pc for i in self.instructions}
        for number, offset in enumerate(self.labels):
            if offset != 0xFFFFFFFF and offset not in starts and offset != len(self.code):
                raise FormatError(f'Label {number} does not start an instruction')
        self.by_offset = {}
        for number, offset in enumerate(self.labels):
            if offset != 0xFFFFFFFF:self.by_offset.setdefault(offset, []).append(number)

    def _decode(self):
        out = [];pc = 0
        while pc < len(self.code):
            ins = self._one(pc);out.append(ins);pc = ins.end
        return out

    def _decode_flow(self, linear):
        """Instructions and DATA items when a linear decode fails: the code area cut at every label offset.

        Episode I&II keep bytes PSO3_QuestVM_Run 0x8010A404 never runs inside the code area: data tables that labels
        point at (floats, counts; quest26 0x5488..) and older inline-argument code its decoders, the same on Episode
        I&II and III, cannot read (battle_mlt_stg7 'cb <int> <int> "rule 1"'). Each label segment decodes linearly;
        if it fails, or an instruction would run past the next label, the segment keeps its instructions up to its
        last ret / exit / jmp / switch_jmp and the rest becomes one DATA item, written back byte for byte."""
        cuts = sorted({o for o in self.labels if o != 0xFFFFFFFF and o <= len(self.code)} | {0, len(self.code)})
        out, data_labels = [], set()
        for a, b in zip(cuts, cuts[1:]):
            seg, pc, keep, kept_end = [], a, 0, a
            try:
                while pc < b:
                    ins = self._one(pc)
                    if ins.end > b:raise FormatError('instruction runs past the next label')
                    seg.append(ins);pc = ins.end
                    if ins.name in FLOW_END:keep, kept_end = len(seg), pc
                keep, kept_end = len(seg), b
            except FormatError:
                data_labels.add(kept_end)
            out += seg[:keep]
            if kept_end < b:out.append(Instruction(kept_end, None, DATA, None, [('x', self.code[kept_end:b])], b))
        if not any(i.name != DATA for i in out):raise linear
        data_starts = {i.pc for i in out if i.name == DATA}
        self.data_labels = sorted(n for n, o in enumerate(self.labels) if o != 0xFFFFFFFF and o in data_starts)
        return out

    def _one(self, pc):
        table_ops, signatures = ops(), table()['signatures'];code = self.code
        if True:
            start = pc;b = code[pc];pc += 1
            if b in (0xF8, 0xF9):
                if pc >= len(code):raise FormatError(f'Truncated opcode at {start:#x}')
                b = (b << 8) | code[pc];pc += 1
            if b not in table_ops:raise FormatError(f'Undefined opcode {b:04X} at code offset {start:#x}')
            name, decoder = table_ops[b];args = []
            try:
                for k in signatures[decoder]:
                    if k == 'b':args.append(('b', code[pc]));pc += 1
                    elif k == 'h':args.append(('h', struct.unpack_from('<H', code, pc)[0]));pc += 2
                    elif k == 'w':args.append(('w', struct.unpack_from('<I', code, pc)[0]));pc += 4
                    elif k == 's':
                        end = code.index(b'\0', pc);args.append(('s', code[pc:end]));pc = end + 1
                    elif k == 'L':
                        n = code[pc];pc += 1;args.append(('L', list(struct.unpack_from('<%dH' % n, code, pc))));pc += 2 * n
                    elif k == 'R':
                        n = code[pc];pc += 1;args.append(('R', list(code[pc:pc + n])));pc += n
            except (IndexError, ValueError, struct.error):
                raise FormatError(f'Truncated arguments of {name} at code offset {start:#x}')
            if pc > len(code):raise FormatError(f'Truncated arguments of {name} at code offset {start:#x}')
            return Instruction(start, b, name, decoder, args, pc)

    # ---- reading ----
    def title(self):
        return self.data[0x14:0x34].split(b'\0')[0].decode('latin-1')

    def text(self, raw):
        return raw.decode(encoding(self.name), errors='replace')

    def used_labels(self):
        return sorted(n for n, o in enumerate(self.labels) if o != 0xFFFFFFFF)

    def label_ranges(self):
        """{label: (first instruction index, end index)}: a label's block runs to the next labelled instruction."""
        marks = sorted({i for i, ins in enumerate(self.instructions) if ins.pc in self.by_offset})
        index_of = {ins.pc: i for i, ins in enumerate(self.instructions)};out = {}
        for n in self.used_labels():
            first = index_of.get(self.labels[n], len(self.instructions))
            later = [m for m in marks if m > first];out[n] = (first, later[0] if later else len(self.instructions))
        return out

    def dialogue(self):
        """[{string, label, op, speaker, text}] for every string argument, in code order. ``string`` numbers the
        string arguments of the script (the key for ``rebuild``); ``op`` is the instruction that consumes it
        (message / add_msg / window_msg / ...); ``speaker`` the message's first pushed value when constant."""
        label_of = {};current = None
        for i, ins in enumerate(self.instructions):
            if ins.pc in self.by_offset:current = self.by_offset[ins.pc][0]
            label_of[i] = current
        out = [];pending = [];number = 0
        for i, ins in enumerate(self.instructions):
            for kind, value in ins.args:
                if kind == 's':
                    out.append({'string': number, 'label': label_of[i], 'op': ins.name, 'speaker': None, 'text': self.text(value), 'index': i})
                    number += 1
            if ins.name in PUSH:
                pending.append((ins, out[-1] if ins.name == 'arg_pushs' else None))
                continue
            if ins.decoder == table()['arglist_decoder']:
                strings = [entry for _, entry in pending if entry is not None]
                for entry in strings:entry['op'] = ins.name
                if ins.name == 'message' and pending and pending[0][0].name == 'arg_pushl':
                    for entry in strings:entry['speaker'] = pending[0][0].args[0][1]
                pending = []
        return out

    def summary(self, label, dialogue=None):
        """One line for a label: its first dialogue line, or what it mainly does."""
        lines = [d for d in (dialogue or self.dialogue()) if d['label'] == label]
        if lines:return lines[0]['text'].replace('\n', ' ')[:70]
        first, end = self.label_ranges()[label]
        names = [i.name for i in self.instructions[first:end] if i.name not in PUSH and i.name not in ('ret', 'nop', DATA)]
        return ', '.join(dict.fromkeys(names[:6])) if names else '(empty)'

    def listing(self, label):
        """Readable lines for one label's block (arguments of argument-list opcodes folded in)."""
        first, end = self.label_ranges()[label];out = [];pending = []
        arglist = table()['arglist_decoder']
        for ins in self.instructions[first:end]:
            args = self.format_args(ins)
            if ins.name in PUSH:
                pending.append(args);continue
            if ins.decoder == arglist:args = ', '.join(pending);pending = []
            out.append((ins.pc, ins.name, args))
        return out

    def format_args(self, ins):
        t = table();parts = []
        for k, (kind, value) in enumerate(ins.args):
            last = k == len(ins.args) - 1
            if kind == 'b':parts.append(str(value) if ins.name == 'arg_pushb' else f'r{value}')
            elif kind == 'h':
                label = (last and ins.decoder in t['label_tail']) or ins.name in t['label_names'] or (ins.decoder == '0x80109dc8' and k == 0)
                parts.append(f'label {value}' if label else str(value))
            elif kind == 'w':
                signed = value - (1 << 32) if value & 0x80000000 else value
                as_float = struct.unpack('<f', struct.pack('<I', value))[0]
                if ins.name.startswith('f') or (abs(as_float) > 1e-3 and abs(as_float) < 1e6 and not 0 <= signed < 0x100000):
                    parts.append(f'{as_float:g}')
                else:parts.append(str(signed))
            elif kind == 's':parts.append('"' + self.text(value).replace('\n', '\\n') + '"')
            elif kind == 'L':parts.append('[' + ', '.join(f'label {x}' for x in value) + ']')
            elif kind == 'R':parts.append('[' + ', '.join(f'r{x}' for x in value) + ']')
            elif kind == 'x':parts.append(f'{len(value)} byte(s) never run: ' + value.hex(' '))
        return ', '.join(parts)

    def jumps_to(self):
        """{label: [labels whose code branches/calls/threads to it]}."""
        t = table();out = {}
        ranges = self.label_ranges();owner = {}
        for label, (first, end) in ranges.items():
            for i in range(first, end):owner.setdefault(i, label)
        for i, ins in enumerate(self.instructions):
            for k, (kind, value) in enumerate(ins.args):
                last = k == len(ins.args) - 1
                targets = []
                if kind == 'h' and ((last and ins.decoder in t['label_tail']) or ins.name in t['label_names'] or (ins.decoder == '0x80109dc8' and k == 0)):
                    targets = [value]
                elif kind == 'L':targets = value
                for target in targets:out.setdefault(target, []).append(owner.get(i))
        return out

    # ---- editing ----
    def rebuild(self, texts):
        """Bytes with string arguments replaced ({string number: new text}); labels re-pointed."""
        enc = encoding(self.name);replaced = {}
        for number, text in texts.items():
            if '\0' in text:raise FormatError('Dialogue cannot contain a NUL character')
            try:replaced[number] = text.encode(enc)
            except UnicodeEncodeError as error:
                raise FormatError(f'Line {number}: "{error.object[error.start:error.end]}" cannot be written in this script\'s text encoding ({enc})')
        code = bytearray();moved = {};number = 0
        for ins in self.instructions:
            moved[ins.pc] = len(code)
            raw = self.code[ins.pc:ins.end]
            if any(kind == 's' for kind, _ in ins.args):
                # Re-emit: opcode bytes, then arguments with replaced strings.
                head = self.code[ins.pc:ins.pc + (2 if ins.op > 0xFF else 1)];body = bytearray(head);pos = ins.pc + len(head)
                for kind, value in ins.args:
                    if kind == 's':
                        body += replaced.get(number, value) + b'\0';pos += len(value) + 1;number += 1
                    else:
                        size = {'b': 1, 'h': 2, 'w': 4}.get(kind)
                        if size is None:size = 1 + len(value) * (2 if kind == 'L' else 1)
                        body += self.code[pos:pos + size];pos += size
                raw = bytes(body)
            code += raw
        moved[len(self.code)] = len(code)
        labels = [o if o == 0xFFFFFFFF else moved[o] for o in self.labels]
        head = bytearray(self.data[:self.code_off]);lab_off = self.code_off + len(code)
        out = head + code + struct.pack('<%dI' % len(labels), *labels)
        struct.pack_into('<II', out, 4, lab_off, len(out))
        return bytes(out)


def data_blocks(script):
    """The raw blocks (bytes the VM never runs) of a script, in order."""
    return [bytes(i.args[0][1]) for i in script.instructions if i.name == DATA]


def validate(data, name, game='ep3', original=None):
    """An edited script must decode completely, with every label on an instruction. On Episode I&II (whose scripts
    may hold raw blocks) the edited script must keep exactly the original's raw blocks: an edit that breaks an
    instruction would otherwise read as raw bytes and reach the game as code it cannot run."""
    script = Script(data, name, game)
    if game == 'ep12' and original is not None and data_blocks(script) != data_blocks(Script(original, name, game)):
        raise FormatError('The edit changes the bytes this game never runs as code, or leaves code the quest VM cannot '
                          'read; keep the data lines as they are and check the edited instructions')
    return data


def apply(project, asset_id, data):
    """Store an edited script as one Undo step (unchanged = edit removed)."""
    from .scene_import import Reader
    asset = project.report['assets'][asset_id]
    if not is_script(asset):raise FormatError('Select a quest / story script (.bin)')
    from .game_profiles import game
    project.editable_asset(asset_id)
    reader = Reader(project.report, project);edits = dict(project.edits);original = reader.read(asset_id, False)
    validate(data, asset['name'], game(project.report), original)
    if data == original:edits.pop(str(asset_id), None)
    else:edits[str(asset_id)] = project.store(data)
    if str(asset_id) not in project.state['stock']:project.state['stock'][str(asset_id)] = project.store(original)
    project.change(edits)


def chapter_files(report, name):
    """For a chapter script or set: the NPC set, object set and scripts of the same chapter (asset dicts)."""
    m = re.match(r'(scenario/[^/]+/map_city_scenario_[hd]_\d+|scenario/battle_(?:on|off)/map_city_(?:on|off)_battle)', name.lower())
    if not m:return {}
    stem = m.group(1);out = {'scripts': {}}
    for a in report['assets']:
        low = a['name'].lower()
        if a['depth'] or not low.startswith(stem):continue
        if low.endswith('_e.dat'):out['npcs'] = a
        elif low.endswith('_o.dat'):out['objects'] = a
        elif low.endswith('.bin') and is_script(a):out['scripts'][language(low)] = a
    return out


# ---- assembler: script text <-> instructions <-> bytes ----
#
# Text form: one instruction per line ("name arg, arg, ..."), "label N:" lines before the instruction a label
# points to, "#" comments. Argument syntax follows each opcode's decoder signature: b = rN (or a number),
# h = number or "label N", w = integer (decimal/0x hex) or float (with "." / "e"), s = "text" with \n \t \" \\
# and \xNN escapes, L = [label N, ...], R = [rN, ...]. Argument-list opcodes take the arg_push* lines before them.

def _float_text(bits):
    value = struct.unpack('<f', struct.pack('<I', bits))[0]
    if value != value or value in (float('inf'), float('-inf')):return f'{bits:#010x}'
    text = repr(value)
    for digits in range(1, 10):
        candidate = f'{value:.{digits}g}'
        if struct.pack('<f', float(candidate)) == struct.pack('<I', bits):text = candidate;break
    if not any(c in text for c in '.e'):text += '.0'
    return text


def _string_text(raw, enc):
    out = []
    for ch in raw.decode(enc, errors='surrogateescape'):
        if 0xDC80 <= ord(ch) <= 0xDCFF:out.append('\\x%02x' % (ord(ch) - 0xDC00))
        elif ch == '\\':out.append('\\\\')
        elif ch == '"':out.append('\\"')
        elif ch == '\n':out.append('\\n')
        elif ch == '\t':out.append('\\t')
        elif ord(ch) < 32:out.append('\\x%02x' % ord(ch))
        else:out.append(ch)
    return '"' + ''.join(out) + '"'


def _is_label_arg(ins_name, decoder, k, count):
    t = table()
    return (k == count - 1 and decoder in t['label_tail']) or ins_name in t['label_names'] or (decoder == '0x80109dc8' and k == 0)


def instruction_text(script, ins):
    if ins.name == DATA:   # bytes the VM never runs: written back unchanged
        return DATA + ' ' + ins.args[0][1].hex(' ')
    enc = encoding(script.name);parts = []
    for k, (kind, value) in enumerate(ins.args):
        if kind == 'b':parts.append(str(value) if ins.name == 'arg_pushb' else f'r{value}')
        elif kind == 'h':parts.append(f'label {value}' if _is_label_arg(ins.name, ins.decoder, k, len(ins.args)) else str(value))
        elif kind == 'w':
            signed = value - (1 << 32) if value & 0x80000000 else value
            as_float = struct.unpack('<f', struct.pack('<I', value))[0]
            floaty = ins.name.startswith('f') or (abs(as_float) > 1e-3 and abs(as_float) < 1e6 and not -0x100000 < signed < 0x100000)
            parts.append(_float_text(value) if floaty else str(signed))
        elif kind == 's':parts.append(_string_text(value, enc))
        elif kind == 'L':parts.append('[' + ', '.join(f'label {x}' for x in value) + ']')
        elif kind == 'R':parts.append('[' + ', '.join(f'r{x}' for x in value) + ']')
    return ins.name + (' ' + ', '.join(parts) if parts else '')


def program(script):
    """[('label', n) | Instruction] in code order; labels at the end of the code come last."""
    out = []
    for ins in script.instructions:
        for n in sorted(script.by_offset.get(ins.pc, [])):out.append(('label', n))
        out.append(ins)
    for n in sorted(script.by_offset.get(len(script.code), [])):out.append(('label', n))
    return out


def to_text(script, items=None):
    lines = []
    for item in (program(script) if items is None else items):
        if isinstance(item, tuple):
            if lines and not lines[-1].startswith('label '):lines.append('')
            lines.append(f'label {item[1]}:')
        else:lines.append('  ' + instruction_text(script, item))
    return '\n'.join(lines) + '\n'


def _split_args(text, line_no):
    """Split on top-level commas (outside quotes and brackets)."""
    parts, cur, depth, quote, escape = [], [], 0, False, False
    for ch in text:
        if quote:
            cur.append(ch)
            if escape:escape = False
            elif ch == '\\':escape = True
            elif ch == '"':quote = False
            continue
        if ch == '"':quote = True;cur.append(ch)
        elif ch == '[':depth += 1;cur.append(ch)
        elif ch == ']':depth -= 1;cur.append(ch)
        elif ch == ',' and depth == 0:parts.append(''.join(cur).strip());cur = []
        else:cur.append(ch)
    if quote or depth:raise FormatError(f'Line {line_no}: unclosed quote or bracket')
    parts.append(''.join(cur).strip())
    return parts


def _strip_comment(line):
    quote = escape = False
    for i, ch in enumerate(line):
        if quote:
            if escape:escape = False
            elif ch == '\\':escape = True
            elif ch == '"':quote = False
        elif ch == '"':quote = True
        elif ch == '#':return line[:i]
    return line


def _parse_string(token, enc, line_no):
    if len(token) < 2 or token[0] != '"' or token[-1] != '"':raise FormatError(f'Line {line_no}: expected "text"')
    body = token[1:-1];out = bytearray();i = 0;chunk = []
    def flush():
        if chunk:
            try:out.extend(''.join(chunk).encode(enc))
            except UnicodeEncodeError as error:
                raise FormatError(f'Line {line_no}: "{error.object[error.start:error.end]}" cannot be written in this script\'s encoding ({enc})')
            chunk.clear()
    escapes = {'n': '\n', 't': '\t', '"': '"', '\\': '\\'}
    while i < len(body):
        ch = body[i]
        if ch == '\\' and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in escapes:chunk.append(escapes[nxt]);i += 2;continue
            if nxt == 'x' and re.fullmatch(r'[0-9a-fA-F]{2}', body[i + 2:i + 4]):flush();out.append(int(body[i + 2:i + 4], 16));i += 4;continue
            raise FormatError(f'Line {line_no}: unknown escape \\{nxt}')
        if ch == '"':raise FormatError(f'Line {line_no}: write a quote inside text as \\"')
        chunk.append(ch);i += 1
    flush()
    if 0 in out:raise FormatError(f'Line {line_no}: text cannot contain \\x00')
    return bytes(out)


def _number(token, line_no, what):
    try:return int(token, 0)
    except ValueError:raise FormatError(f'Line {line_no}: {what} expected, got "{token}"')


def parse_text(text, name):
    """Items from script text (see the assembler notes above)."""
    t = table();by_name = {v[0]: (int(k, 16), v[1]) for k, v in t['ops'].items()};enc = encoding(name)
    items = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw).strip()
        if not line:continue
        m = re.fullmatch(r'label\s+(\d+)\s*:', line)
        if m:items.append(('label', int(m.group(1))));continue
        name_part, _, rest = line.partition(' ')
        if name_part == DATA:
            try:raw = bytes.fromhex(rest.strip())
            except ValueError:raise FormatError(f'Line {line_no}: data takes hex bytes ("data 00 f8 91")')
            if not raw:raise FormatError(f'Line {line_no}: data without bytes')
            items.append(Instruction(-1, None, DATA, None, [('x', raw)], -1));continue
        if name_part not in by_name:raise FormatError(f'Line {line_no}: unknown instruction "{name_part}"')
        op, decoder = by_name[name_part];signature = t['signatures'][decoder]
        tokens = _split_args(rest.strip(), line_no) if rest.strip() else []
        if len(tokens) != len(signature):
            raise FormatError(f'Line {line_no}: {name_part} takes {len(signature)} inline argument(s), got {len(tokens)}')
        args = []
        for kind, token in zip(signature, tokens):
            if kind == 'b':
                value = _number(token[1:], line_no, 'register') if re.fullmatch(r'r\d+', token) else _number(token, line_no, 'byte')
                if not 0 <= value <= 0xFF:raise FormatError(f'Line {line_no}: {token} out of range 0-255')
            elif kind == 'h':
                m2 = re.fullmatch(r'label\s+(\d+)', token);value = int(m2.group(1)) if m2 else _number(token, line_no, 'number')
                if not 0 <= value <= 0xFFFF:raise FormatError(f'Line {line_no}: {token} out of range 0-65535')
            elif kind == 'w':
                if re.fullmatch(r'[+-]?(0x[0-9a-fA-F]+|\d+)', token):
                    value = int(token, 0)
                    if not -(1 << 31) <= value < (1 << 32):raise FormatError(f'Line {line_no}: {token} does not fit 32 bits')
                    value &= 0xFFFFFFFF
                else:
                    try:value = struct.unpack('<I', struct.pack('<f', float(token)))[0]
                    except (ValueError, OverflowError, struct.error):raise FormatError(f'Line {line_no}: number expected, got "{token}"')
            elif kind == 's':value = _parse_string(token, enc, line_no)
            else:
                if not (token.startswith('[') and token.endswith(']')):raise FormatError(f'Line {line_no}: expected [ ... ] list')
                entries = [e.strip() for e in token[1:-1].split(',') if e.strip()]
                pattern = r'label\s+(\d+)' if kind == 'L' else r'r(\d+)'
                value = []
                for e in entries:
                    m2 = re.fullmatch(pattern, e)
                    if not m2:raise FormatError(f'Line {line_no}: "{e}" is not a {"label" if kind == "L" else "register"}')
                    value.append(int(m2.group(1)))
                limit = 0xFFFF if kind == 'L' else 0xFF
                if len(value) > 0xFF or any(v > limit for v in value):raise FormatError(f'Line {line_no}: list too long or value out of range')
            args.append((kind, value))
        items.append(Instruction(-1, op, name_part, decoder, args, -1))
    return items


def _encode(ins):
    if ins.name == DATA:return bytes(ins.args[0][1])
    out = bytearray(struct.pack('>H', ins.op) if ins.op > 0xFF else bytes([ins.op]))
    for kind, value in ins.args:
        if kind == 'b':out.append(value)
        elif kind == 'h':out += struct.pack('<H', value)
        elif kind == 'w':out += struct.pack('<I', value)
        elif kind == 's':out += value + b'\0'
        elif kind == 'L':out.append(len(value));out += struct.pack('<%dH' % len(value), *value)
        elif kind == 'R':out.append(len(value));out += bytes(value)
    return bytes(out)


def stock_missing(script):
    """Label numbers the script's own instructions reference but its label table does not define."""
    defined = {n for n, o in enumerate(script.labels) if o != 0xFFFFFFFF}
    out = set()
    for ins in script.instructions:
        for k, (kind, value) in enumerate(ins.args):
            if kind == 'h' and _is_label_arg(ins.name, ins.decoder, k, len(ins.args)) and value not in defined:out.add(value)
            if kind == 'L':out |= {v for v in value if v not in defined}
    return out


def assemble(script, items):
    """Bytes for items (labels + instructions), keeping the script's header and label-table length (grown when
    new label numbers are used). Every referenced label must be defined; none defined twice."""
    code = bytearray();offsets = {}
    if getattr(script, 'game', 'ep3') == 'ep12':
        bad = sorted({i.name for i in items if not isinstance(i, tuple) and i.op in EP3_ONLY_OPS})
        if bad:raise FormatError(f'{", ".join(bad)} is an Episode III instruction; the Episode I&II quest VM does not run it')
    for item in items:
        if isinstance(item, tuple):
            if item[1] in offsets:raise FormatError(f'label {item[1]} is defined twice')
            if item[1] > 0xFFFF:raise FormatError(f'label {item[1]} is above 65535')
            offsets[item[1]] = len(code)
        else:code += _encode(item)
    missing = set()
    for item in items:
        if isinstance(item, tuple):continue
        for k, (kind, value) in enumerate(item.args):
            if kind == 'h' and _is_label_arg(item.name, item.decoder, k, len(item.args)) and value not in offsets:missing.add(value)
            if kind == 'L':missing |= {v for v in value if v not in offsets}
    missing -= stock_missing(script)   # references the original script already left undefined (kept as they are)
    if missing:raise FormatError('Undefined label(s) referenced: ' + ', '.join(map(str, sorted(missing)[:12])))
    count = max([len(script.labels)] + [n + 1 for n in offsets])
    labels = [offsets.get(n, 0xFFFFFFFF) for n in range(count)]
    out = bytearray(script.data[:script.code_off]) + code + struct.pack('<%dI' % count, *labels)
    struct.pack_into('<II', out, 4, script.code_off + len(code), len(out))
    return bytes(out)


def label_block(script, label):
    """(start, end, items): one label's label line(s) and instructions up to the next label."""
    items = program(script);start = items.index(('label', label))
    while start > 0 and isinstance(items[start - 1], tuple):start -= 1   # labels sharing the instruction
    end = start
    while end < len(items) and isinstance(items[end], tuple):end += 1
    while end < len(items) and not isinstance(items[end], tuple):end += 1
    return start, end, items


def replace_block(script, label, text):
    """Bytes with one label's block replaced by text (which may define further labels)."""
    start, end, items = label_block(script, label)
    new = parse_text(text, script.name)
    if ('label', label) not in new:raise FormatError(f'The edited block must keep its "label {label}:" line')
    return assemble(script, items[:start] + new + items[end:])
