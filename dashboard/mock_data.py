"""Small invented dataset for the shell example; not LANL observations."""

import pandas as pd


def hourly_activity() -> pd.DataFrame:
    """Return a fresh synthetic hourly series with an explicit coverage gap."""
    return pd.DataFrame(
        {
            "relative_hour": list(range(12)),
            "logins": [3, 2, 1, 0, 2, 5, 11, 15, None, 13, 9, 5],
        }
    )
