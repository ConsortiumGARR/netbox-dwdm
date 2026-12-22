# Design: spectrum claims

Status: agreed with the maintainer on 2026-12-01; phases 1 to 7 implemented on 2026-12-01/02.
The follow-up at the end of phase 7 is left for later. Once agreed it is the source of truth for the work; tick the
checklists as phases land.

> The migration and `sql/` file numbers in this record are from before the first release, when
> the migrations were squashed into `0001_initial` and `0002_functions_and_triggers`. The SQL
> is now in `netbox_dwdm/sql/0002_*.sql`, each object in its final version.

## 1. What we are building

It must be **impossible to store a network in which two lights overlap in frequency on the
same fibre**, however the optical hardware is built: switches (WSS, OXC), passive splitters,
combiners and NxM couplers (MMI), muxes, in any combination. The database refuses the
transaction that would do it, whoever writes (people, the orchestrator, scripts, NetBox's own
forms and API), and concurrent writers cannot get round it.

Today only cross-connects are checked, per switching block and pin (`no_overlap_on_source`,
`no_overlap_on_target`). Light that meets in a passive block is not checked at all: two inputs
of a combiner may carry the same frequency, a splitter's light is not known on its other
branches, two WSS on different cards may meet in a coupler.

How: every optical point of the installed hardware is a row (**installed pin**); where each
spectrum service's light is, is a row per installed pin (**claim**); one Postgres exclusion
constraint on the claims refuses an overlap; triggers in the database move the claims along
the fibres whenever services, hardware or cabling change.

