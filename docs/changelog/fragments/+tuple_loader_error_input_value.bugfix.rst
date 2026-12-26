Fixed ``ExtraItemsLoadError`` and ``NoRequiredItemsLoadError`` raised by the
fixed length tuple loader: the ``input_value`` of these errors is now the
original value passed to the loader, not a normalized tuple.