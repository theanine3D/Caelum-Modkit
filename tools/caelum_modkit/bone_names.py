"""Descriptive bone names in the Modkit's GLB files: the 64-node humanoid skeleton (characters and NPCs) and the
skeletons of the creatures with arms and legs (CREATURES).

The game's nodes have no names. Every named character, every town NPC class and the player classes, on Episode III and
Episode I&II, share one node tree (PARENTS); the hero side Governor has it without node 59. Exports name those bones
as Blender's own human rig (Rigify meta-rig) does where it has the bone: spine, thigh.L, shin.L, foot.L, toe.L,
shoulder.L, upper_arm.L, forearm.L, hand.L, palm.L, pelvis.L. Two differ: the neck and the head are "neck" and "head"
(Rigify: spine.004, spine.006), because retargeting tools such as Unity's Avatar mapper look for those words.

The bones the motions turn are 0, 2, 4, 5, 8, 13, 14, 17, 25, 28, 29, 32, 41, 42, 45, 56 (checked over 164 player and
town motions); those carry the rig names. The others never move against their parent:
- attach_*: where the game hangs things (pso-decomp): item_equip_attach_equip_flag_table (mag 63 with 62 its mirror,
  armor 24, shield 36, weapon 48), the left hand's weapon / effects 35 (TItemWeapon::get_joint_position), paired
  shields 10 and 19 (TItemProShield::render_equipped), head 58, hair and cap 59 (TObjPlayer). 49 mirrors 36. Shoulder
  50 is in the same table for a slot no traced item uses; 37 mirrors it. attach_waist, attach_waist_back, attach_legs,
  attach_throat and attach_back are named from their place only: no use of them was found.
- *_joint, *_end, chest_front*: fixed helper nodes between the moving bones and at their tips.
Left is the character's left (+X in the file); node 48 is the right hand in the game's code too.

Inside the Modkit bones keep their numbered names, <part>_<node> (body_056 / model_056): to_numbered() turns the names
of an imported file back into them, so files with descriptive names, the numbered names of older exports and
the bone_056 names of other PSO rips all import alike. Animations target nodes, so they follow by themselves.
"""
import re

PARENTS = (None, 0, 1, 2, 3, 4, 5, 5, 7, 8, 5, 3, 2, 12, 13, 14, 14, 16, 17, 14, 12, 2, 2, 2, 2, 24, 25, 26, 27, 28, 29,
           29, 31, 32, 32, 32, 29, 28, 27, 25, 39, 40, 41, 42, 42, 44, 45, 45, 45, 42, 41, 40, 25, 52, 53, 25, 55, 56,
           56, 56, 25, 25, 25, 25)
NAMES = ("root", "body_center", "spine",
         "pelvis.L", "thigh.L", "shin.L", "shin_end.L", "leg_joint.L", "foot.L", "toe.L", "attach_leg.L", "pelvis_end.L",
         "pelvis.R", "thigh.R", "shin.R", "shin_end.R", "leg_joint.R", "foot.R", "toe.R", "attach_leg.R", "pelvis_end.R",
         "attach_waist", "attach_waist_back", "attach_legs", "attach_armor", "spine.001",
         "shoulder.L", "arm_joint.L", "upper_arm.L", "forearm.L", "forearm_end.L", "forearm_joint.L", "hand.L",
         "hand_end.L", "palm.L", "attach_weapon.L", "attach_shield.L", "attach_shoulder.L", "arm_joint_end.L",
         "shoulder.R", "arm_joint.R", "upper_arm.R", "forearm.R", "forearm_end.R", "forearm_joint.R", "hand.R",
         "hand_end.R", "palm.R", "attach_weapon.R", "attach_shield.R", "attach_shoulder.R", "arm_joint_end.R",
         "chest_front_joint", "chest_front", "chest_front_end",
         "neck", "head", "head_end", "attach_head", "attach_hair",
         "attach_throat", "attach_back", "attach_mag.L", "attach_mag.R")
HAIR = 59   # the node the hero side Governor's skeleton lacks


def _without_hair():
    keep = [i for i in range(len(NAMES)) if i != HAIR];new = {old: i for i, old in enumerate(keep)}
    return tuple(None if PARENTS[i] is None else new[PARENTS[i]] for i in keep), tuple(NAMES[i] for i in keep)


