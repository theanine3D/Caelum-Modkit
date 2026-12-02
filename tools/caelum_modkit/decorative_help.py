"""Decorative placement Help and stock PAL reference catalog.
Native sources: Item Light 800BD228/800BD0E4, Particle 800BDF54/800BDE0C,
SET argument adjustment 801250CC, particle_tables.py/particleentry.dat/effect_nt.gvm.
The complete pages, titles and parent links require ja/es/de/fr translations.
"""

DECORATIVE_OBJECTS = """DECORATIVE OBJECTS
Use a separate visual placement to mark an invisible warp, menu station or trigger. Put it at the
trigger's source Position, not the warp's Destination. The decoration and trigger do not need a
matching ID. Moving or deleting one does not automatically move or delete the other.

QUICK RECIPE: THE HEART LIGHT
Add Item Light (type 22) at the warp's source X/Y/Z. Set Scale X = 0, Scale Y/Z = 1,
Angle X/Y/Z = 0 and WORK 1/2/3 = 0. Use Block 0 / Wave 0 for an ordinary city/lobby placement.
Adjust Position Y if the marker is buried in the floor. This is the small heart effect used in
the lobby warp test; it does not create a warp or collision by itself.

Item Light's Scale X is a pickup radius in game units, NOT the visual size. Zero makes it persistent:
no player can enter a distance smaller than zero. A positive value makes it disappear when an eligible
player approaches within that horizontal radius. A negative value uses the game's default radius 30.
Scale Y/Z and WORK 1-3 do not select a sprite or resize it. The angles orient the particle effect;
billboard sprites may still face the camera. It is already available in city and lobby object lists.

The object always uses particle effect 458 (0x1CA), named hiakriobj in particleentry.dat. The stock
effect uses sprite t032_heart_apn01, texture ID 750801. There is no per-placement sprite selector for
Item Light. Editing that effect or texture changes every user of it, not just your marker.

CHOOSE ANOTHER EFFECT: PARTICLE (TYPE 1)
For an independently chosen particle effect, use Particle instead of Item Light. It is listed in
city, lobby and battle object tables, although its factory skips split-screen mode.
|Field|Starting value / meaning
|Position X/Y/Z|Where the effect appears; use the invisible object's source position
|Angle X/Y/Z|Emitter orientation; start at 0, 0, 0
|Scale X|Effect number as a whole number; 458 reproduces the Item Light effect
|Scale Y|Not a size control for this object; leave at 1
|Scale Z|Controller mode, not size; use 0 for this recipe
|WORK 1|Use 1: creates the same controller flag used by Item Light
|WORK 2|Use 0; 1 selects an additional special rendering path
|WORK 3|Use 1 with WORK 1 = 1 for the longer distance limit
|Block / Wave|0 / 0 for the normal initial group, unless your quest deliberately spawns a later group

With WORK 1/3 = 1 the placement can still be deleted when very far from the camera (10,000 game
units). Other WORK combinations use shorter limits. A particle's individual sprites have their own
lifetimes, motion, emission rate and size in the effect definition; placement Scale is not a general
visual-size multiplier. Some effects are brief, directional or depend on special rendering resources.
Check your chosen effect in the actual scene; a catalog entry is not a promise of an endless marker.

FIND AND EDIT EFFECTS / SPRITES
In Parameters, select particleentry.dat and use Edit > Particles.... Search by name, decimal ID or
hex ID. This is the full shared list of 512 effects, numbered 0-511 (0x000-0x1FF). The Texture selector
lists the sprites from effect_nt.gvm and shows a preview. Change Size, emission, lifetime, colour and
motion here, rather than trying to resize Particle with Scale Y/Z. Apply Changes saves the effect edit
in your project. It affects every placement or game action that uses the edited effect.

Area tables particleentryaNN.dat and particleentryacard.dat supply IDs 512-575 (0x200-0x23F).
Those numbers refer to the current area's table, so the same number can look different in another
scene. Prefer a shared effect for reusable markers. To replace a sprite image, edit its texture in
the Textures tab; this also changes every effect using that sprite. A texture ID is not an effect
number: put the effect number in Particle's Scale X, never the texture ID.

The following catalog lists all 512 shared effect names and all 54 stock sprite filenames/texture IDs.
Names are kept exactly as shipped, including spelling. It is a PAL stock reference; project edits or
another disc's data may differ. Use the particle editor's actual texture preview to choose the look.
[[decorative_catalog]]

MODEL DECORATIONS: CITY WARP PADS
|Type|Object|Setup
|723|Card City Map Warp 0|Animated city pad, variant chosen by this class
|729|Card City Map Warp 1|Animated city pad, variant chosen by this class
|739|Card City Map Warp 2|Animated city pad, variant chosen by this class
|742|City Warp Off|Static switched-off pad

Copy a stock placement of the desired class in a city, move Position X/Y/Z to the marker location
and set Angle Y for facing (65536 = one turn). Keep its other stock settings. The class selects the
model; WORK does not turn it into a teleporter. These objects do not move players. Pair one with an
actual warp if needed, and keep its destination and trigger settings on the warp placement.
They require city model/texture resources and are not unlocked in lobbies by entering their type IDs.
A model-backed pad can have collision: leave the walk-in trigger accessible.

OTHER MODEL DECORATIONS
The city also lists Labo Design furniture: types 694/693/692/691/690/689 select variants A/B/C/D/E/F.
Use these for visible furniture around a menu station. Copy a stock instance, move its Position and
adjust Angle Y; keep its other settings. The class selects its model, not a WORK sprite number.
Preview the models in Props > City. These are city-resource objects with collision, not portable
meshless markers; do not block the player from reaching the interaction point.

Do not confuse Light (type 4) with Item Light: it controls illumination, not a visible marker sprite.
Lobby seasonal props and Particle Lobby (396) depend on event/lobby state and resources; duplicating
them is not a reliable way to create an independent always-visible decoration.

ANIMATED DECORATION: FISH (TYPE 544)
One Fish placement is a whole school of swimming fish, like the aquarium tanks of the stock lobby
map_lobby_05. It is offered in lobbies. Its WORK fields are fish counts, one per kind of fish. Each
kind is its own model and texture, so the kinds differ in shape as well as colour.
|Field|Meaning
|Position X/Y/Z|Centre of the swimming area
|Angle Y|Turns the whole school; leave Angle X/Z at 0
|Scale X/Y/Z|Half-size of the swimming box in game units on each axis, measured from Position
|WORK 1|Number of yellow fish (model lobby_suisou_sakana01_yellow)
|WORK 2|Number of red fish (model lobby_suisou_sakana02_red)
|WORK 3|Number of blue fish (model lobby_suisou_sakana03_bule)

The school has WORK 1 + WORK 2 + WORK 3 fish; with all three at 0 it has one blue fish. Each fish
starts at a random point inside the box and turns back at its walls. The fish do not collide with the
scenery, so keep the box inside a visible tank or pool. They swim away from your own character when it
comes within 30 units and wander otherwise. The stock lower tanks use Scale 15/7/15 with WORK 1/2/4,
the upper tanks Scale 15/15/15 with WORK 4/1/2. In lobbies the three kinds come from
bm_sakana_obj_lobby.bml; some battle maps load their own fish set instead, chosen by the scene, not by
the placement. Fish are not created in split-screen mode.

Fish Scale is a half-size in game units, and Scale Y is the height. The box is twice the Scale on
each axis: for a box 5 x 5 game units wide and 1 unit tall, use Scale 2.5 / 0.5 / 2.5. Modkit's
Blender exports use 10 game units per metre, and Blender's Z axis is the game's Y, so a box 5 x 5
metres wide and 1 metre tall in Blender is Scale 25 / 5 / 25. Only each fish's centre stays inside
the box; the bodies stick out a little. The stock lower tanks (15 / 7 / 15) are 3 x 1.4 x 3 metres
in Blender.

ANIMATED DECORATION: BIRDS (TYPE 387)
One bird placement is a single bird flying a fixed path, like the pigeons of the stock lobbies. It is
offered in lobbies. All birds come from bm_obj_lobby_pigeon.bml: a pigeon (lobby_obj_hato), a crow
(lobby_obj_karasu) and three flight paths. WORK 2 and WORK 3 together choose the bird and the lobby
event during which it appears.
|Field|Meaning
|Position X/Y/Z|Where the flight path starts
|Angle Y|Turns the flight path; leave Angle X/Z at 0
|Scale X/Y/Z|Not used; leave at 1
|WORK 1|Flight path 0, 1 or 2 (path01/02/03_h_pigeon); lower counts as 0, higher as 2; stock birds use 1
|WORK 2 / WORK 3|Bird and lobby event, see the next table

|WORK 2|WORK 3|Bird and when it appears
|0|0|Pigeon, when no lobby event is running
|0|1 or more|Crow, when no lobby event is running
|1|0|Pigeon, during the Wedding event
|2 or more|0|Pigeon, during Valentine's Day and White Day
|1 or more|1 or more|Crow, during Halloween

A bird is shown only while the server's lobby event matches its own. When the event changes while you
are in the lobby, birds grow into view or shrink away. Use WORK 2 = 0 for a bird that is there on
ordinary days. Stock lobbies mostly hold event birds: Halloween crows use WORK 1/2/3 = 1/1/1, Valentine's
Day and White Day pigeons 1/2/0. Everyday pigeons (1/0/0) appear only in map_lobby_06, wedding pigeons
(1/1/0) only in map_lobby_10. The flight paths are fixed animations in the model file, so choose
Position and Angle Y to fit the flight into your scene. Birds do not collide with the scenery.

ANIMATED DECORATION: BUTTERFLIES (TYPE 388)
One Butterfly placement is a single butterfly that flutters around on its own, like the
butterflies of the stock lobby map_lobby_02. It is offered in lobbies. Both colours come from
bm_butterfly_lobby.bml.
|Field|Meaning
|Position X/Y/Z|Starting point; the butterfly keeps to about this height
|Angle Y|Starting direction only; it turns at random afterwards
|Scale X/Y/Z|Not used; leave at 1
|WORK 1|0 = blue butterfly (lobby_chou00_bule), 1 or more = red butterfly (lobby_chou01_red)
|WORK 2 / WORK 3|Not used; leave at 0

Each butterfly drifts in random directions with random turns and pauses, bobbing about 3 units up and
down. It stays roughly between 6 units below and 12 units above its starting height, but nothing holds
it near its starting point: in the stock lobby they wander 30-60 units away. Only the scene's collision
keeps it in, so give its area walls and floors that collide. Butterflies are the opposite of event
decorations: they show only while no lobby event is running. When an event starts they shrink away,
and when it ends they come back. The stock lobby uses 8 blue (WORK 1 = 0) and 9 red (WORK 1 = 1).

AVAILABILITY AND TESTING
Choose a class offered for the target scene in Placements. Copying a type number from another area
does not load its class or assets. Map Force Warp is supported in Caelum's cities and lobbies, but this
does not make other city props available in lobbies. Decorations do not enlarge or enable the invisible
object's trigger. Test appearance, repeat approaches, camera distance, scene re-entry and visibility
on other clients separately.

CARD CITY WARP PADS IN LOBBIES (CAELUM)
Card City Map Warp Variant 0, 1 and 2 (723, 729, 739) are offered in lobby Placements lists as well. Caelum
loads their city archive for the lobby when a lobby set places one. They are decorations without a trigger:
put a Map Force Warp at the same position for a pad that warps."""

