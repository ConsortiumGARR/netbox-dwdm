# Design: path computation (routing and spectrum assignment)

Status: draft for review, written on 2026-12-04 after a prototype and a stress test (§11).
Decisions 7 (always symmetric), 10 (no overlaps, guard bands included) and 12 (state from the
arriving chains) settled with the maintainer on 2026-12-04; the others are proposed, as the
prototype did them. Once agreed it is the source of truth for the work; tick the checklists as
phases land.

> The migration and `sql/` file numbers in this record are from before the first release, when
> the migrations were squashed into `0001_initial` and `0002_functions_and_triggers`. The SQL
> is now in `netbox_dwdm/sql/0002_*.sql`, each object in its final version.

## 1. What we are building

Creating or changing an optical spectrum service today means entering its two ends and then, by
hand, every cross-connect its light needs on every switch along the way. Nothing finds the way.
orchestrator-optical has a constrained K-shortest-path engine, but on a different graph: optical
nodes as vertices, fibre spans as edges, a node's inside described by declared internal routes.

netbox-dwdm knows much more than that: every installed pin, every fibre, every block and what it
does to light, and, through the spectrum claims, exactly where each service's light is. The engine
uses that, and nothing else:

- **Ask**: two ends (add/drop front port and position), a band (or only a width), constraints.
- **Get**: the K best routes, each a set of cross-connects to create (and existing ones to share),
  with the sites it crosses, its cost, and the free spectrum on it when no band was given.
- **Choose**: the service and its cross-connects are written in one transaction; the database
  checks them as it checks any write, and is the last word.

