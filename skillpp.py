#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""SKILL++ object system for Pill: classes, instances, generic functions.

Classes and method tables come from a context heap dump (binary/ctxheap.py),
method bodies from decompiled functions (daenerys). Instances and class
objects are dict-like, so SKILL's obj->slot and obj->slot = v (compiled by
Pill to subscripts) work on them.

Dispatch is on the class of the first argument along its precedence list,
then t. callNextMethod/nextMethodp use a stack of dispatch frames.
"""

import copy
import re

classes = {}            # name -> SkillClass
generics = {}           # name -> {specializer: procedure name}
_frames = []            # dispatch frames: (generic, remaining procedure names, args, kwargs)
_procs = None           # skill.procedures, set by install()


class SkillClass:
    def __init__(self, name, supers=(), slots=()):
        self.name = name
        self.supers = list(supers)          # precedence order, without self and t
        self.slots = list(slots)
        self.data = {}                      # class-level slots (self->__class__->x)

    @property
    def cpl(self):
        return [self.name] + self.supers

    def __getitem__(self, key):
        if key == 'name':
            return self.name
        return self.data.get(key)

    def __setitem__(self, key, value):
        self.data[key] = value

    def __repr__(self):
        return '<class %s>' % self.name


class SkillObject:
    def __init__(self, cls):
        object.__setattr__(self, '_cls', cls)
        object.__setattr__(self, '_slots', {s: None for s in cls.slots})

    def __getitem__(self, key):
        if key == '__class__':
            return getattr(self, '_bag', None) or self._cls
        if key in self._slots:
            return self._slots[key]
        bag = getattr(self, '_bag', None)
        return bag.data.get(key) if bag is not None else None

    def __setitem__(self, key, value):
        #like the runtime's Setattr on a pcObj: a key that is not a slot goes
        #to the object's __class__ table
        if key == '__class__':
            object.__setattr__(self, '_cls', value)
        elif key in self._slots or getattr(self, '_bag', None) is None:
            self._slots[key] = value
        else:
            self._bag.data[key] = value

    def __contains__(self, key):
        return key in self._slots

    def __repr__(self):
        return '<%s instance>' % self._cls.name


def _name(x):
    """A class or generic given as symbol (str), class, or None."""
    if isinstance(x, SkillClass):
        return x.name
    return x


def class_of(x):
    """The SKILL++ class of an instance (SkillObject, or a runtime object
    implemented in Python that carries _cls)."""
    return getattr(x, '_cls', None) if not isinstance(x, SkillClass) else None


def _eqv_keys(x):
    """eqv specializers x matches: (eqv nil), or a function or class by name
    (SKILL++ has one namespace, so a class name evaluates to the function
    of that name)."""
    if x is None:
        return [('eqv', None)]
    if isinstance(x, SkillClass):
        return [('eqv', x.name)]
    if callable(x) and hasattr(x, '__name__'):
        return [('eqv', x.__name__)]
    if isinstance(x, str):
        return [('eqv', x)]
    return []


def cpl_of(x):
    """Precedence list used to dispatch on x."""
    return _eqv_keys(x) + _cpl_of(x)


def _cpl_of(x):
    c = class_of(x)
    if c is not None:
        return c.cpl + ['t']
    if isinstance(x, SkillClass):
        return ['class', 'standardObject', 't']
    if x is None:
        return ['null', 'symbol', 'list', 't']
    if isinstance(x, bool):
        return ['symbol', 't']
    if isinstance(x, int):
        return ['fixnum', 'number', 't']
    if isinstance(x, float):
        return ['flonum', 'number', 't']
    if isinstance(x, str):
        return ['string', 'symbol', 't']
    if isinstance(x, (list, tuple)):
        return ['list', 't']
    return ['t']


def applicable(generic, cpl):
    table = generics.get(generic, {})
    return [table[c] for c in cpl if c in table]


def _call(generic, methods, args, kwargs):
    if not methods:
        raise RuntimeError('no applicable method for %s on %r' % (generic, args[:1]))
    _frames.append((generic, methods[1:], args, kwargs))
    try:
        return _procs[methods[0]](*args, **kwargs)
    finally:
        _frames.pop()


def dispatch(generic, args, kwargs):
    if not args:
        raise RuntimeError('generic %s called without arguments' % generic)
    return _call(generic, applicable(generic, cpl_of(args[0])), list(args), kwargs)


def make_generic(name):
    def generic(*args, **kwargs):
        return dispatch(name, args, kwargs)
    generic.__name__ = name
    return generic


# ---- SKILL++ functions ------------------------------------------------------

def callNextMethod(*args, **kwargs):
    if not _frames:
        raise RuntimeError('callNextMethod outside a method')
    generic, rest, fargs, fkwargs = _frames[-1]
    if not args and not kwargs:
        args, kwargs = fargs, fkwargs
    return _call(generic, rest, list(args), kwargs)


def nextMethodp(*args):
    return bool(_frames and _frames[-1][1])


def findClass(name):
    return classes.get(_name(name))


def classOf(x):
    return class_of(x)


def className(c):
    return c.name if isinstance(c, SkillClass) else None


native = {}             # class name -> constructor, for classes implemented in Python
native_bases = {}       # runtime base class name -> factory(cls) for SKILL++ subclasses of it


def allocateInstance(cls):
    if not isinstance(cls, SkillClass) and _name(cls) in native:
        return native[_name(cls)]()
    c = cls if isinstance(cls, SkillClass) else classes[_name(cls)]
    for base in c.cpl:
        if base in native_bases:
            return native_bases[base](c)
    return SkillObject(c)


on_make = []            # hooks called with each new instance (before initializeInstance)


def instance_bag(obj):
    """The runtime's apcGen initializeInstance gives each PCell object its own
    __class__ property table, so per-cell data (cdf_map, pBag, flags set by
    ApcInitClassData...) does not carry over to the next cell of the class."""
    bag = copy.copy(obj._cls)
    bag.data = {'__name__': obj._cls.name, 'self': obj}
    object.__setattr__(obj, '_bag', bag)


def makeInstance(cls, **initargs):
    obj = allocateInstance(cls)
    if hasattr(obj, '_cls') and 'apcGen' in obj._cls.cpl:
        instance_bag(obj)
    for hook in on_make:
        hook(obj)
    for k, v in initargs.items():
        obj[k] = v
    if 'initializeInstance' in generics:
        dispatch('initializeInstance', [obj], initargs)
    return obj


def callAs(cls, generic, *args, **kwargs):
    """Call generic's method as if args[0] were an instance of cls."""
    c = cls if isinstance(cls, SkillClass) else classes.get(_name(cls))
    cpl = (c.cpl if c else [_name(cls)]) + ['t']
    return _call(_name(generic), applicable(_name(generic), cpl), list(args), kwargs)


