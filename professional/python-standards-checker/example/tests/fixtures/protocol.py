"""Fixture for protocol: expects 3 violations."""

import typing as t
from abc import ABC, abstractmethod
from typing import Protocol, TypeVar

T = TypeVar("T")


class Reader(Protocol):
    def read(self) -> str: ...


class Box(Protocol[T]):
    def get(self) -> T: ...


class Writer(t.Protocol):
    def write(self, text: str) -> None: ...


class Base(ABC):
    @abstractmethod
    def run(self) -> None: ...