PARENTS_63, NAMES_63 = _without_hair()


# Creatures with arms and legs, one table per shared skeleton: (parents, names). The same trees are on Episode I&II.
# The moving bones (checked over each family's own motions) are named by where they sit and what they carry; the fixed
# helpers after their neighbour (*_joint before a bone, *_end at a tip). Legs that stand on their toes run thigh, shin,
# foot, toe, as in Rigify's animal rigs. attach_muzzle is where Dubchics shoot from (pso-decomp TObjEneDubchik.cpp).
CREATURES = {
    # Boomas, the Sharks, Dimenians, Bartle, Barble, Tollaw, Vulmers, Melqueek, Arlan, Merlan, Del-D, Merillia,
    # Meriltas
    "booma": ((
        None, 0, 1, 2, 3, 4, 5, 6, 7, 5, 4, 10, 11, 12, 10, 4, 15, 16, 17, 4, 19, 20, 20, 22, 23, 4, 2, 2, 27, 28,
        28, 30, 31, 32, 32, 34, 35, 27, 2, 38, 39, 39, 41, 42, 43, 43, 45, 46, 38, 0, 0),
        """root body_center spine spine_001_joint spine.001 shoulder.R upper_arm.R forearm.R hand.R arm_end.R
        shoulder.L upper_arm.L forearm.L hand.L arm_end.L crest_joint crest crest.001 crest_001_end neck head
        head_end jaw_joint jaw jaw_end spine_001_end spine_end pelvis.L thigh.L thigh_end.L thigh_joint.L shin.L
        foot.L foot_end.L foot_joint.L toe.L toe_end.L pelvis_end.L pelvis.R thigh.R thigh_end.R thigh_joint.R
        shin.R foot.R foot_end.R foot_joint.R toe.R toe_end.R pelvis_end.R root_end root_end_2""".split()),
    # every Rappy
    "rappy": ((
        None, 0, 1, 2, 3, 4, 4, 6, 7, 8, 6, 4, 11, 12, 13, 11, 4, 16, 17, 17, 19, 20, 17, 22, 23, 17, 25, 26, 27,
        17, 29, 30, 31, 17, 2, 34, 35, 2, 37, 38, 2, 40, 41, 42, 42, 44, 45, 46, 42, 48, 49, 40, 2, 52, 53, 54, 54,
        56, 57, 58, 54, 60, 61, 52),
        """root body_center spine spine.001 spine.002 spine_002_end shoulder.R upper_arm.R forearm.R hand.R
        arm_end.R shoulder.L upper_arm.L forearm.L hand.L arm_end.L neck head head_end jaw_joint jaw jaw_end
        beak_joint beak beak_end crest_joint.L crest.L crest_tip.L crest_tip_end.L crest_joint.R crest.R
        crest_tip.R crest_tip_end.R head_end_2 belly_joint belly belly_end tail_joint tail tail_end pelvis.R
        thigh.R shin.R shin_end.R shin_joint.R foot.R toe.R toe_end.R shin_joint_2.R heel.R heel_end.R
        pelvis_end.R pelvis.L thigh.L shin.L shin_end.L shin_joint.L foot.L toe.L toe_end.L shin_joint_2.L heel.L
        heel_end.L pelvis_end.L""".split()),
    # Sinow Beat, Gold, Blue, Red, Zoa, Zele (Berill and Spigell are another model format)
    "sinow": ((
        None, 0, 1, 2, 2, 2, 5, 6, 7, 8, 6, 10, 11, 12, 11, 14, 14, 16, 16, 18, 19, 19, 18, 11, 6, 6, 25, 26, 26,
        28, 28, 30, 30, 32, 33, 33, 32, 26, 37, 2, 39, 40, 41, 41, 43, 44, 45, 44, 41, 40, 39, 2, 51, 52, 53, 53,
        55, 56, 57, 56, 53, 52, 51),
        """root body_center spine spine_end spine_end_2 waist spine.001 head_joint head head_end arm_joint.L
        shoulder.L shoulder_plate.L arm_end.L shoulder_joint.L attach_blade.L upper_arm.L upper_arm_end.L
        forearm.L forearm_joint.L hand.L forearm_end.L forearm_end_2.L arm_end_2.L spine_001_end arm_joint.R
        shoulder.R arm_end.R shoulder_joint.R attach_blade.R upper_arm.R upper_arm_end.R forearm.R
        forearm_joint.R forearm_end.R hand.R forearm_end_2.R shoulder_plate.R arm_end_2.R pelvis.L thigh.L shin.L
        shin_end.L shin_joint.L foot.L foot_joint.L toe.L foot_end.L shin_end_2.L thigh_end.L attach_leg.L
        pelvis.R thigh.R shin.R shin_end.R shin_joint.R foot.R foot_joint.R toe.R foot_end.R shin_end_2.R
        thigh_end.R attach_leg.R""".split()),
    # Hildebear, Hildeblue, Hildelt, Hildetorr
    "hildebear": ((
        None, 0, 0, 0, 3, 4, 5, 6, 7, 7, 9, 10, 5, 4, 4, 14, 15, 16, 16, 18, 19, 14, 4, 22, 23, 24, 25, 26, 26, 28,
        29, 24, 23, 32, 33, 34, 34, 36, 37, 32, 23, 23, 41, 42, 42, 44, 45, 42, 23, 48, 49, 23, 51, 52),
        """root root_end root_end_2 body_center spine pelvis.R thigh.R shin.R shin_end.R shin_joint.R foot.R
        foot_end.R pelvis_end.R spine_end pelvis.L thigh.L shin.L shin_end.L shin_joint.L foot.L foot_end.L
        pelvis_end.L spine_001_joint spine.001 shoulder.L upper_arm.L forearm.L forearm_end.L forearm_joint.L
        hand.L hand_end.L arm_end.L shoulder.R upper_arm.R forearm.R forearm_end.R forearm_joint.R hand.R
        hand_end.R arm_end.R spine_001_end neck head head_end jaw_joint jaw jaw_end head_end_2 belly_joint belly
        belly_end chest_front_joint chest_front chest_front_end""".split()),
    # Dubchic, Gillchic, Dubchich, Gillchich
    "dubchic": ((
        None, 0, 1, 2, 3, 4, 4, 6, 6, 6, 9, 10, 10, 2, 2, 14, 15, 16, 17, 18, 18, 20, 17, 15, 23, 24, 25, 26, 25,
        28, 28, 30, 31, 32, 32, 32, 31, 30, 15, 15, 39, 39, 39, 15, 43, 44, 45, 46, 47, 47, 49, 46, 45, 52, 2, 2,
        55, 56, 57, 57, 59, 60, 60, 57, 56),
        """root body_center spine pelvis.R thigh.R thigh_end.R shin.R shin_end.R shin_end_2.R shin_joint.R foot.R
        foot_end.R foot_end_2.R spine_end waist spine.001 neck_joint neck head_joint head_end head head_end_2
        neck_end shoulder.R shoulder_joint.R upper_arm.R upper_arm_joint.R upper_arm_end.R forearm.R
        forearm_end.R hand.R hand_joint.R fingers.R fingers_end.R attach_muzzle fingers_end_2.R thumb.R
        hand_end.R spine_001_end spine_001_joint spine_001_end_2 spine_001_end_3 spine_001_end_4 shoulder.L
        shoulder_joint.L upper_arm.L forearm.L hand.L hand_end.L hand_joint.L fingers.L forearm_end.L
        upper_arm_joint.L upper_arm_end.L spine_end_2 pelvis.L thigh.L shin.L shin_end.L shin_joint.L foot.L
        foot_end.L foot_end_2.L shin_end_2.L thigh_end.L""".split()),
    # Ul Gibbon, Zol Gibbon
    "gibbon": ((
        None, 0, 0, 2, 3, 4, 5, 6, 6, 8, 9, 3, 11, 12, 13, 13, 15, 16, 3, 18, 19, 20, 21, 22, 23, 23, 25, 26, 27,
        26, 29, 30, 20, 32, 33, 34, 34, 36, 37, 38, 37, 40, 41, 20, 20, 44, 45, 20, 47, 48, 49, 49, 51, 52, 49, 54,
        55, 49, 57, 58, 20, 60, 61, 62, 20, 64, 65, 66, 20, 68, 69, 70, 20, 72, 73, 74, 20, 76, 77, 78, 20, 80, 81,
        82, 3),
        """root root_end body_center spine pelvis.R thigh.R shin.R shin_end.R shin_joint.R foot.R foot_end.R
        pelvis.L thigh.L shin.L shin_end.L shin_joint.L foot.L foot_end.L spine_001_joint spine.001 spine.002
        shoulder.R upper_arm.R forearm.R forearm_end.R forearm_joint.R hand.R fingers.R fingers_end.R
        hand_joint.R thumb.R thumb_end.R shoulder.L upper_arm.L forearm.L forearm_end.L forearm_joint.L hand.L
        fingers.L fingers_end.L hand_joint.L thumb.L thumb_end.L spine_002_end throat_joint throat throat_end
        neck_joint neck head head_end jaw_joint jaw jaw_end ear_joint.L ear.L ear_end.L ear_joint.R ear.R
        ear_end.R tuft_a_joint.L tuft_a.L tuft_a_tip.L tuft_a_tip_end.L tuft_b_joint.L tuft_b.L tuft_b_tip.L
        tuft_b_tip_end.L tuft_c_joint.L tuft_c.L tuft_c_tip.L tuft_c_tip_end.L tuft_a_joint.R tuft_a.R
        tuft_a_tip.R tuft_a_tip_end.R tuft_b_joint.R tuft_b.R tuft_b_tip.R tuft_b_tip_end.R tuft_c_joint.R
        tuft_c.R tuft_c_tip.R tuft_c_tip_end.R spine_end""".split()),
    # Dark Belra, Indi Belra
    "belra": ((
        None, 0, 0, 0, 3, 4, 5, 6, 6, 8, 9, 10, 4, 12, 13, 13, 15, 16, 17, 4, 4, 20, 21, 22, 23, 24, 25, 23, 27, 28,
        28, 30, 31, 31, 33, 34, 35, 36, 37, 35, 39, 40, 35, 42, 43, 35, 45, 46, 35, 48, 49, 23, 51, 52, 52, 54, 55,
        56, 57, 58, 59, 60, 58, 62, 63, 58, 65, 66, 58, 68, 69, 58, 71, 72, 55, 23, 75, 76, 77, 23, 79, 80, 81, 23),
        """root root_end root_end_2 body_center spine pelvis.L thigh.L thigh_end.L thigh_joint.L shin.L foot.L
        foot_end.L pelvis.R thigh.R thigh_end.R thigh_joint.R shin.R foot.R foot_end.R spine_end spine_001_joint
        spine.001 spine.002 spine.003 neck head head_end arm_joint.L shoulder.L arm_end.L shoulder_joint.L
        upper_arm.L upper_arm_end.L elbow_joint.L elbow_joint_2.L forearm.L forearm_joint.L spike_a.L
        spike_a_end.L forearm_joint_2.L spike_b.L spike_b_end.L forearm_joint_3.L spike_c.L spike_c_end.L hand.L
        fist.L fist_tip.L forearm_joint_4.L spike_d.L spike_d_end.L arm_joint.R shoulder.R arm_end.R
        shoulder_joint.R upper_arm.R elbow_joint.R elbow_joint_2.R forearm.R forearm_joint.R spike_a.R
        spike_a_end.R forearm_joint_2.R spike_c.R spike_c_end.R forearm_joint_3.R spike_b.R spike_b_end.R hand.R
        fist.R fist_tip.R forearm_joint_4.R spike_d.R spike_d_end.R upper_arm_end.R tube_joint.R tube.R
        tube_tip.R tube_tip_end.R tube_joint.L tube.L tube_tip.L tube_tip_end.L spine_003_end""".split()),
    # Delsaber
    "delsaber": ((
        None, 0, 1, 2, 3, 4, 5, 5, 7, 8, 3, 2, 11, 12, 13, 13, 15, 16, 11, 2, 2, 20, 21, 22, 23, 24, 24, 22, 21, 28,
        29, 30, 30, 30, 28, 21, 35, 36, 21, 38, 39, 21, 41, 42, 21, 44, 45, 21, 47, 48, 21, 0, 0, 0),
        """root body_center spine pelvis.R thigh.R shin.R shin_end.R shin_joint.R foot.R foot_end.R pelvis_end.R
        pelvis.L thigh.L shin.L shin_end.L shin_joint.L foot.L foot_end.L pelvis_end.L spine_end spine_001_joint
        spine.001 shoulder.L upper_arm.L forearm.L hand.L shield.L shoulder_plate.L shoulder.R upper_arm.R
        forearm.R hand.R attach_blade.R forearm_end.R arm_end.R neck head head_end fin_a_joint.L fin_a.L
        fin_a_end.L fin_b_joint.L fin_b.L fin_b_end.L fin_b_joint.R fin_b.R fin_b_end.R fin_a_joint.R fin_a.R
        fin_a_end.R spine_001_end root_end root_end_2 root_end_3""".split()),
}


