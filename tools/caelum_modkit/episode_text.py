"""Character episode text (the manga cutscenes: Scenario/<kranz|silfer|inolis|lura|endu|break><NN>_<E|J|f|g|s>.bin).

From the game's readers (PAL, Ghidra; the loaded script at object +0x1C):
* PSO3_Table_GetEntryPtr 0x802920A0 / PSO3_Table_GetEntryAddr 0x80292034: table A (the messages) starts at
  0x30 + header[0x00], header[0x04] entries; an entry is the offset of its text from the end of the table.
* PSO3_Table_GetEntryPtrAlt 0x80291FC4 / PSO3_EventScript_AdvanceToOffset 0x80291F58: table B (the script's entry
  points) starts at 0x30 + header[0x08], header[0x0C] entries, offsets into the command stream that follows it.
  (ANALYSIS_PROGRESS Block 104 read +0x08 as "text size" and +0x0C as a "format version"; they are table B's
  position and count.)
* header[0x10] name[0x20]: the .pae art package the episode plays against (Block 105).
* The commands (op 03 = show message N) name messages by index, so messages can change length freely: build()
  rewrites table A and the text (in index order, NUL-terminated, zero padding to 4), sets header[0x08], and keeps
  table B and the commands byte for byte. Rebuilding the unchanged messages reproduces all 145 disc files exactly.
Text: 0x0C starts a page, 0x07 waits for the button (and ends the page), "\\n" breaks a line, "\\t" starts a colour
code (\\tC1 highlight ... \\tC0 normal); Latin-1 in E / f / g / s, Shift-JIS in J. Messages may run a page across
two messages, so the editor shows the codes as tokens: {page} = 0x0C, {wait} = 0x07, \\t = tab, \\\\ = backslash.
"""
import re
import struct

from .formats import FormatError

NAME = re.compile(r"scenario/(kranz|silfer|inolis|lura|endu|break)(\d+)_([ejfgs])\.bin", re.I)
PAGE, WAIT = "{page}", "{wait}"
MAX_MESSAGES = 4096


def is_episode(asset):
    return asset.get("depth", 1) == 0 and bool(NAME.fullmatch(asset["name"]))


def language(name):
    m = NAME.fullmatch(name)
    return m.group(3).upper() if m else "E"


def encoding(lang):
    return "shift_jis" if lang.upper() == "J" else "latin-1"


def parse(data):
    """{'messages': [raw bytes], 'name': text, 'table_b': offset} of an episode script."""
    if len(data) < 0x30:
        raise FormatError("Episode script too small")
    first, count, b_at, b_count = struct.unpack_from(">4I", data, 0)
    if first != 0 or count > MAX_MESSAGES or 0x30 + 4 * count > len(data):
        raise FormatError("Unsupported episode message table")
    if 0x30 + b_at + 4 * b_count > len(data) or b_count > MAX_MESSAGES:
        raise FormatError("Episode entry table out of bounds")
    base = 0x30 + 4 * count
    messages = []
    for i in range(count):
        start = base + struct.unpack_from(">I", data, 0x30 + 4 * i)[0]
        stop = data.find(b"\0", start)
        if start >= 0x30 + b_at or stop < 0 or stop >= 0x30 + b_at:
            raise FormatError("Episode message outside the text area")
        messages.append(data[start:stop])
    return {"messages": messages, "name": data[0x10:0x30].split(b"\0")[0].decode("latin-1"), "table_b": 0x30 + b_at}


def build(data, messages):
    """data with its messages replaced (same count); table B and the command stream unchanged."""
    current = parse(data)
    if len(messages) != len(current["messages"]):
        raise FormatError("An episode keeps its number of messages (the commands show them by number)")
    text, offsets = b"", []
    for raw in messages:
        if not isinstance(raw, (bytes, bytearray)) or b"\0" in raw:
            raise FormatError("A message cannot contain a NUL byte")
        offsets.append(len(text))
        text += bytes(raw) + b"\0"
    body = struct.pack(f">{len(offsets)}I", *offsets) + text
    body += b"\0" * (-len(body) % 4)
    out = data[:8] + struct.pack(">I", len(body)) + data[12:0x30] + body + data[current["table_b"]:]
    from . import music_catalog
    music_catalog.episode_commands(out)   # the command stream still walks to the end of the file
    if parse(out)["messages"] != list(messages):
        raise FormatError("Episode rebuild did not read back")
    return out


