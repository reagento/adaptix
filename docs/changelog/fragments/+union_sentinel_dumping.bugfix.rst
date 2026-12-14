Fixed a bug that prevented creating a dumper for some unions containing a sentinel.
For example, an optional callable with a custom dumper can now share a union with ``Omitted``.
