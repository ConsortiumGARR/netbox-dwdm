"""
Hardware description of optical equipment.

A hardware model (a NetBox DeviceType or ModuleType) is described, for its optics, as a small graph:

* OpticalBlock: a functional stage, such as an amplifier, a mux or a WSS.
* DeviceOrModuleTypeOpticalPin: one end point of a block, or of the hardware type itself.
* InternalOpticalLink: a fixed connection between two pins of the same hardware type.

and, for its digital layer, on NetBox's own interfaces and module bays (docs/design/digital-layer.md):

* Transceiver: where a signal becomes light, an interface; TransceiverMode: one of its modes.
* OduBlock: an ODU mux or an ODU switch, with interfaces and module bays as its ports.

Everything here describes the hardware *model*, never an installed unit. The units are
joined by what NetBox already records: a cable between two front ports joins the pins on
those ports, and a card installed in a module bay joins its bay-connector pins to the pins
the chassis has on that bay. Backplanes are therefore described once, on the chassis type.

Cross-connects are the exception: they are configuration set on installed units, an optical one
on the pins a unit's type describes, a digital one between two installed interfaces of an ODU switch.

Rules about a single row are database constraints, so they hold for every way of writing
data. Rules that need other rows (the block a pin belongs to, the other pins of a block)
are checked in `clean()`.
"""

import re
from urllib.parse import urlencode

import yaml
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import ArrayField, IntegerRangeField, RangeOperators
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import IntegrityError, connections, models, router, transaction
from django.db.models import F, Q
from django.urls import reverse
from netbox.models import NetBoxModel
from utilities.choices import unpack_grouped_choices
from utilities.fields import NaturalOrderingField
from utilities.ordering import naturalize
from utilities.querysets import RestrictedQuerySet

from . import g709
from .choices import (
    BlockTypeChoices,
    DirectionChoices,
    GridChoices,
    OduBlockKindChoices,
    SignalChoices,
    signal_of_type,
)
from .units import thz_number

IN = DirectionChoices.DIRECTION_IN
OUT = DirectionChoices.DIRECTION_OUT
BIDI = DirectionChoices.DIRECTION_BIDI


def _yaml_document(obj, **fields):
    """
    One YAML document for the list view's export, in the shape of the object's import form, so
    an export can be imported again. `obj` names its hardware type the way the import form does.
    Empty values are left out.
    """
    if obj.device_type:
        hardware_type = {"device_type": obj.device_type.model}
    else:
        hardware_type = {"module_type": obj.module_type.model}
    data = {**hardware_type, **fields, "tags": [tag.slug for tag in obj.tags.all()]}
    return yaml.dump({k: v for k, v in data.items() if v not in (None, "", [])}, sort_keys=False, allow_unicode=True)


class HardwareTypeModel(NetBoxModel):
    """Something that belongs to exactly one hardware type: a device type or a module type."""

    device_type = models.ForeignKey(
        to="dcim.DeviceType",
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
    module_type = models.ForeignKey(
        to="dcim.ModuleType",
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(device_type__isnull=False, module_type__isnull=True)
                    | Q(device_type__isnull=True, module_type__isnull=False)
                ),
                name="%(app_label)s_%(class)s_one_hardware_type",
                violation_error_message="Choose either a device type or a module type.",
            ),
        ]

    @property
    def hardware_type(self):
        """The device type or module type this belongs to."""
        return self.device_type or self.module_type

    def _require_same_hardware_type(self, obj, field):
        """Raise a validation error on `field` unless `obj` belongs to the same hardware type."""
        if obj is None:
            return
        if (obj.device_type_id, obj.module_type_id) != (self.device_type_id, self.module_type_id):
            raise ValidationError({field: f"{obj} belongs to a different hardware type."})


class OpticalBlock(HardwareTypeModel):
    """A functional stage inside a hardware type. `block_type` says what it does to the signal."""

    name = models.CharField(max_length=64)
    _name = NaturalOrderingField(target_field="name", naturalize_function=naturalize, max_length=100, blank=True)
    block_type = models.CharField(max_length=20, choices=BlockTypeChoices)
    grid = models.CharField(
        max_length=10,
        choices=GridChoices,
        blank=True,
        help_text="Only a WSS has a grid: it is where a passband is set.",
    )
    description = models.CharField(max_length=200, blank=True)

    class Meta(HardwareTypeModel.Meta):
        ordering = ("device_type", "module_type", "_name")
        constraints = [
            *HardwareTypeModel.Meta.constraints,
            models.UniqueConstraint(
                fields=("device_type", "name"),
                name="%(app_label)s_%(class)s_unique_name_per_device_type",
                violation_error_message="This device type already has a block with this name.",
            ),
            models.UniqueConstraint(
                fields=("module_type", "name"),
                name="%(app_label)s_%(class)s_unique_name_per_module_type",
                violation_error_message="This module type already has a block with this name.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(block_type__in=BlockTypeChoices.WITH_GRID, grid__gt="")
                    | (~Q(block_type__in=BlockTypeChoices.WITH_GRID) & Q(grid=""))
                ),
                name="%(app_label)s_%(class)s_grid_only_where_configured",
                violation_error_message="A WSS needs a grid; other blocks have none.",
            ),
        ]

    def __str__(self):
        return self.name

    def to_yaml(self):
        return _yaml_document(
            self, name=self.name, block_type=self.block_type, grid=self.grid, description=self.description
        )

    @property
    def single_pin_directions(self):
        """
        The directions in which this block has one optical pin: both for a 1x1, `in` for a demux.
        A mux or demux with a common port takes any number of both.
        """
        if self.block_type in (BlockTypeChoices.TYPE_MUX, BlockTypeChoices.TYPE_DEMUX) and self.common_port:
            return set()
        return {
            direction
            for direction, types in ((IN, BlockTypeChoices.ONE_IN), (OUT, BlockTypeChoices.ONE_OUT))
            if self.block_type in types
        }

    @property
    def common_port(self):
        """The block's `bidi` pin (its common port), or None."""
        if not self.pk:
            return None
        return self.pins.filter(direction=BIDI).first()

    @property
    def takes_bidi_pin(self):
        """Whether the block may have a `bidi` pin, a common port."""
        return self.block_type in BlockTypeChoices.WITH_COMMON_PORT

    def one_pin_message(self, direction):
        """Why this block can't take a second optical pin in `direction`, written for people."""
        message = f"A {self.get_block_type_display()} block has one {direction} pin."
        if self.block_type not in (BlockTypeChoices.TYPE_DEMUX, BlockTypeChoices.TYPE_MUX):
            message += " Describe a tap as a splitter block, and a band split as a demux."
        return message

    def clean(self):
        super().clean()

        if self.pk:
            # Changing the type must not leave a BiDi pin the new type cannot have,
            if (common := self.common_port) and not self.takes_bidi_pin:
                raise ValidationError({
                    "block_type": f"A {self.get_block_type_display()} block can't keep the BiDi pin {common.name}."
                })
            # nor more pins on a side than the new type has.
            for direction in sorted(self.single_pin_directions):
                side = list(self.pins.filter(direction=direction))
                if len(side) > 1:
                    names = ", ".join(pin.name for pin in side)
                    raise ValidationError({"block_type": f"{self.one_pin_message(direction)} This one has {names}."})


def _at_most_one_surface():
    """A check that at most one of a pin's surfaces is set."""
    front, rear = Q(front_port_template__isnull=False), Q(rear_port_template__isnull=False)
    connector, interface = ~Q(connector=""), Q(interface_template__isnull=False)
    surfaces = (front, rear, connector, interface)
    condition = Q()
    for i, a in enumerate(surfaces):
        for b in surfaces[i + 1:]:
            condition &= ~(a & b)
    return condition


