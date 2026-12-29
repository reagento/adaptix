Fixed loading of ``Literal``: ``Literal[1]`` and ``Literal[True]`` no longer share a loader inside one retort,
enum members and ``bytes`` are loaded if the literal also contains ``bool``, ``0`` or ``1``,
and unhashable data leads to ``BadVariantLoadError`` instead of ``TypeError``.
