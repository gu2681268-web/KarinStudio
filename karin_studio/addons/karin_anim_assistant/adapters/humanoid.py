# -*- coding: utf-8 -*-
"""Humanoid role adapter (pure Python, no bpy dependency).

The studio only accepts humanoid characters.  This module maps skeleton bone
names to standard humanoid roles.  It understands the bone naming conventions
of Karin/VRChat avatars, Mixamo and 3ds Max Biped; a per-model override table
always wins, so unusual names are handled by one JSON edit rather than code.
"""
import re

# Required for every humanoid: torso, head and both arm/leg chains (17 roles).
REQUIRED_ROLES = [
    "hips", "spine", "chest", "neck", "head",
    "left_upper_arm", "left_lower_arm", "left_hand",
    "right_upper_arm", "right_lower_arm", "right_hand",
    "left_upper_leg", "left_lower_leg", "left_foot",
    "right_upper_leg", "right_lower_leg", "right_foot",
]
OPTIONAL_ROLES = ["left_shoulder", "right_shoulder", "left_toe", "right_toe"]

ROLE_ALIASES = {
    "hips": ["hips", "pelvis", "bip01pelvis"],
    "spine": ["spine", "bip01spine"],
    "chest": ["chest", "spine2", "spine1", "bip01spine1", "bip01spine2"],
    "neck": ["neck", "bip01neck"],
    "head": ["head", "bip01head"],
    "left_shoulder": ["leftshoulder", "leftclavicle", "bip01lclavicle", "leftcollarbone", "shoulderl"],
    "right_shoulder": ["rightshoulder", "rightclavicle", "bip01rclavicle", "rightcollarbone", "shoulderr"],
    "left_upper_arm": ["leftupperarm", "leftarm", "bip01lupperarm", "lupperarm", "upperarml"],
    "right_upper_arm": ["rightupperarm", "rightarm", "bip01rupperarm", "rupperarm", "upperarmr"],
    "left_lower_arm": ["leftlowerarm", "leftforearm", "bip01lforearm", "lforearm", "lowerarml"],
    "right_lower_arm": ["rightlowerarm", "rightforearm", "bip01rforearm", "rforearm", "lowerarmr"],
    "left_hand": ["lefthand", "bip01lhand", "lhand", "handl"],
    "right_hand": ["righthand", "bip01rhand", "rhand", "handr"],
    "left_upper_leg": ["leftupperleg", "leftupleg", "bip01lthigh", "lthigh", "upperlegl"],
    "right_upper_leg": ["rightupperleg", "rightupleg", "bip01rthigh", "rthigh", "upperlegr"],
    "left_lower_leg": ["leftlowerleg", "leftleg", "bip01lcalf", "lcalf", "lowerlegl"],
    "right_lower_leg": ["rightlowerleg", "rightleg", "bip01rcalf", "rcalf", "lowerlegr"],
    "left_foot": ["leftfoot", "bip01lfoot", "lfoot", "footl"],
    "right_foot": ["rightfoot", "bip01rfoot", "rfoot", "footr"],
    "left_toe": ["lefttoe", "lefttoebase", "lefttoe0", "bip01ltoe0", "bip01ltoe1"],
    "right_toe": ["righttoe", "righttoebase", "righttoe0", "bip01rtoe0", "bip01rtoe1"],
}


def normalize(name):
    """Normalize a bone name: drop Mixamo prefix, case, spaces, punctuation."""
    s = str(name).strip().lower()
    s = re.sub(r"^mixamorig[:\s_]*", "", s)
    s = re.sub(r"^armature[:\s]*", "", s)
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def resolve_roles(bone_names, overrides=None):
    """Map bone names to standard humanoid roles.

    Returns dict: roles (role -> actual bone name | None), missing_required,
    missing_optional, matched_required, required_total, is_humanoid.
    """
    by_norm = {}
    for n in bone_names:
        by_norm.setdefault(normalize(n), n)
    names_set = set(bone_names)
    roles = {}
    for role, aliases in ROLE_ALIASES.items():
        found = None
        if overrides and overrides.get(role):
            cand = overrides[role]
            if cand in names_set:
                found = cand
        if found is None:
            for alias in [role] + aliases:
                na = normalize(alias)
                if na in by_norm:
                    found = by_norm[na]
                    break
        roles[role] = found
    missing_req = [r for r in REQUIRED_ROLES if roles.get(r) is None]
    missing_opt = [r for r in OPTIONAL_ROLES if roles.get(r) is None]
    return {
        "roles": roles,
        "missing_required": missing_req,
        "missing_optional": missing_opt,
        "matched_required": len(REQUIRED_ROLES) - len(missing_req),
        "required_total": len(REQUIRED_ROLES),
        "is_humanoid": not missing_req,
    }


def summary(result):
    """One-line summary for UI/logs."""
    txt = "humanoid %d/%d" % (result["matched_required"], result["required_total"])
    if result["missing_required"]:
        txt += " missing=" + ",".join(result["missing_required"])
    return txt
