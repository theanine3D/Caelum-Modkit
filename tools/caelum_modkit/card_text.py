"""Bounded TextCard page edits; IDs, tokens, layout and trailer stay intact."""
import hashlib
import json
from pathlib import Path
import re

from .formats import FormatError

STRIDE, COUNT = 1024, 754
LANGUAGES = {"E": "English", "F": "French", "G": "German", "J": "Japanese", "S": "Spanish"}


def language(asset):
    match = re.fullmatch(r"TextCard([EFGJS])\.bin", asset["name"])
    if not match:
        raise FormatError("Select a supported TextCard language file")
    return match[1]


def encoding(lang):
    if lang not in LANGUAGES:
        raise FormatError("Unsupported card-text language")
    return "shift_jis" if lang == "J" else "latin-1"


def profile(report, asset, data):
    lang = language(asset)
    if asset["depth"] != 0 or len(asset["locator"]) != 1 or asset["locator"][0]["path"] != asset["name"]:
        raise FormatError("Unsupported card-text container")
    profiles = json.loads(Path(__file__).with_name("source_profiles.json").read_text())["profiles"]
    keys = ("disc_id", "revision", "header_sha256", "fst_sha256")
    known = next((p for p in profiles if all(p["identity"][k] == report["identity"].get(k) for k in keys)), None)
    if known is None or known.get("card_text", {}).get(asset["name"]) != hashlib.sha256(data).hexdigest():
        raise FormatError("Card-text authoring requires a verified stock source profile")
    records(data)
    return lang


def records(data):
    if len(data) != COUNT*STRIDE+4 or data[-4:] != (COUNT*STRIDE).to_bytes(4, "little"):
        raise FormatError("Expected complete TextCard records and unchanged size trailer")
    result = []
    for ordinal in range(COUNT-1):
        row = data[ordinal*STRIDE:(ordinal+1)*STRIDE]
        end = row.find(b"\0")
        if end < 0 or row[:end] != b"\t\t"+str(ordinal+1).encode("ascii"):
            raise FormatError("Invalid card-text ID or record boundary")
        used = len(row.rstrip(b"\0"))
        if used >= STRIDE:
            raise FormatError("Unterminated card-text record")
        pages = row[end+1:used].split(b"\0") if used > end else []
        if len(pages) > 9:
            raise FormatError("Unsupported card-text page count")
        result.append((ordinal+1, row[:end+1], pages))
    if data[(COUNT-1)*STRIDE:COUNT*STRIDE] != b"\xff"+bytes(STRIDE-1):
        raise FormatError("Unsupported card-text sentinel")
    return result


def display(raw, lang):
    try:
        text = raw.decode(encoding(lang), "strict")
        if text.encode(encoding(lang)) != raw:
            raise UnicodeError("Non-round-tripping encoding")
    except UnicodeError as error:
        raise FormatError("Unsupported text encoding; bytes retained read-only") from error
    return text.replace("\\", "\\\\").replace("\t", "\\t")


def encode_display(text, lang):
    if not isinstance(text, str) or len(text) > STRIDE*2:
        raise FormatError("Text page exceeds size limit")
    result, i = [], 0
    while i < len(text):
        char = text[i]
        if char == "\\":
            i += 1
            if i >= len(text) or text[i] not in ("t", "\\"):
                raise FormatError("Retain \\t formatting tokens; use \\\\ for a literal backslash")
            char = "\t" if text[i] == "t" else "\\"
        if ord(char) < 32 and char not in ("\n", "\t") or ord(char) == 127:
            raise FormatError("NUL, CR and other control characters are not editable text")
        result.append(char)
        i += 1
    try:
        return "".join(result).encode(encoding(lang), "strict")
    except UnicodeError as error:
        raise FormatError("Character cannot be encoded in this language") from error


# ---- line width: the card's text box ----
# The formatted card-text drawers break lines only at newlines, never by width (PSO3_CardText_DrawFormattedInScissor
# 80222B4C / ...Alt 80222E38, port render/zz_modkit_cards.c draw_formatted), so a line wider than the text box runs
# past the card (user report 2026-11-11: room for 16 characters). Stock lines are at most 16 characters (English
# 52 lines of 17 with narrow letters such as "will be inflicted": the font is proportional) and Japanese at most 18
# bytes (9 full-width characters; 7,366 lines). The limit counts visible characters: formatting codes and trailing
# spaces do not show. A line exactly as the stock file has it is always accepted.
LINE_LIMIT = 16          # characters (English, French, German, Spanish)
LINE_LIMIT_J = 18        # bytes in Shift-JIS (a full-width character is 2)
_CODES = re.compile(r"\tC.|\t[A-Z]|\t")


def line_limit(lang):
    return LINE_LIMIT_J if lang == "J" else LINE_LIMIT


def limit_text(lang):
    return (f"{LINE_LIMIT_J // 2} full-width (or {LINE_LIMIT_J} half-width) characters" if lang == "J"
            else f"{LINE_LIMIT} characters")


