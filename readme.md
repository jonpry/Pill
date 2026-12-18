## Intro

   Pill is an open source interpreter for the Cadence Skill language. Its purpose is to run PCell generator codes used in VLSI. Pill is written in Python and compiles the source into Python bytecode where it is then executed alongside regular python functions at similar speed to "native" python codes. Geometry functions are called through the Klayout API to yield usable gds2.
  
  The process of importing PDK codes and then validating the results is tedious. At this time, Pill is more of a tool to help you create a working Klayout-based PDK than an out-of-the-box solution to import. 
  
## Requirements
- Python 3.7+
- KLayout's Python module: `python3 -m pip install klayout` (the standalone package provides `klayout.db` and `klayout.lib`; there is no need to build KLayout). Install it with the same `python3` that runs Pill: `ModuleNotFoundError: No module named 'klayout.db'` usually means it went to another interpreter.
- Parsimonious, eg. `python3 -m pip install parsimonious`
- Python bytecode package, eg. `python3 -m pip install bytecode`
- For Python 2 PyCells: `lib2to3` (Python 3.12 and older), or `python3 -m pip install fissix` where it is missing (Python 3.13 removed it)
- G++ for CDB/Virtuoso binary tools

`daenerys` reads 64-bit context files only. Virtuoso installs keep those in a `64bit/` directory beside the 32-bit ones.
   
## CDB Examples
1. Run 'git submbodule update --init' to download the example PDK
2. cd into ./binary
3. Run ./build.sh
4. Run ./proc_examples.sh
5. From the root directory, run ./entry.py
6. This will takes some time to compile all of the cells, future runs will be faster. 
7. Open foo.gds in klayout

## Getting started with PCELLS
   First you must extract data from the PDK and make appropriate edits to entry.py. Entry.py is a template file for cell generation.
   1.  Find your layermap file. Pill knows how to read files with '#' comments and 4 element tuples describing each layer. Such as:
```
 ref		drawing		0	0`
```
   Copy this file into the pill directory
   In entry.py, change `layermap_file` to the filename.
   
   2.  In virtuoso, run:

```
    dbOpenBag(ddGetObj("@lib","@cell"))~>prop~>??
```

Copy and paste the output into yourcell_props.il then edit `props_file` in entry.py to this filename

   3. In virtuoso, run: 
   ```
