# Optical spectrum services

A band of spectrum carried between two add/drop ports, both ways. See [Services](../services.md).

| Field | Meaning |
|---|---|
| Name | Unique. |
| Frequency start / end | The A→Z band. THz in the UI, forms and imports, to the MHz; whole MHz in the database, the REST API and GraphQL; the end not included. |
| Z→A start / end | The Z→A band, only when it is not the A→Z one: on a single fibre (BiDi optics) the two directions must use different spectrum. Both or neither. |
| A add/drop port, position | Where the A→Z light enters the optical system: the first port after the transceiver (if a passive mux or combiner sits between the transceiver and the ROADM, its port). |
| Z add/drop port, position | Where the Z→A light enters, and the A→Z light leaves. |
| Description | Free text. |

A band cannot change under the carriers of the service's transport signals: the change is
refused (on the form, and by the database) while a carrier would fall outside it, either way.

The path, and the platforms it crosses, are not stored: they are where the light goes. A
spectrum service crossing several line systems is one service; the page names the platforms.

The service's **cross-connects** are listed on its page: those that belong to it (see
[Optical cross-connects](opticalcrossconnect.md)). Deleting the service deletes those no other
service uses.