class DeviceOrModuleTypeOpticalPin(HardwareTypeModel):
    """
    One end point of a block, or of the hardware type itself: one fibre end.

    Most pins are one-way: light enters a block through an `in` pin and leaves it through an `out`
    pin. A pin without a block is an end point of the hardware type, so there `in` means light
    enters the type from outside. A `bidi` pin is a single fibre carrying light both ways: the
    common port of a circulator, diplexer or bidirectional mux.

    A pin can surface in one place, where it meets other hardware:

    * on the faceplate, at a position of a front port, met by a cable;
    * at a position of a rear port, met by a cable or, through NetBox's port mappings, by the
      front ports it is mapped to;
    * on a bay connector, met by the card installed in the bay. A card's pin gives the
      connector name only; the chassis's pin also gives the module bay it faces;
    * on an interface: the fibre between the type's optics and the transceiver on that interface,
      or what NetBox cables to the interface.
    """

    optical_block = models.ForeignKey(
        to=OpticalBlock,
        on_delete=models.CASCADE,
        related_name="pins",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=64)
    _name = NaturalOrderingField(target_field="name", naturalize_function=naturalize, max_length=100, blank=True)
    direction = models.CharField(max_length=10, choices=DirectionChoices)
    passband_start = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="MHz. The fixed passband of a filter, mux port or amplifier.",
    )
    passband_end = models.PositiveIntegerField(null=True, blank=True, help_text="MHz, not included.")
    insertion_loss_db = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Loss between the core of the block and this pin, in dB.",
    )

    # Where the pin surfaces
    front_port_template = models.ForeignKey(
        to="dcim.FrontPortTemplate",
        on_delete=models.CASCADE,
        related_name="deviceormoduletypeopticalpins",
        null=True,
        blank=True,
    )
    rear_port_template = models.ForeignKey(
        to="dcim.RearPortTemplate",
        on_delete=models.CASCADE,
        related_name="deviceormoduletypeopticalpins",
        null=True,
        blank=True,
    )
    port_position = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "Position on the front or rear port: one lane. It holds an in pin and an out pin (a duplex "
            "connector's Tx/Rx pair), or one BiDi pin (a single fibre)."
        ),
    )
    module_bay_template = models.ForeignKey(
        to="dcim.ModuleBayTemplate",
        on_delete=models.CASCADE,
        related_name="deviceormoduletypeopticalpins",
        null=True,
        blank=True,
        help_text="On a chassis: the module bay whose connector this pin faces.",
    )
    connector = models.CharField(
        max_length=64,
        blank=True,
        help_text="Name of the bay connector the pin surfaces on, for example BP1.",
    )
    interface_template = models.ForeignKey(
        to="dcim.InterfaceTemplate",
        on_delete=models.CASCADE,
        related_name="deviceormoduletypeopticalpins",
        null=True,
        blank=True,
        help_text=(
            "The interface the pin surfaces on: the fibre between the type's optics and the transceiver on it."
        ),
    )

    description = models.CharField(max_length=200, blank=True)

    class Meta(HardwareTypeModel.Meta):
        # Order on the natural-sort columns: ordering by `optical_block` would follow the block's
        # own ordering back to the hardware types, which Django rejects as a loop.
        ordering = ("device_type", "module_type", "optical_block___name", "_name")
        constraints = [
            *HardwareTypeModel.Meta.constraints,
            # Names are unique per block, and among the pins without a block.
            models.UniqueConstraint(
                fields=("device_type", "optical_block", "name"),
                condition=Q(device_type__isnull=False),
                nulls_distinct=False,
                name="%(app_label)s_%(class)s_unique_name_per_device_type_block",
                violation_error_message="This block already has a pin with this name.",
            ),
            models.UniqueConstraint(
                fields=("module_type", "optical_block", "name"),
                condition=Q(module_type__isnull=False),
                nulls_distinct=False,
                name="%(app_label)s_%(class)s_unique_name_per_module_type_block",
                violation_error_message="This block already has a pin with this name.",
            ),
            # One in pin and one out pin per front or rear port position.
            models.UniqueConstraint(
                fields=("front_port_template", "port_position", "direction"),
                name="%(app_label)s_%(class)s_unique_front_port_lane",
                violation_error_message="Another pin already uses this front port position in this direction.",
            ),
            models.UniqueConstraint(
                fields=("rear_port_template", "port_position", "direction"),
                name="%(app_label)s_%(class)s_unique_rear_port_lane",
                violation_error_message="Another pin already uses this rear port position in this direction.",
            ),
            # The same for a bay connector.
            models.UniqueConstraint(
                fields=("device_type", "module_bay_template", "connector", "direction"),
                condition=Q(device_type__isnull=False) & ~Q(connector=""),
                nulls_distinct=False,
                name="%(app_label)s_%(class)s_unique_device_type_connector_lane",
                violation_error_message="Another pin already uses this connector in this direction.",
            ),
            models.UniqueConstraint(
                fields=("module_type", "module_bay_template", "connector", "direction"),
                condition=Q(module_type__isnull=False) & ~Q(connector=""),
                nulls_distinct=False,
                name="%(app_label)s_%(class)s_unique_module_type_connector_lane",
                violation_error_message="Another pin already uses this connector in this direction.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(passband_start__isnull=True, passband_end__isnull=True)
                    | Q(passband_start__lt=F("passband_end"))
                ),
                name="%(app_label)s_%(class)s_passband_start_before_end",
                violation_error_message="Give both ends of the passband, with the start below the end.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(front_port_template__isnull=True, rear_port_template__isnull=True, port_position__isnull=True)
                    | Q(front_port_template__isnull=False, port_position__isnull=False)
                    | Q(rear_port_template__isnull=False, port_position__isnull=False)
                ),
                name="%(app_label)s_%(class)s_port_with_position",
                violation_error_message="A front or rear port and its position go together.",
            ),
            models.CheckConstraint(
                condition=_at_most_one_surface(),
                name="%(app_label)s_%(class)s_one_surface",
                violation_error_message=(
                    "A pin surfaces in one place: a front port, a rear port, a bay connector or an interface."
                ),
            ),
            # An interface has one Rx and one Tx, or one BiDi pin.
            models.UniqueConstraint(
                fields=("interface_template", "direction"),
                name="%(app_label)s_%(class)s_one_lane_per_interface",
                violation_error_message="Another pin already surfaces on this interface in this direction.",
            ),
            models.CheckConstraint(
                condition=Q(module_bay_template__isnull=True) | ~Q(connector=""),
                name="%(app_label)s_%(class)s_module_bay_needs_connector",
                violation_error_message="Name the connector of the module bay.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(optical_block__isnull=False)
                    | Q(front_port_template__isnull=False)
                    | Q(rear_port_template__isnull=False)
                    | Q(interface_template__isnull=False)
                    | ~Q(connector="")
                ),
                name="%(app_label)s_%(class)s_has_block_or_surface",
                violation_error_message=(
                    "A pin belongs to a block, or surfaces on a port, an interface or a bay connector."
                ),
            ),
        ]

    def __str__(self):
        # The block can be missing even with an id set: GraphQL leaves out blocks the user may not view.
        block = self.optical_block if self.optical_block_id else None
        return f"{block.name}.{self.name}" if block else self.name

    def to_yaml(self):
        return _yaml_document(
            self,
            optical_block=self.optical_block.name if self.optical_block else None,
            name=self.name,
            direction=self.direction,
            passband_start=thz_number(self.passband_start),
            passband_end=thz_number(self.passband_end),
            insertion_loss_db=float(self.insertion_loss_db) if self.insertion_loss_db is not None else None,
            front_port_template=self.front_port_template.name if self.front_port_template else None,
            rear_port_template=self.rear_port_template.name if self.rear_port_template else None,
            port_position=self.port_position,
            module_bay_template=self.module_bay_template.name if self.module_bay_template else None,
            connector=self.connector,
            interface_template=self.interface_template.name if self.interface_template else None,
            description=self.description,
        )

    @property
    def surface_field(self):
        """The field naming where this pin surfaces, or None."""
        for field in ("front_port_template", "rear_port_template", "interface_template"):
            if getattr(self, f"{field}_id"):
                return field
        return "connector" if self.connector else None

    @property
    def sends_into_links(self):
        """
        Whether light from this pin flows into the internal links it starts. A BiDi pin's
        link carries light both ways.
        """
        if self.direction == BIDI:
            return True
        if self.optical_block_id:
            return self.direction == OUT  # light leaves the block
        return self.direction == IN  # light enters the hardware type

    def clean(self):
        super().clean()

        self._require_same_hardware_type(self.optical_block, "optical_block")
        self._require_same_hardware_type(self.front_port_template, "front_port_template")
        self._require_same_hardware_type(self.rear_port_template, "rear_port_template")
        self._require_same_hardware_type(self.module_bay_template, "module_bay_template")
        self._require_same_hardware_type(self.interface_template, "interface_template")

        block = self.optical_block
        port = self.front_port_template or self.rear_port_template
        if port and self.port_position and self.port_position > port.positions:
            raise ValidationError({"port_position": f"{port} has {port.positions} position(s)."})

        if block and self.direction in block.single_pin_directions:
            other = block.pins.filter(direction=self.direction).exclude(pk=self.pk).first()
            if other:
                raise ValidationError({
                    "direction": f"{block.one_pin_message(self.direction)} {block} already has {other.name}."
                })

        self._check_lane()
        if block:
            self._check_bidi_in_block(block)

        # A type's pin is put on every installed unit of the type at once: each needs the component
        # it surfaces on (or the bay it faces), named as the template resolves.
        if (field := self.surface_field or ("module_bay_template" if self.module_bay_template_id else None)):
            from .installed import missing_components, placement_changed

            if placement_changed(self) and (units := missing_components(self)):
                names = ", ".join(str(unit) for unit in units[:10]) + (" …" if len(units) > 10 else "")
                raise ValidationError({
                    field: f"Installed units of this type have no component named as this template resolves "
                    f"(renamed or removed): {names}."
                })

        # One fibre end meets one other: a block's optical pin is reached by a link or where it
        # surfaces, never both.
        if block and self.pk and (field := self.surface_field):
            if self.links_from.exists() or self.links_to.exists():
                raise ValidationError({
                    field: "This pin has an internal link: a block's optical pin has a link or surfaces, not both."
                })

    def lane_mates(self):
        """The other pins on the same port position, interface or bay connector."""
        if self.front_port_template_id:
            where = Q(front_port_template=self.front_port_template_id, port_position=self.port_position)
        elif self.rear_port_template_id:
            where = Q(rear_port_template=self.rear_port_template_id, port_position=self.port_position)
        elif self.interface_template_id:
            where = Q(interface_template=self.interface_template_id)
        elif self.connector:
            where = Q(
                device_type=self.device_type_id, module_type=self.module_type_id,
                module_bay_template=self.module_bay_template_id, connector=self.connector,
            )
        else:
            return DeviceOrModuleTypeOpticalPin.objects.none()
        return DeviceOrModuleTypeOpticalPin.objects.filter(where).exclude(pk=self.pk)

    def _check_lane(self):
        """A lane holds an in pin and an out pin (a duplex pair), or one BiDi pin (a single fibre)."""
        field = self.surface_field
        if not field:
            return
        mates = self.lane_mates()
        if self.direction == BIDI and (other := mates.first()):
            raise ValidationError({
                "direction": f"A BiDi pin is the whole fibre of its lane, which already has {other}."
            })
        if self.direction != BIDI and (other := mates.filter(direction=BIDI).first()):
            raise ValidationError({"direction": f"This lane is a single fibre: {other} is on it, both ways."})

    def _check_bidi_in_block(self, block):
        """Where a block may have a BiDi pin, and how many."""
        if block.block_type == BlockTypeChoices.TYPE_CIRCULATOR and (self.passband_start or self.passband_end):
            raise ValidationError({"passband_start": "A circulator does not filter: its pins have no passband."})
        others = block.pins.exclude(pk=self.pk)
        if self.direction == BIDI:
            if not block.takes_bidi_pin:
                raise ValidationError({
                    "direction": f"A {block.get_block_type_display()} block has no BiDi pin: only a passive "
                    "block's common port (circulator, mux, demux, splitter, combiner) is both ways."
                })
            if other := others.filter(direction=BIDI).first():
                raise ValidationError({"direction": f"{block} already has its BiDi pin, {other.name}."})


