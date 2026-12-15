#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Utilities of the PyCell API used by PyCell libraries."""

import sys


class AttrDict:
    """A dictionary whose entries are read and written as attributes."""

    def __init__(self, *args, **kw):
        self.__dict__.update(*args, **kw)

    def __getitem__(self, k):
        return self.__dict__[k]

    def __setitem__(self, k, v):
        self.__dict__[k] = v

    def __delitem__(self, k):
        del self.__dict__[k]

    def __contains__(self, k):
        return k in self.__dict__

    def __iter__(self):
        return iter(self.__dict__)

    def __len__(self):
        return len(self.__dict__)

    def keys(self):
        return list(self.__dict__)

    def items(self):
        return list(self.__dict__.items())

    def values(self):
        return list(self.__dict__.values())

    def get(self, k, d=None):
        return self.__dict__.get(k, d)

    def has_key(self, k):
        return k in self.__dict__

    def __repr__(self):
        return 'AttrDict(%r)' % self.__dict__


def importConstants(clslist, env=None, explist=None):
    """Copy the upper-case members of each class into a namespace (the
    caller's globals by default): importConstants(Direction) makes NORTH
    etc. available."""
    if env is None:
        env = sys._getframe(1).f_globals
    if not isinstance(clslist, (list, tuple)):
        clslist = [clslist]
    for cls in clslist:
        for n in dir(cls):
            if n.isupper():
                env[n] = getattr(cls, n)
                if explist is not None:
                    explist.append(n)


def getMinExtensions(tech, outerLayer, innerLayer, width=None):
    """(minExtension, endOfLineExt, all4sidesExt) of outerLayer over
    innerLayer from the technology's rules; None where there is no rule."""
    ext = None
    if tech.physicalRuleExists('minExtension', outerLayer, innerLayer):
        ext = float(tech.getPhysicalRule('minExtension', outerLayer, innerLayer))
    return (ext, None, None)