def _key(name):
    """A name as compared on import: other programs write "thigh.L" as "thigh_L" or "Thigh L"."""
    return re.sub(r"[. ]", "_", str(name)).lower()


_TREES = {PARENTS: NAMES, PARENTS_63: NAMES_63, **{parents: tuple(names) for parents, names in CREATURES.values()}}
_INDEXES = [{_key(n): i for i, n in enumerate(names)} for names in _TREES.values()]
_EVIDENCE = {_key(n) for n in ("thigh.L", "thigh.R", "shin.L", "shin.R", "upper_arm.L", "upper_arm.R", "forearm.L", "forearm.R")}


def for_tree(parents):
    """The bone names of a node tree (each node's parent index, traversal order), or None when it has no table."""
    return _TREES.get(tuple(parents))


def for_part(nodes):
    return for_tree(n["parent"] for n in nodes)


def display(nodes, index):
    """How an export names a node of this part, for messages; None when it has no descriptive name."""
    names = for_part(nodes)
    return names[index] if names and 0 <= index < len(names) else None


def _joints(gltf):
    out = []
    for skin in gltf.get("skins") or []:
        out += [j for j in skin.get("joints", []) if j not in out]
    return out


def role_of(gltf, default="model"):
    """The part the humanoid skeleton is: "body" (a named character) or "model" (an NPC, a single model)."""
    found = {(n.get("extras") or {}).get("part") for n in (gltf["nodes"][j] for j in _joints(gltf)) if isinstance(n.get("extras"), dict)}
    for role in ("body", "model"):
        if role in found:return role
    names = [str(gltf["nodes"][j].get("name", "")) for j in _joints(gltf)] + [str(m.get("name", "")) for m in gltf.get("materials") or []]
    if any(re.match(r"(body|head|hair|cap)_(\d{3}|slot)|custom_slot", n) for n in names):return "body"
    if any(re.match(r"model_(\d{3}|slot)", n) for n in names):return "model"
    return default