def line_width(line, lang):
    """Visible width of one line of decoded page text (real tab codes): characters, or Shift-JIS bytes for Japanese."""
    visible = _CODES.sub("", line).rstrip(" ")
    if lang == "J":
        try:
            return len(visible.encode("shift_jis"))
        except UnicodeError:
            return 2 * len(visible)
    return len(visible)


def display_line_width(line, lang):
    """line_width of a line as the editors show it (\\t codes and \\\\ written out)."""
    return line_width(line.replace("\\\\", "\x00").replace("\\t", "\t").replace("\x00", "\\"), lang)


_stock_lines = {}


def stock_lines(stock, lang):
    """Every line of the stock file's pages (decoded): lines the game already draws, accepted as they are."""
    key = (hashlib.sha256(stock).hexdigest(), lang)
    if key not in _stock_lines:
        _stock_lines[key] = {line for _, _, pages in records(stock) for page in pages
                             for line in page.decode(encoding(lang), "replace").split("\n")}
    return _stock_lines[key]


def long_lines(page, lang, allowed=frozenset()):
    """[(line number from 1, width, line)] of a decoded page's lines wider than the limit and not in `allowed`."""
    limit = line_limit(lang)
    return [(n, line_width(line, lang), line) for n, line in enumerate(page.split("\n"), 1)
            if line_width(line, lang) > limit and line not in allowed]


def check_lines(raw, lang, allowed=frozenset(), where="This page"):
    """FormatError naming the lines of a page (bytes) that would run past the card's text box."""
    found = long_lines(raw.decode(encoding(lang), "replace"), lang, allowed)
    if found:
        def quote(line):
            visible = _CODES.sub("", line).rstrip(" ")
            return visible if len(visible) <= 40 else visible[:40] + "…"
        shown = "; ".join(f'line {n} has {w} ("{quote(line)}")' for n, w, line in found[:4])
        raise FormatError(f"{where}: a line of card text holds at most {limit_text(lang)}, or it runs past the card: "
                          f"{shown}{' …' if len(found) > 4 else ''}. Break it into two lines.")


def runs(raw):
    """Separate protected tab commands/newlines from editable text runs."""
    return re.split(rb"(\tC[^\x00\t\n]|\t[A-Z]|\t|\n)", raw)


def glyphs(stock, lang):
    return set("".join(page.decode(encoding(lang), "strict") for _, _, pages in records(stock) for page in pages))


def check_page(before, after, lang, supported):
    if not before and not after:
        return
    old, new = runs(before), runs(after)
    if not after or len(old) != len(new) or old[1::2] != new[1::2]:
        raise FormatError("Keep every formatting token, newline and page boundary in its original order")
    if any(b"\t" in part for part in new[::2]):
        raise FormatError("Unrecognized formatting command")
    for a, b in zip(old[::2], new[::2]):
        if len(b) > len(a):
            raise FormatError("A text run exceeds its stock byte budget; shorten it without moving formatting tokens or newlines")
    # Encoding must round trip; new glyphs are limited to observed stock characters.
    try:
        text = after.decode(encoding(lang), "strict")
    except UnicodeError as error:
        raise FormatError("Invalid text encoding") from error
    if text.encode(encoding(lang)) != after or not set(text) <= supported:
        raise FormatError("Text contains a glyph not present in this stock language")
    if encode_display(display(after, lang), lang) != after:
        raise FormatError("Unsupported control or text encoding")


def update(stock, current, lang, card_id, page_index, text):
    original, edited = records(stock), records(current)
    if type(card_id) is not int or not 1 <= card_id < COUNT:
        raise FormatError("Unknown card-text ID")
    _, header, pages = edited[card_id-1]
    if type(page_index) is not int or not 0 <= page_index < len(pages):
        raise FormatError("Select an existing text page")
    after = encode_display(text, lang)
    check_page(original[card_id-1][2][page_index], after, lang, glyphs(stock, lang))
    check_lines(after, lang, stock_lines(stock, lang))
    pages = list(pages);pages[page_index] = after
    row = header + b"\0".join(pages) + b"\0"
    if len(row) > STRIDE:
        raise FormatError("Card text exceeds its fixed record budget")
    start = (card_id-1)*STRIDE
    output = current[:start] + row.ljust(STRIDE, b"\0") + current[start+STRIDE:]
    validate(stock, output, lang)
    return output


def validate(stock, edited, lang):
    original, changed = records(stock), records(edited)
    if stock[(COUNT-1)*STRIDE:] != edited[(COUNT-1)*STRIDE:]:
        raise FormatError("Card-text sentinel/trailer must stay unchanged")
    supported = None
    for (_, header, before), (_, new_header, after) in zip(original, changed):
        if header != new_header or len(before) != len(after):
            raise FormatError("Card-text IDs and page counts must stay unchanged")
        for a, b in zip(before, after):
            if a != b:
                if supported is None:
                    supported = glyphs(stock, lang)
                check_page(a, b, lang, supported)