def to_display(raw, lang):
    """The editor's text of a raw message."""
    try:
        text = raw.decode(encoding(lang), "strict")
    except UnicodeError as error:
        raise FormatError("This message has bytes the editor cannot show; it stays as it is") from error
    out = []
    for c in text:
        if c == "\\":out.append("\\\\")
        elif c == "\t":out.append("\\t")
        elif c == "\x0c":out.append(PAGE)
        elif c == "\x07":out.append(WAIT)
        elif c in "{}":out.append(c * 2)
        else:out.append(c)
    return "".join(out)


def from_display(text, lang):
    """Raw bytes of an edited message (the reverse of to_display)."""
    if not isinstance(text, str):
        raise FormatError("Message text must be text")
    out, i = [], 0
    while i < len(text):
        if text.startswith(PAGE, i):out.append("\x0c");i += len(PAGE);continue
        if text.startswith(WAIT, i):out.append("\x07");i += len(WAIT);continue
        c = text[i]
        if c in "{}":
            if text[i:i + 2] != c * 2:
                raise FormatError("Use {page} and {wait} as they are; write {{ or }} for a brace")
            out.append(c);i += 2;continue
        if c == "\\":
            nxt = text[i + 1:i + 2]
            if nxt not in ("t", "\\"):
                raise FormatError("Keep \\t colour codes as they are; write \\\\ for a backslash")
            out.append("\t" if nxt == "t" else "\\");i += 2;continue
        if c == "\r":
            i += 1;continue
        if ord(c) < 32 and c != "\n":
            raise FormatError("Control characters other than line breaks are written as {page}, {wait} or \\t")
        out.append(c);i += 1
    try:
        return "".join(out).encode(encoding(lang), "strict")
    except UnicodeError as error:
        raise FormatError(f"A character cannot be written in this language's text ({error.reason})") from error


def texts(data, lang):
    """[editor text or None (bytes it cannot show)] per message."""
    out = []
    for raw in parse(data)["messages"]:
        try:out.append(to_display(raw, lang))
        except FormatError:out.append(None)
    return out


def apply(data, changes, lang):
    """data with {message index: editor text} applied."""
    messages = list(parse(data)["messages"])
    for index, text in changes.items():
        if type(index) is not int or not 0 <= index < len(messages):
            raise FormatError(f"This episode has no message {index}")
        messages[index] = from_display(text, lang)
    return build(data, messages)


def long_lines(raw_messages, lang, limit=None):
    """[(message index, line)] longer than the language's longest stock line (STOCK_WIDTH): the text box does not wrap."""
    limit = limit or STOCK_WIDTH[lang.upper()]
    out = []
    for i, raw in enumerate(raw_messages):
        for line in re.split(rb"[\n\x0c\x07]", raw):
            width = len(line) if lang.upper() == "J" else len(line.decode(encoding(lang), "replace"))
            if width > limit:out.append((i, line.decode(encoding(lang), "replace")))
    return out


def current(report, project, asset_id):
    """The episode script as the project has it."""
    from . import music_catalog
    return music_catalog.current_bytes(report, project, asset_id)


def save(project, asset_id, changes):
    """Store {message index: editor text} in the project as one Undo step (music cues and commands stay). Returns True
    when anything changed."""
    asset = project.report["assets"][asset_id]
    if not is_episode(asset):
        raise FormatError("Select a character episode script (Scenario/<name><NN>_<language>.bin)")
    from . import music_catalog
    updated = apply(current(project.report, project, asset_id), changes, language(asset["name"]))
    return music_catalog._change(project, {asset_id: updated})


# The longest line of the disc's episodes per language (characters; Japanese: Shift-JIS bytes): a warning, not a rule.
STOCK_WIDTH = {"E": 45, "F": 28, "G": 28, "J": 48, "S": 31}
