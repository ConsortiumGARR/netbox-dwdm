import re

from utilities.choices import ChoiceSet, unpack_grouped_choices


class BlockTypeChoices(ChoiceSet):
    """What a block does to the signal that passes through it."""

    key = "OpticalBlock.block_type"

    # Optical, passive: light reaches every out pin of the block. With a `bidi` pin, that pin is
    # the common port: the in pins go into it and it goes to the out pins.
    TYPE_MUX = "mux"
    TYPE_DEMUX = "demux"
    TYPE_SPLITTER = "splitter"
    TYPE_COMBINER = "combiner"
    TYPE_FILTER = "filter"
    TYPE_AMPLIFIER = "amplifier"
    TYPE_VOA = "voa"
    TYPE_CIRCULATOR = "circulator"

    # Optical, switching: any in pin can reach any out pin.
    TYPE_WSS = "wss"
    TYPE_OXC = "oxc"

    CHOICES = [
        (
            "Optical, passive",
            (
                (TYPE_MUX, "Mux"),
                (TYPE_DEMUX, "Demux"),
                (TYPE_SPLITTER, "Splitter"),
                (TYPE_COMBINER, "Combiner"),
                (TYPE_FILTER, "Filter"),
                (TYPE_AMPLIFIER, "Amplifier"),
                (TYPE_VOA, "Variable optical attenuator (VOA)"),
                (TYPE_CIRCULATOR, "Circulator (in → common → out)"),
            ),
        ),
        (
            "Optical, switching",
            (
                (TYPE_WSS, "Wavelength-selective switch (WSS)"),
                (TYPE_OXC, "Optical cross-connect (OXC, whole fibre)"),
            ),
        ),
    ]

    # The blocks with one optical pin on a side: amplifiers, VOAs and filters are 1x1, a demux is
    # 1xN, a mux Nx1, a circulator has one in, one out and its common port. WSS, OXC, splitter and
    # combiner are NxM. A monitor tap is a splitter block, a band split (OSC, C/L) a demux. A mux or
    # demux with a `bidi` common port (a diplexer, a bidirectional AWG) takes any number of both.
    ONE_IN = (TYPE_AMPLIFIER, TYPE_VOA, TYPE_FILTER, TYPE_DEMUX, TYPE_CIRCULATOR)
    ONE_OUT = (TYPE_AMPLIFIER, TYPE_VOA, TYPE_FILTER, TYPE_MUX, TYPE_CIRCULATOR)

    # The passive blocks that may have one `bidi` optical pin, their common port; a circulator
    # always has it.
    WITH_COMMON_PORT = (TYPE_MUX, TYPE_DEMUX, TYPE_SPLITTER, TYPE_COMBINER, TYPE_CIRCULATOR)

    # The blocks where a passband or a frequency is configured, so the only ones with a grid.
    WITH_GRID = (TYPE_WSS,)


class GridChoices(ChoiceSet):
    """Which frequencies and widths a WSS or a transceiver's laser takes."""

    key = "OpticalBlock.grid"

    GRID_FREE = "free"
    GRID_ITU_FLEX = "itu-flex"

    CHOICES = [
        (GRID_FREE, "Free (any frequency and width)"),
        (GRID_ITU_FLEX, "ITU-T G.694.1 flex-grid"),
    ]


class DirectionChoices(ChoiceSet):
    """
    A pin is one fibre end. Most are one-way: light enters a block through an `in` pin and leaves
    it through an `out` pin. A `bidi` pin is a single fibre carrying light both ways (a circulator's
    or a diplexer's common port).
    """

    key = "DeviceOrModuleTypeOpticalPin.direction"

    DIRECTION_IN = "in"
    DIRECTION_OUT = "out"
    DIRECTION_BIDI = "bidi"

    CHOICES = [
        (DIRECTION_IN, "In"),
        (DIRECTION_OUT, "Out"),
        (DIRECTION_BIDI, "Both ways"),
    ]


class OduBlockKindChoices(ChoiceSet):
    """What an ODU block does with the client signals: fixed positions in a line, or cross-connects."""

    key = "OduBlock.kind"

    KIND_MUX = "mux"
    KIND_SWITCH = "switch"

    CHOICES = [
        (KIND_MUX, "ODU mux (fixed)"),
        (KIND_SWITCH, "ODU switch"),
    ]


class SignalChoices(ChoiceSet):
    """The signal a transceiver mode sends and receives (see `g709.py`)."""

    key = "TransceiverMode.signal"

    CHOICES = [
        (
            "Ethernet",
            (
                ("1ge", "1GE"),
                ("10ge", "10GE"),
                ("25ge", "25GE"),
                ("40ge", "40GE"),
                ("100ge", "100GE"),
                ("200ge", "200GE"),
                ("400ge", "400GE"),
                ("800ge", "800GE"),
                ("1600ge", "1.6TE"),
            ),
        ),
        (
            "OTN",
            (
                ("otu2", "OTU2 (10G)"),
                ("otu2e", "OTU2e (10G)"),
                ("otu4", "OTU4 (100G)"),
                *((f"otuc{n}", f"OTUC{n} ({n * 100}G)") for n in range(1, 17)),
            ),
        ),
    ]


_ETHERNET_TYPE = re.compile(r"^(1000|\d+(?:\.\d+)?[gt])base-")


def signal_of_type(port):
    """
    The Ethernet signal NetBox's type of an interface (or interface template) names, for example
    100ge for 100GBASE-LR4 or QSFP28; None when it names none. Nobody has to say it twice: a grey
    port needs nothing else. A management port is no client, and an interface with channels is split
    in ways its type does not tell.
    """
    if port.mgmt_only or (port.channels or 1) > 1:
        return None
    found = _ETHERNET_TYPE.match(port.type or "")
    if found is None:
        return None
    signal = {"1000": "1ge", "1.6t": "1600ge"}.get(found[1], f"{found[1]}e")
    return signal if signal in dict(unpack_grouped_choices(SignalChoices.CHOICES)) else None