def isCallable(name):
    f = _procs.get(_name(name))
    return f is not None and not getattr(f, '_missing', False)


def apply(fn, *args):
    """apply(fn [arg ...] list): leading arguments, then the list's elements."""
    f = _procs[fn] if isinstance(fn, str) else fn
    if not args:
        return f()
    return f(*args[:-1], *(args[-1] or []))


def Hasattr(obj, name):
    if hasattr(obj, '_slots'):
        if name in obj._slots:
            return obj._slots[name] is not None
        bag = getattr(obj, '_bag', None)     # not a slot: the __class__ table
        return bag is not None and name in bag.data
    if isinstance(obj, SkillClass):
        return name in obj.data
    if isinstance(obj, dict):               # a table: Has_key
        return name in obj and obj[name] != 'unbound'
    return False


def Setattr(obj, name, value):
    obj[name] = value
    return value


def Getattr(obj, name):
    return obj[name]


_vars = None            # skill.variables, set by install()


class Environment(dict):
    """theEnvironment(): a frame's variables as an object (env->? lists the
    names, env->name gives a value)."""
    def __getitem__(self, key):
        if key == '?':
            return list(self.keys())
        return dict.get(self, key)


def theEnvironment(names=None):
    """The variables of the current frame. The decompiler names them, as
    Pill has no environment objects: theEnvironment('(a b ...))."""
    env = Environment()
    for n in names or []:
        for k in (n, n.replace('\\', '')):
            if _vars is not None and k in _vars:
                env[n.replace('\\', '')] = _vars[k]
                break
    return env


