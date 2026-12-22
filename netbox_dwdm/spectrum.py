"""
What an installed pin carries, and what is still free on it (docs/design/spectrum-claims.md §5).

Read from the claims: the occupied spectrum is the claims on the pin; the free spectrum is the pin's
passband (unbounded where its type gives none) minus their union, one `int4multirange` query.
This is what a routing and spectrum assignment engine reads.
"""

from dataclasses import dataclass

from django.db import connection

from .units import mhz_to_thz

FREE = """
SELECT int4multirange(COALESCE(int4range(p.passband_start, p.passband_end), '(,)'::int4range))
       - COALESCE((SELECT range_agg(int4range(c.frequency_start, c.frequency_end))
                   FROM netbox_dwdm_spectrumclaim c WHERE c.pin_id = r.id), '{}'::int4multirange)
FROM netbox_dwdm_deviceormoduleopticalpin r
LEFT JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
WHERE r.id = %s
"""


@dataclass
class Band:
    start: int | None  # MHz; None: unbounded
    end: int | None

    @property
    def label(self):
        start = mhz_to_thz(self.start) if self.start is not None else "…"
        end = mhz_to_thz(self.end) if self.end is not None else "…"
        return f"{start}–{end} THz"

    def as_dict(self):
        return {"start": self.start, "end": self.end}


def free(row_id):
    """The spectrum still free on an installed pin, as bands (MHz, None where unbounded)."""
    with connection.cursor() as cursor:
        cursor.execute(FREE, [row_id])
        found = cursor.fetchone()
    if found is None or found[0] is None:
        return []
    return [Band(r.lower, r.upper) for r in found[0] if not r.isempty]


def occupied(row):
    """The claims on an installed pin: who uses what, which way."""
    return list(row.claims.select_related("spectrum_service").order_by("frequency_start"))