DECORATIVE_CATALOG = """PARTICLE AND SPRITE CATALOG

SHARED EFFECTS: NUMBERS FOR PARTICLE SCALE X
All 512 records of stock PAL particleentry.dat, in file order. Names are identifiers, not guarantees of appearance or duration.
Use these effect numbers in Particle (type 1), not in Item Light. Item Light always uses 458 (0x1CA).
|Decimal effect|Hex effect|Stock name
|0|0x000|guard_a
|1|0x001|guard_b
|2|0x002|guard_c
|3|0x003|guard_d
|4|0x004|hit_a
|5|0x005|hit_b
|6|0x006|hit_c
|7|0x007|critical_a
|8|0x008|enemy_lost_01_l
|9|0x009|gun_b
|10|0x00A|xtra_frame
|11|0x00B|critical_b
|12|0x00C|critical_c
|13|0x00D|hit_d
|14|0x00E|critical_d
|15|0x00F|enemy_lost_02_l
|16|0x010|lightning
|17|0x011|tokushu_effect
|18|0x012|tokushu_effect_b
|19|0x013|load_blue
|20|0x014|feio_hontai
|21|0x015|load_yellow
|22|0x016|load_carsol
|23|0x017|loadhikari
|24|0x018|feio_bakuhatu
|25|0x019|resta_small
|26|0x01A|rafoie_shuku
|27|0x01B|questload_d
|28|0x01C|shifta_test
|29|0x01D|load_circle
|30|0x01E|barta_hontai
|31|0x01F|barta_star
|32|0x020|enemy_st_02_01
|33|0x021|short_effect
|34|0x022|gifeio_hatudou
|35|0x023|enemy_st_02_02
|36|0x024|konran
|37|0x025|poison_effect
|38|0x026|mahi_effect
|39|0x027|slow_effect
|40|0x028|kougeki_up
|41|0x029|bougyo_up
|42|0x02A|kougeki_up
|43|0x02B|sifta_level02
|44|0x02C|kaifuku_hikari
|45|0x02D|kaifuku_hosi
|46|0x02E|kaifuku_karadahi
|47|0x02F|scene_load_b
|48|0x030|anti_hikari
|49|0x031|anti_rain
|50|0x032|anti_karadahika
|51|0x033|ice_breaker
|52|0x034|riverser_chuusin
|53|0x035|riverser_hosi
|54|0x036|riverser_fukkatu
|55|0x037|riverser_shuugo
|56|0x038|riverser_wakka
|57|0x039|rafoie_ring
|58|0x03A|rafoie_hikari
|59|0x03B|rafoie_sennkou
|60|0x03C|rafoie_tame
|61|0x03D|rafoie_katamari
|62|0x03E|rafoie_hassha
|63|0x03F|rafoie_jimenn
|64|0x040|enemy_lost_01
|65|0x041|hunka
|66|0x042|hibana
|67|0x043|enemy_lost_02
|68|0x044|kurokoge
|69|0x045|conbang
|70|0x046|bangkake
|71|0x047|keikoku
|72|0x048|kinoko
|73|0x049|mizupasya
|74|0x04A|awadati
|75|0x04B|taki
|76|0x04C|enemy_lost_03
|77|0x04D|drahori
|78|0x04E|drataki
|79|0x04F|dokuhokori
|80|0x050|hinoko
|81|0x051|ytakikemu
|82|0x052|2mename
|83|0x053|magmanohi
|84|0x054|magkemuri
|85|0x055|dekahinoko
|86|0x056|patihidama
|87|0x057|takisibuki
|88|0x058|takipasya
|89|0x059|takiyoko
|90|0x05A|domizumore
|91|0x05B|dodengeki
|92|0x05C|doreiki
|93|0x05D|wakame
|94|0x05E|kikahibana
|95|0x05F|hasipasya
|96|0x060|swlight
|97|0x061|glass01
|98|0x062|glass02
|99|0x063|tkaihuku
|100|0x064|dokan
|101|0x065|sceneload
|102|0x066|extra_charge
|103|0x067|extra_barsak
|104|0x068|extra_heat
|105|0x069|extra_frame
|106|0x06A|extra_ice
|107|0x06B|rafute
|108|0x06C|mug_deffence
|109|0x06D|gun_c
|110|0x06E|load_red
|111|0x06F|scene_load
|112|0x070|map3_main_doku
|113|0x071|mikame01
|114|0x072|map2_ereki
|115|0x073|anc_yuge
|116|0x074|map1_tutu_awa
|117|0x075|taki_1
|118|0x076|houden
|119|0x077|map3_doku
|120|0x078|light_energy
|121|0x079|light_hikari
|122|0x07A|map3_houshi
|123|0x07B|map2_ene
|124|0x07C|map3_houshi2
|125|0x07D|s_ene_doku1
|126|0x07E|s_ene_doku2
|127|0x07F|monument
|128|0x080|enemy_start_01
|129|0x081|weapon_start_03
|130|0x082|enemy_start_03
|131|0x083|lobby_tensou
|132|0x084|hanabi_utiage
|133|0x085|hanabi_core
|134|0x086|hanabi_haretu
|135|0x087|hanabi_red
|136|0x088|hanabi_green
|137|0x089|hanabi_ring
|138|0x08A|christmascar
|139|0x08B|zirai_s_damage
|140|0x08C|zirai_l_damage
|141|0x08D|zirai_cure
|142|0x08E|zirai_status
|143|0x08F|turigane_smoke
|144|0x090|christmas
|145|0x091|easter
|146|0x092|shop_t
|147|0x093|razonde_1
|148|0x094|weapon_st_01
|149|0x095|bougyo_up_oku
|150|0x096|kougeki_up_oku
|151|0x097|weapon_st_02
|152|0x098|poison
|153|0x099|kaifuku
|154|0x09A|extra_freez
|155|0x09B|w_itemget
|156|0x09C|w_buribullet
|157|0x09D|w_spread
|158|0x09E|w_assenble
|159|0x09F|egg_bullet
|160|0x0A0|zonde_tame
|161|0x0A1|zonde_houdenn
|162|0x0A2|mizusibuki_taiki
|163|0x0A3|zonde_inazuma
|164|0x0A4|mizu_tex
|165|0x0A5|mizu_tama
|166|0x0A6|mizuhamon_taiki
|167|0x0A7|ryuka_yellow_b
|168|0x0A8|extra_kyuushuu
|169|0x0A9|ryuka_green_b
|170|0x0AA|razonde_2
|171|0x0AB|razonde_3
|172|0x0AC|gifoie_seokou
|173|0x0AD|razonde_kami1
|174|0x0AE|razonde_kami2
|175|0x0AF|soul
|176|0x0B0|gate_circle
|177|0x0B1|gate_fuwafuwa
|178|0x0B2|gate_yurayura
|179|0x0B3|gate_hatudou
|180|0x0B4|hikari
|181|0x0B5|hikari_shougeki
|182|0x0B6|hikari_wakka
|183|0x0B7|hikari_tame
|184|0x0B8|hikari_tameb
|185|0x0B9|zonde_hit
|186|0x0BA|zonde_hitb
|187|0x0BB|rabarta_tameice
|188|0x0BC|rabarta_tame
|189|0x0BD|extra_freez
|190|0x0BE|extra_shock
|191|0x0BF|extra_brezard
|192|0x0C0|dra_honoo
|193|0x0C1|kusahane
|194|0x0C2|resta_other_a
|195|0x0C3|dra_shogeki
|196|0x0C4|dra_fireball
|197|0x0C5|dra_fsonic
|198|0x0C6|extra_dark01
|199|0x0C7|bm3_kona
|200|0x0C8|bm3_barth
|201|0x0C9|extra_dark02
|202|0x0CA|re1_ito
|203|0x0CB|bm2_jump
|204|0x0CC|bm2_fsonic
|205|0x0CD|bm4_sibuki
|206|0x0CE|bm4_blad
|207|0x0CF|bm4_tama
|208|0x0D0|re2_toge
|209|0x0D1|re2_togemae
|210|0x0D2|re5_beam1
|211|0x0D3|re2_doku
|212|0x0D4|re5_beam2
|213|0x0D5|re5_beam3
|214|0x0D6|re5_baria
|215|0x0D7|re5_baria2
|216|0x0D8|re5_rbeam1
|217|0x0D9|re5_rbeam2
|218|0x0DA|re5_rbeam3
|219|0x0DB|re5_dk
|220|0x0DC|re7_atume
|221|0x0DD|re8_housya
|222|0x0DE|re2_noroi
|223|0x0DF|boss2_tama
|224|0x0E0|bm4_nodam
|225|0x0E1|bm4_tamasii
|226|0x0E2|bm4_sonic
|227|0x0E3|mecha_hahen
|228|0x0E4|gensei_dead
|229|0x0E5|ab_dead
|230|0x0E6|dark_apper
|231|0x0E7|bakuhatu_p
|232|0x0E8|dark_dead
|233|0x0E9|ab_appear
|234|0x0EA|ab_appear2
|235|0x0EB|df3_tpkyusyu
|236|0x0EC|dark_dead2
|237|0x0ED|df3_tame 
|238|0x0EE|df3_beam
|239|0x0EF|df3_sonic
|240|0x0F0|eall_smoke
|241|0x0F1|eall_monblad
|242|0x0F2|eall_abblad
|243|0x0F3|eall_smokes
|244|0x0F4|bm6_laser
|245|0x0F5|bm6_beam
|246|0x0F6|bm6_beam2
|247|0x0F7|bm6_tame
|248|0x0F8|short_test
|249|0x0F9|bm6_bakuen
|250|0x0FA|bm6_strup
|251|0x0FB|eall_bakuhatu1
|252|0x0FC|eall_bakuhatu2
|253|0x0FD|bm6_lsonic
|254|0x0FE|bm4_haretu
|255|0x0FF|bm4_tame
|256|0x100|df3_cool
|257|0x101|df1_shield1
|258|0x102|df1_shield2
|259|0x103|df1_shield3
|260|0x104|df1_shielddam
|261|0x105|bm7_kakusan
|262|0x106|bm7_gattai
|263|0x107|bm7_redtame
|264|0x108|bm7_redlaser
|265|0x109|bm7_redsonic
|266|0x10A|bm7_brtame
|267|0x10B|bm7_bbtame
|268|0x10C|bm7_bluetame
|269|0x10D|df_blad
|270|0x10E|df1_shirevive
|271|0x10F|granz_lv4
|272|0x110|dub_hibana
|273|0x111|dub_bowgun
|274|0x112|gya_missile
|275|0x113|kana_spark
|276|0x114|sinowa_flash
|277|0x115|sinowa_masatu
|278|0x116|sinowa_smoke
|279|0x117|canadin_warp01 
|280|0x118|canadin_warp02
|281|0x119|dub_frash
|282|0x11A|me5p01_flash
|283|0x11B|core_hamon
|284|0x11C|me5p02_hokaku
|285|0x11D|me5p02_h_kiseki
|286|0x11E|me5p02_left_fog
|287|0x11F|me5p02_f_flash
|288|0x120|boss2_water1
|289|0x121|boss2_water2
|290|0x122|boss2_atume
|291|0x123|boss2_beam
|292|0x124|boss2_moe
|293|0x125|boss2_koge
|294|0x126|boss2_senkou
|295|0x127|boss2_chi
|296|0x128|re6_conb1
|297|0x129|re6_flash
|298|0x12A|re6_katamari
|299|0x12B|re6_last1
|300|0x12C|re6_hari
|301|0x12D|b_eff_reiki
|302|0x12E|b_eff_kirameki
|303|0x12F|re1_itomaki
|304|0x130|goulla_houden
|305|0x131|goulla_rakurai
|306|0x132|goulla_para
|307|0x133|goulla_sonic
|308|0x134|pilla_beam
|309|0x135|goulla_bari
|310|0x136|pilla_syusoku
|311|0x137|pilla_syusoku2
|312|0x138|pilla_syusoku3
|313|0x139|pilla_kira
|314|0x13A|pilla_upbeam
|315|0x13B|pilla_upbeam2
|316|0x13C|pilla_bomsonic
|317|0x13D|pilla_sonic
|318|0x13E|pm_barth1
|319|0x13F|pm_barth2
|320|0x140|pilla_bakuhatu
|321|0x141|goulla_yoin
|322|0x142|pm_barth3
|323|0x143|pm_barth4
|324|0x144|df_walk
|325|0x145|df_walk2
|326|0x146|df3_kira
|327|0x147|df3_eye
|328|0x148|df3_gokou
|329|0x149|df_mark
|330|0x14A|df_toubaku
|331|0x14B|df1_touhikari
|332|0x14C|df1_kurokemu
|333|0x14D|df1_kurokemu2
|334|0x14E|df2_moku
|335|0x14F|df2_blad
|336|0x150|re7_ikioi
|337|0x151|pm_f_03
|338|0x152|pm_f_01
|339|0x153|b_eff_koori
|340|0x154|pm_l_03
|341|0x155|pm_l_04
|342|0x156|pm_l_05
|343|0x157|pm_l_06
|344|0x158|pm_l_07
|345|0x159|pm_e_01
|346|0x15A|pm_e_02
|347|0x15B|pm_e_03
|348|0x15C|pm_e_04
|349|0x15D|pm_e_05
|350|0x15E|pm_e_06
|351|0x15F|pm_f_02
|352|0x160|boss2_kemuri
|353|0x161|boss2_houden
|354|0x162|pm_e_bakuhatu
|355|0x163|pm_e_shibuki
|356|0x164|pm_m_me
|357|0x165|pm_f_taiki
|358|0x166|pm_m_taiki
|359|0x167|pm_m_ato
|360|0x168|pm_m_tame
|361|0x169|pm_m_furi
|362|0x16A|boss2_toge1
|363|0x16B|boss2_toge2
|364|0x16C|pm_l_kouka1
|365|0x16D|pm_l_kouka2
|366|0x16E|pm_m_kouka
|367|0x16F|pm_m_kouka2
|368|0x170|-
|369|0x171|boss2_water4
|370|0x172|pm_e_07
|371|0x173|pm_f_4
|372|0x174|pm_flash
|373|0x175|pm_flash2
|374|0x176|boss2_beam_a
|375|0x177|boss2_beam_b
|376|0x178|df3_hahen
|377|0x179|df3_deadkira
|378|0x17A|df3_syutugen
|379|0x17B|df2_dead
|380|0x17C|df2_blad
|381|0x17D|chu_chu
|382|0x17E|explode_small
|383|0x17F|explode_large
|384|0x180|gibartalv1star
|385|0x181|gibartalv1kemu
|386|0x182|gibartalv1toge
|387|0x183|gibartalv2toge
|388|0x184|gibartalv3toge
|389|0x185|gibartalv4toge
|390|0x186|gibartalv5toge
|391|0x187|deband_level02
|392|0x188|razondebari
|393|0x189|rafoielv2wakka
|394|0x18A|barta6_hahen
|395|0x18B|rabartalv6model
|396|0x18C|rafoielv3wakka
|397|0x18D|rafoielv3hinoko
|398|0x18E|gibartalv6toge
|399|0x18F|rabartalv6hahen
|400|0x190|barta_lv1hontai
|401|0x191|barta_lv1kemu
|402|0x192|barta_lv1kira
|403|0x193|barta_lv6turara
|404|0x194|rabarta_lv2hon
|405|0x195|rabarta_lv3hon
|406|0x196|rabata_lv2
|407|0x197|rabata_lv3
|408|0x198|barta_lv1head
|409|0x199|rabarta_lv4hon
|410|0x19A|rabarta_lv5hon
|411|0x19B|rabarta_lv6hon
|412|0x19C|foie_lv6
|413|0x19D|hojo_15m_c
|414|0x19E|foie_yuragi
|415|0x19F|razonde_kona
|416|0x1A0|me5p02_l_flash
|417|0x1A1|me5p02_r_flash
|418|0x1A2|me5p02_kaifuku
|419|0x1A3|missile_fire
|420|0x1A4|granzlv5
|421|0x1A5|rafoielv5wakka
|422|0x1A6|gate_kaminari
|423|0x1A7|gate_hassei
|424|0x1A8|extra_dim01
|425|0x1A9|extra_dim02
|426|0x1AA|extra_bind
|427|0x1AB|extra_panic
|428|0x1AC|extra_davil
|429|0x1AD|192_kai
|430|0x1AE|firewand
|431|0x1AF|w_itemuse
|432|0x1B0|atshield00
|433|0x1B1|shield01
|434|0x1B2|shield02
|435|0x1B3|shield03
|436|0x1B4|geffect01
|437|0x1B5|geffect02
|438|0x1B6|geffect03
|439|0x1B7|geffect04
|440|0x1B8|mshield01
|441|0x1B9|mshield02
|442|0x1BA|armorset
|443|0x1BB|gfire
|444|0x1BC|gsmoke
|445|0x1BD|meffect01
|446|0x1BE|heart01
|447|0x1BF|hane_ef01
|448|0x1C0|granzlv4_kona
|449|0x1C1|sifta_level02
|450|0x1C2|granzlv6_kona
|451|0x1C3|deband_level02
|452|0x1C4|megido_lebel01ke
|453|0x1C5|megido_lebel01ta
|454|0x1C6|megido_lv6model
|455|0x1C7|megido_lv6face
|456|0x1C8|megido_lv01pa
|457|0x1C9|granz_lv6
|458|0x1CA|hiakriobj
|459|0x1CB|granz_lv1
|460|0x1CC|granz_lv3
|461|0x1CD|hinoko_lv2
|462|0x1CE|hinoko_lv3
|463|0x1CF|megidolv6sphere
|464|0x1D0|gun_housha
|465|0x1D1|gun_hamon
|466|0x1D2|gun_kabehinoko
|467|0x1D3|granz_konakona
|468|0x1D4|granz_kona
|469|0x1D5|granz_pika
|470|0x1D6|gibarta_lv6mode
|471|0x1D7|barta_model02
|472|0x1D8|barta_model03
|473|0x1D9|rabarta_kira
|474|0x1DA|granz_lv6_center
|475|0x1DB|rabarta_kemuri
|476|0x1DC|foie_kabe
|477|0x1DD|foie_kabeb
|478|0x1DE|rafoie_shuuchuu
|479|0x1DF|rabarta_hontai
|480|0x1E0|rabarta_jimen01
|481|0x1E1|rabarta_jimen02
|482|0x1E2|rafoie_yuragi
|483|0x1E3|title_a
|484|0x1E4|title_b
|485|0x1E5|title_seiunn
|486|0x1E6|rafoie_hibasira
|487|0x1E7|megido_tame
|488|0x1E8|megido_tameb
|489|0x1E9|zonde_hit
|490|0x1EA|zonde_hitb
|491|0x1EB|rafoie_sen
|492|0x1EC|anti_lastkona
|493|0x1ED|hojo_0m
|494|0x1EE|rafoie_hinoko
|495|0x1EF|megido_tamec
|496|0x1F0|zonde_ryuusi
|497|0x1F1|duel_circle
|498|0x1F2|hojo_15m_b
|499|0x1F3|stage_load_b
|500|0x1F4|muzokuseitame_a
|501|0x1F5|muzokuseitame_b
|502|0x1F6|resta_other_a
|503|0x1F7|resta_other_b
|504|0x1F8|anti_other_a
|505|0x1F9|hojo_5m
|506|0x1FA|hojo_10m
|507|0x1FB|hojo_15m
|508|0x1FC|deband_other_b
|509|0x1FD|enemy_red
|510|0x1FE|enemy_blue
|511|0x1FF|anti_karadahikar

SPRITE TEXTURES: CHOICES IN THE PARTICLE EDITOR
All 54 entries of stock effect_nt.gvm. These are texture IDs for the particle editor's Texture selector, NOT Particle placement effect numbers.
Use its preview to inspect the actual image; filenames and IDs are kept as shipped. The heart is t032_heart_apn01 (750801).
|Texture ID|Stock sprite filename
|700360|f008_white_npr01
|752301|f032_awa_apn01
|760251|f032_chun_npn01
|750331|f032_flash_apr01
|785911|f032_fog_npn01
|700460|f032_gunbullet_apr01
|750201|f032_kisekigreen_apn01
|750203|f032_kisekired_apn01
|750202|f032_kisekiviolet_apn01
|700531|f032_lens01_apn01
|700535|f032_lens02_apn01
|700536|f032_lens03_apn01
|700537|f032_lens04_apn01
|700534|f032_lens05_apn01
|700533|f032_lens06_apn01
|700532|f032_lens07_apn01
|750576|f032_mshield01_apn01
|750577|f032_mshield02_apn01
|785981|f032_netload_apr01
|700521|f032_redgray_apn01
|700315|f032_senkou_apr01
|700431|f032_sennkou_apr01
|750571|f032_shield01_apn01
|750291|f032_slow_apn01
|700420|f032_tama_apn01
|751651|f064_hane_apr01
|700450|f064_hitfirec_apr01
|700440|f064_hitfirered_apr01
|700461|f064_hitmark_apr01
|700540|f064_hitmarkblue_apr01
|700430|f064_impacte_apn01
|785997|f064_lens01resize_apn01
|785601|f064_megido_apr01
|785991|f064_monshou_apr01
|785921|f064_questloadapn16
|700511|f064_senblue_apn01
|750572|f064_shield02_apn01
|750573|f064_shield03_apn01
|750574|f064_shield04_apn01
|750575|f064_shield05_apn01
|700051|f128_bakuhatu_apn16
|700201|f128_blackfog_nln16
|750071|f128_feio_aln16
|700151|f128_fog_aln16
|785591|f128_granz_aln16
|700080|f128_hibana_aln16
|750141|f128_houden_apr16
|750061|f128_lightning_alr16
|700350|f128_smoke_apn16
|750461|f128_worm_alr16
|750321|f256_zonde_alr16
|203000|k016_happa_npr01
|750801|t032_heart_apn01
|750561|u064_glasshahen_npr01"""
