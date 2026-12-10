"""Episode I&II Creatures and Items tabs: the enemy and boss models and the weapon, shield and mag models of an Episode
I&II disc, found the way the game finds them (pso-decomp, the GameCube Episode I&II decompilation).

Creatures (pso-decomp src/pso/enemy/*, src/pso/boss/*): each enemy class has its own BmlResourceDescriptor (archive,
model and motion names; include/pso/system/BmlResourceDescriptor.h); no central table exists, so CREATURES copies
them: the BML, its Ultimate archive (load_enemy_bml_resource_named with the _a archive when check_v2_mode(): Ultimate
difficulty), the split-screen archive (Episode II classes: *_low.bml) and the online event Rappies. A BML holds the
models first, then the motions; a model's textures are the GVM after it in the BML (BmlResource.cpp
LoadTextureSub / LoadBmlExec). Classes that load more textures by name (Rappy recolours, Dubchic) list them in 'extra'.
The English names are the game's own (TextEnglish.pr2 group 2 by rt index, include/pso/enemy/EnemyRtIndex.h); the
names here are those texts for the variants one archive draws.

Items (src/pso/item/TItemLoad.cpp request_item_model_load, item_pmt.cpp): the item's ItemPMT record (+4 s16 model,
+6 s16 texture, -1 = none) plus the class offset (item_class_model_offsets {0, 0x10A, 0xC7, 0} and
item_class_texture_offsets {0, 0x11F, 0xDC, 0} by item type: weapon, armor (shields), mag) picks the ItemModel.afs
member (Ninja chunks: up to four models and an optional motion) and the ItemTexture.afs member (a GVM, bound by
position). Frames and units have no model, tools only the ground boxes of item.bml. Names: TextEnglish.pr2 group 0 by
the record's id (+0).
"""
import struct

from .formats import FormatError