class InternalOpticalLink(NetBoxModel):
    """
    A fixed connection between two pins of the same hardware type: a fibre or a waveguide.

    Light flows from the source to the target. The source is where light leaves a block (its out
    pin) or enters the hardware type (an in pin without a block); the target is where light enters
    a block or leaves the hardware type. A pin is one fibre end, so it has at most one link. A link
    between two BiDi pins carries light both ways, so its source and target are just the two ends.
    """

    source_pin = models.ForeignKey(to=DeviceOrModuleTypeOpticalPin, on_delete=models.CASCADE, related_name="links_from")
    target_pin = models.ForeignKey(to=DeviceOrModuleTypeOpticalPin, on_delete=models.CASCADE, related_name="links_to")
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("source_pin__optical_block___name", "source_pin___name")
        constraints = [
            models.UniqueConstraint(
                fields=("source_pin",),
                name="%(app_label)s_%(class)s_one_link_from_a_pin",
                violation_error_message="This source pin already has a link.",
            ),
            models.UniqueConstraint(
                fields=("target_pin",),
                name="%(app_label)s_%(class)s_one_link_to_a_pin",
                violation_error_message="This target pin already has a link.",
            ),
            models.CheckConstraint(
                condition=~Q(source_pin=F("target_pin")),
                name="%(app_label)s_%(class)s_two_different_pins",
                violation_error_message="A link joins two different pins.",
            ),
        ]

    def __str__(self):
        return f"{self.source_pin} → {self.target_pin}"

    def to_yaml(self):
        source, target = self.source_pin, self.target_pin
        return _yaml_document(
            self,
            source_block=source.optical_block.name if source.optical_block else None,
            source_pin=source.name,
            target_block=target.optical_block.name if target.optical_block else None,
            target_pin=target.name,
            description=self.description,
        )

    @property
    def hardware_type(self):
        return self.source_pin.hardware_type

    @property
    def device_type(self):
        return self.source_pin.device_type

    @property
    def module_type(self):
        return self.source_pin.module_type

    def clean(self):
        super().clean()
        source, target = self.source_pin, self.target_pin
        if source is None or target is None or source == target:
            return  # required fields and the constraint above report these

        if (source.device_type_id, source.module_type_id) != (target.device_type_id, target.module_type_id):
            raise ValidationError({"target_pin": "Both pins must belong to the same hardware type."})
        if (source.direction == BIDI) != (target.direction == BIDI):
            field = "target_pin" if source.direction == BIDI else "source_pin"
            raise ValidationError({field: "A BiDi pin is a single fibre: it links to another BiDi pin."})

        for field, pin in (("source_pin", source), ("target_pin", target)):
            if pin.optical_block_id and pin.surface_field:
                raise ValidationError({
                    field: f"{pin} surfaces on its hardware type: a block's pin has a link or surfaces, not both."
                })

        if source.direction != BIDI:
            if not source.sends_into_links:
                raise ValidationError({
                    "source_pin": "Light does not leave through this pin: use a block's out pin, "
                    "or an in pin of the hardware type itself."
                })
            if target.sends_into_links:
                raise ValidationError({
                    "target_pin": "Light does not arrive through this pin: use a block's in pin, "
                    "or an out pin of the hardware type itself."
                })
        else:
            # A BiDi pin has one link, whichever end of it the pin is.
            others = InternalOpticalLink.objects.exclude(pk=self.pk)
            for field, pin in (("source_pin", source), ("target_pin", target)):
                if others.filter(Q(source_pin=pin) | Q(target_pin=pin)).exists():
                    raise ValidationError({field: f"{pin} already has a link."})


#
# The digital layer (docs/design/digital-layer.md): where a signal becomes light, and where the
# client signals go inside a transponder. Described on NetBox's own templates, interfaces and module
# bays, with no blocks and no pins: the digital layer has no fibres to follow.
#


def _type_label(template):
    """The device type or module type of a NetBox component template."""
    return template.device_type or template.module_type


class Transceiver(NetBoxModel):
    """
    Where a digital signal becomes light: an interface of a device type or module type. A pluggable
    is a module type whose interface (`{module}`) has a transceiver; a built-in line or client port is
    an interface of its type with one. Its modes say what it sends (the modem: signal and carrier
    width), its grid and tuning range where (the laser).

    Its light is the interface's: what NetBox cables to the interface (an add/drop port, a patch
    panel, a router port), or the type's optical pins on the interface, when the type has optics
    between the transceiver and its faceplate.
    """

    interface_template = models.OneToOneField(
        to="dcim.InterfaceTemplate",
        on_delete=models.CASCADE,
        related_name="transceiver",
        help_text="The interface the transceiver is: `{module}` on a pluggable.",
    )
    grid = models.CharField(
        max_length=10,
        choices=GridChoices,
        blank=True,
        help_text="The frequencies the laser takes. Empty on a grey transceiver.",
    )
    tuning_range_start = models.PositiveIntegerField(
        null=True, blank=True, help_text="MHz. The lowest frequency the laser tunes to."
    )
    tuning_range_end = models.PositiveIntegerField(null=True, blank=True, help_text="MHz, not included.")
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("interface_template__device_type", "interface_template__module_type", "interface_template___name")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(tuning_range_start__isnull=True, tuning_range_end__isnull=True)
                    | Q(tuning_range_start__lt=F("tuning_range_end"))
                ),
                name="%(app_label)s_%(class)s_tuning_range_start_before_end",
                violation_error_message="Give both ends of the tuning range, with the start below the end.",
            ),
            models.CheckConstraint(
                condition=Q(tuning_range_start__isnull=True) | ~Q(grid=""),
                name="%(app_label)s_%(class)s_tuning_range_on_a_grid",
                violation_error_message="A laser that tunes has a grid.",
            ),
        ]

    def __str__(self):
        if not self.interface_template_id:
            return "Transceiver"
        template = self.interface_template
        name = template.name
        return str(_type_label(template)) if name == "{module}" else f"{_type_label(template)} {name}"

    @property
    def device_type(self):
        return self.interface_template.device_type if self.interface_template_id else None

    @property
    def module_type(self):
        return self.interface_template.module_type if self.interface_template_id else None

    @property
    def hardware_type(self):
        return self.device_type or self.module_type

    @property
    def tuning_range(self):
        if self.tuning_range_start is None:
            return None
        return self.tuning_range_start, self.tuning_range_end

    def to_yaml(self):
        template = self.interface_template
        hardware_type = {"device_type": template.device_type.model} if template.device_type else {
            "module_type": template.module_type.model}
        data = {
            **hardware_type,
            "interface_template": template.name,
            "grid": self.grid,
            "tuning_range_start": thz_number(self.tuning_range_start),
            "tuning_range_end": thz_number(self.tuning_range_end),
            "description": self.description,
            "tags": [tag.slug for tag in self.tags.all()],
        }
        return yaml.dump({k: v for k, v in data.items() if v not in (None, "", [])}, sort_keys=False,
                         allow_unicode=True)


class OduBlock(HardwareTypeModel):
    """
    Where client signals go inside a transponder: an ODU mux puts each client in fixed tributary
    slots of its line, an ODU switch wherever its digital cross-connects say.

    Its ports are the type's interfaces (built-in ports) and its module bays (the cages: the
    transceivers of what is installed there). A mux has one line port and its client
    ports, which take the line's tributary slots in the natural order of their names, as many as
    G.709 says the client signal takes in the line's mode (nothing about slots is stored). A switch
    has its ports.
    """

    name = models.CharField(max_length=64)
    _name = NaturalOrderingField(target_field="name", naturalize_function=naturalize, max_length=100, blank=True)
    kind = models.CharField(max_length=10, choices=OduBlockKindChoices)
    line_interface_template = models.ForeignKey(
        to="dcim.InterfaceTemplate",
        on_delete=models.CASCADE,
        related_name="+",
        null=True,
        blank=True,
        verbose_name="line interface",
        help_text="A mux's line: a built-in line transceiver's interface…",
    )
    line_module_bay_template = models.ForeignKey(
        to="dcim.ModuleBayTemplate",
        on_delete=models.CASCADE,
        related_name="+",
        null=True,
        blank=True,
        verbose_name="line module bay",
        help_text="… or the cage of a line pluggable.",
    )
    client_signal = models.CharField(
        max_length=10,
        choices=SignalChoices,
        blank=True,
        help_text="What each client of a mux carries, for example 100GE. Empty: what its client interfaces carry.",
    )
    interface_templates = models.ManyToManyField(
        to="dcim.InterfaceTemplate",
        related_name="odu_blocks",
        blank=True,
        verbose_name="interfaces",
        help_text="A mux's clients, or a switch's ports: built-in interfaces.",
    )
    module_bay_templates = models.ManyToManyField(
        to="dcim.ModuleBayTemplate",
        related_name="odu_blocks",
        blank=True,
        verbose_name="module bays",
        help_text="A mux's clients, or a switch's ports: cages, for the pluggables installed in them.",
    )
    description = models.CharField(max_length=200, blank=True)

    class Meta(HardwareTypeModel.Meta):
        ordering = ("device_type", "module_type", "_name")
        verbose_name = "ODU block"
        constraints = [
            *HardwareTypeModel.Meta.constraints,
            models.UniqueConstraint(
                fields=("device_type", "name"),
                name="%(app_label)s_%(class)s_unique_name_per_device_type",
                violation_error_message="This device type already has an ODU block with this name.",
            ),
            models.UniqueConstraint(
                fields=("module_type", "name"),
                name="%(app_label)s_%(class)s_unique_name_per_module_type",
                violation_error_message="This module type already has an ODU block with this name.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(kind=OduBlockKindChoices.KIND_MUX) & ~Q(client_signal="") & (
                        Q(line_interface_template__isnull=False, line_module_bay_template__isnull=True)
                        | Q(line_interface_template__isnull=True, line_module_bay_template__isnull=False)
                    )
                    | Q(kind=OduBlockKindChoices.KIND_SWITCH, client_signal="", line_interface_template__isnull=True,
                        line_module_bay_template__isnull=True)
                ),
                name="%(app_label)s_%(class)s_mux_has_a_line_and_a_client_signal",
                violation_error_message=(
                    "A mux has one line (an interface or a module bay) and a client signal; a switch has neither."
                ),
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_mux(self):
        return self.kind == OduBlockKindChoices.KIND_MUX

    @property
    def line(self):
        """A mux's line port: an interface template or a module bay template; None on a switch."""
        return self.line_interface_template or self.line_module_bay_template

    def ports(self):
        """A mux's clients, or a switch's ports, in the natural order of their names."""
        if not self.pk:
            return []
        found = [*self.interface_templates.all(), *self.module_bay_templates.all()]
        return sorted(found, key=lambda t: _natural_key(t.name))

    def to_yaml(self):
        return _yaml_document(
            self,
            name=self.name,
            kind=self.kind,
            line_interface_template=self.line_interface_template.name if self.line_interface_template else None,
            line_module_bay_template=self.line_module_bay_template.name if self.line_module_bay_template else None,
            client_signal=self.client_signal,
            interface_templates=",".join(t.name for t in self.interface_templates.all()),
            module_bay_templates=",".join(t.name for t in self.module_bay_templates.all()),
            description=self.description,
        )

    @staticmethod
    def client_signal_of(interfaces):
        """
        The one signal a mux's client interfaces (templates) have: their transceivers' grey modes, or
        what NetBox's types name; "" when they have none in common, or several. It fills in a client
        signal left empty.
        """
        shared = None
        for template in interfaces:
            modes = TransceiverMode.objects.filter(transceiver__interface_template=template, carrier_width=None)
            signals = {m.signal for m in modes} or ({signal_of_type(template)} - {None})
            shared = signals if shared is None else shared & signals
        return shared.pop() if shared and len(shared) == 1 else ""

    def check_ports(self, interfaces, bays):
        """
        The rules about a block's ports, which need its many-to-many fields (the forms and the REST
        API call it with what they are about to save). Raises ValidationError.
        """
        hardware = (self.device_type_id, self.module_type_id)
        line = self.line
        for field, template in (("line_interface_template", self.line_interface_template),
                                ("line_module_bay_template", self.line_module_bay_template)):
            if template is not None and (template.device_type_id, template.module_type_id) != hardware:
                raise ValidationError({field: f"{template} belongs to a different hardware type."})
        for field, templates in (("interface_templates", interfaces), ("module_bay_templates", bays)):
            for template in templates:
                if (template.device_type_id, template.module_type_id) != hardware:
                    raise ValidationError({field: f"{template} belongs to a different hardware type."})
                if template == line:
                    raise ValidationError({field: f"{template} is the line: a mux's clients are its other ports."})
        def described(template):
            return Transceiver.objects.filter(interface_template=template).exists()

        if self.line_interface_template is not None and not described(self.line_interface_template):
            raise ValidationError({
                "line_interface_template": f"{self.line_interface_template.name} has no transceiver: describe it first."
            })
        for template in () if self.is_mux else interfaces:  # a mux says what its clients carry
            if signal_of_type(template) is None and not described(template):
                raise ValidationError({"interface_templates": (
                    f"{template.name} has no transceiver, and its type in NetBox ({template.get_type_display()}) names no "
                    "signal: give it the type of its optic, 400GBASE-SR4 for example, or describe a transceiver."
                )})
        count = len(interfaces) + len(bays)
        if self.is_mux and count < 1:
            raise ValidationError({"module_bay_templates": "A mux has at least one client."})
        if not self.is_mux and count < 2:
            raise ValidationError({"module_bay_templates": "A switch has at least two ports."})
        if self.is_mux and (not self.client_signal or self.client_signal.startswith("otuc")):
            raise ValidationError({"client_signal": "G.709 multiplexes no ODU of this signal into a line."})
        # A port is in one block of its type at most.
        others = OduBlock.objects.filter(device_type_id=self.device_type_id, module_type_id=self.module_type_id)
        if self.pk:
            others = others.exclude(pk=self.pk)
        taken_interfaces, taken_bays = set(), set()
        for other in others.prefetch_related("interface_templates", "module_bay_templates"):
            taken_interfaces |= {other.line_interface_template_id, *(t.pk for t in other.interface_templates.all())}
            taken_bays |= {other.line_module_bay_template_id, *(t.pk for t in other.module_bay_templates.all())}
        for field, template, taken in (
            ("line_interface_template", self.line_interface_template, taken_interfaces),
            ("line_module_bay_template", self.line_module_bay_template, taken_bays),
            *(("interface_templates", t, taken_interfaces) for t in interfaces),
            *(("module_bay_templates", t, taken_bays) for t in bays),
        ):
            if template is not None and template.pk in taken:
                raise ValidationError({field: f"{template.name} is a port of another ODU block of this type."})


