"""Characterization tests for `mod_001` (generated; review before keeping)."""

import mod_001 as m
import pytest


def test_label_of_0() -> None:
    assert repr(m.label_of("Hello World")) == "'Hello World'"


def test_label_of_1() -> None:
    assert repr(m.label_of("a")) == "'A'"


def test_label_of_2() -> None:
    assert repr(m.label_of("")) == "''"


def test_label_of_3() -> None:
    assert repr(m.label_of(None)) == "'unknown'"


def test_label_of_4() -> None:
    assert repr(m.label_of("x,y,z")) == "'X,Y,Z'"


def test_parse_int_5() -> None:
    assert repr(m.parse_int("")) == "0"
