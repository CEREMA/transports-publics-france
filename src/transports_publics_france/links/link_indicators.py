"""
Compute the frequency and average speed for each unique link
Based on stop_parent_id, all directions combined
"""

from datetime import date
import gtfs_kit as gk
import pandas as pd
import numpy as np
import geopandas as gpd
from loguru import logger

from transports_publics_france.links.unique_link import (
    create_unique_links,
    get_available_modes,
)
from transports_publics_france.stops.stop_indicators import get_active_service_ids
from transports_publics_france.config import ROUTE_TYPE_GTFS


def haversine_dist(lat1, lon1, lat2, lon2):
    """
    Compute the distance between two GPS points in kilometers
    Uses the Haversine formula
    """
    rayon = 6371  # Earth's radius in km

    lat1, lon1, lat2, lon2 = map(np.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    c = 2 * np.arcsin(np.sqrt(a))

    return rayon * c


def convert_time_to_seconds(temps_str):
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


def prepare_parent_stops_mapping(feed):
    """
    mapping between stop_id and parent_station
    If parent_station does not exist, use stop_id as parent
    """
    stops = feed.stops.copy()

    # If parent_station does not exist or is empty, use stop_id
    if "parent_station" not in stops.columns:
        stops["parent_station"] = stops["stop_id"]
    else:
        stops["parent_station"] = stops["parent_station"].fillna(stops["stop_id"])
        # Replace empty strings with stop_id
        stops.loc[stops["parent_station"] == "", "parent_station"] = stops["stop_id"]

    return (
        stops[["stop_id", "parent_station"]]
        .set_index("stop_id")["parent_station"]
        .to_dict()
    )


def freq_links(feed, df_unique_links, service_ids, route_type):
    """
    Frequency and average speed for each unique link

    Parameters:
    -----------
    feed : gtfs_kit Feed object
        Loaded GTFS feed
    df_unique_links : DataFrame
        Table of unique links with the columns:
        stop_depart_parent_id, stop_arrivee_parent_id, troncon_unique_id, etc.
    service_ids : list
        List of active service_ids for the analyzed date
    route_type: int
        The type of route (0=tram, 3=bus, etc.)

    Returns:
    --------
    DataFrame with frequency and average speed per link
    """
    logger.info("\nCalcul de la fréquentation par tronçon unique...")

    # Mapping stop_id -> parent_station
    mapping_parent = prepare_parent_stops_mapping(feed)

    # Filter active trips and route_type
    trips_actifs = feed.trips[feed.trips["service_id"].isin(service_ids)].copy()
    routes_filtrees = feed.routes[feed.routes["route_type"] == route_type]
    trips_actifs = trips_actifs[
        trips_actifs["route_id"].isin(routes_filtrees["route_id"])
    ]
    logger.info(f"✓ {len(trips_actifs)} trips actifs")

    # Complete stop_times with the necessary information
    stop_times = feed.stop_times.merge(
        trips_actifs[["trip_id", "route_id"]], on="trip_id"
    )
    stop_times["stop_parent_id"] = stop_times["stop_id"].map(mapping_parent)

    # Sort by trip and sequence
    stop_times = stop_times.sort_values(["trip_id", "stop_sequence"])

    logger.info(f"✓ {len(stop_times)} stop_times à analyser")

    # Number of passages for each pair
    passages_list = []

    for trip_id, groupe in stop_times.groupby("trip_id"):
        groupe = groupe.sort_values("stop_sequence").reset_index(drop=True)

        for i in range(len(groupe) - 1):
            origine = groupe.iloc[i]
            destination = groupe.iloc[i + 1]

            # Travel time duration
            temps_depart = convert_time_to_seconds(origine["departure_time"])
            temps_arrivee = convert_time_to_seconds(destination["arrival_time"])

            if temps_depart is not None and temps_arrivee is not None:
                duree_secondes = temps_arrivee - temps_depart

                if duree_secondes > 0:
                    # Identify the link (all directions combined)
                    parent_depart = origine["stop_parent_id"]
                    parent_arrivee = destination["stop_parent_id"]

                    # Create a normalized key (alphabetical order to group both directions)
                    stops_pair = tuple(sorted([parent_depart, parent_arrivee]))

                    passages_list.append(
                        {
                            "stop_pair": stops_pair,
                            "stop_origine": parent_depart,
                            "stop_destination": parent_arrivee,
                            "duration_seconds": duree_secondes,
                            "trip_id": trip_id,
                        }
                    )

    logger.info(f"✓ {len(passages_list)} passages détectés")

    if not passages_list:
        logger.warning("⚠ Aucun passage détecté")
        return None

    df_passages = pd.DataFrame(passages_list)

    # Aggregate each stop pair (all directions combined)
    # Number of passages and average duration
    pair_stats = (
        df_passages.groupby("stop_pair")
        .agg(
            num_passages=("trip_id", "count"),
            av_dur_sec=("duration_seconds", "mean"),
            min_dur_sec=("duration_seconds", "min"),
            max_dur_sec=("duration_seconds", "max"),
        )
        .reset_index()
    )
    logger.info(f"✓ Statistiques calculées pour {len(pair_stats)} paires de stops")

    # Prepare join with df_unique_links
    # Create same the same normalized key in df_unique_links
    df_unique_links["stop_pair"] = df_unique_links.apply(
        lambda row: tuple(sorted([row["id_stop_ori"], row["id_stop_dest"]])),
        axis=1,
    )

    # Join stats
    df_res = df_unique_links.merge(pair_stats, on="stop_pair", how="left")
    df_res = df_res.drop(columns=["stop_pair"])

    # Distance if not already present
    if "distance_km" not in df_res.columns:
        df_res["distance_km"] = df_res.apply(
            lambda row: haversine_dist(
                row["lat_ori"],
                row["lon_ori"],
                row["lat_dest"],
                row["lon_dest"],
            ),
            axis=1,
        )

    # Average, min and max speed in km/h
    df_res["av_speed_kmh"] = df_res["distance_km"] / (df_res["av_dur_sec"] / 3600)
    df_res["min_speed_kmh"] = df_res["distance_km"] / (df_res["max_dur_sec"] / 3600)
    df_res["max_speed_kmh"] = df_res["distance_km"] / (df_res["min_dur_sec"] / 3600)

    # Replace NaN (links without passages) by 0
    df_res["num_passages"] = df_res["num_passages"].fillna(0).astype(int)

    # Sort by number of passages descending
    df_res = df_res.sort_values("num_passages", ascending=False).reset_index(drop=True)

    logger.info(f"✓ Fréquentation calculée pour {len(df_res)} tronçons uniques")
    logger.info(f"✓ Tronçons avec passages : {(df_res['num_passages'] > 0).sum()}")

    return df_res


if __name__ == "__main__":
    GTFS_ZIP_PATH = "data/GTFS_STAR_BUS_METRO_EN_COURS.zip"  # À modifier
    DATE_OBJ = date.today()  # À modifier
    DATE_STR = DATE_OBJ.strftime("%Y%m%d")

    logger.info("Chargement du GTFS...")
    feed = gk.read_feed(GTFS_ZIP_PATH, dist_units="km")

    active_service_ids = get_active_service_ids(feed, DATE_STR)
    available_modes = get_available_modes(feed)

    for mode, mode_name in ROUTE_TYPE_GTFS.items():
        if mode not in available_modes:
            continue

        logger.info(f"\nCréation des indicateurs par tronçon pour le {mode_name}...")

        df_unique_links = create_unique_links(feed, route_type=mode)
        indicateurs = freq_links(
            feed, df_unique_links, active_service_ids, route_type=mode
        )
        gdf_bus = gpd.GeoDataFrame(indicateurs, geometry="geometry", crs="EPSG:4326")

        # Exports
        indicateurs.drop(columns=["geometry"], errors="ignore").to_csv(
            f"data/indicateurs_troncons_{mode_name}_{DATE_STR}.csv",
            index=False,
            encoding="utf-8-sig",
            sep=";",
        )
        indicateurs.to_file(
            f"data/indicateurs_troncons_{mode_name}_{DATE_STR}.geojson",
            driver="GeoJSON",
        )