def _natural_key(name):
    """A name's natural sort key: numbers by value, so "C2" comes before "C10"."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower()) for part in re.split(r"(\d+)", name or "")]


class TransceiverMode(NetBoxModel):
    """An operating mode of a transceiver, as named by the vendor: the signal it sends, and its carrier."""

    transceiver = models.ForeignKey(to=Transceiver, on_delete=models.CASCADE, related_name="modes")
    name = models.CharField(max_length=64, help_text="The vendor's name for the mode.")
    signal = models.CharField(
        max_length=10, choices=SignalChoices, help_text="What the transceiver sends and receives: 100GE, OTUC2…"
    )
    carrier_width = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="MHz of spectrum the carrier takes. Coherent line modes only.",
    )
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("transceiver", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("transceiver", "name"),
                name="%(app_label)s_%(class)s_unique_name_per_transceiver",
                violation_error_message="This transceiver already has a mode with this name.",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def device_type(self):
        return self.transceiver.device_type

    @property
    def module_type(self):
        return self.transceiver.module_type

    def to_yaml(self):
        template = self.transceiver.interface_template
        hardware_type = {"device_type": template.device_type.model} if template.device_type else {
            "module_type": template.module_type.model}
        data = {
            **hardware_type,
            "interface_template": template.name,
            "name": self.name,
            "signal": self.signal,
            "carrier_width": self.carrier_width,
            "description": self.description,
            "tags": [tag.slug for tag in self.tags.all()],
        }
        return yaml.dump({k: v for k, v in data.items() if v not in (None, "", [])}, sort_keys=False,
                         allow_unicode=True)

    @property
    def signal_summary(self):
        """What G.709 says about the signal, for example 'carries ODUC2: 200G, 160 tributary slots of 1.25G, in fours'."""
        return g709.describe(self.signal)


PIN_SIDES = ("left", "right", "top", "bottom")


def _is_coordinate(value):
    """Whether `value` is a number from 0 to 100000."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100_000


def _is_point(value):
    """Whether `value` is [x, y], two numbers from 0 to 100000."""
    return isinstance(value, list) and len(value) == 2 and all(_is_coordinate(v) for v in value)


class OpticalLayout(HardwareTypeModel):
    """
    Where the Optical Internals diagram of a hardware type puts its blocks and ports, as people
    arranged them and saved, so everyone sees the same drawing. Only presentation: what is not
    placed here is laid out automatically, and nothing else is read from it.

    `positions` maps a drawn item to where it is:

    * `block:<id>`: the top-left corner of a block, inside the cell (the hardware type), as `[x, y]`;
    * `port:<model label>:<template id>` (`port:dcim.frontport:12`) and
      `connector:<bay template id or 0>:<name>`: the pad of a port or interface, or of a bay
      connector, on the cell's border, as `[side, start]`: the side (`left`, `right`, `top` or
      `bottom`) and where the pad starts along it (its top on the left and right, its left on
      the top and bottom);
    * `pin:<id>`: where a block's pin sits on the block's border, as `[side, fraction]`, the side
      being `left`, `right`, `top` or `bottom` and the fraction how far along it (0 to 1);
    * `line:link:<id>` and `line:port:<pin id>`: the waypoints a line passes through, as
      `[[x, y], ...]`, for an internal link or for the line from a block's pin to its port.
    """

    positions = models.JSONField(default=dict, blank=True)

    class Meta(HardwareTypeModel.Meta):
        ordering = ("device_type", "module_type")
        verbose_name = "optical layout"
        constraints = [
            *HardwareTypeModel.Meta.constraints,
            models.UniqueConstraint(
                fields=("device_type",),
                name="%(app_label)s_%(class)s_one_per_device_type",
                violation_error_message="This device type already has a layout.",
            ),
            models.UniqueConstraint(
                fields=("module_type",),
                name="%(app_label)s_%(class)s_one_per_module_type",
                violation_error_message="This module type already has a layout.",
            ),
        ]

    def __str__(self):
        return f"Layout of {self.hardware_type}"

    def get_absolute_url(self):
        """The layout has no page of its own: it is the drawing on the type's Optical Internals tab."""
        view = "dcim:devicetype_optical_internals" if self.device_type_id else "dcim:moduletype_optical_internals"
        return reverse(view, kwargs={"pk": self.device_type_id or self.module_type_id})

    def clean(self):
        super().clean()
        positions = self.positions
        if not isinstance(positions, dict):
            raise ValidationError({"positions": "Give an object of item → [x, y]."})
        for key, value in positions.items():
            kind = key.split(":")[0] if isinstance(key, str) else None
            if kind == "block":
                if not _is_point(value):
                    raise ValidationError({"positions": f"{key}: give [x, y], two numbers from 0 to 100000."})
            elif kind in ("port", "connector"):
                if not (isinstance(value, list) and len(value) == 2 and value[0] in PIN_SIDES and _is_coordinate(value[1])):
                    raise ValidationError(
                        {"positions": f"{key}: give [side, start], the side of the cell one of {PIN_SIDES}, the start from 0 to 100000."}
                    )
            elif kind == "pin":
                if not (
                    isinstance(value, list) and len(value) == 2 and value[0] in PIN_SIDES
                    and isinstance(value[1], (int, float)) and 0 <= value[1] <= 1
                ):
                    raise ValidationError({"positions": f"{key}: give [side, fraction], the side one of {PIN_SIDES}."})
            elif kind == "line":
                if not (isinstance(value, list) and len(value) <= 50 and all(_is_point(p) for p in value)):
                    raise ValidationError({"positions": f"{key}: give the waypoints as [[x, y], ...]."})
            else:
                raise ValidationError({"positions": f"{key!r} is not a block, port, connector, pin or line."})


UNIT_KEY = re.compile(r"^(device|module):[1-9][0-9]*$")
CABLE_KEY = re.compile(r"^cable:[1-9][0-9]*$")
ROTATIONS = (0, 90, 180, 270)


