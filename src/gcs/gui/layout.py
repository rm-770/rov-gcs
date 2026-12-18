"""Camera grid placement (R11)."""


def grid_position(index, columns):
    """Cell (row, column) of the index-th camera in a grid `columns` wide."""
    if columns < 1:
        raise ValueError("columns must be at least 1")
    return divmod(index, columns)