# (name, {label: archive file}, main model member): pso-decomp descriptors (EnemyFactoryTables.cpp lists the areas).
CREATURES = (
    ("Rag Rappy / Al Rappy", {"Normal": "bm_ene_lappy.bml", "Ultimate": "bm_ene_lappy_ap.bml",
                              "Christmas": "bm_ene_lappy_xs.bml", "Easter": "bm_ene_lappy_es.bml", "Halloween": "bm_ene_lappy_hw.bml",
                              "Ultimate Christmas": "bm_ene_lappy_ap_xs.bml", "Ultimate Easter": "bm_ene_lappy_ap_es.bml",
                              "Ultimate Halloween": "bm_ene_lappy_ap_hw.bml"}, "re3_b_lappy_base.nj"),
    ("Booma / Gobooma / Gigobooma", {"Normal": "bm_ene_re8_b_beast.bml", "Ultimate": "bm_ene_re8_b_beast_a.bml"}, "re8_b_beast_wola_body.nj"),
    ("Hildebear / Hildeblue", {"Normal": "bm_ene_bm2_moja.bml", "Ultimate": "bm_ene_bm2_moja_a.bml"}, None),
    ("Monest / Mothmant", {"Normal": "bm_ene_bm3_fly.bml", "Ultimate": "bm_ene_bm3_fly_a.bml"}, None),
    ("Savage Wolf / Barbarous Wolf", {"Normal": "bm_ene_bm5_wolf.bml", "Ultimate": "bm_ene_bm5_wolf_a.bml"}, None),
    ("Grass Assassin", {"Normal": "bm_ene_grass.bml", "Ultimate": "bm_ene_grass_a.bml"}, None),
    ("Poison Lily / Nar Lily", {"Normal": "bm_ene_re2_flower.bml", "Ultimate": "bm_ene_re2_flower_a.bml"}, None),
    ("Del Lily", {"Normal": "bm_ene_dkflower.bml"}, None),
    ("Nano Dragon", {"Normal": "bm_ene_nanodrago.bml"}, None),
    ("Evil Shark / Pal Shark / Guil Shark", {"Normal": "bm_ene_bm1_shark.bml", "Ultimate": "bm_ene_bm1_shark_a.bml"}, None),
    ("Pofuilly Slime / Pouilly Slime", {"Normal": "bm4_ps_ma_body.bml"}, None),
    ("Pan Arms / Migium / Hidoom", {"Normal": "bm7_s_paa_body.bml"}, None),
    ("Dubchic / Gillchic", {"Normal": "bm_ene_dubchik.bml", "Ultimate": "bm_ene_dubchik_a.bml"}, None),
    ("Garanz", {"Normal": "bm_ene_gyaranzo.bml", "Ultimate": "bm_ene_gyaranzo_a.bml"}, None),
    ("Sinow Beat / Sinow Gold", {"Normal": "bm_ene_me3_shinowa.bml", "Ultimate": "bm_ene_me3_shinowa_a.bml"}, None),
    ("Canadine / Canane", {"Normal": "bm_ene_me1_mb.bml", "Ultimate": "bm_ene_me1_mb_a.bml"}, None),
    ("Delsaber", {"Normal": "bm_ene_df1_saver.bml"}, None),
    ("Chaos Sorcerer", {"Normal": "bm_ene_re4_sorcerer.bml", "Ultimate": "bm_ene_re4_sorcerer_a.bml"}, None),
    ("Dark Gunner / Death Gunner", {"Normal": "bm_ene_darkgunner.bml"}, "re5_b_gunner_body.nj"),
    ("Chaos Bringer", {"Normal": "bm_ene_df2_bringer.bml", "Ultimate": "bm_ene_df2_bringer_a.bml"}, None),
    ("Dark Belra", {"Normal": "bm_ene_re7_berura.bml", "Ultimate": "bm_ene_re7_berura_a.bml"}, None),
    ("Dimenian / La Dimenian / So Dimenian", {"Normal": "bm_ene_df3_dimedian.bml", "Ultimate": "bm_ene_df3_dimedian_a.bml"}, None),
    ("Bulclaw / Claw", {"Normal": "bm_ene_balclaw.bml"}, None),
    ("Merillia / Meriltas", {"Normal": "bm_ene_re8_merill_lia.bml", "Split screen": "bm_ene_re8_merill_lia_low.bml"}, None),
    ("Mericarol / Merikle / Mericus", {"Normal": "bm_ene_bm9_s_mericarol.bml", "Split screen": "bm_ene_bm9_s_mericarol_low.bml"}, None),
    ("Ul Gibbon / Zol Gibbon", {"Normal": "bm_ene_bm5_gibon_u.bml", "Split screen": "bm_ene_bm5_gibon_u_low.bml"}, None),
    ("Gibbles", {"Normal": "bm_ene_gibbles.bml", "Split screen": "bm_ene_gibbles_low.bml"}, None),
    ("Gee", {"Normal": "bm_ene_me1_gee.bml", "Split screen": "bm_ene_me1_gee_low.bml"}, None),
    ("Gi Gue", {"Normal": "bm_ene_gi_gue.bml", "Split screen": "bm_ene_gi_gue_low.bml"}, None),
    ("Sinow Berill / Sinow Spigell", {"Normal": "bm_ene_me3_stelthshinowa.bml", "Split screen": "bm_ene_me3_beril_low.bml"}, None),
    ("Dolmolm / Dolmdarl", {"Normal": "bm_ene_abgc01_wola_body.bml", "Split screen": "bm_ene_abgc01_wola_body_low.bml"}, None),
    ("Morfos", {"Normal": "bm_ene_morfos.bml", "Split screen": "bm_ene_morfos_low.bml"}, None),
    ("Recobox / Recon", {"Normal": "bm_ene_recobox.bml", "Split screen": "bm_ene_recobox_low.bml"}, None),
    ("Sinow Zoa / Sinow Zele", {"Normal": "bm_ene_me3_shinowa_zoa.bml", "Split screen": "bm_ene_me3_zoa_low.bml"}, None),
    ("Deldepth", {"Normal": "bm_ene_del_depth.bml", "Split screen": "bm_ene_del_depth_low.bml"}, None),
    ("Delbiter", {"Normal": "bm_ene_biter_body.bml", "Split screen": "bm_ene_biter_body_low.bml"}, None),
    ("Ill Gill", {"Normal": "bm_ene_ill_gill.bml"}, None),
    ("Epsilon", {"Normal": "bm_ene_epsilon.bml"}, None),
    ("Dragon (boss)", {"Normal": "bm_boss1_dragon.bml", "Ultimate": "bm_boss1_dragon_a.bml"}, "boss1_s_nb_dragon.nj"),
    ("De Rol Le (boss)", {"Normal": "bm_boss2_de_rol_le.bml", "Ultimate": "bm_boss2_de_rol_le_a.bml"}, None),
    ("Vol Opt (boss)", {"Normal": "bm_boss3_volopt.bml", "Ultimate": "bm_boss3_volopt_ap.bml"}, None),
    ("Dark Falz (boss)", {"Normal": "darkfalz_dat.bml"}, None),
    ("Gal Gryphon (boss)", {"Normal": "bm_boss5_gryphon.bml"}, "boss5_s_body.nj"),
    ("Olga Flow (boss)", {"Normal": "boss06_plotfalz_dat.bml"}, None),
    ("Barba Ray (boss)", {"Normal": "bm_boss7_de_rol_le_c.bml"}, None),
    ("Barba Ray's minions", {"Normal": "bm_boss7_crawfish.bml"}, None),
    ("Gol Dragon (boss)", {"Normal": "bm_boss8_dragon.bml"}, "boss1_s_nb_dragon.nj"),
)
EXTRA_TEXTURES = {   # textures a class loads by name besides its BML's (LoadPvmFileTls)
    "Rag Rappy / Al Rappy": ("re3_b_lappy_base_ao.gvm", "re3_b_lappy_base_niji.gvm"),
    "Dubchic / Gillchic": ("me2_y_me2_z.gvm", "me2_y_me2_z_a.gvm"),
    "Dark Gunner / Death Gunner": ("re5_b_gunner_body_pika.gvm",),
}
MODEL_OFFSETS = {0: 0, 1: 0x10A, 2: 0xC7}      # item_class_model_offsets (TItemLoad.cpp, .rodata 0x8043E4C0)
TEXTURE_OFFSETS = {0: 0, 1: 0x11F, 2: 0xDC}    # item_class_texture_offsets (0x8043E4C8)
KINDS = {0: "Weapon", 1: "Shield", 2: "Mag"}


