exec('''
import time, os
from django.db import transaction, connection
from pathstress.kits import Kit
N = int(os.environ.get("GRID", "10"))
kit = Kit(f"G{N}")
nodes = {}
t0 = time.perf_counter(); times = []
for x in range(N):
    for y in range(N):
        deg = sum(1 for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)) if 0 <= x+dx < N and 0 <= y+dy < N)
        t = time.perf_counter()
        with transaction.atomic():
            nodes[x, y] = kit.device(f"n{x}-{y}", kit.roadm(deg, 2), kit.site(f"{x}-{y}"))
        times.append(time.perf_counter() - t)
        if len(times) in (1, 2, 5, 10, 25, 50, 100, 200, 400):
            print(f"BUILD device {len(times)}: {times[-1]:.2f}s (total {time.perf_counter()-t0:.0f}s)", flush=True)
used = {k: 0 for k in nodes}
def port(k):
    used[k] += 1
    return f"L{used[k]}"
for x in range(N):
    for y in range(N):
        for dx, dy in ((1,0),(0,1)):
            if (x+dx, y+dy) in nodes:
                with transaction.atomic():
                    kit.cable(nodes[x, y], port((x, y)), nodes[x+dx, y+dy], port((x+dx, y+dy)))
print(f"BUILD done {N}x{N} in {time.perf_counter()-t0:.0f}s", flush=True)
with connection.cursor() as c:
    c.execute("SELECT count(*) FROM netbox_dwdm_deviceormoduleopticalpin"); print("BUILD rows total", c.fetchone()[0])
''')