Services are created by a routing and spectrum assignment engine (to come, not part of this
work): it finds the path and the frequencies, and creates the spectrum service with the
cross-connects it needs. Cross-connects are not entered by hand.

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | Where the rule lives | In Postgres: an exclusion constraint (GiST, `btree_gist`) on the claims, propagation in PL/pgSQL triggers, removal by `ON DELETE CASCADE` constraints written in SQL (§3; Django's own `DB_CASCADE` cannot be used, phase 1). Nothing a writer can skip. |
| 2 | Installed pins | Stored: one row per pin of the unit's type on every installed device and module, and one per direction per position of every front and rear port (patch panels have no pins of ours); a single-fibre position (a `bidi` pin of ours on it) has one row. An interface has rows only when a pin of ours is on it: a plain router port cabled to the line is where light ends. |
| 3 | Claims | Stored: (installed pin, frequency range, spectrum service). Derived data, kept right by the database and always recomputable from what people enter. "Derive, don't store" becomes "derive; store only what a database constraint must see" (§8). |
| 4 | Owner | The spectrum service, alone. A transport signal's carrier is always inside its service's band, on its service's path: it adds no claims. Its carrier is checked on its own row: inside the band (as today) and apart from the other carriers of the same service. |
| 5 | Where light comes from | The spectrum service's two ends, both ways: its A→Z band enters at A, its Z→A band (the same unless set otherwise, decision 20) at Z. An end is the first port after the transceiver: if a passive mux or combiner sits between the transceiver and the line system, the end is on it. Light before an end is not known. |
| 6 | Where light goes | Everywhere the hardware sends it: through every passive block to every out pin (narrowed by the pins' passbands), through switches along their cross-connects (narrowed by the slot), along links, bay connectors, cables and port mappings. It ends at the other end's `out` row, or where nothing goes on. |
| 7 | What is refused | Two claims overlapping on one installed pin: two services, or one service arriving twice (multipath, a loop, both directions meeting on a fibre). One constraint. |
| 8 | Segments | `SinglePlatformSpectrumSegment` is removed: its ends move to the spectrum service, the path and the platforms it crosses are derived. "Single-platform" is no longer a rule; the service's page says which platforms it crosses. |
| 9 | Cross-connects | Belong to the spectrum services that use them (many to many: a WSS slot has one in practice, an OXC carries many). This is intent, written by whoever creates the service. A cross-connect belongs to at least one service (checked at commit). When a service goes, its cross-connects no other service uses go with it. |
| 10 | Which template a component came from | NetBox does not record it, but knows it at creation, and the plugin captures it then in a `post_save` handler (phase 1): a component NetBox creates for a module, and every module bay, carries `_source_template`; a device's other components are found by name, which is then exactly the template's resolved name (NetBox refuses duplicates); a component a module adopts (`adopt_components`) arrives with `module` in `update_fields` and is found by name the same way. A component made by hand has no template, rightly. A deferred constraint trigger refuses the commit if any pin of a unit's type is left without its installed pin. |
| 11 | Cable profiles | NetBox maps positions in Python classes (`dcim/cable_profiles.py`). Their tables are copied to a plugin table on every `migrate` (`post_migrate`), so the database can follow a profiled cable. |
| 12 | Removing hardware | Never refused because of claims: removing a cable, mapping, component or unit removes the claims through it and everything downstream of them; the services become broken. The ends of a service stay protected, as today. |
| 13 | Changing a type with installed units | A new pin is installed on every unit of the type; a pin that surfaces on a component finds it by its exact resolved name, or the change is refused naming the units. Passband, link, block-type and direction changes re-propagate the claims through that pin on every unit. |
| 14 | Service state | From the claims (§5). `trace.py` stays for the diagram, the digital layer, the short hops between a transceiver and a service end, and for saying why light stops. |
| 15 | Errors people read | Triggers raise with the plugin's own SQLSTATE (`DW001`) and a sentence naming the pin, the spectrum and the services. A plugin middleware turns it into an error message on the same NetBox page (a redirect: what was typed in the form is lost) and a 409 on the API; it runs before NetBox's own error handling (phase 1). |
| 16 | Concurrency | The exclusion constraint closes races between claims. Propagation locks the installed pin it reads from, so a claim arriving at a pin and a new fibre leaving it cannot miss each other (write skew). Deadlocks abort one writer, who retries. |
| 17 | Migrations | Models by `make migrations`; functions and triggers by hand-written `RunSQL` migrations loading `netbox_dwdm/sql/*.sql` (an exception to the rule in `CLAUDE.md`, like `0003_postgres_extensions`). Every function sets its own `search_path` and no trigger has a `WHEN` clause using an extension's operator: NetBox lost its own triggers on dump and restore that way (`dcim/migrations/0251_fix_ltree_cascade_triggers.py`). |
| 18 | NetBox versions | The triggers read NetBox tables (`dcim_cabletermination`, `dcim_cable.profile`, `dcim_portmapping`, `dcim_frontport.positions`, …). The strict version pairing stays, and every NetBox upgrade runs the trigger tests first. |
| 19 | Names | The two kinds of pin say which they are: the existing `OpticalPin` is renamed `DeviceOrModuleTypeOpticalPin` (on a device or module type), the new one is `DeviceOrModuleOpticalPin` (on an installed device or module). Then `SpectrumClaim`, `CableProfileLaneCopy`, `CrossConnectServiceRelation`. The rename changes the REST endpoint, the GraphQL fields, the YAML import/export and the seed data; nothing outside the plugin uses them yet. |
| 20 | BiDi optics | An optical pin may be `bidi`: one fibre carrying light both ways. A port position holds an `in` + `out` pair (duplex) or one `bidi` pin (single fibre). Installed, a single fibre is one row, so both directions' claims meet on it and the constraint refuses them overlapping: that is why a spectrum service (and a transport signal) may have a Z→A band (carrier) different from its A→Z one. A patch-panel position (no pins of ours) keeps its pair: its chain neither splits nor joins light, so an overlap on it is caught at the `bidi` ends. |
| 21 | Splitting the two directions | A transceiver may have one `bidi` optical pin instead of an `in` and an `out`: it sends and receives on it. On a passive block a `bidi` pin is the common port: its `in` pins go into it, it goes to its `out` pins, and `in` never reaches `out` directly; one `bidi` pin per block at most. A mux or demux with a `bidi` common may have several `in` and several `out` pins (a diplexer, a bidirectional AWG; passbands on them). A new passive block type, `circulator` (one `bidi`, one `in`, one `out`, no passbands), names the common case. |

## 3. Data model

Cascades: Django 6.1 refuses `DB_CASCADE` on a FK whose model is referenced with a Python-level
`on_delete` anywhere (check `fields.E323`), and every NetBox model and every model of ours is.
So every FK of the tables below is declared `on_delete=models.DO_NOTHING, db_constraint=False`
(Django leaves it to the database), and the same migration that loads the triggers adds its
constraint in SQL, `FOREIGN KEY … ON DELETE CASCADE`. Below, *cascade* means that. Django's
own deletions (NetBox deleting a cable) then cascade in the database too (phase 1).

### 3.1 DeviceOrModuleOpticalPin

A pin of an installed unit, or a fibre of a port position.

| Field | |
|---|---|
| `device` / `module` | The unit, exactly one. For a port's rows, the unit the port belongs to. |
| `pin` | FK `DeviceOrModuleTypeOpticalPin`, null on a port position no pin of the unit's type surfaces on. |
| `front_port` / `rear_port` / `interface` + `position` | Where it surfaces, at most one; an interface is position 1. |
| `module_bay` | The installed bay, for a pin the type puts on a bay connector (`pin.module_bay_template`). |
| `direction` | `in`: light enters the unit (or block) there; `out`: it leaves; `bidi`: one fibre, both ways. The pin's direction when there is a pin. |

Rules:

- Single row (check constraints): exactly one unit; at most one surface; `position` with a
  surface and only then; `module_bay` only with a pin.
- Unique: (unit, pin); (front port, position, direction); the same for rear ports and
  interfaces.
- Deferred to commit (constraint trigger), for every unit touched: each pin of its type has
  exactly one row on it; each pin surfacing on a component template sits on a component of
  that unit; each port position has its `in` and `out` row, or one `bidi` row when a `bidi`
  pin of the type is on it.
- Type rule (new, in `clean()`): a block pin has an internal link or a surface, not both.
  Today the trace takes the link when there is one (`trace.py:436-442`); a pin fed both ways
  is a description error.

What creates and removes the rows:

| Event | Rows | Done by |
|---|---|---|
| Device or module inserted | One per pin of its type that does not surface on a port or interface | SQL trigger |
| Front or rear port inserted, `positions` changed | `in` and `out` for every position, `pin` empty | SQL trigger |
| Port, interface or module bay created by NetBox from a template | Puts `pin` on the port rows of the pins on that template (a `bidi` pin replaces the position's pair with one `bidi` row); creates the interface's rows; puts `module_bay` on the parent's bay pins | Python `post_save` (`created=True`) |
| Pin added to a type with installed units | Rows on every unit (decision 13) | Python, `DeviceOrModuleTypeOpticalPin.save()` |
| Commit | The deferred check | SQL constraint trigger |
| Pin, component or unit deleted | Rows go, their claims with them | cascade |

Digital pins get rows too (the transceiver behind an interface is found through them), but
claims only go on optical ones.

### 3.2 CableProfileLaneCopy

`(profile, side, connector, position) → (far connector, far position)`, unique on the first
four. Filled on `post_migrate` from every profile NetBox knows, by calling its
`get_mapped_position` for each connector and position it declares. Profiles without a mapping
(symmetrical) get their rows too, so the database never needs Python to cross a cable.

### 3.3 SpectrumClaim

| Field | |
|---|---|
| `pin` | FK `DeviceOrModuleOpticalPin` (an optical one), cascade. |
| `frequency_start`, `frequency_end` | MHz, end excluded, start below end. |
| `spectrum_service` | FK, cascade: whose light it is. |
| `parent` | FK `SpectrumClaim`, cascade; empty on a root (a service end). |
| `heading` | On a `bidi` row only: whether the light is going into the unit or out of it, which decides where it goes next. Not part of the constraint: both headings meet on the fibre. |
| `via_cable` / `via_port_mapping` / `via_link` / `via_cross_connect` / `via_module` | What the light crossed from the parent's pin to this one, at most one, cascade. Empty through a passive block. |

One constraint, `no_overlap`:
`EXCLUDE USING gist (pin WITH =, int4range(frequency_start, frequency_end) WITH &&)`.
The trigger that inserts the claim catches the violation and says which case it is: another
service, or the same one arriving by another way.

A claim is never written by people: there are no forms and no write API. It is read through
the REST API and GraphQL; it has no pages of its own (people do not think in claims): pages of
installed pins, ports and services show what the claims say, as light, free spectrum and state.

### 3.4 Services and cross-connects (changed)

**OpticalSpectrumService** gains its ends, from the removed segment: `a_front_port` +
`a_position`, `z_front_port` + `z_position` (installed `dcim.FrontPort`, `PROTECT`). Single
row: the two ends differ. `clean()`: positions exist on their ports.
It also gains `z_to_a_frequency_start`, `z_to_a_frequency_end`: the Z→A band, empty when it
is the A→Z one (`frequency_start`, `frequency_end`). Single row: both or neither, start below
end. On a duplex path both directions may use the same band; on a single fibre they must not.

**SinglePlatformSpectrumSegment**: removed, across every file listed in `CLAUDE.md`. The
migration moves each service's ends from its segments: one segment gives its A and Z; several
in a chain give the first A and the last Z. A service whose segments do not chain is deleted, with its transport signals and the digital services on them; the migration prints what it deleted.

**OpticalTransportSignal** gains `z_to_a_central_frequency`, empty when it is
`central_frequency`. New trigger: each carrier (central frequency ± half the mode's width) lies
inside its service's band in the same direction and apart from the carriers of the service's
other transport signals in that direction, checked under a lock on the service's row. A band and its
carriers can change in one transaction, the check deferred to its end: moving a service's band moves
them (`sql/0003_retune.sql`, [Changing a band](../services.md#changing-a-band)).

**OpticalCrossConnect** gains `spectrum_services` (many to many, through
`CrossConnectServiceRelation` with both FKs cascading):

- Deferred to commit: every cross-connect has at least one service.
- When a `CrossConnectServiceRelation` row goes (its service deleted, or the service no longer using
  it), a trigger deletes the cross-connect if no service is left on it.
- The existing exclusion constraints on cross-connects stay.
- Migration: no existing cross-connect belongs to a service (the relation is new), so all of them are deleted and printed; the services they served become broken until they are created again with their cross-connects.

## 4. Propagation

### 4.1 Where light goes from an installed pin

One SQL function, `optical_next(pin)`, returns the next pins, what was crossed and the range
that passes:

| From | To | Via | Passes |
|---|---|---|---|
| An `out` port row, or a `bidi` one with light heading out | The `in` or `bidi` row (heading in) at the far end of its cable: without a profile the n-th termination of one end meets the n-th of the other, position to position; with one, through `CableProfileLaneCopy` and the terminations' `positions` | cable | all |
| An `in` port row without a pin | The `out` row of the mapped rear (front) port position | port mapping | all |
| A pin that sends into a link | The link's target pin on the same unit | link | all |
| A passive block's `in` pin, on a block without a `bidi` pin | Every `out` pin of the block | — | ∩ both pins' passbands |
| A WSS or OXC `in` pin | The target of every cross-connect from it | cross-connect | ∩ slot (OXC: all) ∩ passbands |
| A transceiver's optical `in` pin | Nothing: a receiver | | |
| A `bidi` row with light heading in | The block its pin is on: a passive block's `out` pins (decision 21); a transceiver: nothing, a receiver | — | ∩ both pins' passbands |
| A passive block's `in` pin, on a block with a `bidi` pin | Its `bidi` pin, heading out (not its `out` pins) | — | ∩ both pins' passbands |
| A card's `out` pin on connector C | The parent's `in` pin on the bay the card is in, connector C | module | all |
| A parent's `out` pin on a bay, connector C | The installed card's `in` pin on connector C | module | all |

These are the edges of `trace.py` (§4 of the site diagram design), in one direction: light
only flows downstream. Light from A stops at Z's `out` row, light from Z at A's.

### 4.2 Events

| Event | What the database does |
|---|---|
| Claim inserted | Locks its pin, inserts a child on every next pin where the range is not empty. Recursive: each child does the same. |
| Spectrum service inserted, band or ends changed | Its roots (on A's `in` row with the A→Z band, on Z's with the Z→A band; on a `bidi` end, the row itself, heading in) are deleted, with everything under them, and inserted again. |
| Cable termination inserted, deleted or changed; cable profile changed | Re-propagates from the `out` rows at both ends. |
| Port mapping inserted, deleted or changed | Re-propagates from its `in` rows. |
| Cross-connect inserted, deleted or changed | Re-propagates from its source pin. |
| Module installed | Re-propagates from the parent's bay `out` pins. |
| Type changed (passband, link, block type, direction) | Re-propagates from that pin on every unit of the type. |
| `CrossConnectServiceRelation` row deleted | Deletes the cross-connect if no service is left on it. |
| Transport signal inserted or changed | Checks its carrier (§3.4). |
| Anything deleted | Cascades: claims on the deleted rows, claims via the deleted thing, and all their descendants. |

Re-propagating from a pin: lock it, delete the claims whose parent is on it, insert the
children of every claim on it again. A loop (light coming back to a pin it already crossed)
is refused by the constraint, so propagation always ends.

### 4.3 Errors

Every trigger raises with SQLSTATE `DW001` and a sentence:
*"193.100–193.175 THz on ROADM-1 / 1/3 WSS in already carries service S-42; S-77 cannot use it."*
The sentence always names the services, also one the writer may not view: the database does not know who writes, and the conflict cannot be understood without it. The plugin middleware (`PluginConfig.middleware`) catches it: NetBox's forms show it as an
error message on the same page (a redirect: the form's contents are lost), the REST API answers
409 with it. The plugin's
own forms check what they can in `clean()` first.

## 5. Service state

| Service | Complete when |
|---|---|
| Spectrum service | Its A→Z band reaches Z whole from A, and its Z→A band reaches A whole from Z; and its cross-connects are exactly the ones its light crosses. |
| Transport signal | Its spectrum service is complete, and each transceiver's line meets the service's end on its side (the trace, over the few hops between them). |
| Digital service | Unchanged: from the trace. |

When it is broken, the panel shows how far the claims went; the trace, started from there,
says why it stops (no matching cross-connect, an empty bay, a passband that cuts the band). A
cross-connect of the service its light does not cross, or one its light crosses that belongs
to another service, is named.

Claims are not filtered by object permissions (the constraint must see everything); pages show
only the objects the user may view.

The spectrum still free on a pin is one query: the pin's passband (or the grid's band) minus
`range_agg` of its claims, as an `int4multirange`. It is shown on ports and pins and offered in
the REST API and GraphQL: it is what the routing and spectrum assignment engine will read. The
engine itself is not part of this work.

## 6. What this does not cover

- Light nobody entered: a transceiver lit without a spectrum service.
- Light before a service's ends: an end must be the first port after the transceiver.
- Power, ASE, guard bands, non-linear effects: a service is its band, nothing more.
- The digital layer, which keeps its own checks.
- A NetBox upgrade that changes the tables the triggers read: caught by the tests, not by the
  design.

## 7. Stress cases (the test list)

Each is a fixture with the expected result: refused (R) or accepted (A).

| Case | |
|---|---|
| Two inputs of a combiner, same frequency | R |
| NxM coupler (MMI): one input's light on every output, another input reusing it | R |
| Splitter then combiner (multipath), same service | R |
| Broadcast-and-select ROADM: splitter on ingress, WSS on egress | A; overlapping cross-connects R |
| Multicast switch add (end on the MCS client port → OXC → combiner) and drop (splitter → OXC) | A with distinct bands; same band on two inputs R; an OXC pin used twice R |
| Two WSS on different cards into one passive coupler | R |
| Ring: a service coming back to a pin it crossed | R |
| Both directions of one service meeting on one fibre (a loopback) | R |
| BiDi single fibre: the same band both ways | R |
| Circulator: light from `in` never reaches `out` directly | as written |
| Bidirectional AWG: two channels on the common fibre, one each way | A |
| BiDi single fibre: different A→Z and Z→A bands | A |
| Duplex: the same band both ways | A |
| Two transport signals of one service with overlapping carriers | R |
| A service deleted: its WSS cross-connects go, an OXC cross-connect another service uses stays | A |
| A cross-connect created without a service | R |
| A service whose light crosses another service's cross-connect | not complete |
| Plain and profiled trunks, patch-panel chains, card in a bay, nested cards | claims cross them as the trace does |
| A cable re-terminated, a mapping changed, a module removed | claims follow; services become broken |
| A passband narrowed on a type with installed units | claims re-propagated on every unit |
| A component created by raw SQL, or bulk-created without `post_save` | commit refused |
| Two connections: one cables a port, the other creates a service reaching it | no claim missed; an overlap refused in one of them |
| `pg_dump` and restore into an empty database | every function, trigger and constraint is back |
| Parity: on every trace fixture, the pins the claims reach = the pins a downstream trace with the same span reaches | equal |

## 8. Phases and checklists

Each phase ends with migrations, `make test` green, `make update-query-counts`, docs,
`CHANGELOG.md`.

### Phase 1: spike on the dev stack

- [x] a trigger on `dcim_cabletermination` in a `RunSQL` migration, fired by NetBox's cable form and API
- [x] a cascade in the database on a FK to a NetBox model
- [x] `post_save` on components NetBox bulk-creates: name = the template's resolved name, also for modules in nested bays
- [x] a deferred constraint trigger refusing a commit
- [x] the middleware turning `DW001` into a form message and a 409, with the transaction rolled back
- [x] write up what held and what did not, here, before phase 2

Done on 2026-12-01 against NetBox 4.7 / Django 6.1 / PostgreSQL 16, with throwaway tests
(12, all green) and a throwaway migration, both removed afterwards. What held:

- **Triggers on NetBox tables.** A `RunSQL` migration depending on the latest `dcim`
  migration installs a `BEFORE INSERT` trigger on `dcim_cabletermination` and a deferred
  constraint trigger on `dcim_cable`; reversing it drops them. Both fire from the cable form
  and from `POST /api/dcim/cables/`. NetBox itself installs PL/pgSQL triggers this way
  (`dcim/migrations/0242_ltree_paths.py`).
- **Errors.** Without the middleware the API raises `django.db.utils.DatabaseError` whose
  `__cause__.sqlstate` is `DW001`. With it: the API answers `409 {"detail": "<sentence>"}`, the
  form redirects to the same page with the message, and in both cases nothing was saved, for
  the immediate trigger and for the deferred one (NetBox's views and viewsets commit inside
  their own `transaction.atomic`, so the commit-time error still reaches the middleware).
  NetBox appends plugin middleware after its own (`netbox/settings.py:1029`), so ours handles
  the exception first.
- **Deferred checks in tests.** Django's `TestCase` runs `SET CONSTRAINTS ALL IMMEDIATE` after
  every test, so deferred checks are exercised by every ordinary test; a test that expects a
  refusal runs `SET CONSTRAINTS ALL IMMEDIATE` itself inside `transaction.atomic()` and then
  repairs the row. A deferred check reads the state at commit, not `NEW` (the row may have
  changed or gone). `TransactionTestCase` works too but costs about 15 s per test: keep it for
  the few tests that need a real commit (the views' error path).
- **Provenance.** On a chassis with ports, an interface and two bays, a card with a nested
  subcard, and a card adopting a port made by hand: every component NetBox created matched
  exactly one template; module components and all module bays carried `_source_template`, which
  agreed with the name match; the adopted port arrived as `post_save(created=False,
  update_fields=[…, "module", …])` and matched by name; the port made by hand matched none.

What did not hold, and what replaces it:

- **`DB_CASCADE`** (Django 6.1) is refused by the system check `fields.E323` on any FK to a
  NetBox model, and would be on any FK to a model of ours. Replaced by `DO_NOTHING` +
  `db_constraint=False` + a SQL `FOREIGN KEY … ON DELETE CASCADE` (§3): tested, NetBox's ORM
  delete of a cable and a raw SQL delete both remove the referencing rows.

Learned on the way: deleting NetBox rows in raw SQL needs NetBox's cached columns cleared first
(`dcim_interface.cable_id`), so raw SQL is a poor way to bypass anything; NetBox lost its own
triggers on dump and restore (decision 17).

### Phase 2: installed pins

- [x] rename `OpticalPin` → `DeviceOrModuleTypeOpticalPin` (decision 19) across code, REST, GraphQL, YAML, seed data and docs
- [x] `bidi` optical pins on types (decisions 20, 21): constraint, one `bidi` pin or an `in`/`out` pair per position, at most one per block, the common-port rule, the many-pin mux/demux with a `bidi` common, the `circulator` block type, the Optical tab, `trace.py`
- [x] `DeviceOrModuleOpticalPin` across every file listed in `CLAUDE.md` (read-only: no add/edit views, no write API)
- [x] triggers creating rows; the `post_save` handler; the deferred check; `DeviceOrModuleTypeOpticalPin.save()` on types with units
- [x] the type rule "a link or a surface"; check the seed data
- [x] backfill migration: existing units through `Tracer.installed`; anything ambiguous fails the migration with the list
- [x] tests

Done on 2026-12-01 (869 tests green). How it came out:

- **Where things are.** `sql/0012_installed_pins.sql` (loaded by migration 0012): the cascades,
  the triggers creating port fibres and unit pins, one moving a component's rows with it when a
  module adopts it, and the check at commit. `installed.py`: what only Python knows (which
  template a component came from; a type's pin put on, or taken off, every unit). `signals.py`
  calls it. Migration 0013 backfills existing units.
- **Provenance** comes from `_source_template` when NetBox sets it (module components, every
  module bay) and otherwise from the name, which at creation is exactly the template's resolved
  name. A type's pin is moved on its units only when where it is changes (`installed.placement`):
  editing its description leaves units whose components were renamed alone.
- **The model** is a plain `models.Model` with a `RestrictedQuerySet`, like NetBox's own derived
  rows (`CablePath`): no tags, custom fields or change log, which rows removed by the database
  would leave dangling. Digital pins have rows too (direction *both ways*).
- **The middleware** (`middleware.py`, planned for phase 5) came now: the check at commit can
  already refuse a write from NetBox's own pages, such as deleting a port that carries a pin of
  the unit's type.
- **Tests and the check at commit.** PostgreSQL saves the constraint mode in a savepoint at the
  first `SET CONSTRAINTS` run in it, and a rollback to it restores what it saved. A test that runs
  `SET CONSTRAINTS ALL IMMEDIATE` in an inner savepoint must therefore first run `SET CONSTRAINTS
  ALL DEFERRED` at its own level, or the next test of the class starts with checks that do not
  wait (`tests/test_installed.py`, `at_commit`).

### Phase 3: edges

- [x] `CableProfileLaneCopy` + `post_migrate`
- [x] `optical_next()` in SQL
- [x] parity tests against `trace.py` on every trace fixture

Done on 2026-12-02. `sql/0015_optical_next.sql`: `netbox_dwdm_optical_next(row, heading)` and
`netbox_dwdm_optical_reach(rows, headings, range)` (a recursive query over it). A row's heading is
where its light is going: `in` (deeper into the unit or block) or `out`; only a BiDi row needs it
given. The parity test (`test_trace.py`, every fixture class) starts from every block pin,
downstream, with the trace stopped at the optical layer (light ends at a receiver, as a claim
does), and compares the pins reached.

### Phase 4: services and cross-connects

- [x] spectrum service ends; segment removed with its data migration (services whose segments do not chain deleted and printed)
- [x] `CrossConnectServiceRelation`, the commit check, the orphan trigger; the migration deletes every existing cross-connect and prints them
- [x] Z→A band on the service, Z→A central frequency on the transport signal; the carrier trigger
- [x] site diagram: no more creating cross-connects by dragging (they come with services)

Done on 2026-12-02. Migrations 0016–0019 (`sql/0019_cross_connect_services.sql`). Notes:

- A cross-connect created and its service deleted in one transaction must go, not be refused.
  A column of the SQL's own, `netbox_dwdm_owned` (not declared in Django's model), turns true when
  a cross-connect gets its first service; at commit one without services goes if it was owned and
  is refused if it never was. Replacing a cross-connect's services (`set()`, which removes before
  it adds) keeps it. A note kept with `set_config(..., true)` was tried and failed: PostgreSQL
  undoes such a setting when a function with a `SET` clause returns, and the foreign keys'
  cascades run their actions at a level of their own too.
- A CHECK constraint passes on NULL: "both ends of the Z→A band or neither" spells out both
  `IS NOT NULL`.
- The test fixtures' line is duplex (an add/drop port with the mux's in and the demux's out),
  since a service must arrive both ways; a one-way amplifier chain is rightly broken Z→A.

### Phase 5: claims

- [x] `SpectrumClaim` + `no_overlap`
- [x] propagation triggers for every event of §4.2, with the pin locks
- [x] `DW001` errors + middleware
- [x] backfill: claims for every existing service; overlaps fail the migration with the list
- [x] the stress cases of §7, including the two-connection one

Done on 2026-12-02. Migrations 0020–0021 (`sql/0021_spectrum_claims.sql`). How it came out:

- **No nesting.** Light is followed in a loop over a queue (`netbox_dwdm_propagate`), never by a
  claim's own insert trigger: a path of hundreds of pins would exhaust PostgreSQL's stack. For the
  same reason a claim's `parent` is `ON DELETE SET NULL`, and a row trigger deletes an orphan's
  subtree in one flat statement; only `via_*`, `pin` and `spectrum_service` cascade.
- **Events.** A service created or changed re-lays its light from its ends (unchanged columns
  skip it); cable terminations, a cable's profile, port mappings and cross-connects re-propagate
  from the installed pins they touch, at once; a module installed, and a type's pins, links or
  blocks changed, re-propagate at commit (constraint triggers), once the new pins exist, from
  where light enters the units (`netbox_dwdm_entry_rows`).
- **Locks.** Propagation locks each installed pin before reading where light leaves it, and
  re-propagation locks the pins it starts from: the two-writer test (one cables the span, the
  other creates the service reaching it) passes because of it.
- **Dump and restore** checked by hand on the dev database: `pg_dump | psql` into an empty
  database gives the same functions (28), triggers (25), constraints (160), claims and installed
  pins, and the functions run with an empty `search_path`.

### Phase 6: using the claims

- [x] service state from the claims (§5); the trace only for the short hops and for why light stops
- [x] free spectrum on pins and ports: panel, REST API, GraphQL
- [x] site diagram: what a selected port or pin carries

Done on 2026-12-02. `services.py` (a spectrum service's state and its diagram highlight from its
claims), `spectrum.py` (free spectrum: the pin's passband minus `range_agg` of its claims, an
`int4multirange`), the installed pin's **Spectrum** panel and `free_spectrum` (REST, GraphQL), a
**Spectrum** card on NetBox's front port, rear port and interface pages (`template_content.py`),
and the site diagram's side panel, which reads a selected port's or pin's claims from the REST API.
A transport signal's state needs both its transceivers' lines to meet the service's ends.

### Phase 7: wrap-up

- [x] `CLAUDE.md`: the design rule becomes *"Derive, don't store — except what a database constraint must see. Installed pins and spectrum claims are stored because the exclusion constraint that makes overlapping light impossible needs rows; the database keeps them right (triggers, cascades), and they can always be recomputed from what people enter."*; the migrations exception; segments gone; the new modules
- [x] `docs/services.md`, `docs/hardware.md`, `docs/diagram.md`, `docs/models/*.md`, `COMPATIBILITY.md` (trigger tests per NetBox release)
- [ ] follow-up, not in these phases: `trace.py` reads its optical edges from `optical_next()`, so the physics is written once (until then, the parity tests keep the two in step)
- [ ] follow-up: orchestrator-optical writes spectrum services with their cross-connects to NetBox and reads their state and the free spectrum back

## 9. To decide in review

Nothing left open. Settled with the maintainer on 2026-12-01: the names (decision 19),
interfaces only with pins of ours (decision 2), errors always naming the services (§4.3),
deleting existing cross-connects and unchainable segments at migration (§3.4), two bands per
service (decision 20), the common-port rule and `circulator` (decision 21).
