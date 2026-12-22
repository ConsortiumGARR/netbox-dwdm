# Path computation stress test (prototype, not part of the plugin)

A routing engine for spectrum services on the installed pin graph, and the harness that checks it
against an exhaustive oracle and the database. Nothing here is imported by `netbox_dwdm`.

| File | What |
|---|---|
| `engine.py` | The engine: `Net` (installed rows, `netbox_dwdm_optical_next()`, claims, cross-connects, read per request), the light simulator (`propagate`: the claims the database would put down, ours and other services' light through new cross-connects), `routes()` (A* + Yen over the decisions at switches, heuristic = inter-site cable hops to the goal's site), `oracle()` (exhaustive branching, small networks). |
| `kits.py` | Hardware: ROADMs route-and-select / broadcast-and-select / MCS CDC, colored AWG terminals, ILAs with passbands, circulators (BiDi), whole-fibre OXC switches, ODFs with rear-to-rear trunks, modular chassis with degree cards in bays. |
| `tests.py` | 21 scenarios. Every route is applied in the database (service + cross-connects, checks at commit) and must be refused by nothing, complete, put down exactly the predicted claims, and change no other service's state. |
| `fuzz.py` | Random networks (every node and span kind mixed), random existing services, random requests (`FUZZ_SEEDS`, default 40). |
| `bench.py` | Scale in the test database (slow to build: one transaction). |
| `buildgrid.py`, `bench2.py` | Scale on a persistent copy of the dev DB (`netbox_stress`), built one device per transaction. |

Run (the dev stack up):

```sh
C=$(docker compose -f develop/docker-compose.yml -p netbox_dwdm ps -q netbox)
docker exec $C rm -rf /opt/netbox/netbox/pathstress
docker cp develop/pathstress $C:/opt/netbox/netbox/pathstress
docker exec -w /opt/netbox/netbox $C python manage.py test pathstress.tests --keepdb --noinput
docker exec -e FUZZ_SEEDS=60 -w /opt/netbox/netbox $C python manage.py test pathstress.fuzz --keepdb --noinput
# scale, on a copy of the dev database
docker compose -f develop/docker-compose.yml -p netbox_dwdm exec -T netbox-postgres sh -c \
  'dropdb -U netbox --if-exists netbox_stress && createdb -U netbox netbox_stress && pg_dump -U netbox netbox | psql -q -U netbox netbox_stress'
docker compose -f develop/docker-compose.yml -p netbox_dwdm exec -T -e DB_NAME=netbox_stress -e GRID=30 -w /opt/netbox/netbox netbox \
  python manage.py nbshell < develop/pathstress/buildgrid.py
docker compose -f develop/docker-compose.yml -p netbox_dwdm exec -T -e DB_NAME=netbox_stress -e GRID=30 -w /opt/netbox/netbox netbox \
  python manage.py nbshell < develop/pathstress/bench2.py
```