class SiteDiagramLayout(NetBoxModel):
    """
    A saved view of the site diagram, under a name: a scope (a site, a location, a rack or a
    virtual chassis), the filters, and how people arranged it, so anyone can pick it and see the
    same drawing. It applies when the page names it, whatever filters are then set on it, or shows
    exactly its scope and its filters. Only presentation: what is not placed here is laid out
    automatically, and nothing else is read from it.

    `filters` maps each filter given (`FILTERS`) to its values, as strings, sorted: as the page's
    URL gives them (`filters_of`).

    `positions` maps a unit (`device:<id>` or `module:<id>`) to `[x, y, rotation, mirrored]`:
    where its drawing's corner is (a device on the page; a module inside its parent's drawing),
    its rotation in degrees (0, 90, 180 or 270, clockwise) and whether it is mirrored left to
    right (before turning). It also maps a cable people moved (`cable:<id>`) to `[x, y]`, the
    point on the page its line passes through, its label there. `expanded` lists the units drawn open.
    """

    site = models.ForeignKey(to="dcim.Site", on_delete=models.CASCADE, related_name="+", null=True, blank=True)
    location = models.ForeignKey(to="dcim.Location", on_delete=models.CASCADE, related_name="+", null=True, blank=True)
    rack = models.ForeignKey(to="dcim.Rack", on_delete=models.CASCADE, related_name="+", null=True, blank=True)
    virtual_chassis = models.ForeignKey(
        to="dcim.VirtualChassis", on_delete=models.CASCADE, related_name="+", null=True, blank=True
    )
    name = models.CharField(max_length=100, unique=True)
    filters = models.JSONField(default=dict, blank=True)
    positions = models.JSONField(default=dict, blank=True)
    expanded = models.JSONField(default=list, blank=True)

    SCOPES = ("site", "location", "rack", "virtual_chassis")
    FILTERS = ("role", "manufacturer", "device_type", "module_type", "status", "tenant", "tag", "hide_empty_bays")

    class Meta:
        ordering = ("name",)
        verbose_name = "site diagram layout"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(site__isnull=False, location__isnull=True, rack__isnull=True, virtual_chassis__isnull=True)
                    | Q(site__isnull=True, location__isnull=False, rack__isnull=True, virtual_chassis__isnull=True)
                    | Q(site__isnull=True, location__isnull=True, rack__isnull=False, virtual_chassis__isnull=True)
                    | Q(site__isnull=True, location__isnull=True, rack__isnull=True, virtual_chassis__isnull=False)
                ),
                name="%(app_label)s_%(class)s_one_scope",
                violation_error_message="Choose one of a site, a location, a rack or a virtual chassis.",
            ),
            *(
                models.UniqueConstraint(
                    fields=(scope, "filters"),
                    name=f"%(app_label)s_%(class)s_{scope}_filters",
                    violation_error_message=f"This {scope.replace('_', ' ')} already has a view with these filters.",
                )
                for scope in ("site", "location", "rack", "virtual_chassis")
            ),
        ]

    @property
    def scope(self):
        """The site, location, rack or virtual chassis whose diagram this arranges."""
        return self.site or self.location or self.rack or self.virtual_chassis

    def __str__(self):
        return self.name

    @classmethod
    def filters_of(cls, params):
        """The filters a page's URL parameters give, as a view keeps them."""
        filters = {}
        for name in cls.FILTERS:
            values = sorted({str(v) for v in params.getlist(name) if v})
            if name == "hide_empty_bays":
                values = ["True"] if {"True", "true", "1"} & set(values) else []  # as the form takes them
            if values:
                filters[name] = values
        return filters

    def get_absolute_url(self):
        """The view has no page of its own: it is the site diagram that opens it, with its scope and filters."""
        name = next((s for s in self.SCOPES if getattr(self, f"{s}_id")), "site")
        query = urlencode([
            ("view", self.pk), (name, getattr(self, f"{name}_id")),
            *((k, v) for k, vs in self.filters.items() for v in vs),
        ])
        return f"{reverse('plugins:netbox_dwdm:site_diagram')}?{query}"

    def clean(self):
        super().clean()
        if not isinstance(self.positions, dict):
            raise ValidationError({"positions": "Give an object of unit → [x, y, rotation, mirrored]."})

        def coordinate(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and -100_000 <= v <= 100_000

        for key, value in self.positions.items():
            if isinstance(key, str) and CABLE_KEY.match(key):
                if not (isinstance(value, list) and len(value) == 2 and all(coordinate(v) for v in value)):
                    raise ValidationError({"positions": f"{key}: give [x, y], two numbers."})
                continue
            if not (isinstance(key, str) and UNIT_KEY.match(key)):
                raise ValidationError({"positions": f"{key!r} is not a unit (device:<id> or module:<id>) or a cable (cable:<id>)."})
            if not (
                isinstance(value, list) and len(value) == 4
                and all(coordinate(v) for v in value[:2])
                and value[2] in ROTATIONS and not isinstance(value[2], bool) and isinstance(value[3], bool)
            ):
                raise ValidationError(
                    {"positions": f"{key}: give [x, y, rotation, mirrored]: two numbers, one of {ROTATIONS}, true or false."}
                )
        if not (
            isinstance(self.expanded, list) and len(self.expanded) <= 1000
            and all(isinstance(k, str) and UNIT_KEY.match(k) for k in self.expanded)
        ):
            raise ValidationError({"expanded": "Give a list of units (device:<id> or module:<id>)."})
        if not (
            isinstance(self.filters, dict)
            and all(
                k in self.FILTERS and isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)
                for k, v in self.filters.items()
            )
            and self.filters.get("hide_empty_bays", ["True"]) == ["True"]
        ):
            raise ValidationError(
                {"filters": f"Give an object of filter → list of values; the filters are {', '.join(self.FILTERS)}."}
            )
        self.filters = {k: sorted(set(v)) for k, v in self.filters.items()}


#
# Configuration of installed units
#

# ITU-T G.694.1 flexible grid: a slot's centre is 193.1 THz + n × 6.25 GHz, its width m × 12.5 GHz.
FLEX_GRID_ANCHOR = 193_100_000  # MHz
FLEX_GRID_CENTRE_STEP = 6_250  # MHz
FLEX_GRID_WIDTH_STEP = 12_500  # MHz


def on_flex_grid(start, end):
    """Whether [start, end) MHz is a slot of the ITU-T G.694.1 flexible grid."""
    centre_twice = start + end - 2 * FLEX_GRID_ANCHOR
    return (end - start) % FLEX_GRID_WIDTH_STEP == 0 and centre_twice % (2 * FLEX_GRID_CENTRE_STEP) == 0


def _int4range(start, end):
    """The frequency range of a row as a Postgres int4range; unbounded when no frequencies are given."""
    return models.Func(F(start), F(end), function="int4range", output_field=IntegerRangeField())


class InstalledUnitModel(NetBoxModel):
    """
    Something configured on an installed unit: a device (for what its device type describes) or a
    module (for what its module type describes). The hardware itself is described on the types;
    this only records what is set on one unit, and never copies what the types or NetBox record.
    """

    device = models.ForeignKey(
        to="dcim.Device", on_delete=models.CASCADE, related_name="%(class)ss", null=True, blank=True
    )
    module = models.ForeignKey(
        to="dcim.Module", on_delete=models.CASCADE, related_name="%(class)ss", null=True, blank=True
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=Q(device__isnull=False, module__isnull=True) | Q(device__isnull=True, module__isnull=False),
                name="%(app_label)s_%(class)s_one_unit",
                violation_error_message="Choose either a device or a module.",
            ),
        ]

    @property
    def unit(self):
        """The device or module this is set on."""
        if self.device_id:
            return self.device
        return self.module if self.module_id else None

    @property
    def hardware_type(self):
        if self.device_id:
            return self.device.device_type
        return self.module.module_type if self.module_id else None

    def _check_pins(self, block_types):
        """Both pins belong to one block of the unit's type, of one of `block_types`."""
        source = self.source_pin if self.source_pin_id else None
        target = self.target_pin if self.target_pin_id else None
        unit_type = self.hardware_type
        if unit_type is None or source is None or target is None:
            return None
        for field, pin in (("source_pin", source), ("target_pin", target)):
            if pin.hardware_type != unit_type:
                raise ValidationError({field: f"{pin} is not a pin of {unit_type}."})
        block = source.optical_block
        if block is None or block.block_type not in block_types:
            names = " or ".join(_label(BlockTypeChoices, t) for t in block_types)
            raise ValidationError({"source_pin": f"A cross-connect is set on a pin of a {names} block."})
        if target.optical_block_id != block.pk:
            raise ValidationError({"target_pin": f"Both pins must belong to {block}."})
        return block


def _label(choices, value):
    """The label of a value of a (possibly grouped) NetBox choice set."""
    return dict(unpack_grouped_choices(choices.CHOICES)).get(value, value)


def _per_unit_exclusions(name, fields, message):
    """One exclusion constraint for devices and one for modules: the same rows on the same unit may not overlap."""
    return [
        ExclusionConstraint(
            name=f"%(app_label)s_%(class)s_{name}_{unit}",
            expressions=[(unit, RangeOperators.EQUAL), *fields],
            condition=Q(**{f"{unit}__isnull": False}),
            violation_error_message=message,
        )
        for unit in ("device", "module")
    ]


def _kept_by_the_database(to, **kwargs):
    """
    A foreign key the database keeps: Django does nothing on delete, and the constraint, with
    `ON DELETE CASCADE`, is written in SQL by the migration (docs/design/spectrum-claims.md §3:
    Django's own DB_CASCADE is refused by its check fields.E323 next to NetBox's models).
    """
    return models.ForeignKey(
        to=to, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, **kwargs
    )


