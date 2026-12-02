"""Plain-language help for the Card abilities window: what an ability is called, what its magnitude means.

Magnitudes are a small expression language the game evaluates in battle (ported in caelum/port/rules/magnitude.c,
PSO3_CardAbility_ParseMagnitude 80249690 and PSO3_MagnitudeExpr_NextToken 802494BC):
- a number, or a value name (the 39 below, PSO3_MAGVAR_NAMES 8047B278), joined by + - * / and //;
- strictly left to right, without precedence: "2+3*4" is 20;
- "/" divides and rounds half up, "//" divides and rounds down;
- a word that is no value name counts as nothing.
What each value holds is filled by PSO3_CardAbility_BuildVariables 802483EC (rules/cond.c) when the ability runs.

Ability names come from the card's own text (TextCard?.bin): the first page lists the abilities ("\\tCG\\tS" lines,
continued by "\\tCG  " lines) and the later pages describe each one. One ability can use several of the record's
three ability slots and one effect type serves many abilities, so a slot gets a name only when the card has as many
names as active slots (422 of the 575 stock cards with abilities)."""
import collections
import re

from . import card_text, cards

# (value name, what it holds) by number, from PSO3_CardAbility_BuildVariables (rules/cond.c)
VARIABLES = (
    ("f", "the number of your living cards on the field"),
    ("d", "the dice roll"),
    ("ap", "this card's AP"),
    ("tp", "this card's TP"),
    ("hp", "this card's current HP"),
    ("mhp", "this card's maximum HP"),
    ("dm", "the attacking card's attack power (0 for a technique)"),
    ("tdm", "the attacking card's technique power (0 for a physical attack)"),
    ("tf", "the number of your cards that have been destroyed"),
    ("ac", "your remaining ATK points"),
    ("php", "this card's maximum HP (as mhp)"),
    ("dc", "the dice roll (as d)"),
    ("cs", "this card's cost"),
    ("a", "the number of living cards on the field, all teams"),
    ("kap", "the AP of the action cards played with the attack"),
    ("ktp", "the TP of the action cards played with the attack"),
    ("dn", "nothing: the game never sets it, so it is always 0"),
    ("hf", "the number of item and creature cards in your hand"),
    ("df", "the number of your team's cards lost while this card was on the field"),
    ("ff", "the number of living cards on your team"),
    ("ef", "the number of living enemy cards"),
    ("bi", "the number of Native creatures on the field"),
    ("ab", "the number of A.Beast creatures on the field"),
    ("mc", "the number of Machine creatures on the field"),
    ("dk", "the number of Dark creatures on the field"),
    ("sa", "the number of Sword-type items on the field"),
    ("gn", "the number of Gun-type items on the field"),
    ("wd", "the number of Cane-type items on the field"),
    ("tt", "the attacking card's attack power (0 for a technique, as dm)"),
    ("lv", "your team's level (its ATK dice bonus, 0 to 8)"),
    ("adm", "the attacking card's power, physical or technique"),
    ("ddm", "the attack power about to hit this card"),
    ("sat", "the number of Sword-type items on your side"),
    ("edm", "the attack power about to hit the other card (the target or linked card)"),
    ("ldm", "the damage of the last attack after defense"),
    ("rdm", "the damage of the last hit"),
    ("fdm", "the total damage this attack has done"),
    ("ndm", "the number of cards this attack has damaged"),
    ("ehp", "the other card's current HP (the target or linked card)"),
)
NAMES = dict(VARIABLES)
OPERATORS = {"+": "plus", "-": "minus", "*": "times", "/": "divided by (rounded half up)", "//": "divided by (rounded down)"}
TOKEN = re.compile(r"//|[+\-*/]|[0-9]+|[a-z]+|\s+|.")


