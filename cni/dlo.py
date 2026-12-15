#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""The PyCell (DLO) layout API: geometry, technology, components and the
DloGen generator base class.

Written from the API's published reference and from probing its
behaviour; coordinates are user units (microns) on the surface and
integer database units inside.
"""

import math
import re

from .geo import *            # noqa: F401,F403  (enums, Point, Box, ...)
from .geo import _d, _u, _fmt, _units
from .comps import *          # noqa: F401,F403
from .tech import *           # noqa: F401,F403
from .gen import *            # noqa: F401,F403