def _roots(report):
    return {a["name"].lower(): a for a in report["assets"] if a["depth"] == 0}


_CHILDREN = {}


def _children(report, asset_id):
    """The assets whose parent is asset_id, in catalog order (a parent index built once per catalog and asset count:
    a project adds assets to the same list)."""
    assets = report["assets"]
    key = (id(report), len(assets))
    index = _CHILDREN.get(key)
    if index is None or index[0] is not assets:
        by_parent = {}
        for a in assets:
            by_parent.setdefault(a.get("parent"), []).append(a)
        _CHILDREN.clear()
        index = _CHILDREN[key] = (assets, by_parent)
    return list(index[1].get(asset_id, ()))


def texts(report, group):
    """{index: English text} of a TextEnglish.pr2 group ({} when the archive cannot be read)."""
    from .catalog import resolve
    from . import text_archive
    pr2 = next((a for a in report["assets"] if a["name"] == "TextEnglish.pr2.decoded"), None)
    pr3 = next((a for a in report["assets"] if a["name"] == "TextEnglish.pr3.decoded"), None)
    if pr2 is None or pr3 is None:
        return {}
    try:
        table = text_archive.strings(bytes(resolve(report, pr2["id"])), bytes(resolve(report, pr3["id"])))
    except Exception:
        return {}
    out = {}
    for (g, i), raw in table.items():
        if g == group:
            text = raw.decode("latin-1", "replace")
            out[i] = text[2:] if text[:1] == "\t" else text   # (a leading tab command: a colour code)
    return out


def creatures(report):
    """[{'key', 'name', 'variant', 'archive' (BML asset id), 'model' (main model member id), 'parts', 'textures',
    'motions' (count), 'extra' (texture asset ids)}] of the disc, in CREATURES order; archives the disc lacks are
    left out."""
    roots = _roots(report)
    # Most Episode I enemy archives are members of the area GSL archives (gsl_forest01.gsl ...), which the game reads
    # before a loose file of that name (gsl.py); the first copy stands for all (the same file in several areas).
    bmls = dict(roots)
    for a in report["assets"]:
        if a["kind"] == "BML archive" and a["depth"] == 1 and a["name"].lower() not in bmls:
            bmls[a["name"].lower()] = a
    rows = []
    for name, archives, main in CREATURES:
        for variant, filename in archives.items():
            archive = bmls.get(filename.lower())
            if archive is None or archive["kind"] != "BML archive":
                continue
            members = _children(report, archive["id"])
            models = [m for m in members if m["kind"] == "Ninja model"]
            if not models:
                continue
            first = next((m for m in models if main and m["name"].lower() == main.lower()), models[0])
            extra = [roots[n.lower()]["id"] for n in EXTRA_TEXTURES.get(name, ()) if n.lower() in roots]
            rows.append({"key": f"{filename.lower()}", "name": name, "variant": variant, "archive": archive["id"],
                         "model": first["id"], "parts": [m["id"] for m in models if m["id"] != first["id"]],
                         "textures": [m["id"] for m in members if m["kind"] == "GVM texture bank"],
                         "motions": sum(1 for m in members if m["kind"] == "Ninja motion"), "extra": extra})
    return rows


def _pmt(report):
    from .catalog import resolve
    wrapper = _roots(report).get("itempmt.prs")
    if wrapper is None:
        raise FormatError("ItemPMT.prs is not on this disc")
    decoded = next(a for a in _children(report, wrapper["id"]))
    return bytes(resolve(report, decoded["id"]))


