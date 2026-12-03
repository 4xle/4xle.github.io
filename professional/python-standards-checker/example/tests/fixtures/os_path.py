"""Fixture for os-path: expects 4 violations."""

import os
import os as operating
import os.path
from os import getcwd, path
from os.path import join


def f(p):
    return operating.path.join(p, getcwd())
