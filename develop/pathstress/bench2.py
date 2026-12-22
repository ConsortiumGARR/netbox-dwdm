exec('''
import time, os
from django.db import connection
from dcim.models import Device
from pathstress.engine import Net, routes
from pathstress.tests import spec, verify
N = int(os.environ.get("GRID", "10"))
B1 = (193_075_000, 193_125_000)
with connection.cursor() as c:
    c.execute("SELECT count(*) FROM netbox_dwdm_deviceormoduleopticalpin r JOIN dcim_device d ON d.id = r.device_id WHERE d.name LIKE %s", [f"G{N}-n%"])
    total = c.fetchone()[0]
def node(x, y):
    return Device.objects.get(name=f"G{N}-n{x}-{y}")
m = N // 2
cases = [("3 hops", (m-1, m-1), (m, m+1)), ("10 hops", (m-3, m-3), (m+2, m+2)), (f"corner to corner {2*(N-1)} hops", (0, 0), (N-1, N-1))]
for label, a, z in cases:
    sp = spec((node(*a), "AD1"), (node(*z), "AD1"), B1)
    for k in (1, 3):
        net, st = Net(), {}
        t = time.perf_counter(); found = routes(net, sp, k=k, stats=st); t = time.perf_counter() - t
        ok = all(verify(sp, r)[0] == "complete" for r in found)
        print(f"BENCH {N}x{N} ({total} rows) {label} k={k}: {len(found)} routes {[round(r.cost,3) for r in found]} {'verified' if ok else 'NOT VERIFIED'} "
              f"in {t:.1f}s, {st['queries']} queries, {st['rows_loaded']} rows read ({100*st['rows_loaded']/total:.1f}%), "
              f"expanded {st['a2z_expanded']}+{st['z2a_expanded']}, A→Z tried {st['a2z_tried']}", flush=True)
''')
