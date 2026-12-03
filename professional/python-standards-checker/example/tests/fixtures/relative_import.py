"""Fixture for relative-import: expects 3 violations."""

import pkg
from pkg.models import Ok

from ..pkg import other
from . import sibling
from .models import Thing
