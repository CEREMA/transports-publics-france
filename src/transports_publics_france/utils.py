"""
Utility functions useful everywhere
"""

import sys
import importlib.metadata
import numpy as np
import pandas as pd
import polars as pl
from loguru import logger


def _flatten_nested_columns(df: pl.DataFrame) -> pl.DataFrame:
    """Convert List / Struct cols to String for CSV export."""
    for col, dtype in df.schema.items():
        if isinstance(dtype, pl.List):
            if isinstance(dtype.inner, pl.Struct):
                # List[Struct] -> JSON of each element, separated by ","
                expr = (
                    pl.col(col)
                    .list.eval(pl.element().struct.json_encode())
                    .list.join(",")
                )
            else:
                # List[scalaire] -> String, separated by ","
                expr = (
                    pl.col(col).list.eval(pl.element().cast(pl.String)).list.join(",")
                )
            df = df.with_columns(expr.alias(col))
        elif isinstance(dtype, pl.Struct):
            # Struct -> JSON
            df = df.with_columns(pl.col(col).struct.json_encode().alias(col))
    return df


def enable_logs(level="INFO") -> int:
    """
    Enable logs of the `transports-publics-france` package and set a simple log sink.

    :param level: logging level

    :return: identifier associated with the added sink
    """
    # enable package logs
    logger.enable("transports_publics_france")

    # add a simple sink
    return logger.add(
        sys.stderr,
        format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <8} :: {message}</level>",
        level=level,
    )


def get_package_version() -> str:
    """
    Get the version of transports-publics-france.
    :return: Version in SemVer format (major.minor.patch)
    """
    return importlib.metadata.version("transports-publics-france")


def haversine_dist(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Compute the distance between two GPS points in kilometers
    Uses the Haversine formula
    """
    radius = 6371  # Earth's radius in km

    lat1, lon1, lat2, lon2 = map(np.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    c = 2 * np.arcsin(np.sqrt(a))

    return radius * c


def convert_time_to_seconds(temps_str: str) -> int | None:
    """
    Convert a GTFS time (HH:MM:SS) to seconds
    Handles hours > 24 (e.g., 25:30:00 for 01:30 the next day)
    """
    if pd.isna(temps_str):
        return None

    parts = str(temps_str).split(":")
    hours = int(parts[0])
    minutes = int(parts[1])
    seconds = int(parts[2])

    return hours * 3600 + minutes * 60 + seconds