The same engine re-routes an existing service, and is the optical half of routing a digital
service (§8).

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | The graph | The installed pins (`DeviceOrModuleOpticalPin`) are the vertices; the edges are `netbox_dwdm_optical_next()`: cables (plain and profiled), port mappings, internal links, bay connectors, existing cross-connects, each with the range that passes. Nothing new is stored and no graph is cached between requests. |
| 2 | Where the choices are | Only at switching blocks (WSS, OXC): a new cross-connect from an `in` pin to an `out` pin of the same block on the same unit. Everything else is deterministic: light goes everywhere the hardware sends it (splitters broadcast, passbands narrow). |
| 3 | What a route is | A set of new cross-connects (and existing ones to share, decision 9). Its cost in spectrum is everything its light reaches with them: the main way and every spill, both directions, as the claims would be. |
| 4 | Search | A* and Yen's K shortest paths on the contracted graph whose vertices are the switch `in` pins the light reaches whole, and whose edges are "set this cross-connect, then follow the light deterministically to the next such pins" (§4). Explored lazily: only what the search reaches is read. |
| 5 | Cost | Inter-site cables crossed on each way's arriving chain (hops, as in orchestrator-optical); then, as tie-breakers, one thousandth per new cross-connect and a millionth per cable inside a site. Routes are optimal in hops; tie-breakers are best effort on large networks (§4.3). |
| 6 | Sites | A site is used only for the heuristic (inter-site cable hops to the goal's site, a lower bound) and for the cost. There is no "visit each node once" rule: a route may cross a site twice (two ROADMs of one site on two rings) or come back to its own node round a ring. Loops are what the database already refuses: one light reaching a pin twice. |
| 7 | Direction | Always symmetric: the Z→A way crosses exactly the inter-site cables of the A→Z way. Inside a site the two ways use their own pins. |
| 8 | Both ways together | Each way is searched on its own, then every pair is checked together (a BiDi fibre carries both; one way's light can reach the other's cross-connects, e.g. an OXC drop): a pair is a route only if the full simulation of both is clean. |
| 9 | Sharing a cross-connect | An existing OXC cross-connect on the way is shared: the new service is added to its services, and the spectrum it uses is only its claims. An existing WSS cross-connect is never shared (decision 10). A new OXC cross-connect needs both its pins free of cross-connects; a new WSS one needs its slot apart from every slot on both its pins (the existing exclusion constraints). |
| 10 | No overlaps, guard bands included | A WSS slot belongs to its services, guard band included: no light enters a WSS cross-connect that does not belong to its service, on its way or as spill, not even in the part of the slot outside the band; and a new WSS slot never takes in another service's light. Enforced by the database (§7.1), so no writer can get round it; the engine never proposes it. |
| 11 | Spill | Light that spills (splitters, an MCS drop that hands every channel of a degree to each client port) is claims and nothing more: it takes spectrum where it is, and the overlap rule applies to it, but it does not make any service broken. |
| 12 | Service state | From the arriving chains (§7.2): each way arrives whole at the far end; the cross-connects on the arriving chains are the service's own; its own are all on them. Replaces "its cross-connects are exactly the ones its light crosses", which marked spill through an MCS drop as broken (stress case 04d). |
| 13 | Other services' light | A new cross-connect may let in other services' light (an OXC drop on a splitter). The engine follows it, as the database would, checks it for overlaps and shows the extra claims; decision 10 refuses it on a WSS. |
| 14 | Spectrum | Two ways to ask: a band (routes on which that band fits), or a width (routes regardless of frequency, each with the free spectrum on it, then the person chooses the band, as orchestrator-optical's frequencies page). A different Z→A band (BiDi single fibre) can be given. |
| 15 | Flex grid | On an ITU-T flex-grid WSS the slot is the narrowest grid slot containing the band; it is what the exclusion constraints and decision 10 see. A band off the grid therefore reserves its whole slot. |
| 16 | Constraints | Exclude sites, devices, cables; waypoints: sites to cross, in order (orchestrator-optical's nodes and pipes). An excluded thing may still receive spill; it is never on an arriving chain. |
| 17 | K | `PLUGINS_CONFIG['netbox_dwdm']['path_k']`, default 5 (orchestrator-optical's `OPTICAL_PATH_K`). |
| 18 | Modifying a service | Worked out in a savepoint where the service has its new band and ends and none of its cross-connects (its own deleted, the shared ones left): the database is the scratchpad, and the service's own light no longer counts against it. The savepoint is rolled back; the chosen route is written in a new transaction. |
| 19 | Writing a route | One transaction: the service, its new cross-connects (each with the service), the service added to the shared ones. The database checks everything at commit; a refusal (another writer was faster) is shown, and the routes are computed again. |
| 20 | Where the code lives | `routing.py` (the engine, the light simulator, the search) and one SQL function following light from a set of rows with hypothetical cross-connects (`netbox_dwdm_light_through`, §3.3). The simulator must agree with the claims exactly: parity tests, as `optical_next()` has with `trace.py`. |
| 21 | Digital services | Routed on top of the spectrum engine: the line transceivers each client can reach, an existing transport signal with room or a new spectrum service and transport signal between two of them (§8). |
| 22 | Who uses it | The plugin's own pages (a route finder on the spectrum service add and edit pages, and on the digital service ones), the REST API (candidates, then writing one), and so orchestrator-optical later. |

## 3. The graph

### 3.1 Vertices and edges

Every installed pin row is a vertex. From a row (and, on a BiDi row, a heading),
`netbox_dwdm_optical_next()` gives the next rows with the range that passes: it is the same
function the claims propagate with, so the engine sees exactly what the database will do.

### 3.2 Decisions

A **decision** is a switch `in` row (a WSS or OXC pin, direction `in`) that the light reaches
with the whole band of its way. Its **options** are the new cross-connects possible there:

- the block's `out` pins on the same unit;
- WSS: the slot (decision 15) inside both pins' passbands, apart from every existing slot on the
  source pin and on the target pin;
- OXC: no existing cross-connect on either pin (one on the source pin makes it an existing
  edge, decision 9).

Light that arrives narrowed (a passband cut it) is never a decision: a service needs its whole
band at the far end, and light only narrows.

### 3.3 Segments

Setting an option and following the light deterministically from its `out` pin gives a
**segment**: every row the light reaches, with its range and its parent (a tree), until it stops
(a receiver, a switch without a matching cross-connect, the far end's out fibre). From a segment
the contracted graph gets one edge to each decision it reaches, and one to the goal if it
arrives whole at the far end. An edge is kept only if its segment overlaps nothing (other
services' claims, its own light twice) and its chain crosses no excluded thing and no other
service's WSS cross-connect.

`netbox_dwdm_light_through(rows, headings, range, hypothetical cross-connects)` returns a segment
in one query (a recursive CTE over `optical_next()` plus the hypothetical edges), with parents.
The prototype did it row by row; that is the main cost to remove (§10).

### 3.4 The full simulation

A candidate's light, from both ends, with all its new cross-connects, plus other services' light
on the `in` pins of the new cross-connects (it goes through them too, decision 13): exactly the
claims the database would write. It decides: no overlap (with any claim, or the light's own,
whichever service), each way arrives whole, every new cross-connect is on an arriving chain,
no two new cross-connects overlap on a pin, nothing breaks decision 10.

## 4. The search

### 4.1 One way

A* from the start (the way's root row, or, when the end itself is a switch `in` pin, that
decision) to the goal (arriving whole at the far end's out fibre). The heuristic is the number of
inter-site cables between the vertex's site and the goal's site, by BFS over the sites joined by
cables (one query over NetBox's cached termination sites); a site the goal's site cannot be
reached from is pruned. The heap is ordered by hops first, then the deeper vertex, then the exact
cost: without it, the tie-breakers (which the heuristic does not bound) make A* sweep every
plateau of equal paths, which on a grid is the whole rectangle between the ends (§10).

Yen's algorithm on top gives the next paths, in cost order, lazily; each is checked by the full
simulation of that way, and dropped when it fails.

### 4.2 Both ways

For each valid A→Z path, in order, Z→A is searched constrained to the same inter-site cables
(decision 7) and the pair is checked together (decision 8). The A→Z enumeration stops when its
next path, plus the cheapest Z→A found once without constraint, cannot beat the K-th route found:
ties add nothing.

### 4.3 What is guaranteed

- Every route returned is one the database accepts as written, complete, with exactly the
  claims shown: checked by the full simulation, and the database checks again at commit.
- The first route has the fewest hops of any route (stress test: equal to the exhaustive
  oracle's on every case it could finish).
- Among routes of equal hops, the tie-breakers are best effort.
- No route is missed for being long or odd (a site twice, round a ring, through other services'
  OXC cross-connects); Yen gives up after a bound (40 paths per way in the prototype), and then
  says so.

## 5. Spectrum

**A band given.** Decisions need the whole band; the slot on each new WSS cross-connect is the
band, or its narrowest flex-grid slot (decision 15).

**A width given.** The search runs without a band: a switch `in` row is a decision when any light
reaches it, and each candidate route (its switch crossings, without slots) gets its free
spectrum: light is followed with an `int4multirange` (everything the line passbands allow) instead
of a range, every row reached keeps the frequencies that reach it, and a frequency is usable when,
on every row it reaches, it is free (no claim, not reaching twice) and it arrives at both far ends.
Another service's light at the `in` pin of a new WSS cross-connect only takes its own frequencies away
there: the slot will keep off them (decision 10), so two services share an express path side by side.
Light is linear in frequency, so this is exact for the light; the slot-specific rules (flex
rounding, existing slots on the pins, decision 10) are checked when the person picks the band, by
the full simulation of §3.4. Candidates whose free spectrum has no run as wide as asked are
dropped. This is the flow orchestrator-optical has (paths regardless of frequency, then the free
ranges of the chosen one), and it needs its own stress cases (§11.3).

**First fit.** For scripts: the lowest band of the width that has a route.

## 6. Writing a route

**Create.** One transaction (decision 19): the service; each new cross-connect with its slot and
the service; the service added to each shared OXC cross-connect. The database lays the light,
checks the overlaps, the cross-connect ownership and decision 10 at commit. A `DW001` refusal is
shown with its sentence and the routes are offered again.

**Modify** (band, ends, or the same service rerouted, e.g. avoiding a site): the savepoint of
decision 18. Inside it the routes are computed exactly as for a new service; the service's own old
light and cross-connects are gone, so a route may reuse its old way. Writing the chosen one is the
same transaction as the savepoint did, for real: delete its own cross-connects (the shared ones
lose it), change the service, create the new ones. A service with transport signals keeps them
only if their carriers still fit its new band. Today nothing checks that: the carrier trigger
(`netbox_dwdm_transport_signal_carriers`) runs when a transport signal is written, not when its
service's band changes, so a band can be narrowed under its carriers. Phase 1 closes it.

**Delete** is unchanged: its WSS cross-connects go with it, an OXC cross-connect another service
uses stays.

## 7. Changes to what exists

### 7.1 Decision 10 in the database

A deferred constraint trigger (at commit, because a cross-connect is created before its service
relation): every claim whose `via_cross_connect` is a WSS cross-connect belongs to a service of
that cross-connect; otherwise the commit is refused with a sentence naming the cross-connect, the
light and both services. It runs on inserted claims and on removed `CrossConnectServiceRelation`
rows. The engine's check is the same rule, so it never proposes what this refuses.

### 7.2 Service state (decision 12)

`services.py`: a spectrum service is complete when each way arrives whole at its far end (as
today), the cross-connects on the arriving chains (from the arrival claim up its parents) are its
own, and its own are all on them. Spill crossing other cross-connects is no longer an issue; with
§7.1 it can only be through OXC cross-connects.

### 7.3 CLAUDE.md

"Path computation (routing and spectrum assignment) comes next, reading the free spectrum the
claims leave; don't add it speculatively" becomes the description of `routing.py`.

## 8. Digital services

A digital service runs between two client interfaces over one transport signal (or two, reverse
multiplexing). Routing one:

1. From each client interface, the trace through the digital layer (ODU muxes, ODU switches)
   gives the line transceivers it can reach, and the digital cross-connects each needs.
2. Between a pair of them: an existing transport signal with room for the client signal (G.709
   tributary slots), or a new one, which needs a spectrum service between the first ports after
   the two line transceivers: the spectrum engine (§4, §5, with the mode's width).
3. Candidates are ranked by: reusing capacity first, then the spectrum route's cost.
4. Writing: the digital cross-connects, the transport signal and the spectrum service with its
   cross-connects, the digital service, in one transaction.

Reverse multiplexing asks for two such routes; whether they must avoid each other (diverse) is
left for review (§13): the engine offers plans on one transport signal. The digital layer has no
claims: its slots are checked by the existing lock and re-check on save.

As built (`routing_digital.py`, 2026-12-04):

- The walk from a client is the trace's own, kept to the digital layer: at a transceiver it stops
  and notes it (a line transceiver is one with a mode that has a carrier width).
- Where it stops at an ODU switch, a new digital cross-connect from that pin to each other pin of
  the switch is tried. Its slots: as many as G.709 says the client's ODU takes in the line's (1 when
  the line carries it alone); on the client side the lowest free on that pin, on the line side the
  lowest free on the line-side pins of **both** ends, the same numbers, so the trace finds the ODU at
  the far end. A line ODU without that many slots left is full.
- An existing transport signal between the two line transceivers is offered first (cost 0); on a
  line with no ODU switch before it (a transponder), only when no digital service uses it.
- A new transport signal only between line transceivers that have none: a line transceiver sends one
  carrier. Its mode: one both transceivers have (same signal and width) that can carry the client's
  ODU. Its spectrum service runs between the front port positions where the lines' light enters the
  optical system (`Tracer.first_port`: across cables and patch panels, to any position of an MPO),
  routed regardless of frequency with the mode's width; the carrier takes the lowest band that fits,
  centred on the 6.25 GHz grid.
- A coherent pluggable in a router is its own line (2026-12-23): no cross-connect, and only on a mode
  that carries the client whole.
- Every plan is written in a savepoint and offered only if the digital service and its transport
  signal are complete there (the trace), then rolled back: odd combinations (a cross-connect between
  two client ports) are dropped there.

## 9. UI and API

- **Spectrum service add**: the ends, a band or a width, the Z→A band (BiDi), constraints, then
  **Find routes**: a table of the candidates (sites crossed in order, hops, new and shared
  cross-connects, the free spectrum when no band was given, other services' light it would let in,
  e.g. on an MCS drop), each also drawable on the site diagram; choosing one (and its band) writes
  it. A custom view (as the site diagram), not a NetBox model form.
- **Spectrum service edit**: **Re-route**, the same table from the savepoint of decision 18.
- **Digital service add**: the client interfaces and the signal, then the candidates of §8.
- **REST API**: `POST …/optical-spectrum-services/routes/` (the request, as above) returns the
  candidates, each with its `crossings` (the (in row, out row) of each new cross-connect), the
  cross-connects to create and to share, and more; `POST …/optical-spectrum-services/` accepts a
  candidate's `crossings` as `route` with the service: the route is worked out again from them at the
  service's band and written in one transaction (400 when it no longer fits, 409 with the sentence
  when the database refuses). `POST …/optical-spectrum-services/{id}/routes/` and `PATCH` with
  `route` re-route. Digital services: `POST …/optical-digital-services/routes/` returns plans,
  `POST …/optical-digital-services/routes/create/` writes one.
- A candidate is drawn on the site diagram from a signed URL (`?route=`): nothing is stored.
- Permissions: adding a service with its cross-connects needs the add permissions of both.

## 10. Scale

What one request reads depends on the length of the way, not on the size of the network. The
prototype, on grids of route-and-select ROADMs:

| Grid of route-and-select ROADMs | Installed rows | 3 hops | 10 hops | corner to corner |
|---|---|---|---|---|
| 10 × 10 sites | 7 376 | 693 rows read (9.4 %) | 1 640 (22 %) | 18 hops: 1 939 (26 %) |
| 30 × 30 sites | 72 496 | 693 (1.0 %) | 1 648 (2.3 %) | 58 hops: 6 339 (8.7 %) |

The plugin (`manage.py dwdm_routing_bench`, 2026-12-04, k = 3, every route checked by the database
afterwards), first as built, then after the work below:

| Grid | Installed rows | 3 hops | 10 hops | corner to corner |
|---|---|---|---|---|
| 10 × 10 sites | 26 122 (with other grids) | 0.83 → 0.44 s | 1.73 → 0.99 s | 18 hops: 2.34 → 1.27 s |
| 30 × 30 sites | 79 872 | 1.28 → 0.73 s (876 rows read) | 2.99 → 1.55 s (2 159 rows) | 58 hops: 11.8 → 5.5 s (8 022 rows) |

About a hundred rows per hop. The site graph is one query over the whole network per request
(cables between sites).

How `netbox_dwdm_light_through()` got there: one call per vertex expanded (every option of a switch
pin followed at once, each judged on its own), the rows' metadata and claims in the same answer,
PL/pgSQL with a generic plan (an SQL function is planned on every call), each row fetched by its key
(`LATERAL … OFFSET 0`: otherwise the planner hashed the whole table of installed pins on every
call), and no JIT (the estimates are far above what one segment costs: compiling took 640 ms for
3 ms of work). Then (the second numbers):

- `netbox_dwdm_optical_next()` faster with the same edges (`sql/0027_optical_next_faster.sql`): a
  cable without a profile finds the facing termination in one query, not four; the far end's fibre
  is found with one query per kind of component, each on its index (a `CASE` in the condition kept
  the planner off them once the plan was generic). The claims use it too, so writes gain as well.
- The outputs of the switches a light reaches, with their metadata and claims, in one call
  (`netbox_dwdm_switch_outs()`, PL/pgSQL for a kept plan), not three queries; the units' rows by
  their own indexes (an `OR` of device and module read the whole table).
- The light of the same starts and cross-connects followed once per request.

What is left is following light, about 0.2–0.4 ms a row in `optical_next()` (a PL/pgSQL call per
row): 10 hops cost about 3 000 rows followed, half of them again to check the candidates. Going
further would mean the edges written set-wise, not row by row: the physics the claims use rewritten,
which is not worth its risk now. The target of "well under a second for 10 hops on a million rows"
is met on the 10 × 10 grid with k = 3, not on the 30 × 30 one (1.5 s).

Not routing, but seen on the way: creating many units in one transaction gets slow (36 ROADMs: 23
minutes; one device per transaction: 0.2 s each, flat). The deferred checks pile up (tests are one
transaction each, so the routing tests take minutes); worth a look for bulk imports, separately.

## 11. Stress test

### 11.1 How

A prototype of the engine (`develop/pathstress/` on this branch, see its `README.md`) and two
references independent of it:

- an **exhaustive oracle**: for each way, every set of cross-connects, branching on every
  decision the light reaches (each option, or none; a conflict prunes, since more cross-connects
  only add light), then every pair checked together; minimal sets only (every cross-connect on an
  arriving chain);
- **the database**: every route the engine returns is written in a savepoint (service,
  cross-connects, shared ones, checks at commit) and rolled back. It must be accepted, complete,
  with exactly the claims the engine predicted; other services must keep their state, lose no
  claim, and gain exactly the claims the engine predicted (their light through the new
  cross-connects).

### 11.2 Results (2026-12-03)

- 21 scenarios, 48 checks, all green: route-and-select and broadcast-and-select ROADMs, a
  multicast-switch CDC, colored AWG terminals, ILAs with passbands, BiDi ends and BiDi spans on
  circulators, whole-fibre OXC switches (sharing, a taken pin), ODFs with a rear-to-rear trunk, a
  modular chassis with degree cards in bays, many carriers on one colorless port, a site crossed
  twice, round a ring back home, parallel fibres, first fit, symmetric vs not, excluding a site,
  modifying a service (its own light ignored, a new band, avoiding the site it used).
- 300 random requests on 60 random networks (every kind of node and span mixed, random services
  already there, random bands including off-grid and guard-band ones, BiDi ends): 0 failures; 104
  with routes, 196 without, the oracle agreeing every time it could finish (it could not in 22).
- A ring in the dev database (virtual chassis, cards in bays, MPO profiled
  cables): the same routes as the oracle, all complete in the database.
- Found and fixed in the prototype on the way: a new OXC cross-connect passes the other way's
  light too (it was passing only the band it was chosen for); the pairing of the two ways missed
  routes; equal-cost plateaus were swept (§4.1).
- Found in the plugin: decision 12 (stress case 04d: an MCS drop made two services broken).

In the plugin (2026-12-04): the 20 scenarios and the parity, spectrum, API, page and digital tests
are in `netbox_dwdm/tests/test_routing*.py`; the random networks run 5 by default
(`ROUTING_FUZZ_SEEDS`), and 40 were run once, green. The oracle stops at 1 500 light simulations per
way in the random networks (each is a query now), so the largest requests are checked against the
database only.

### 11.3 To port into the plugin's tests

The 21 scenarios and the fuzz (fixed seeds, as a slow test), the oracle as a test helper, plus:

- decision 10: a guard-band leak refused at commit, by the engine and by a direct write;
- a width instead of a band: the free spectrum of each candidate equals the bands the full
  simulation accepts, on a sweep of the grid, including flex rounding next to an existing slot;
- waypoints;
- digital services (§8);
- parity: on every claims fixture, the simulator's light = the claims.

## 12. What this does not cover

- Power, OSNR, reach, non-linear effects: a route is feasible when the light gets there whole and
  overlaps nothing. Reach limits could come later as a constraint on the cost.
- Protection: a 1+1 service lit two ways at once (the database refuses one light arriving twice).
- Wavelength conversion: no regenerators in the optical layer; a digital service may use two
  transport signals back to back only through the digital layer (§8).
- Defragmentation, or re-routing other services to make room.

## 13. To decide in review

- The cost: hops (as now, decision 5) or cable length where NetBox has it.
- Reverse multiplexing (§8): must the two transport signals' spectrum routes be diverse (no
  common site, or no common cable)?
- The REST API's shape (§9): built as candidates first, then a write of the chosen one by its
  crossings; a one-call "compute and write the best" can be added on top.

## 14. Phases and checklists

Each phase ends with migrations, `make test` green, `make update-query-counts`, docs,
`CHANGELOG.md`.

### Phase 1: the rules that change (decisions 10, 12)

- [x] deferred trigger: a claim through a WSS cross-connect belongs to one of its services; on claims and on removed relations; the sentence; `DW001`
- [x] `services.py`: state from the arriving chains (§7.2)
- [x] a service's band (either way) changed under its transport signals' carriers is refused (§6)
- [x] tests: guard-band leak refused (by the trigger), MCS drop spill complete for both services, a band narrowed under a carrier refused, the existing state tests
- [x] `docs/services.md` (state, guard bands)

Done on 2026-12-04 (`sql/0025_wss_slots.sql`). The rule is checked at once in
`netbox_dwdm_insert_claim()` for a WSS cross-connect that already has its services, and at commit
(the existing per cross-connect check of 0019) for a new one and for a service taken off one: a
cross-connect is created before its services are given, so its own services' light cannot be told
from another's until then. A slot given to two services is accepted: sharing has to be said.

### Phase 2: the light simulator

- [x] `routing.py`: rows, `optical_next()` in batches, hypothetical cross-connects, other services' light through them, overlap and arrival checks (§3.4)
- [x] `netbox_dwdm_light_through()` (§3.3), loaded by a `RunSQL` migration from `sql/`
- [x] parity: on every claims fixture and on random networks, simulated light = claims

### Phase 3: the search

- [x] decisions and options (§3.2), segments as contracted edges (§3.3)
- [x] A* with the site heuristic and the hop-first ordering, Yen, symmetric pairing, the stop bound (§4)
- [x] constraints: excluded sites, devices, cables; waypoints
- [x] `path_k` setting, `docs/configuration.md`
- [x] tests: the 21 scenarios, the fuzz with fixed seeds, the oracle helper

### Phase 4: spectrum

- [x] a band given; flex-grid slots
- [x] a width given: routes regardless of frequency, free spectrum per candidate (§5)
- [x] first fit
- [x] tests of §11.3

### Phase 5: writing, API and UI

- [x] create a service with its route in one transaction; modify in a savepoint (decision 18)
- [x] REST API: candidates; writing a route; re-routing; 409 on refusal
- [x] route finder views: add, re-route; candidates drawn on the site diagram
- [x] permissions; view tests

### Phase 6: scale

- [x] segments in one query each, row metadata in batches
- [x] a benchmark command (grid networks) and its numbers in `docs/`; the target of §10

### Phase 7: digital services

- [x] prototype and stress cases first (§8), written up here before the code
- [x] engine, API, UI

### Phase 8: wrap-up

- [x] `CLAUDE.md` (§7.3), `docs/routing.md` (new, in `mkdocs.yml`), `README.md`
- [ ] follow-up: orchestrator-optical asks netbox-dwdm for routes and writes them through the API
