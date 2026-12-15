#!/usr/bin/env python3
#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Generate a PyCell (Python DLO PCell) from an OA library to GDS.

  pycellgen.py --lib LIBDIR [--props DIR ...] CELL [name=value ...] -o out.gds

The library directory holds the cells' data.dm (CDF and properties), the
tech.db, and the PyCell code packages (<dir>/<package>/__init__.py with
definePcells(lib)). Python 2 package code is converted on import.
--props adds directories searched for cell data.dm files the library
lacks (an install's spare cells).
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import py2load            # noqa: E402
import cni._coord         # noqa: E402
from cni import dlo       # noqa: E402
from cni import gen       # noqa: E402
from cni.out import write_gds   # noqa: E402

# the native coordinate module PyCell libraries import, by platform name,
# and the runtime's extension module
for _n in ('_coord_x86_64', '_coord_i686', '_coord_sol'):
    sys.modules[_n] = cni._coord
import cni._PyxDloApi    # noqa: E402
sys.modules['_PyxDloApi'] = cni._PyxDloApi


def parse_value(v, default=None):
    """A name=value string as the type of the parameter's default."""
    if isinstance(default, str):
        return v
    if isinstance(default, bool):
        if v.lower() in ('true', 't', '1', 'yes'):
            return True
        if v.lower() in ('false', 'nil', '0', 'no'):
            return False
        raise SystemExit('boolean parameter given %r' % v)
    for f in (int, float):
        try:
            return f(v)
        except ValueError:
            pass
    return v


def setup(libdir, props=(), name=None):
    libdir = os.path.abspath(libdir)
    name = name or os.path.basename(libdir)
    dlo.Lib.define(name, libdir, extra=[os.path.abspath(p) for p in props])
    gen.add_package_dir(name, libdir)
    lib = dlo.Lib.open(name)
    lib.getTech()
    return name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--lib', required=True, help='OA library directory')
    ap.add_argument('--props', action='append', default=[], help='extra directories of cell data.dm')
    ap.add_argument('cell')
    ap.add_argument('params', nargs='*', help='name=value')
    ap.add_argument('--params-json', help='parameters as a JSON object (exact types)')
    ap.add_argument('-o', '--out', help='output GDS')
    ap.add_argument('--list-params', action='store_true',
                    help="print the cell's parameters and defaults, then exit")
    a = ap.parse_args(argv)
    if not a.out and not a.list_params:
        ap.error('-o/--out is required')
    name = setup(a.lib, a.props)
    specs = gen.param_specs(name, a.cell)
    if a.list_params:
        for k in specs.keys():
            sp = specs[k]
            print('%s = %r%s' % (k, sp.defaultValue, '  # ' + sp.description if sp.description else ''))
        return
    params = dict(p.split('=', 1) for p in a.params)
    params = {k: parse_value(v, specs[k].defaultValue if k in specs.keys() else None)
              for k, v in params.items()}
    if a.params_json:
        import json
        params.update(json.loads(a.params_json))
    for k in params:
        if k not in specs.keys():
            print('warning: %s has no parameter %r (ignored); see --list-params'
                  % (a.cell, k), file=sys.stderr)
    m = gen.generate(name, a.cell, 'layout', params)
    write_gds(m, a.out, a.cell)


if __name__ == '__main__':
    main()
