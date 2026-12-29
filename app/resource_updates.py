"""Refresh subscribers for one data source, including older embedded hosts."""


def refresh_reading(owner, key):
    # Standalone readers and legacy hosts implement only display().
    if hasattr(owner, 'data_changed'):
        owner.data_changed(key)
    else:
        owner.display()