FUNCTIONS = [theEnvironment, callNextMethod, nextMethodp, findClass, classOf, className, allocateInstance,
             makeInstance, callAs, isCallable, apply, Hasattr, Setattr, Getattr]


# ---- loading ----------------------------------------------------------------

def load_heap_dump(path, read_datum, names_by_addr=None):
    """Read ctxClasses and ctxMethods from a ctxheap.py dump. names_by_addr
    (hex code address -> function label) renames functions in eqv
    specializers to their decompiled labels."""
    names_by_addr = names_by_addr or {}

    def spec_key(spec):
        if isinstance(spec, list):          # (first-arg-spec t t ...)
            if any(e is not True for e in spec[1:]):
                print('skillpp: only the first argument is dispatched on:', spec)
            spec = spec[0]
        if isinstance(spec, list) and spec and spec[0] == 'eqv':
            if len(spec) == 2:              # (eqv nil)
                return ('eqv', spec[1])
            label = spec[2][0]              # (eqv function (label@addr))
            name, addr = label.split('@')
            return ('eqv', names_by_addr.get(addr, name))
        return spec
    text = open(path).read()

    def quoted(var):
        m = re.search(r"^%s = '" % var, text, re.M)
        start = m.end()
        depth, i = 0, start
        while True:                      # find the end of the quoted list
            ch = text[i]
            if ch == '"':
                i += 1
                while text[i] != '"':
                    i += 2 if text[i] == '\\' else 1
            elif ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    return read_datum(text[start:i + 1])
            i += 1

    for entry in quoted('ctxClasses') or []:
        name, supers, slots = entry[0], entry[1] or [], entry[2] or []
        classes[name] = SkillClass(name, supers, [s[0] for s in slots if s])
    for entry in quoted('ctxMethods') or []:
        gen, methods = entry[0], entry[1:]
        table = generics.setdefault(gen, {})
        for spec, label in methods:
            key = spec_key(spec)
            if isinstance(key, (str, tuple)):
                table[key] = names_by_addr.get(label.split('@')[1], label.split('@')[0])
    # SKILL++ top-level data definitions (define'd lists, strings, numbers)
    if re.search(r"^ctxDefines = '", text, re.M):
        for entry in quoted('ctxDefines') or []:
            defines[entry[0]] = entry[1] if len(entry) > 1 else None
    # base classes that live in Virtuoso, not in the context
    for c in list(classes.values()):
        for s in c.supers:
            if s not in classes:
                classes[s] = SkillClass(s, [x for x in c.supers[c.supers.index(s) + 1:]])


defines = {}            # context name -> value of a SKILL++ top-level define


RUNTIME_CLASS_VARIABLES = {
    'apcGen', 'AttrDict', 'Box', 'CompoundComponent', 'Exception', 'Grouping',
    'GroupingRef', 'iBox', 'InstanceArray', 'InstanceArrayRef', 'InstanceRef',
    'InstPin', 'iPoint', 'MultiPath', 'ParamSpec', 'pcGrid', 'pcObj', 'pcSet',
    'pcTransform', 'PhysCompRef', 'Point', 'PROG_RETURN', 'Rect', 'ShapeRef',
    'str', 'string'}


def install(procedures, variables=None):
    """Install the SKILL++ functions and a dispatcher for every generic.
    defclass binds no variable: only the classes the runtime itself binds
    ((setq Rect (findClass 'Rect)) ...) become global variables; other class
    names stay unbound (nil), which (eqv nil) methods rely on."""
    global _procs, _vars
    _procs = procedures
    _vars = variables
    if variables is not None:
        for name, c in classes.items():
            if name in RUNTIME_CLASS_VARIABLES:
                variables.setdefault(name, c)
    for f in FUNCTIONS:
        procedures[f.__name__] = f
    for g in generics:
        procedures[g] = make_generic(g)