dbDumpPcDefinePcell(dbOpenCellViewByType("@lib" "pch" "layout" "maskLayout") "/tmp/pch.il")
```
4. Open the resulting file. There should be 3 primary sections, the first being a description of the cell. The second is a list of triplet parameters, and the third is code. The triplets needs to be copied into the `defaults =` section of the entry.py. Typically the code section wraps a single function call. We will make the target of that call our `func=` in entry.py.
5. Extract code. Use `pp(functionName)` in Virtuoso to pretty-print the skill of interest. Create a .il file with the function. In practice this function will call many other PDK functions that must also be exported. It is best to not have functions that self-reference in the same file, so you will end up with several files that must be loaded in a specific order. These will be listed in the `codes=[]`.
6. Execute entry.py and the pcell should be generated
7. In your props.il there will be at least one function near the text "callback", this function should also be exported to allow the default parameters to be modified. 

## Notes

The compiler is fairly slow. The compiled bytecode objects are cached, so subsequent runs will be faster. If codegen changes, you will need to force a recompile (not necessary if only runtime functions are modified). To force a recompile, bump the iversion. Modified skill files are automatically recompiled. 

The Skill language is difficult to parse, and the meaning of statements changes drastically depending on if an identifier is a function. In many cases a parse error will be caused by undelcared functions (which are incorrectly assumed to be variables). The parsing errors give approximate line locations which often correlate to an undeclared function, typically another PDK function you need to export, or a missing runtime function. 

Sometimes functions needs to be defined, but don't need to exist.  For example "xxxx_customer_Callback" style functions. To overcome these issues, before calling cload(), add a line like `interp.skill.procedures['xxxx_customer_Callback'] = None`

## Python interop
Skill calls python code through the interp.skill.procedures dictionary, which is largely populated in runtime.py. Types are largely native or can be coerced into native types. Very little needs to be done in order to marshal things in/out of the python world. In some rare cases a piece of code will call ~> on something that is actually a list, in which case returned lists should be instances of tools.SkillDeref instead. 

## Binary contexts
Many people do not have the SkillDev license required to pretty-print skill code from within Virtuoso. If your PDK is distributed in binary form, the binary subdirectory contains a program that can dump 64bit context files. This is a work in progress, but generates 99% working code. 

## Encrypted Skill
`binary/ile_decrypt.py` recovers the key from the ciphertext and extracts usable skill code from .ile/.cbe files

## CDB File format
A beta tool is available for extracting the contents of CDB format files. Currently it seems to extract usable Skill and static geometry, but pcell extraction is somewhat manual as far as extracting code and props, and then importing into Pill. Currently only loads files written from big-endian 32-bit machines because I don't have any other CDB's to test on. 
### Loading static CDB files
1. cd binary
2. ./build.sh
3. ./xx /path/to/pdk/library/cell_name/LAYOUT/LAYOUT.CDB      //It is important that the destination path is formatted correctly as the cell name is extracted from the subdirectory
4. The output will be written to output/cell_name.il   //Viewing this file will show any instantiated cells that may also need to be extracted
5. Edit static_cells[] in entry.py to load the cells. 
6. Change interp.layout("cell_name") in entry.py to correct cell
7. Run ./entry.py and the output will be generated into "foo.gds"


## OpenAccess tech.db (work in progress)
The `oadb` package is a start at reading OpenAccess 22.60 `tech.db` files, aiming to pull out layers, purposes and rules without a Virtuoso license. So far it decodes the table directory, the string table, the generic column-store table format, purposes, layers (numbers, material, mask numbers, abbreviations and other AppDefs, and derived layer operations with their operands and parameters), via definitions, and constraints (design rules) with their groups, parameters and values, including ranges, arrays and lookup tables.

    python3 -m oadb pdk/tech.db              # table directory and version info
    python3 -m oadb pdk/tech.db -s           # string table
    python3 -m oadb pdk/tech.db -t 0x10e     # hex dump a table
    python3 -m oadb pdk/tech.db -x tables/   # write each table to a file
    python3 -m oadb pdk/tech.db -l           # layers, incl. derived layer definitions
    python3 -m oadb pdk/tech.db -p           # purposes
    python3 -m oadb pdk/tech.db -v           # via definitions
    python3 -m oadb pdk/tech.db -c [GROUP]   # constraints by group
    python3 -m oadb lib/cell/data.dm         # cell/view properties (data.dm)
    python3 -m oadb lib/cell/data.dm --cdf   # the cell's CDF as SKILL text
    python3 -m oadb lib/cell/layout/layout.oa  # a layout's shapes

Layout cellviews (`layout.oa`) are read by `oadb.LayoutData`: rectangles, polygons, paths and labels with their layer-purpose pairs, in database units. Instances are counted but their masters are not decoded yet. A SKILL PCell supermaster's parameter values, when the layout stores them, come from `LayoutData.pcell_params()`. Checked against the OpenAccess API (`oadb/oracle/run_layout.sh`) on a 5nm PDK library, shape for shape.

`data.dm` files (OA's library, cell and view property stores) are read by `oadb.DMData`. In a PDK the cell-level one holds the CDF (`cdfData`), with every parameter's default, choices and callback, plus cell properties like `pdk_version`. Previously that came from `dbOpenBag(...)~>prop~>??` in Virtuoso.

If an OpenAccess install with Tcl bindings is available (Synopsys PyCell Studio ships one), `oadb/oracle` dumps the same data through the real OA API and checks oadb against it:

    oadb/oracle/run.sh pdk/tech.db /tmp/oracle
    python3 -m oadb.oracle.compare pdk/tech.db /tmp/oracle
    oadb/oracle/run_dm.sh lib/cell - /tmp/dm.txt        # or a view name instead of -
    python3 -m oadb.oracle.compare --dm lib/cell/data.dm /tmp/dm.txt

To answer a PCell's tech file queries from a tech.db, set `tech_db = "pdk/tech.db"` in entry.py (or call `interp.load_tech(path)` after `interp.init()`). This installs `techGetTechFile`, `techGetLayerNum`/`Name`/`Abbrev`, `techGetPurposeNum`/`Name`, `techGetSpacingRule`, `techGetOrderedSpacingRule`, `techGetMfgGridResolution` and `techGetParam` (see `oadb/skill.py` for how rules are looked up). Distances come back in user units. `techParams` are not decoded yet, so `techGetParam` only knows the tech properties such as `cadGrid`.

## Python PyCells
Libraries whose PCells are Python "PyCells" (the DLO API: `from cni.dlo import *`, classes derived from `DloGen`) can be generated without the vendor runtime:

```
python3 pycellgen.py --lib /path/to/oalib CELL [name=value ...] [--params-json '{...}'] -o cell.gds
```

The library directory must hold the cells' `data.dm` (CDF and property bag), the `tech.db`, and the PyCell code packages (`<lib>/<package>/__init__.py` defining `definePcells(lib)`). `--props DIR` adds directories searched for cell `data.dm` files the library lacks.
`--list-params` prints the cell's parameters and defaults. `name=value` values take the type of the parameter's default (many PDK parameters are strings such as `100n`); `--params-json` passes exact types. Unknown parameter names are reported and ignored.

- `cni/` is a Python 3 implementation of the PyCell API (geometry, components, instances, hierarchical references, pins and terminals, parameters, technology access). Its behaviour, including rounding and snapping details, was matched against the original runtime by probing.
- `cni/_coord.py` stands in for the native integer-coordinate module (`_coord_<platform>`) that iPDK PyCell code imports.
- `py2load.py` imports Python 2 PyCell code: lib2to3 for syntax, plus an AST pass for semantics that differ silently (integer `/`, `round()`, ordering against `None`, `sort(cmp=)`, StopIteration ending generators, implicit relative imports). Converted code is cached in `~/.cache/pill/py2`.
- Output goes through klayout: OA layer numbers as GDS layers, datatype 0 for the drawing purpose and the purpose number otherwise.

Not supported yet: the design-rule driven operations (`fgPlace`, `fgMinSpacing`, ...), `Contact`, `ContactRing`, `Bar`, `RoutePath`, and round path ends.
