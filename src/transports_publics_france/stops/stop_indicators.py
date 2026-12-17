"""
Get for each stop the number of passages, first and last departure
Works only with GTFS data in txt format within a zip file
"""

from datetime import date
import gtfs_kit as gk
import pandas as pd
from loguru import logger

from transports_publics_france.config import DAYS_EN


def get_active_service_ids(feed, date_str):
    """
    Identify active service_id for a given date
    Taking into account calendar and calendar_dates
    Args:
        feed: gtfs_kit Feed object
        date_str (str): Date string in YYYYMMDD format
    Returns:
        list[str]: active service_id list
    """
    date_obj = pd.to_datetime(date_str, format="%Y%m%d")
    day_of_week = DAYS_EN[date_obj.weekday()]
    day_of_week = date_obj.strftime("%A").lower()  # lundi, mardi, etc.

    service_ids = set()

    # Verify calendar.txt
    if hasattr(feed, "calendar") and feed.calendar is not None:
        calendar = feed.calendar.copy()
        # Convert dates
        calendar["start_date"] = pd.to_datetime(calendar["start_date"], format="%Y%m%d")
        calendar["end_date"] = pd.to_datetime(calendar["end_date"], format="%Y%m%d")

        # Filter active services for the given day
        services_calendar = calendar[
            (calendar["start_date"] <= date_obj)
            & (calendar["end_date"] >= date_obj)
            & (calendar[day_of_week] == 1)
        ]["service_id"].tolist()

        service_ids.update(services_calendar)

    # Verify calendar_dates.txt (exceptions)
    if hasattr(feed, "calendar_dates") and feed.calendar_dates is not None:
        calendar_dates = feed.calendar_dates.copy()
        calendar_dates["date"] = pd.to_datetime(calendar_dates["date"], format="%Y%m%d")

        exceptions = calendar_dates[calendar_dates["date"] == date_obj]

        for _, row in exceptions.iterrows():
            if row["exception_type"] == 1:  # Service added
                service_ids.add(row["service_id"])
            elif row["exception_type"] == 2:  # Service removed
                service_ids.discard(row["service_id"])

    service_ids = list(service_ids)
    logger.info(
        f"✓ Services actifs le {date_obj.strftime('%Y-%m-%d')} : {len(service_ids)} service(s)"
    )
    return service_ids


def stops_indicators(feed, active_service_ids: list[str], date_str: str):
    """
    Compute the indicators for each stop:
    - Number of routes served
    - Number of passages
    - Time of the first departure
    - Time of the last departure
    - Time amplitude
    - Mean, minimum and maximum waiting times

    Returns:
        Panda Dataframe with one row of indicators per stop.

    TODO: ajouter le mode des lignes desservant l'arrêt
    Format JSON car plusieurs modes possibles pour un même arrêt
    """
    logger.info("\nCalcul des indicateurs aux arrêts...")

    if not active_service_ids:
        logger.warning("⚠ Aucun service actif pour cette date")
        return None

    # Filter active trips for the given day
    trips_actifs = feed.trips[feed.trips["service_id"].isin(active_service_ids)]
    logger.info(f"✓ {len(trips_actifs)} trips actifs")

    # Join stop_times
    stop_times_actifs = feed.stop_times.merge(
        trips_actifs[["trip_id", "service_id"]], on="trip_id"
    )

    # Compute the indicators by stop
    indicators = (
        stop_times_actifs.groupby("stop_id")
        .agg(
            num_departures=("trip_id", "count"),
            first_departure=("departure_time", "min"),
            last_departure=("departure_time", "max"),
        )
        .reset_index()
    )

    # Use gtfs_kit to get headway statistics
    indic_gk = feed.compute_stop_stats([date_str])
    indicators = indicators.merge(
        indic_gk[["stop_id", "mean_headway", "max_headway", "num_routes"]],
        on="stop_id",
        how="left",
    )

    # Join with stop information
    indicators = indicators.merge(
        feed.stops[["stop_id", "stop_name", "stop_lat", "stop_lon"]],
        on="stop_id",
        how="left",
    )

    # Compute the time amplitude
    indicators["service_span"] = pd.to_timedelta(
        indicators["last_departure"]
    ) - pd.to_timedelta(indicators["first_departure"])
    # clean to remove the "0 days"
    indicators["service_span"] = indicators["service_span"].apply(
        lambda x: str(x).replace("0 days ", " ").strip()
    )

    # Reorganize the columns
    indicators = indicators[
        [
            "stop_id",
            "stop_name",
            "stop_lat",
            "stop_lon",
            "num_routes",
            "num_departures",
            "first_departure",
            "last_departure",
            "service_span",
            "mean_headway",
            "max_headway",
        ]
    ]

    # Sort by number of passages descending
    indicators = indicators.sort_values("num_departures", ascending=False)

    logger.info(f"✓ indicators calculés pour {len(indicators)} arrêts")
    return indicators


if __name__ == "__main__":

    GTFS_ZIP_PATH = "data/GTFS_STAR_BUS_METRO_EN_COURS.zip"  # À modifier
    DATE_OBJ = date.today()  # À modifier

    DATE_STR = DATE_OBJ.strftime("%Y%m%d")  # chaîne pour gtfs_kit

    feed = gk.read_feed(GTFS_ZIP_PATH, dist_units="km")  # "km" ou "m"
    active_service_ids = get_active_service_ids(feed, DATE_STR)
    stop_indicators_df = stops_indicators(feed, active_service_ids, DATE_STR)
    logger.info(stop_indicators_df.head())

    stop_indicators_df.to_csv(
        f"data/indicateurs_arrets_{DATE_STR}.csv", index=False, sep=";"
    )