class DeviceOrModuleOpticalPin(models.Model):
    """
    A pin of an installed device or module, or one fibre of a port position: the points of the
    installed hardware light can be at (docs/design/spectrum-claims.md §3.1).

    One row per pin of the unit's type, and per position of every front and rear port one row per
    direction (`in`, `out`), or one `bidi` row where a BiDi pin makes the position a single fibre.
    A pin of the type that surfaces on a port is that port's row. An interface has rows only for
    the pins of ours on it.

    Never written by people. The database keeps the rows (triggers in `sql/`), the plugin tells
    it which template each component came from when NetBox creates it (`signals.py`), and a
    check at commit refuses any unit left without its rows. Like NetBox's own derived rows
    (cable paths), it has no tags, custom fields or change log.
    """

    device = _kept_by_the_database("dcim.Device", related_name="+")
    module = _kept_by_the_database("dcim.Module", related_name="+")
    pin = _kept_by_the_database(DeviceOrModuleTypeOpticalPin, related_name="installed")
    front_port = _kept_by_the_database("dcim.FrontPort", related_name="+")
    rear_port = _kept_by_the_database("dcim.RearPort", related_name="+")
    interface = _kept_by_the_database("dcim.Interface", related_name="+")
    position = models.PositiveSmallIntegerField(null=True, blank=True)
    module_bay = _kept_by_the_database("dcim.ModuleBay", related_name="+")
    direction = models.CharField(max_length=10, choices=DirectionChoices)

    objects = RestrictedQuerySet.as_manager()

    class Meta:
        ordering = ("device", "module", "front_port", "rear_port", "interface", "position", "pin", "direction")
        verbose_name = "device or module optical pin"
        constraints = [
            models.CheckConstraint(
                condition=Q(device__isnull=False, module__isnull=True) | Q(device__isnull=True, module__isnull=False),
                name="%(app_label)s_%(class)s_one_unit",
                violation_error_message="A pin is on a device or on a module.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(front_port__isnull=True, rear_port__isnull=True, interface__isnull=True, position__isnull=True)
                    | Q(front_port__isnull=False, rear_port__isnull=True, interface__isnull=True, position__gte=1)
                    | Q(front_port__isnull=True, rear_port__isnull=False, interface__isnull=True, position__gte=1)
                    | Q(front_port__isnull=True, rear_port__isnull=True, interface__isnull=False, position=1)
                ),
                name="%(app_label)s_%(class)s_one_surface_with_position",
                violation_error_message="A pin surfaces on one port position or interface at most.",
            ),
            models.CheckConstraint(
                condition=Q(pin__isnull=False) | Q(front_port__isnull=False) | Q(rear_port__isnull=False),
                name="%(app_label)s_%(class)s_pin_or_port",
                violation_error_message="A row is a pin of the unit's type or a fibre of a port.",
            ),
            models.CheckConstraint(
                condition=Q(module_bay__isnull=True) | Q(pin__isnull=False),
                name="%(app_label)s_%(class)s_bay_with_pin",
                violation_error_message="Only a pin of the unit's type faces a module bay.",
            ),
            models.UniqueConstraint(
                fields=("device", "pin"), condition=Q(pin__isnull=False, device__isnull=False),
                name="%(app_label)s_%(class)s_once_per_device",
            ),
            models.UniqueConstraint(
                fields=("module", "pin"), condition=Q(pin__isnull=False, module__isnull=False),
                name="%(app_label)s_%(class)s_once_per_module",
            ),
            models.UniqueConstraint(
                fields=("front_port", "position", "direction"), name="%(app_label)s_%(class)s_front_port_fibre",
            ),
            models.UniqueConstraint(
                fields=("rear_port", "position", "direction"), name="%(app_label)s_%(class)s_rear_port_fibre",
            ),
            models.UniqueConstraint(
                fields=("interface", "pin"), name="%(app_label)s_%(class)s_interface_pin",
            ),
        ]

    def __str__(self):
        where = self.front_port or self.rear_port or self.interface
        unit = self.module or self.device
        what = str(self.pin) if self.pin_id else ""
        if where is not None:
            lane = f"{where}" + (f" #{self.position}" if self.front_port_id or self.rear_port_id else "")
            what = f"{lane} {self.direction}" + (f" ({what})" if what else "")
        return f"{unit} {what}"

    def get_absolute_url(self):
        return reverse("plugins:netbox_dwdm:deviceormoduleopticalpin", args=[self.pk])

    @property
    def unit(self):
        return self.module if self.module_id else self.device


class CableProfileLaneCopy(models.Model):
    """
    A copy of NetBox's cable profiles, so the database can follow a profiled cable: which far
    connector and position a near one meets (docs/design/spectrum-claims.md §3.2). NetBox keeps
    the profiles in Python classes (`dcim.cable_profiles`); the plugin copies them after every
    `migrate` (`signals.copy_cable_profiles`). Internal: no pages, no API.
    """

    profile = models.CharField(max_length=50)
    side = models.CharField(max_length=1)  # "A" or "B": the near end
    connector = models.PositiveSmallIntegerField()
    position = models.PositiveSmallIntegerField()
    far_connector = models.PositiveSmallIntegerField()
    far_position = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("profile", "side", "connector", "position"), name="%(app_label)s_%(class)s_one_mapping"
            ),
        ]

    def __str__(self):
        return f"{self.profile} {self.side}{self.connector}.{self.position} → {self.far_connector}.{self.far_position}"


class OpticalCrossConnect(InstalledUnitModel):
    """
    Light switched from an in pin to an out pin of a WSS or an OXC on one installed unit. A WSS
    switches a frequency slot; an OXC the whole fibre, so it has no frequencies.

    The cross-connects on one pin never overlap: a new one that would is refused (the database
    checks it, so concurrent writers cannot get round it). Delete the old one first.
    """

    spectrum_services = models.ManyToManyField(
        to="OpticalSpectrumService", through="CrossConnectServiceRelation", related_name="cross_connects",
        help_text="The spectrum services that use it: it goes with the last of them.",
    )
    source_pin = models.ForeignKey(to=DeviceOrModuleTypeOpticalPin, on_delete=models.CASCADE, related_name="optical_cross_connects_from")
    target_pin = models.ForeignKey(to=DeviceOrModuleTypeOpticalPin, on_delete=models.CASCADE, related_name="optical_cross_connects_to")
    frequency_start = models.PositiveIntegerField(null=True, blank=True, help_text="MHz. Empty on an OXC.")
    frequency_end = models.PositiveIntegerField(null=True, blank=True, help_text="MHz, not included.")
    description = models.CharField(max_length=200, blank=True)

    # Clone sets up the same slot on the same unit: only the pins are left to choose.
    clone_fields = ("device", "module", "frequency_start", "frequency_end", "description")

    class Meta(InstalledUnitModel.Meta):
        ordering = ("device", "module", "source_pin___name", "frequency_start")
        verbose_name = "optical cross-connect"
        constraints = [
            *InstalledUnitModel.Meta.constraints,
            models.CheckConstraint(
                condition=~Q(source_pin=F("target_pin")),
                name="%(app_label)s_%(class)s_two_different_pins",
                violation_error_message="A cross-connect joins two different pins.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(frequency_start__isnull=True, frequency_end__isnull=True)
                    | Q(frequency_start__lt=F("frequency_end"))
                ),
                name="%(app_label)s_%(class)s_frequency_start_before_end",
                violation_error_message="Give both ends of the frequency slot, with the start below the end.",
            ),
            *_per_unit_exclusions(
                "no_overlap_on_source",
                [("source_pin", RangeOperators.EQUAL),
                 (_int4range("frequency_start", "frequency_end"), RangeOperators.OVERLAPS)],
                "Another cross-connect already uses this spectrum on the source pin. Delete it first.",
            ),
            *_per_unit_exclusions(
                "no_overlap_on_target",
                [("target_pin", RangeOperators.EQUAL),
                 (_int4range("frequency_start", "frequency_end"), RangeOperators.OVERLAPS)],
                "Another cross-connect already uses this spectrum on the target pin. Delete it first.",
            ),
        ]

    def __str__(self):
        span = (
            f" {self.frequency_start / 1e6:g}–{self.frequency_end / 1e6:g} THz"
            if self.frequency_start is not None and self.frequency_end is not None
            else ""
        )
        return f"{self.source_pin} → {self.target_pin}{span}"

    def to_yaml(self):
        return _unit_yaml(
            self,
            optical_block=self.source_pin.optical_block.name,
            source_pin=self.source_pin.name,
            target_pin=self.target_pin.name,
            frequency_start=thz_number(self.frequency_start),
            frequency_end=thz_number(self.frequency_end),
            spectrum_services=",".join(s.name for s in self.spectrum_services.all()),
            description=self.description,
        )

    def clean(self):
        super().clean()
        block = self._check_pins((BlockTypeChoices.TYPE_WSS, BlockTypeChoices.TYPE_OXC))
        if block is None:
            return
        if self.source_pin.direction != IN:
            raise ValidationError({"source_pin": "Light enters a switch by an in pin."})
        if self.target_pin.direction != OUT:
            raise ValidationError({"target_pin": "Light leaves a switch by an out pin."})
        start, end = self.frequency_start, self.frequency_end
        if block.block_type == BlockTypeChoices.TYPE_OXC:
            if start is not None or end is not None:
                raise ValidationError({
                    "frequency_start": "An OXC switches the whole fibre: leave the frequencies empty."
                })
            return
        if start is None or end is None:
            raise ValidationError({"frequency_start": "A WSS switches a frequency slot: give its start and end."})
        if block.grid == GridChoices.GRID_ITU_FLEX and not on_flex_grid(start, end):
            raise ValidationError({
                "frequency_start": "Not a slot of the ITU-T G.694.1 flexible grid: the centre must be "
                "193.1 THz + n × 6.25 GHz and the width m × 12.5 GHz."
            })
        for field, pin in (("source_pin", self.source_pin), ("target_pin", self.target_pin)):
            if pin.passband_start is not None and not (pin.passband_start <= start and end <= pin.passband_end):
                raise ValidationError({field: f"The slot is outside the passband of {pin}."})


class DigitalCrossConnect(NetBoxModel):
    """
    An ODU switched between two installed interfaces of one ODU switch: the reconfigurable part of
    the digital layer (an ODU mux has no cross-connects, its slots are fixed). Tributary slots are
    1.25G on every interface (docs/design/tributary-slots.md). A line side gives the line's slots
    the ODU takes; a client side gives none, its whole signal, or a part of it (a client split over
    two lines). Both sides give none when the two signals are carried in the same ODU.
    Cross-connects work both ways.

    The switch and the unit it is on are worked out from the interfaces (`digital.py`): nothing
    about them is stored. G.709 checks the slots: as many as the client's ODU takes in the line's,
    within the line's capacity, in fours on an ODUCn, never used twice on an interface. The unit is
    locked while a cross-connect is saved, so concurrent writers cannot get round it.
    """

    a_interface = models.ForeignKey(to="dcim.Interface", on_delete=models.CASCADE, related_name="+")
    a_tributary_slots = ArrayField(
        base_field=models.PositiveSmallIntegerField(validators=[MinValueValidator(1)]),
        blank=True,
        default=list,
        help_text="Tributary slots of 1.25G. On a line: those the ODU takes, for example 1-80 for a 100GE. "
                  "On a client: empty for its whole signal, or the part of it on this line.",
    )
    z_interface = models.ForeignKey(to="dcim.Interface", on_delete=models.CASCADE, related_name="+")
    z_tributary_slots = ArrayField(
        base_field=models.PositiveSmallIntegerField(validators=[MinValueValidator(1)]),
        blank=True,
        default=list,
        help_text="The same on the Z side.",
    )
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("a_interface", "a_tributary_slots", "pk")
        verbose_name = "digital cross-connect"
        constraints = [
            models.CheckConstraint(
                condition=~Q(a_interface=F("z_interface")),
                name="%(app_label)s_%(class)s_two_different_interfaces",
                violation_error_message="A cross-connect joins two different interfaces.",
            ),
        ]

    def __str__(self):
        def side(interface, slots):
            return f"{interface.device} {interface}" + (f" [{slot_runs(slots)}]" if slots else "")

        if not (self.a_interface_id and self.z_interface_id):
            return "Digital cross-connect"
        return f"{side(self.a_interface, self.a_tributary_slots)} ⇄ {side(self.z_interface, self.z_tributary_slots)}"

    @property
    def device(self):
        return self.a_interface.device if self.a_interface_id else None

    def to_yaml(self):
        data = {
            "device": self.a_interface.device.name,
            "a_interface": self.a_interface.name,
            "a_tributary_slots": self.a_tributary_slots,
            "z_interface": self.z_interface.name,
            "z_tributary_slots": self.z_tributary_slots,
            "description": self.description,
            "tags": [tag.slug for tag in self.tags.all()],
        }
        return yaml.dump({k: v for k, v in data.items() if v not in (None, "", [])}, sort_keys=False,
                         allow_unicode=True)

    def clean(self):
        super().clean()
        for field in ("a_tributary_slots", "z_tributary_slots"):
            slots = getattr(self, field) or []
            if len(set(slots)) != len(slots):
                raise ValidationError({field: "A slot is given twice."})
        if self.a_interface_id and self.z_interface_id and self.a_interface_id != self.z_interface_id:
            from .digital import check_cross_connect

            check_cross_connect(self)

    def save(self, *args, **kwargs):
        from .digital import check_cross_connect_slots, lock_switch_of

        with transaction.atomic():
            # One writer at a time per switch, until the transaction ends; then check again.
            lock_switch_of(self)
            check_cross_connect_slots(self, IntegrityError)
            super().save(*args, **kwargs)


