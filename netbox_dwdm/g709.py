"""
OTN facts from ITU-T G.709, so the plugin works them out instead of storing them.

A transceiver mode only names its signal (for example 100GE or OTUC2). From that signal
this module tells you:

* which ODU carries it (`payload_odu`): 100GE is carried in an ODU4, OTUC2 carries an ODUC2;
* how many tributary slots it offers as a line (`line_slots`). A tributary slot is 1.25G on every
  line (docs/design/tributary-slots.md): an ODU4 has 80, an ODUCn 80 x n, which G.709 groups in
  fours (its 5G slots: `step`);
* how a line carries a client (`carried`): in as many of its slots as the client's ODU takes
  (an ODU2e takes 8, an ODU4 80 of an ODUCn, a 400GE ODUflex 320), or whole, when the client is
  carried in the line's own ODU (100GE in an OTU4);
* how many such clients the line has room for (`clients_in`);
* a client's own slots (`client_slots`), numbered like a line's: what it takes in an ODUCn. A
  client split over two lines (reverse multiplexing) gives each of them a part.

An ODUflex is sized from its client's bit rate: G.709 Table 7-9 gives the slots it takes in an
ODUCn for 25GBASE-R, 200GBASE-R, 400GBASE-R and 800GBASE-R. In an ODU4 it is not sized here.

G.709 has no mapping for 1.6TE yet (up to Amendment 4, 07/2025): no ODU carries it, and it only goes
whole on a 1.6TE line.
"""

ODUFLEX = "ODUflex"
WHOLE = "whole"  # the client is carried in the line's own ODU: it takes the whole line
SLOT_GBPS = 1.25

# The ODU each client signal is mapped into.
_CLIENT_PAYLOAD = {
    "1ge": "ODU0",
    "10ge": "ODU2e",
    "25ge": ODUFLEX,
    "40ge": "ODU3",
    "100ge": "ODU4",
    "200ge": ODUFLEX,
    "400ge": ODUFLEX,
    "800ge": ODUFLEX,
    "otu2": "ODU2",
    "otu2e": "ODU2e",
    "otu4": "ODU4",
}

# Tributary slots of 1.25G a lower-order ODU takes in each kind of higher-order ODU. In an ODUCn,
# four for each of G.709's 5G slots.
_SLOTS_IN_ODU4 = {"ODU0": 1, "ODU1": 2, "ODU2": 8, "ODU2e": 8, "ODU3": 31}
_SLOTS_IN_ODUCN = {"ODU0": 4, "ODU1": 4, "ODU2": 8, "ODU2e": 8, "ODU3": 32, "ODU4": 80}
# The slots of an ODUCn an ODUflex takes, by the client it carries (G.709 Table 7-9: 5, 40, 80, 154 of 5G;
# for 800GE its Note 2 lets "some applications" take 160, which is not described here).
_ODUFLEX_IN_ODUCN = {"25ge": 20, "200ge": 160, "400ge": 320, "800ge": 616}


def _oducn_order(odu):
    """Return n for an ODUCn ('ODUC4' -> 4), or None for any other ODU."""
    if odu and odu.startswith("ODUC") and odu[4:].isdigit():
        return int(odu[4:])
    return None


def payload_odu(signal):
    """Return the ODU that carries `signal`, for example 'ODU4' for '100ge' or 'ODUC2' for 'otuc2'."""
    if signal and signal.startswith("otuc") and signal[4:].isdigit():
        return f"ODUC{int(signal[4:])}"
    return _CLIENT_PAYLOAD.get(signal)


def tributary_slots(odu):
    """The tributary slots of 1.25G `odu` offers to lower-order ODUs, or None if it is not multiplexed."""
    if odu == "ODU4":
        return 80
    if (n := _oducn_order(odu)) is not None:
        return 80 * n
    return None


def line_slots(line_signal):
    """The tributary slots a line signal offers, or None when it does not multiplex (an OTU2, any Ethernet)."""
    if not (line_signal or "").startswith("otu"):
        return None
    return tributary_slots(payload_odu(line_signal))


def step(line_signal):
    """How the line's slots go: 1 on an ODU4, 4 on an ODUCn (G.709's 5G slots); None when it has none."""
    if line_slots(line_signal) is None:
        return None
    return 4 if _oducn_order(payload_odu(line_signal)) is not None else 1


def in_steps(slots, line_signal):
    """Whether `slots` take whole steps of the line: on an ODUCn, every slot with the other three of its four."""
    size = step(line_signal) or 1
    chosen = set(slots)
    return all((s - 1) // size * size + i in chosen for s in chosen for i in range(1, size + 1))


def slots_needed(lower_order_odu, higher_order_odu, client_signal=None):
    """
    Return how many tributary slots `lower_order_odu` takes in `higher_order_odu`. An ODUflex is
    sized by the client it carries (`client_signal`), in an ODUCn.

    Returns None when G.709 gives no fixed number, or the pair cannot be multiplexed.
    """
    if higher_order_odu == "ODU4":
        return _SLOTS_IN_ODU4.get(lower_order_odu)
    if _oducn_order(higher_order_odu) is not None:
        if lower_order_odu == ODUFLEX:
            return _ODUFLEX_IN_ODUCN.get(client_signal)
        return _SLOTS_IN_ODUCN.get(lower_order_odu)
    return None


def carried(client_signal, line_signal):
    """
    How a line carries a client: WHOLE when the client is carried in the line's own ODU (100GE or
    OTU4 in an OTU4 line, 400GE in a 400GE line), else the number of the line's tributary slots its
    ODU takes; None when the line cannot carry it.
    """
    if client_signal and client_signal == line_signal:  # with or without an ODU: 1.6TE has none
        return WHOLE
    client_odu, line_odu = payload_odu(client_signal), payload_odu(line_signal)
    if client_odu is None or line_odu is None:
        return None
    if client_odu == line_odu and client_odu != ODUFLEX:
        return WHOLE
    if line_slots(line_signal) is None:
        return None
    return slots_needed(client_odu, line_odu, client_signal)


def clients_in(client_signal, line_signal):
    """How many such clients the line carries at once: 1 for a whole-line client, 0 when none fits."""
    how = carried(client_signal, line_signal)
    if how is None:
        return 0
    if how == WHOLE:
        return 1
    return line_slots(line_signal) // how


def client_slots(signal):
    """A signal's own slots, the way its parts are numbered: what it takes in an ODUCn (100GE: 80), or its line's."""
    if (count := line_slots(signal)) is not None and payload_odu(signal) != "ODU4":
        return count
    return slots_needed(payload_odu(signal), "ODUC1", signal)


def rate(count):
    """The capacity of `count` tributary slots, for example '100G'."""
    return f"{count * SLOT_GBPS:g}G"


def describe(signal):
    """A one-line summary for people, for example 'carried in ODU4' or 'carries ODUC2: 200G, 160 tributary slots of 1.25G'."""
    odu = payload_odu(signal)
    if odu is None:
        return "no mapping in G.709 yet" if signal == "1600ge" else ""
    if signal.startswith("otu") and (count := tributary_slots(odu)) is not None:
        fours = ", in fours" if step(signal) == 4 else ""
        return f"carries {odu}: {rate(count)}, {count} tributary slots of {SLOT_GBPS:g}G{fours}"
    if signal.startswith("otu"):
        return f"carries {odu}"
    return f"carried in {odu}"
