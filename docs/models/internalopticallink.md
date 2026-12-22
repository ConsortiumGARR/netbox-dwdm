# Internal links

A fixed connection between two pins of the same hardware type: a fibre or waveguide. See [Describing hardware](../hardware.md#internal-links).

| Field | Meaning |
|---|---|
| Source pin | Where light leaves a block (its `out` pin) or enters the hardware type (an `in` pin without a block). |
| Target pin | Where light enters a block or leaves the hardware type. |
| Description | Free text. |

Both pins are on the same hardware type, and each pin has at most one link. A link between two
BiDi pins works both ways, so its source and target are just the two ends.