def slot_runs(slots):
    """Tributary slots as runs, for example `1-8,17`."""
    runs, start, previous = [], None, None
    for slot in sorted(slots or []):
        if start is None:
            start = previous = slot
        elif slot == previous + 1:
            previous = slot
        else:
            runs.append(f"{start}-{previous}" if previous != start else str(start))
            start = previous = slot
    if start is not None:
        runs.append(f"{start}-{previous}" if previous != start else str(start))
    return ",".join(runs)


def slots_label(slots):
    """Tributary slots for people: runs and their capacity, `1-80 (100G)`; `whole` when there are none."""
    return f"{slot_runs(slots)} ({g709.rate(len(set(slots)))})" if slots else "whole"


def _unit_yaml(obj, **fields):
    """One YAML document for the export, in the shape of the import form: the unit by device and module bay."""
    if obj.module_id:
        unit = {"device": obj.module.device.name, "module_bay": obj.module.module_bay.name}
    else:
        unit = {"device": obj.device.name}
    data = {**unit, **fields, "tags": [tag.slug for tag in obj.tags.all()]}
    return yaml.dump({k: v for k, v in data.items() if v not in (None, "", [])}, sort_keys=False, allow_unicode=True)


#
# Services
#
# What is ordered on the network, by its ends and parameters. Which cross-connects and cables
# serve it is never stored: the trace works it out (see `services.py`), and so does its state.
#


# The checks a band and its carriers must pass together (sql/0003_retune.sql).
CARRIER_CHECKS = "netbox_dwdm_transport_signal_carriers, netbox_dwdm_service_carriers"


class OpticalSpectrumService(NetBoxModel):
    """
    A band of spectrum carried between two add/drop ports, both ways: from A to Z on its band,
    from Z to A on its Z→A band (the same unless set, which a single fibre needs: BiDi optics).
    An end is the first port after the transceiver, where the service's light enters the
    documented optical system. The path, and the platforms it crosses, are derived.
    """

    name = models.CharField(max_length=100, unique=True)
    frequency_start = models.PositiveIntegerField(help_text="MHz. The A→Z band.")
    frequency_end = models.PositiveIntegerField(help_text="MHz, not included.")
    z_to_a_frequency_start = models.PositiveIntegerField(
        null=True, blank=True, help_text="MHz. The Z→A band, when it is not the A→Z one."
    )
    z_to_a_frequency_end = models.PositiveIntegerField(null=True, blank=True, help_text="MHz, not included.")
    a_front_port = models.ForeignKey(to="dcim.FrontPort", on_delete=models.PROTECT, related_name="+")
    a_position = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    z_front_port = models.ForeignKey(to="dcim.FrontPort", on_delete=models.PROTECT, related_name="+")
    z_position = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "optical spectrum service"
        constraints = [
            models.CheckConstraint(
                condition=Q(frequency_start__lt=F("frequency_end")),
                name="%(app_label)s_%(class)s_frequency_start_before_end",
                violation_error_message="The start of the band is below its end.",
            ),
            models.CheckConstraint(
                condition=(
                    Q(z_to_a_frequency_start__isnull=True, z_to_a_frequency_end__isnull=True)
                    | Q(
                        z_to_a_frequency_start__isnull=False, z_to_a_frequency_end__isnull=False,
                        z_to_a_frequency_start__lt=F("z_to_a_frequency_end"),
                    )
                ),
                name="%(app_label)s_%(class)s_z_to_a_band",
                violation_error_message="Give both ends of the Z→A band, with the start below the end, or neither.",
            ),
            models.CheckConstraint(
                condition=~Q(a_front_port=F("z_front_port"), a_position=F("z_position")),
                name="%(app_label)s_%(class)s_two_ends",
                violation_error_message="A spectrum service runs between two different add/drop ports.",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def band_a_to_z(self):
        return self.frequency_start, self.frequency_end

    @property
    def band_z_to_a(self):
        if self.z_to_a_frequency_start is not None:
            return self.z_to_a_frequency_start, self.z_to_a_frequency_end
        return self.band_a_to_z

    def clean(self):
        super().clean()
        for field, port_field, position in (
            ("a_position", "a_front_port", self.a_position), ("z_position", "z_front_port", self.z_position)
        ):
            port = getattr(self, port_field) if getattr(self, f"{port_field}_id") else None
            if port is not None and position and position > port.positions:
                raise ValidationError({field: f"{port} has {port.positions} position(s)."})
        if self.pk and all(None not in band and band[0] < band[1] for band in self._bands):
            before = type(self).objects.filter(pk=self.pk).first()
            if before is not None and before._bands != self._bands:
                self._check_followers(before)

    # Set by whoever is about to replace the service's cross-connects: their slots do not matter then.
    replacing_route = False

    @property
    def _bands(self):
        return self.band_a_to_z, self.band_z_to_a

    def _check_followers(self, before):
        """What follows the band where it goes can go there. The database checks the rest."""
        for signal, moved in self._signals_on(before):
            for carrier, band in ((signal.carrier, self.band_a_to_z), (signal.carrier_z_to_a, self.band_z_to_a)):
                if carrier is not None and not (band[0] <= carrier[0] and carrier[1] <= band[1]):
                    raise ValidationError({
                        "frequency_start": f"The carriers of transport signal {signal} do not fit in this band. They "
                        "follow a band that moves and keeps its width: move it first, then change its width."
                    })
            if moved:
                try:
                    signal.check_tuning()
                except ValidationError as e:
                    raise ValidationError({
                        "frequency_start": [f"Transport signal {signal} would follow this band: {m}" for m in e.messages]
                    }) from e
        if self.replacing_route:
            return
        for xc in self._moved_slots(before):
            try:
                xc.full_clean()
            except ValidationError as e:
                raise ValidationError({
                    "frequency_start": [f"Cross-connect {xc} would follow this band: {m}" for m in e.messages]
                }) from e

    def _signals_on(self, before):
        """
        The service's transport signals as they are on this band, each with whether it moved, `before`
        being the service as saved. Each way, carriers that all still fit stay where they are; otherwise
        a band moved as it is (its width the same) takes them all along, so they stay as far apart.
        """
        signals = list(self.transport_signals.select_related("mode"))
        centres = {s.pk: [s.central_frequency, s.centre_z_to_a] for s in signals}
        for way, (old, new) in enumerate(zip(before._bands, self._bands, strict=True)):
            carriers = [s._carrier(centres[s.pk][way]) or (centres[s.pk][way],) * 2 for s in signals]
            if new[1] - new[0] == old[1] - old[0] and not all(new[0] <= c[0] and c[1] <= new[1] for c in carriers):
                for centre in centres.values():
                    centre[way] += new[0] - old[0]
        found = []
        for signal in signals:
            a_to_z, z_to_a = centres[signal.pk]
            moved = (a_to_z, z_to_a) != (signal.central_frequency, signal.centre_z_to_a)
            if moved:
                signal.snapshot()
                if signal.z_to_a_central_frequency is not None or z_to_a != a_to_z:
                    signal.z_to_a_central_frequency = z_to_a
                signal.central_frequency = a_to_z
            found.append((signal, moved))
        return found

    def _moved_slots(self, before):
        """
        The service's WSS cross-connects whose slot held its band and no longer does, with a slot that
        does: as much guard band on each side, on the grid. One shared with other services stays.
        """
        from .routing import flex_slot

        moved = []
        for xc in self.cross_connects.select_related("source_pin__optical_block", "target_pin__optical_block"):
            slot = (xc.frequency_start, xc.frequency_end)
            if slot[0] is None:
                continue  # an OXC switches the whole fibre
            held = [(old, new) for old, new in zip(before._bands, self._bands, strict=True)
                    if slot[0] <= old[0] and old[1] <= slot[1]]
            if all(slot[0] <= new[0] and new[1] <= slot[1] for _, new in held):
                continue
            if xc.spectrum_services.exclude(pk=self.pk).exists():
                continue
            start = min(new[0] for _, new in held) - (min(old[0] for old, _ in held) - slot[0])
            end = max(new[1] for _, new in held) + (slot[1] - max(old[1] for old, _ in held))
            if xc.source_pin.optical_block.grid == GridChoices.GRID_ITU_FLEX:
                start, end = flex_slot((start, end))
            xc.snapshot()
            xc.frequency_start, xc.frequency_end = start, end
            moved.append(xc)
        return moved

    def save(self, *args, **kwargs):
        """
        A band that changes takes along, in the same transaction, the carriers of the service's transport
        signals and its WSS slots (docs/services.md, "Changing a band").
        """
        if self.pk is None:
            return super().save(*args, **kwargs)
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using), connections[using].cursor() as cursor:
            before = type(self).objects.using(using).select_for_update(of=("self",)).filter(pk=self.pk).first()
            if before is None or before._bands == self._bands:
                return super().save(*args, **kwargs)
            signals = [signal for signal, moved in self._signals_on(before) if moved]
            slots = self._moved_slots(before)
            cursor.execute(f"SET CONSTRAINTS {CARRIER_CHECKS} DEFERRED")
            super().save(*args, **kwargs)
            for obj in (*signals, *slots):
                obj.save()
            cursor.execute(f"SET CONSTRAINTS {CARRIER_CHECKS} IMMEDIATE")


class CrossConnectServiceRelation(models.Model):
    """
    A spectrum service uses an optical cross-connect (docs/design/spectrum-claims.md §3.4). Intent,
    written by whoever creates the service: a WSS slot has one service in practice, an OXC
    carries many. The database deletes a cross-connect left without a service, and refuses at
    commit one created without.
    """

    cross_connect = models.ForeignKey(
        to="OpticalCrossConnect", on_delete=models.DO_NOTHING, db_constraint=False, related_name="+"
    )
    spectrum_service = models.ForeignKey(
        to=OpticalSpectrumService, on_delete=models.DO_NOTHING, db_constraint=False, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("cross_connect", "spectrum_service"), name="%(app_label)s_%(class)s_once"),
        ]

    def __str__(self):
        return f"{self.spectrum_service} uses {self.cross_connect}"