def items(report):
    """[{'key', 'name', 'kind', 'item' (type, group, index), 'pmt_id', 'model', 'texture', 'model_index',
    'texture_index'}] of every weapon, shield and mag record of ItemPMT (asset ids or None)."""
    pmt = _pmt(report)
    u32 = lambda o: struct.unpack_from(">I", pmt, o)[0]
    s16 = lambda o: struct.unpack_from(">h", pmt, o)[0]
    root = u32(len(pmt) - 16)   # the REL trailer's root offset (MallocLoadFilePrc.cpp apply_rel_relocations)
    names = texts(report, 0)
    roots = _roots(report)
    models = sorted(_children(report, roots["itemmodel.afs"]["id"]), key=lambda a: a["locator"][-1].get("ordinal", 0))
    textures = sorted(_children(report, roots["itemtexture.afs"]["id"]), key=lambda a: a["locator"][-1].get("ordinal", 0))

    def decoded(member, kind):
        return next((c["id"] for c in _children(report, member["id"]) if c["kind"] == kind), None)

    records = []   # (item code, record offset)
    weapons = u32(root)
    for group in range(1, 0xAA):
        count, ptr = u32(weapons + 8 * group), u32(weapons + 8 * group + 4)
        records += [((0, group, i), ptr + 0x28 * i) for i in range(count)]
    shields = u32(root + 4) + 8
    count, ptr = u32(shields), u32(shields + 4)
    records += [((1, 2, i), ptr + 0x1C * i) for i in range(count)]
    count, ptr = u32(u32(root + 0x10)), u32(u32(root + 0x10) + 4)
    records += [((2, i, 0), ptr + 0x18 * i) for i in range(count)]
    rows = []
    for code, at in records:
        pmt_id, model, texture = u32(at), s16(at + 4), s16(at + 6)
        row = {"key": "%02X%02X%02X" % code, "kind": KINDS[code[0]], "item": list(code), "pmt_id": pmt_id,
               "name": names.get(pmt_id, ""), "model": None, "texture": None, "model_index": None, "texture_index": None}
        if model != -1 and texture != -1:
            mi, ti = model + MODEL_OFFSETS[code[0]], texture + TEXTURE_OFFSETS[code[0]]
            row["model_index"], row["texture_index"] = mi, ti
            if 0 <= mi < len(models):row["model"] = decoded(models[mi], "Ninja model")
            if 0 <= ti < len(textures):row["texture"] = decoded(textures[ti], "GVM texture bank")
        rows.append(row)
    return rows


_CACHE = {}


def catalog(report):
    """{'creatures': [...], 'items': [...]} built once per catalog."""
    key = id(report)
    cached = _CACHE.get(key)
    if cached is None or cached[0] is not report:
        cached = _CACHE[key] = (report, {"creatures": creatures(report), "items": items(report)})
    return cached[1]


def _format(report, asset_id):
    """'gj' for a GX model (GJTL / GJCM chunks), else 'nj' (Ninja chunk model)."""
    from .catalog import resolve
    return "gj" if bytes(resolve(report, asset_id))[:2] == b"GJ" else "nj"


def card_catalog(report):
    """The rows in the form of card_models.catalog, so the Episode III creature and item imports take them
    (card_replacement): {'creatures': {key: row}, 'items': {key: row}, 'by_model': {model: [(tab, key)]},
    'names': {key: (title, '')}}. Keys are 'e2c<n>' / 'e2i<n>' (the tab rows' iids). A creature row's texture bank is
    its model's GVM member in the same BML (texture_member: the BML is rebuilt around it); its motions are the
    BML's motion members (model_files)."""
    from . import model_export
    assets = report["assets"];base = catalog(report)
    out = {"creatures": {}, "items": {}, "by_model": {}, "names": {}, "ep12": True}
    for n, row in enumerate(base["creatures"]):
        key = f"e2c{n}"
        banks, _ = model_export.candidate_banks(assets, assets[row["model"]])
        out["creatures"][key] = {"model": row["model"], "class": row["key"], "motions": None, "model_files": [row["archive"]],
                                 "format": _format(report, row["model"]), "texture_member": banks[0]["id"] if banks else None}
        out["by_model"].setdefault(row["model"], []).append(("Creatures", key))
        out["names"][key] = (f"{row['name']} · {row['variant']}", "")
    for n, row in enumerate(base["items"]):
        if row["model"] is None:
            continue
        key = f"e2i{n}"
        out["items"][key] = {"model": row["model"], "texture": row["texture"], "format": _format(report, row["model"]),
                             "model_index": row["model_index"], "texture_index": row["texture_index"]}
        out["by_model"].setdefault(row["model"], []).append(("Items", key))
        out["names"][key] = (row["name"] or row["key"], "")
    return out
