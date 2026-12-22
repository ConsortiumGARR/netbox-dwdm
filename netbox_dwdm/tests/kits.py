"""
Hardware kits for the routing tests (docs/design/path-computation.md §11): ROADM architectures
(route-and-select, broadcast-and-select, multicast-switch CDC), colored AWG terminals, ILAs,
circulators, whole-fibre OXC switches, patch panels with trunks, modular chassis with degree cards.
Pins are named "BLOCK.PIN".
"""

from dcim.models import (
    Cable, Device, DeviceRole, DeviceType, FrontPort, FrontPortTemplate, Manufacturer, Module, ModuleBay,
    ModuleBayTemplate, ModuleType, PortMapping, RearPort, Site,
)

from netbox_dwdm.models import DeviceOrModuleTypeOpticalPin, InternalOpticalLink, OpticalBlock

C_BAND = (191_300_000, 196_100_000)


class Kit:
    def __init__(self, tag="k"):
        self.tag = tag
        self.mf, _ = Manufacturer.objects.get_or_create(name="Stress", slug="stress")
        self.role, _ = DeviceRole.objects.get_or_create(name="Stress", slug="stress")
        self.types = {}
        self.n = 0

    def site(self, name):
        return Site.objects.get_or_create(name=f"{self.tag}-{name}", slug=f"{self.tag}-{name}".lower())[0]

    # -- types -----------------------------------------------------------------------------------

    def dtype(self, model, ports, blocks, links=(), module=False, bays=(), bay_pins=()):
        """
        ports: names (one position each). blocks: (name, type, grid, [(pin, direction, port, passband, connector)]).
        links: ("B.P", "B.P"). bays (device types): names. bay_pins: (name, direction, bay, connector).
        """
        key = (model, module)
        if key in self.types:
            return self.types[key]
        model_name = f"{self.tag} {model}"
        found = (ModuleType if module else DeviceType).objects.filter(manufacturer=self.mf, model=model_name).first()
        if found is not None:  # built before (a benchmark run again)
            field = "module_type" if module else "device_type"
            self.types[key] = (found, {p.name: p for p in DeviceOrModuleTypeOpticalPin.objects.filter(**{field: found})})
            return self.types[key]
        self.n += 1
        if module:
            t = ModuleType.objects.create(manufacturer=self.mf, model=f"{self.tag} {model}")
            owner = {"module_type": t}
        else:
            t = DeviceType.objects.create(manufacturer=self.mf, model=f"{self.tag} {model}",
                                          slug=f"{self.tag}-t{DeviceType.objects.count() + 1}")
            owner = {"device_type": t}
        tpl = {p: FrontPortTemplate.objects.create(**owner, name=p, type="lc", positions=1) for p in ports}
        bay_tpl = {b: ModuleBayTemplate.objects.create(device_type=t, name=b, position=b) for b in bays}
        pins = {}
        for bname, btype, grid, bpins in blocks:
            block = OpticalBlock.objects.create(**owner, name=bname, block_type=btype, grid=grid or "")
            for spec in bpins:
                pin, direction, port, passband = spec[:4]
                connector = spec[4] if len(spec) > 4 else ""
                pins[f"{bname}.{pin}"] = DeviceOrModuleTypeOpticalPin.objects.create(
                    **owner, optical_block=block, name=f"{bname}.{pin}", direction=direction,
                    front_port_template=tpl[port] if port else None, port_position=1 if port else None,
                    passband_start=passband[0] if passband else None, passband_end=passband[1] if passband else None,
                    connector=connector,
                )
        for name, direction, bay, connector in bay_pins:
            pins[name] = DeviceOrModuleTypeOpticalPin.objects.create(
                **owner, name=name, direction=direction, module_bay_template=bay_tpl[bay], connector=connector
            )
        for s, d in links:
            InternalOpticalLink.objects.create(source_pin=pins[s], target_pin=pins[d])
        self.types[key] = (t, pins)
        return t, pins

    def device(self, name, dtype, site):
        return Device.objects.create(name=f"{self.tag}-{name}", device_type=dtype, site=site, role=self.role)

    def cross_connect(self, device, block, source, target, service, slot=None):
        """A cross-connect on `device` (or a module) from BLOCK.source to BLOCK.target, owned by `service`."""
        from netbox_dwdm.models import OpticalCrossConnect

        owner = {"module": device} if isinstance(device, Module) else {"device": device}
        dtype = device.module_type if isinstance(device, Module) else device.device_type
        pins = DeviceOrModuleTypeOpticalPin.objects.filter(
            **({"module_type": dtype} if isinstance(device, Module) else {"device_type": dtype})
        )
        xc = OpticalCrossConnect(
            **owner, source_pin=pins.get(name=f"{block}.{source}"), target_pin=pins.get(name=f"{block}.{target}"),
            frequency_start=slot[0] if slot else None, frequency_end=slot[1] if slot else None,
        )
        xc.full_clean()
        xc.save()
        xc.spectrum_services.add(service)
        return xc

    @staticmethod
    def port(device, name):
        return FrontPort.objects.get(device=device, name=name)

    def cable(self, a, pa, b, pb):
        c = Cable(a_terminations=[self.port(a, pa) if isinstance(pa, str) else pa],
                  b_terminations=[self.port(b, pb) if isinstance(pb, str) else pb])
        c.save()
        return c

    # -- ROADMs ----------------------------------------------------------------------------------

    def roadm(self, degrees, ads, kind="rs", grid="itu-flex", amps=True, line_passband=None):
        """
        A ROADM with `degrees` line ports L1.. and `ads` add/drop ports AD1.. (duplex).
        kind: "rs" route-and-select (WSS demux), "bs" broadcast-and-select (splitter demux),
              "mcs" broadcast-and-select with a multicast-switch CDC (OXC + combiners/splitters).
        """
        D, J = range(1, degrees + 1), range(1, ads + 1)
        ports = [f"L{d}" for d in D] + [f"AD{j}" for j in J]
        blocks, links = [], []
        for d in D:
            others = [e for e in D if e != d]
            if amps:
                blocks.append((f"PRE{d}", "amplifier", "", [("IN", "in", f"L{d}", line_passband), ("OUT", "out", None, None)]))
                blocks.append((f"BST{d}", "amplifier", "", [("IN", "in", None, None), ("OUT", "out", f"L{d}", line_passband)]))
            dmx_type = "splitter" if kind in ("bs", "mcs") else "wss"
            dmx_pins = [("IN", "in", None if amps else f"L{d}", None)] + [(f"X{e}", "out", None, None) for e in others]
            dmx_pins += [("D1", "out", None, None)] if kind == "mcs" else [(f"D{j}", "out", None, None) for j in J]
            blocks.append((f"DMX{d}", dmx_type, grid if dmx_type == "wss" else "", dmx_pins))
            mux_pins = [(f"X{e}", "in", None, None) for e in others]
            mux_pins += [("A1", "in", None, None)] if kind == "mcs" else [(f"A{j}", "in", None, None) for j in J]
            mux_pins += [("OUT", "out", None if amps else f"L{d}", None)]
            blocks.append((f"MUX{d}", "wss", grid, mux_pins))
            if amps:
                links += [(f"PRE{d}.OUT", f"DMX{d}.IN"), (f"MUX{d}.OUT", f"BST{d}.IN")]
            for e in others:
                links.append((f"DMX{d}.X{e}", f"MUX{e}.X{d}"))
            if kind == "mcs":
                blocks.append((f"CMB{d}", "combiner", "", [(f"C{j}", "in", None, None) for j in J] + [("OUT", "out", None, None)]))
                blocks.append((f"DSP{d}", "splitter", "", [("IN", "in", None, None)] + [(f"S{j}", "out", None, None) for j in J]))
                links += [(f"CMB{d}.OUT", f"MUX{d}.A1"), (f"DMX{d}.D1", f"DSP{d}.IN")]
        for j in J:
            sw = "oxc" if kind == "mcs" else "wss"
            g = "" if sw == "oxc" else grid
            blocks.append((f"ADD{j}", sw, g, [("IN", "in", f"AD{j}", None)] + [(f"O{d}", "out", None, None) for d in D]))
            blocks.append((f"DRP{j}", sw, g, [(f"I{d}", "in", None, None) for d in D] + [("OUT", "out", f"AD{j}", None)]))
            for d in D:
                if kind == "mcs":
                    links += [(f"ADD{j}.O{d}", f"CMB{d}.C{j}"), (f"DSP{d}.S{j}", f"DRP{j}.I{d}")]
                else:
                    links += [(f"ADD{j}.O{d}", f"MUX{d}.A{j}"), (f"DMX{d}.D{j}", f"DRP{j}.I{d}")]
        model = f"ROADM {kind} {degrees}x{ads} {grid} {'amp' if amps else 'noamp'} {line_passband}"
        return self.dtype(model, ports, blocks, links)[0]

    def ila(self, passband=None):
        return self.dtype(f"ILA {passband}", ["W", "E"], [
            ("AE", "amplifier", "", [("IN", "in", "W", passband), ("OUT", "out", "E", passband)]),
            ("AW", "amplifier", "", [("IN", "in", "E", passband), ("OUT", "out", "W", passband)]),
        ])[0]

    def circulator(self):
        """CL: duplex client side (IN, OUT); COM: the single fibre."""
        return self.dtype("Circulator", ["CL", "COM"], [
            ("CIRC", "circulator", "", [("IN", "in", "CL", None), ("OUT", "out", "CL", None), ("COM", "bidi", "COM", None)]),
        ])[0]

    def fibre_switch(self, n):
        """A whole-fibre OXC with duplex ports P1..Pn."""
        P = range(1, n + 1)
        return self.dtype(f"Fibre switch {n}", [f"P{i}" for i in P], [
            ("OXC", "oxc", "", [(f"I{i}", "in", f"P{i}", None) for i in P] + [(f"O{i}", "out", f"P{i}", None) for i in P]),
        ])[0]

    def awg_terminal(self, channels, grid="itu-flex"):
        """A colored terminal: CH{i} add/drop ports with fixed passbands, a mux/demux to one line WSS degree L1."""
        chans = range(1, len(channels) + 1)
        blocks = [
            ("AWGM", "mux", "", [(f"C{i}", "in", f"CH{i}", channels[i - 1]) for i in chans] + [("OUT", "out", None, None)]),
            ("AWGD", "demux", "", [("IN", "in", None, None)] + [(f"C{i}", "out", f"CH{i}", channels[i - 1]) for i in chans]),
            ("MUX1", "wss", grid, [("A1", "in", None, None), ("OUT", "out", "L1", None)]),
            ("DMX1", "wss", grid, [("IN", "in", "L1", None), ("D1", "out", None, None)]),
        ]
        links = [("AWGM.OUT", "MUX1.A1"), ("DMX1.D1", "AWGD.IN")]
        return self.dtype(f"AWG terminal {channels}", [f"CH{i}" for i in chans] + ["L1"], blocks, links)[0]

    def odf(self, site, name, n):
        """A patch panel: front F1..Fn mapped to rear R (n positions)."""
        t = self.dtype(f"ODF {n}", [], [])[0]
        dev = self.device(name, t, site)
        rear = RearPort.objects.create(device=dev, name="R", type="mpo", positions=n)
        for i in range(1, n + 1):
            f = FrontPort.objects.create(device=dev, name=f"F{i}", type="lc", positions=1)
            PortMapping.objects.create(device=dev, front_port=f, front_port_position=1, rear_port=rear, rear_port_position=i)
        return dev

    def modular_roadm(self, degrees, grid="itu-flex"):
        """
        A chassis with one degree card per bay (S1..Sn), express over the backplane:
        card DMX.O{e} (connector O{e}) -> chassis S{d}-O{e} -> link -> chassis S{e}-I{d} -> card MUX.I{d} (connector I{d}).
        Each card has a front port "{module}-LINE".
        """
        D = range(1, degrees + 1)
        card, _ = self.dtype(f"Degree card {degrees} {grid}", ["{module}-LINE"], [
            ("DMX", "wss", grid, [("IN", "in", "{module}-LINE", None)] + [(f"O{e}", "out", None, None, f"O{e}") for e in D]),
            ("MUX", "wss", grid, [(f"I{e}", "in", None, None, f"I{e}") for e in D] + [("OUT", "out", "{module}-LINE", None)]),
        ], module=True)
        bay_pins, links = [], []
        for d in D:
            for e in D:
                if e == d:
                    continue
                bay_pins.append((f"S{d}-O{e}", "in", f"S{d}", f"O{e}"))
                bay_pins.append((f"S{e}-I{d}", "out", f"S{e}", f"I{d}"))
                links.append((f"S{d}-O{e}", f"S{e}-I{d}"))
        chassis, _ = self.dtype(f"Modular chassis {degrees}", [], [], links=links, bays=[f"S{d}" for d in D], bay_pins=bay_pins)
        return chassis, card

    def install_cards(self, chassis_device, card_type):
        mods = []
        for bay in ModuleBay.objects.filter(device=chassis_device).order_by("name"):
            mods.append(Module.objects.create(device=chassis_device, module_bay=bay, module_type=card_type))
        return mods