class SpectrumClaim(models.Model):
    """
    Where a spectrum service's light is: one installed pin, and the part of the service's band that
    reaches it (docs/design/spectrum-claims.md §3.3). The database puts claims down from the
    service's two ends and follows the light, pin by pin, whenever the service, the cabling or the
    hardware changes (`sql/0002_spectrum_claims.sql`); removing anything removes the claims that
    crossed it and all below them. Never written by people.

    `no_overlap` is the rule the whole design is for: on one pin, two claims never overlap. Two
    services there, or one arriving twice (two ways, both directions on one fibre, a loop), are
    refused, whoever writes.
    """

    pin = models.ForeignKey(
        to=DeviceOrModuleOpticalPin, on_delete=models.DO_NOTHING, db_constraint=False, related_name="claims"
    )
    frequency_start = models.PositiveIntegerField(help_text="MHz.")
    frequency_end = models.PositiveIntegerField(help_text="MHz, not included.")
    spectrum_service = models.ForeignKey(
        to=OpticalSpectrumService, on_delete=models.DO_NOTHING, db_constraint=False, related_name="claims"
    )
    from_a = models.BooleanField(help_text="The A→Z light (entering at A); otherwise the Z→A light.")
    root = models.BooleanField(default=False, help_text="Where the light enters: a service end.")
    heading = models.CharField(
        max_length=3, blank=True, help_text="On a BiDi pin: whether the light goes in (deeper) or out."
    )
    parent = _kept_by_the_database("self", related_name="children")
    via_cable = _kept_by_the_database("dcim.Cable", related_name="+")
    via_port_mapping = _kept_by_the_database("dcim.PortMapping", related_name="+")
    via_link = _kept_by_the_database(InternalOpticalLink, related_name="+")
    via_cross_connect = _kept_by_the_database(OpticalCrossConnect, related_name="+")
    via_module = _kept_by_the_database("dcim.Module", related_name="+")

    objects = RestrictedQuerySet.as_manager()

    class Meta:
        ordering = ("spectrum_service", "-from_a", "pk")
        verbose_name = "spectrum claim"
        constraints = [
            models.CheckConstraint(
                condition=Q(frequency_start__lt=F("frequency_end")),
                name="%(app_label)s_%(class)s_start_before_end",
                violation_error_message="A claim's start is below its end.",
            ),
            ExclusionConstraint(
                name="%(app_label)s_%(class)s_no_overlap",
                expressions=[
                    ("pin", RangeOperators.EQUAL),
                    (_int4range("frequency_start", "frequency_end"), RangeOperators.OVERLAPS),
                ],
                violation_error_message="Two lights overlap in frequency on one pin.",
            ),
        ]

    def __str__(self):
        way = "A→Z" if self.from_a else "Z→A"
        return f"{self.spectrum_service} {way} {thz_number(self.frequency_start)}–{thz_number(self.frequency_end)} THz"


class OpticalTransportSignal(NetBoxModel):
    """
    A carrier between two coherent transceivers, inside a spectrum service. Its ends are the
    transceivers' interfaces; its capacity and width come from the mode.
    """

    name = models.CharField(max_length=100, unique=True)
    central_frequency = models.PositiveIntegerField(help_text="MHz.")
    z_to_a_central_frequency = models.PositiveIntegerField(null=True, blank=True)
    mode = models.ForeignKey(to=TransceiverMode, on_delete=models.PROTECT, related_name="transport_signals")
    spectrum_service = models.ForeignKey(
        to=OpticalSpectrumService, on_delete=models.PROTECT, related_name="transport_signals"
    )
    a_interface = models.ForeignKey(to="dcim.Interface", on_delete=models.PROTECT, related_name="+")
    z_interface = models.ForeignKey(to="dcim.Interface", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "optical transport signal"
        constraints = [
            models.CheckConstraint(
                condition=~Q(a_interface=F("z_interface")),
                name="%(app_label)s_%(class)s_two_ends",
                violation_error_message="A transport signal runs between two different interfaces.",
            ),
        ]

    def __str__(self):
        return self.name

    def _carrier(self, centre):
        width = self.mode.carrier_width if self.mode_id else None
        if not width or centre is None:
            return None
        return centre - width // 2, centre + width // 2

    @property
    def carrier(self):
        """The spectrum the A→Z carrier takes, as (start, end) MHz; None when the mode gives no width."""
        return self._carrier(self.central_frequency)

    @property
    def carrier_z_to_a(self):
        """The Z→A carrier: on its own centre when given (BiDi optics), otherwise the A→Z one."""
        return self._carrier(self.centre_z_to_a)

    @property
    def centre_z_to_a(self):
        return self.central_frequency if self.z_to_a_central_frequency is None else self.z_to_a_central_frequency

    @property
    def capacity(self):
        """What G.709 says about the mode's signal."""
        return self.mode.signal_summary if self.mode_id else ""

    @property
    def digital_services(self):
        """The digital services whose walk crosses this transport signal."""
        from .digital import digital_services_of

        return digital_services_of(self)

    def check_tuning(self):
        """Its transceivers have its mode, and can send on its frequencies."""
        from .digital import transceiver_on

        for field, interface in (("a_interface", self.a_interface), ("z_interface", self.z_interface)):
            transceiver = transceiver_on(interface)
            if transceiver is None:
                raise ValidationError({field: f"{interface.device} {interface} has no transceiver."})
            modes = transceiver.modes.all()
            if not any(m.signal == self.mode.signal and m.carrier_width == self.mode.carrier_width for m in modes):
                signal = self.mode.get_signal_display()
                raise ValidationError({field: f"{transceiver} has no mode like {self.mode} ({signal})."})
            for name, centre, carrier in (
                ("central_frequency", self.central_frequency, self.carrier),
                ("z_to_a_central_frequency", self.z_to_a_central_frequency, self.carrier_z_to_a),
            ):
                if centre is None:
                    continue
                if transceiver.tuning_range:
                    lo, hi = transceiver.tuning_range
                    carrier = carrier or (centre, centre + 1)
                    if not (lo <= carrier[0] and carrier[1] <= hi):
                        raise ValidationError({name: f"Outside the tuning range of {transceiver} on {interface}."})
                if transceiver.grid == GridChoices.GRID_ITU_FLEX and (centre - FLEX_GRID_ANCHOR) % FLEX_GRID_CENTRE_STEP:
                    raise ValidationError({
                        name: f"{transceiver} tunes on the ITU-T G.694.1 flexible grid: 193.1 THz + n × 6.25 GHz."
                    })

    def clean(self):
        super().clean()
        if not (self.mode_id and self.a_interface_id and self.z_interface_id):
            return
        self.check_tuning()
        service = self.spectrum_service if self.spectrum_service_id else None
        if service is None:
            return
        for field, carrier, band, others in (
            ("central_frequency", self.carrier, service.band_a_to_z, lambda s: s.carrier),
            ("z_to_a_central_frequency", self.carrier_z_to_a, service.band_z_to_a, lambda s: s.carrier_z_to_a),
        ):
            if carrier is None:
                continue
            if not (band[0] <= carrier[0] and carrier[1] <= band[1]):
                raise ValidationError({field:
                    f"The carrier does not fit in {service}'s band that way. To retune both, move the band of "
                    f"{service}: its transport signals follow."
                })
            for other in service.transport_signals.exclude(pk=self.pk).select_related("mode"):
                theirs = others(other)
                if theirs and theirs[0] < carrier[1] and carrier[0] < theirs[1]:
                    raise ValidationError({field: f"The carrier overlaps {other}'s, in the same service."})


class OpticalDigitalService(NetBoxModel):
    """
    A client signal carried between two client interfaces. The transport signals that carry it are
    worked out from the digital layer (the walk from its A client, `digital.py`): one, or two when
    the client is split over two lines (reverse multiplexing). Nothing about them is stored.
    """

    name = models.CharField(max_length=100, unique=True)
    signal = models.CharField(
        max_length=10, choices=SignalChoices, blank=True,
        help_text="The client signal. Empty: the one both ends have.",
    )
    a_interface = models.ForeignKey(to="dcim.Interface", on_delete=models.PROTECT, related_name="+")
    z_interface = models.ForeignKey(to="dcim.Interface", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "optical digital service"
        constraints = [
            models.CheckConstraint(
                condition=~Q(a_interface=F("z_interface")),
                name="%(app_label)s_%(class)s_two_ends",
                violation_error_message="A digital service runs between two different interfaces.",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def transport_signals(self):
        """The transport signals the service's walk crosses."""
        from .digital import transport_signals_of

        return transport_signals_of(self)

    def clean(self):
        super().clean()
        from .digital import Digital, check_client, resolve_client_signal

        digital = Digital()
        ends = [f for f in ("a_interface", "z_interface") if getattr(self, f"{f}_id")]

        def check(signal):
            for field in ends:
                try:
                    check_client(getattr(self, field), signal, digital)
                except ValidationError as error:
                    raise ValidationError({field: error.messages}) from None

        check("")
        if len(ends) == 2:
            self.signal = resolve_client_signal(self.signal, self.a_interface, self.z_interface, digital)
        check(self.signal)
