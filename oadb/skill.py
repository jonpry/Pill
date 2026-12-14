#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Virtuoso-style tech file functions for Pill, backed by an OA tech.db.

    from oadb import skill as techskill
    techskill.register(interp.skill.procedures, 'pdk/tech.db')

Implements (subset of the SKILL API, values in user units):
  techGetTechFile, techGetLayerNum, techGetLayerName, techGetLayerAbbrev,
  techGetPurposeNum, techGetPurposeName, techGetSpacingRule,
  techGetOrderedSpacingRule, techGetMfgGridResolution, techGetParam
and tf~>dbuPerUU / tf~>mfgGridResolution / tf~>userUnits on the tech file.

Rule lookup: constraints of the given name in the 'foundry' constraint group
and its subgroups (depth first, OA member order) whose layers match. A
constraint without parameters is preferred, as the plain form of the rule.
Distances are converted from DBU to user units, areas (rule names containing
'Area') by DBU squared; non-integer values (tables, ranges) are returned in
oadb's Python form, unconverted.
"""

from .tech import TechDB

# DFII rule names that OA stores under another name, tried if the rule
# itself isn't found
RULE_ALIASES = {'minEnclosure': 'minExtension'}


class TechFile:
    def __init__(self, path):
        self.db = TechDB(path)
        layers = self.db.layers()
        self.layer_by_name = {l.name: l for l in layers}
        self.layer_by_num = {l.number: l for l in layers}
        purposes = self.db.purposes()
        # system purposes that tech files use without defining them
        builtin = {'drawing%d' % i: 240 + i for i in range(1, 10)}
        builtin['drawing'] = -1
        builtin['pin'] = 251            # Virtuoso's system pin purpose (seen in layouts)
        self.purpose_by_name = dict(builtin)
        self.purpose_by_name.update({p.name: p.number for p in purposes})
        self.purpose_by_num = {v: k for k, v in builtin.items()}
        self.purpose_by_num.update({p.number: p.name for p in purposes})
        self.dbu = self.db.dbu_per_uu() or 1000
        self.props = self.db.props()
        self._rules = None

    # ~> access from SKILL
    def __getitem__(self, key):
        return {
            'dbuPerUU': float(self.dbu),
            'mfgGridResolution': self.props.get('mfgGrid'),
            'userUnits': self.db.view_units().get('maskLayout', (None, None))[1],
            'objType': 'techFile',
        }.get(key)

    def layer_num(self, layer):
        """A layer given as name, number or (name purpose) list -> number."""
        if isinstance(layer, (list, tuple)):
            layer = layer[0]
        if isinstance(layer, int):
            return layer
        l = self.layer_by_name.get(layer)
        return l.number if l else None

    def rules(self):
        """{rule name: [Constraint]} for the foundry group, search order."""
        if self._rules is None:
            cons = self.db.constraints()
            groups = self.db.constraint_groups()
            byname = {g.name: i for i, g in enumerate(groups)}
            out, seen = {}, set()

            def walk(gi):
                if gi in seen:
                    return
                seen.add(gi)
                for kind, i in groups[gi].members:
                    if kind == 'g':
                        walk(i)
                    else:
                        out.setdefault(cons[i].name, []).append(cons[i])
            if 'foundry' in byname:
                walk(byname['foundry'])
            self._rules = out
        return self._rules

    def find_rule(self, rule, layers, ordered=True):
        nums = [self.layer_num(l) for l in layers]
        if None in nums:
            return None
        for name in (rule, RULE_ALIASES.get(rule)):
            if not name:
                continue
            cands = [c for c in self.rules().get(name, [])
                     if c.layers is not None and (list(c.layers) == nums or
                                                  (not ordered and sorted(c.layers) == sorted(nums)))]
            if cands:
                plain = [c for c in cands if not c.params]
                return (plain or cands)[0]
        return None

    def to_user(self, rule, value):
        kind, v = value
        if kind == 'IntValue':
            return v / (self.dbu * self.dbu if 'Area' in rule else self.dbu)
        if kind == 'DualIntValue':
            return [x / self.dbu for x in v]
        if kind == 'BooleanValue':
            return bool(v)
        return v


_tf = None


def techGetTechFile(*args):
    return _tf


def techGetLayerNum(tf, name):
    return tf.layer_num(name)


def techGetLayerName(tf, num):
    l = tf.layer_by_num.get(num)
    return l.name if l else None


def techGetLayerAbbrev(tf, name):
    l = tf.layer_by_name.get(name)
    return (l.abbrev or l.name) if l else None


def techGetPurposeNum(tf, name):
    return tf.purpose_by_name.get(name)


def techGetPurposeName(tf, num):
    return tf.purpose_by_num.get(num)


def techGetLP(tf, lpp, purpose=None):
    """The layer-purpose pair ("layer" "purpose"), or nil if the tech does not
    define both. (Virtuoso returns an LP object; callers here only test it.)"""
    if purpose is None and isinstance(lpp, (list, tuple)):
        lpp, purpose = lpp[0], (lpp[1] if len(lpp) > 1 else 'drawing')
    if tf is None or tf.layer_num(lpp) is None:
        return None
    if purpose not in tf.purpose_by_name:
        return None
    return [lpp, purpose]


def techGetSpacingRule(tf, rule, layer1, layer2=None):
    layers = [layer1] if layer2 is None else [layer1, layer2]
    c = tf.find_rule(rule, layers, ordered=False)
    return tf.to_user(rule, c.value) if c else None


def techGetOrderedSpacingRule(tf, rule, layer1, layer2):
    c = tf.find_rule(rule, [layer1, layer2], ordered=True)
    return tf.to_user(rule, c.value) if c else None


def techGetMfgGridResolution(tf):
    return tf.props.get('mfgGrid')


def techGetParam(tf, name):
    # techParams themselves aren't decoded yet (they are probably in the
    # scrambled data); fall back to the tech properties (cadGrid, ...)
    return tf.props.get(name)


FUNCTIONS = [techGetTechFile, techGetLayerNum, techGetLayerName, techGetLayerAbbrev,
             techGetPurposeNum, techGetPurposeName, techGetSpacingRule,
             techGetOrderedSpacingRule, techGetMfgGridResolution, techGetParam, techGetLP]


def register(procedures, path):
    """Load a tech.db and install the tech functions into a SKILL
    procedure table (interp.skill.procedures)."""
    global _tf
    _tf = TechFile(path)
    for f in FUNCTIONS:
        procedures[f.__name__] = f
    return _tf
