import strawberry

from ..choices import BlockTypeChoices, DirectionChoices, GridChoices, OduBlockKindChoices, SignalChoices

# A prefix keeps every enum key a valid GraphQL name (signal "1ge" becomes SIGNAL_1GE).
OpticalBlockTypeEnum = strawberry.enum(BlockTypeChoices.as_enum("OpticalBlockTypeEnum", prefix="type"))
OpticalGridEnum = strawberry.enum(GridChoices.as_enum("OpticalGridEnum", prefix="grid"))
OduBlockKindEnum = strawberry.enum(OduBlockKindChoices.as_enum("OduBlockKindEnum", prefix="kind"))
OpticalDirectionEnum = strawberry.enum(DirectionChoices.as_enum("OpticalDirectionEnum", prefix="direction"))
TransceiverSignalEnum = strawberry.enum(SignalChoices.as_enum("TransceiverSignalEnum", prefix="signal"))