def to_numbered(gltf, default="model"):
    """Rename a file's humanoid bones to the Modkit's numbered names, in place; returns how many were renamed. Only
    skin joints are looked at, and a file without the limbs' names (another skeleton) is left as it is."""
    nodes = gltf.get("nodes") or [];joints = _joints(gltf)
    keys = {j: _key(nodes[j].get("name", "")) for j in joints}
    present = set(keys.values())
    if len(present & _EVIDENCE) >= 4:
        # the skeleton whose names the file holds most of, and of those the one with the fewest left out
        index = max(_INDEXES, key=lambda names: (len(present & names.keys()), -len(names.keys() - present)))
        found = {j: index[k] for j, k in keys.items() if k in index}
    else:
        # bone_000 ... of other PSO rips: only when the tree is this skeleton, node for node
        found = {j: int(m.group(1)) for j, k in keys.items() for m in [re.fullmatch(r"bone_?(\d{1,3})", k)] if m}
        above = {c: p for p, n in enumerate(nodes) for c in n.get("children", [])}
        tree = tuple(found.get(above.get(j)) for j in sorted(found, key=found.get))
        if sorted(found.values()) != list(range(len(found))) or for_tree(tree) is None:return 0
    if not found:return 0
    role = role_of(gltf, default)
    for j, i in found.items():nodes[j]["name"] = f"{role}_{i:03d}"
    return len(found)
