"""
Creation of the unique route segments
The segments are created by mode of transport, both directions combined, at the parent station
"""

import gtfs_kit as gk
import pandas as pd
import geopandas as gpd
from shapely.geometry import LineString

from transports_publics_france.config import ROUTE_TYPE_GTFS


def create_unique_segments(feed, route_type):
    """
    Create GeoDataFrame for unique route segments for a given route type.
    Unique segment = pair of parent stops, both directions combined, without route distinction.

    Parameters:
    -----------
    feed : gtfs_kit Feed object
        Feed GTFS loaded
    route_type : int
        GTFS route type (0=tram, 1=metro, 2=train, 3=bus, etc.)

    Returns:
    --------
    GeoDataFrame of the unique route segments
    """
    print(f"\nCreation of unique route segments for route_type={route_type}...")

    # 1. Prepare mapping to the parent_stations
    stops = feed.stops.copy()
    stops["parent_station"] = stops["parent_station"].fillna(stops["stop_id"])
    stops.loc[stops["parent_station"] == "", "parent_station"] = stops["stop_id"]
    # TODO: et si pas de parent_station ?

    # Mapping stop_id -> parent_station
    stop_to_parent = stops.set_index("stop_id")["parent_station"].to_dict()

    # Parents infos (coords, noms)
    parent_info = (
        stops[stops["stop_id"] == stops["parent_station"]]
        .set_index("stop_id")[["stop_name", "stop_lat", "stop_lon"]]
        .to_dict("index")
    )

    # 2. Filter trips for the given route type
    routes_filtrees = feed.routes[feed.routes["route_type"] == route_type]["route_id"]
    trips_filtres = feed.trips[feed.trips["route_id"].isin(routes_filtrees)]

    if trips_filtres.empty:
        print(f"  ⚠ Aucun trip pour route_type={route_type}, mode ignoré")
        return pd.DataFrame()  # Return empty DataFrame

    # 3. Join stop_times with the filtered trips
    stop_times = feed.stop_times.merge(
        trips_filtres[["trip_id"]], on="trip_id", how="inner"
    )
    print(f"  → {len(trips_filtres)} trips, {len(stop_times)} stop_times")

    # 4. Mapping to parent_stations
    stop_times["stop_parent"] = stop_times["stop_id"].map(stop_to_parent)

    # 5. Sort by trip and sequence
    stop_times = stop_times.sort_values(["trip_id", "stop_sequence"])

    # 6. Create consecutive stop pairs
    print("  → Création des paires d'arrêts consécutifs...")
    stop_times["next_stop_parent"] = stop_times.groupby("trip_id")["stop_parent"].shift(
        -1
    )
    pairs = stop_times.dropna(subset=["next_stop_parent"]).copy()

    # 7. Unique key for each pair (all directions combined)
    print("  → Normalisation des paires (tous sens confondus)...")
    pairs["stop_pair"] = pairs.apply(
        lambda row: tuple(sorted([row["stop_parent"], row["next_stop_parent"]])),
        axis=1,
    )

    # 8. Deduplicate to get unique segments
    unique_segments = pairs[["stop_pair"]].drop_duplicates().reset_index(drop=True)
    print(f"  → {len(unique_segments)} tronçons uniques identifiés")

    # 9. Complete with stops infos
    print("  → Enrichissement avec coordonnées et noms...")

    def complete_segment(stop_pair):
        """Complete a segment with the information of the two stops"""
        stop1, stop2 = stop_pair

        # Parents infos
        info1 = parent_info.get(stop1, {})
        info2 = parent_info.get(stop2, {})

        return {
            "id_stop_ori": stop1,
            "id_stop_dest": stop2,
            "name_stop_ori": info1.get("stop_name", ""),
            "name_stop_dest": info2.get("stop_name", ""),
            "lat_ori": info1.get("stop_lat", None),
            "lon_ori": info1.get("stop_lon", None),
            "lat_dest": info2.get("stop_lat", None),
            "lon_dest": info2.get("stop_lon", None),
        }

    infos_completed = unique_segments["stop_pair"].apply(complete_segment)
    df_completed = pd.DataFrame(infos_completed.tolist())
    unique_segments = pd.concat([unique_segments, df_completed], axis=1)

    # 10. Generate ids and geometries
    print("  → Génération des identifiants et géométries...")

    route_type_prefix = (
        "TRAM" if route_type == 0 else "BUS" if route_type == 3 else f"RT{route_type}"
    )
    unique_segments["unique_segment_id"] = [
        f"TU_{route_type_prefix}_{i:06d}" for i in range(len(unique_segments))
    ]

    # LineString geometry
    unique_segments["geometry"] = unique_segments.apply(
        lambda row: (
            LineString(
                [
                    (row["lon_ori"], row["lat_ori"]),
                    (row["lon_dest"], row["lat_dest"]),
                ]
            )
            if all(
                pd.notna(
                    [
                        row["lon_ori"],
                        row["lat_ori"],
                        row["lon_dest"],
                        row["lat_dest"],
                    ]
                )
            )
            else None
        ),
        axis=1,
    )

    # 11. Create GeoDataFrame
    colonnes_finales = [
        "unique_segment_id",
        "id_stop_ori",
        "id_stop_dest",
        "name_stop_ori",
        "name_stop_dest",
        "lat_ori",
        "lon_ori",
        "lat_dest",
        "lon_dest",
        "geometry",
    ]

    gdf = gpd.GeoDataFrame(
        unique_segments[colonnes_finales], geometry="geometry", crs="EPSG:4326"
    )

    # Delete temp col stop_pair
    if "stop_pair" in gdf.columns:
        gdf = gdf.drop(columns=["stop_pair"])

    print(f"✓ {len(gdf)} tronçons uniques créés")
    return gdf


def get_available_modes(feed):
    """
    Get the list of available modes in the GTFS feed
    Args:
        feed: gtfs_kit Feed object
            Loaded GTFS feed
    Returns: list of available modes
    """
    codes = feed.routes["route_type"].astype(int).unique()
    return sorted(code for code in codes if code in ROUTE_TYPE_GTFS)


if __name__ == "__main__":
    GTFS_ZIP_PATH = "data/GTFS_STAR_BUS_METRO_EN_COURS.zip"  # À modifier
    feed = gk.read_feed(GTFS_ZIP_PATH, dist_units="km")

    available_modes = get_available_modes(feed)
    if not available_modes:
        print("⚠ Aucun mode de transport disponible dans le GTFS")

    for mode, mode_name in ROUTE_TYPE_GTFS.items():
        if mode not in available_modes:
            continue
        print(f"\nCréation des tronçons uniques pour le {mode_name}...")
        troncons = create_unique_segments(feed, route_type=mode)

        if troncons is None or troncons.empty:
            continue
        troncons.drop(columns=["geometry"], errors="ignore").to_csv(
            f"data/troncons_uniques_{mode_name.lower()}.csv",
            index=False,
            encoding="utf-8-sig",
            sep=";",
        )