def explain_magnitude(text):
    """A plain sentence for a magnitude expression, read the way the game reads it (left to right)."""
    text = (text or "").strip()
    if not text:
        return "No magnitude: the ability does not use a number."
    if re.fullmatch(r"-?[0-9]+", text):
        return f"A fixed number: {int(text)}."
    parts, operators, rounding = [], 0, None
    for token in TOKEN.findall(text):
        if token.isspace():
            continue
        if token in OPERATORS:
            if parts and token in ("/", "//"):
                parts[-1] += ","
            parts.append("divided by" if token in ("/", "//") else OPERATORS[token]);operators += 1
            rounding = "rounded half up" if token == "/" else "rounded down" if token == "//" else None
            continue
        if token.isdigit():
            word = token
        elif token in NAMES:
            word = f"{NAMES[token]} ({token})"
        elif token.isalpha():
            word = f"nothing ({token} is no value name)"
        else:
            word = repr(token)
        if rounding:
            word += f", {rounding}";rounding = None
        parts.append(word)
    sentence = " ".join(parts)
    sentence = sentence[0].upper() + sentence[1:]
    if operators > 1:
        sentence += ", worked out left to right"
    return sentence + "."


def glossary():
    """The value names and operators, one per line, for the window's help."""
    lines = ["Operators: + plus, - minus, * times, / divide (rounded half up), // divide (rounded down); "
             "worked out strictly left to right (2+3*4 is 20)."]
    lines += [f"{name}: {meaning}" for name, meaning in VARIABLES]
    return "\n".join(lines)


# ---- names from the card's text ----

def _lines(raw, lang):
    """A page's lines: raw TextCard bytes, or the editor's display text (card_text.display: \\t written as two
    characters, as new cards keep their pages)."""
    if isinstance(raw, (bytes, bytearray)):
        return raw.decode(card_text.encoding(lang), "replace").split("\n")
    return re.sub(r"\\(.)", lambda m: "\t" if m[1] == "t" else m[1], raw).split("\n")


def ability_names(first_page, lang="E"):
    """The ability names the card's first text page lists, in order."""
    names = []
    for line in _lines(first_page, lang):
        if line.startswith("\tCG\tS"):
            names.append(line[5:].strip())
        elif line.startswith("\tCG  ") and names:
            names[-1] += " " + line[5:].strip()
    return names


def ability_descriptions(pages, lang="E"):
    """{ability name: its description} from the card's later text pages (a page that starts with the ability's name;
    "(Continue)" joins the next page)."""
    out, current = {}, None
    for raw in pages[1:]:
        lines = _lines(raw, lang)
        if lines and lines[0].startswith("\tCG\tS"):
            name, body = lines[0][5:].strip(), []
            for line in lines[1:]:
                if line.startswith("\tCG  ") and not body:
                    name += " " + line[5:].strip()
                else:
                    body.append(line)
            current = name;out[current] = []
        else:
            body = lines
        if current is None:
            continue
        out[current] += [line for line in body if line.strip() and line.strip() != "(Continue)"]
    return {name: " ".join(line.strip() for line in body).replace("- ", "-") for name, body in out.items()}


def slot_names(record, first_page, lang="E"):
    """{slot index: ability name} when the card lists one name per active slot, else {}."""
    active = [i for i, slot in enumerate(cards.effect_slots(record)) if cards.active_effect(slot)]
    names = ability_names(first_page, lang) if first_page is not None else []
    return dict(zip(active, names)) if names and len(names) == len(active) else {}


def effect_users(table, text_records, lang="E"):
    """{effect number: Counter of the ability names that use it} over the stock cards whose names line up."""
    pages = {rec[0]: rec[2] for rec in text_records}
    out = collections.defaultdict(collections.Counter)
    for record in cards.records(table):
        ident = int.from_bytes(record[:4], "big")
        if not pages.get(ident):
            continue
        for index, name in slot_names(record, pages[ident][0], lang).items():
            out[cards.effect_slots(record)[index][1]][name] += 1
    return out


def effect_label(number, users):
    """'effect 0x2C (the effect behind Snatch)' from effect_users."""
    names = [name for name, _ in users.get(number, collections.Counter()).most_common(3)]
    return f"effect 0x{number:02X}" + (f" (used by {', '.join(names)})" if names else "")
