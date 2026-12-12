#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""The PyCell-style layout API as SKILL functions, for SKILL++ PCell
libraries written against it (make_Box, Add, MoveBy, ...).

Semantics follow the PyCell API reference (ParamArray, ParamSpecArray, Box,
Rect, Grouping, ...). Shapes are kept as Python objects and written out
through klayout when the cell is finished.
"""

class Props(dict):
    """A SKILL property bag: obj->name is nil when the property is absent."""
    def __missing__(self, key):
        return None


def plist(items):
    """(name value name value ...) -> Props"""
    return Props(zip(items[0::2], items[1::2]))


def read_cdf(text, read_datum):
    """A cell's CDF (cdfData SKILL text, e.g. from oadb's data.dm reader):
    ->parameters is a list of parameters with ->name, ->defValue, ..."""
    cdf = plist(read_datum(text))
    cdf['parameters'] = [plist(p) for p in cdf['parameters'] or []]
    return cdf


class CellView(Props):
    """The PCell's cellview: ->parameters (values given for this instance),
    ->cell (with the cell's CDF), ->libName, ->cellName, ->viewName."""
    def __init__(self, lib, cell, view='layout', parameters=None, cdf=None):
        super().__init__(libName=lib, cellName=cell, viewName=view,
                         parameters=Props(parameters or {}),
                         cell=Props(name=cell, libName=lib, cdf=cdf))


class ParamArray(dict):
    """Name -> value; Add returns the array so calls can chain."""
    def __repr__(self):
        return 'ParamArray(%s)' % dict.__repr__(self)


class ParamSpecArray(dict):
    pass


class LibClass:
    name = 'Lib'


class TechClass:
    name = 'Tech'


Lib = LibClass()
Tech = TechClass()

_state = {'cellview': None, 'tech': None}


def inScheme(*forms):
    return forms[-1] if forms else None


def importSkillVar(*args):
    return None


def SetActiveCellView(lib, cv):
    _state['cellview'] = cv
    return cv


def ClearActiveCellView(lib, cv):
    _state['cellview'] = None
    return None


def ClearCurrentCellView(obj):
    return None


def make_ParamArray(**kw):
    return ParamArray(kw)


def make_ParamSpecArray(**kw):
    return ParamSpecArray(kw)


def Add(target, *args):
    if isinstance(target, (ParamArray, ParamSpecArray)):
        #ParamSpecArray.add(name, value, docString, constraint): keep the value
        target[args[0]] = args[1]
        return target
    raise NotImplementedError('Add on %r' % (target,))


def Open(what, cv):
    if what is Tech:
        return _state['tech']
    raise NotImplementedError('Open %r' % (what,))


def GetActiveCellView(lib=None):
    return _state['cellview']


def cdfGetCellCDF(cell):
    return cell['cdf'] if cell else None


def cdfFindParamByName(cdf, name):
    for p in (cdf['parameters'] if cdf else None) or []:
        if p['name'] == name:
            return p
    return None


def CurrentCellView(cls=None):
    """The PCell object being generated (an apcGen instance)."""
    return _state.get('pcell')


def _on_make(obj):
    if 'apcGen' in obj['__class__'].cpl:
        _state['pcell'] = obj


def GetGridResolution(tech):
    return tech['mfgGridResolution'] if tech is not None else None


def DefineGrid(cls, resolution):
    _state['grid'] = resolution
    return resolution


def HandleException(info):
    return info


def Error(info):
    raise RuntimeError(info)


FUNCTIONS = [inScheme, importSkillVar, SetActiveCellView, ClearActiveCellView,
             ClearCurrentCellView, make_ParamArray, make_ParamSpecArray, Add, Open,
             HandleException, Error, GetActiveCellView, cdfGetCellCDF, cdfFindParamByName,
             CurrentCellView, GetGridResolution, DefineGrid]
VARIABLES = {'Lib': Lib, 'Tech': Tech, 'iCoord': 'iCoord', 'Coord': 'Coord'}


def install(skill, tech=None):
    """skill: interp's skill namespace (procedures, variables)."""
    import skillpp
    _state['tech'] = tech
    if _on_make not in skillpp.on_make:
        skillpp.on_make.append(_on_make)
    for f in FUNCTIONS:
        skill.procedures[f.__name__] = f
    for k, v in VARIABLES.items():
        skill.variables[k] = v
