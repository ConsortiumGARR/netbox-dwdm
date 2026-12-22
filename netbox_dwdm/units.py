"""
Frequencies are stored, and given to the REST API and GraphQL, in whole MHz. People read and type them in THz.
"""

from decimal import Decimal

MHZ_PER_THZ = 1_000_000


def mhz_to_thz(mhz):
    """`mhz` (an int, or a string of one) as a THz string without trailing zeros: 193100000 → '193.1'."""
    if mhz in (None, ""):
        return mhz
    return f"{(Decimal(mhz) / MHZ_PER_THZ).normalize():f}"


def thz_to_mhz(thz):
    """`thz` (a Decimal) in whole MHz."""
    return None if thz is None else int(thz * MHZ_PER_THZ)


def thz_number(mhz):
    """`mhz` in THz as a plain number for an export, so the import form reads it back: 193100000 → 193.1."""
    return None if mhz is None else float(mhz_to_thz(mhz))
