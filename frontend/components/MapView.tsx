"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Coordinates, Destination, Route } from "@/lib/types";

export interface MapStop {
  id: string;
  name: string;
  day: number;
  coordinates: Coordinates;
}

const OSM_STYLE = {
  version: 8 as const,
  sources: {
    osm: {
      type: "raster" as const,
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 19,
      attribution: '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a>',
    },
  },
  layers: [{ id: "osm", type: "raster" as const, source: "osm" }],
};

export function MapView({ destinations, route, stops, selectedId, onSelect, filter, dayView }: {
  destinations: Destination[];
  route: Route | null;
  stops: MapStop[];
  selectedId: string | null;
  onSelect: (stop: MapStop) => void;
  filter: React.ReactNode;
  dayView: boolean;
}) {
  const { points, legs, lines } = useMemo(() => {
    const known = new Map<string, Coordinates>(destinations.map((city) => [city.name, city.coordinates]));
    const legs = [...(route?.legs ?? []), ...(route?.return_leg ? [route.return_leg] : [])];
    for (const leg of legs) {
      if (leg.origin_coordinates) known.set(leg.origin, leg.origin_coordinates);
      if (leg.destination_coordinates) known.set(leg.destination, leg.destination_coordinates);
    }
    const points = Array.from(known, ([name, coordinates]) => ({ name, position: [coordinates.lng, coordinates.lat] as [number, number] }));
    const lines = legs.flatMap((leg) => {
      const a = known.get(leg.origin);
      const b = known.get(leg.destination);
      return leg.available && a && b ? [[[a.lng, a.lat], [b.lng, b.lat]]] : [];
    });
    return { points, legs, lines };
  }, [destinations, route]);

  const container = useRef<HTMLDivElement>(null);
  const stopMarkers = useRef(new Map<string, import("maplibre-gl").Marker>());
  const [loaded, setLoaded] = useState<{ map: import("maplibre-gl").Map; library: typeof import("maplibre-gl") } | null>(null);
  const [failed, setFailed] = useState(false);
  const hasMap = points.length > 0 && !failed;

  useEffect(() => {
    if (!hasMap) return;
    let cancelled = false;
    let map: import("maplibre-gl").Map | undefined;
    void import("maplibre-gl").then((library) => {
      if (cancelled || !container.current) return;
      library.setWorkerUrl(new URL("maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url).href);
      const created = new library.Map({
        container: container.current, style: OSM_STYLE,
        center: [0, 0], zoom: 2, scrollZoom: false,
      });
      map = created;
      created.once("styledata", () => {
        if (!cancelled) setLoaded({ map: created, library });
      });
    }).catch(() => {
      if (!cancelled) setFailed(true);
    });
    return () => {
      cancelled = true;
      map?.remove();
    };
  }, [hasMap]);

  useEffect(() => {
    if (!loaded || !points.length) return;
    const { map, library } = loaded;
    const markers = stopMarkers.current;
    const cities: import("maplibre-gl").Marker[] = [];
    const start: [number, number] = dayView && stops.length
      ? [stops[0].coordinates.lng, stops[0].coordinates.lat]
      : points[0].position;
    const bounds = new library.LngLatBounds(start, start);
    for (const point of points) {
      if (!dayView) bounds.extend(point.position);
      cities.push(new library.Marker({ color: "#1E5C55" }).setLngLat(point.position)
        .setPopup(new library.Popup().setText(point.name)).addTo(map));
    }
    for (const stop of stops) {
      const position: [number, number] = [stop.coordinates.lng, stop.coordinates.lat];
      bounds.extend(position);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "map-stop";
      button.textContent = String(stop.day);
      button.setAttribute("aria-label", `Day ${stop.day}, ${stop.name}`);
      button.addEventListener("click", () => onSelect(stop));
      const marker = new library.Marker({ element: button }).setLngLat(position)
        .setPopup(new library.Popup({ closeButton: false, offset: 17 }).setText(stop.name)).addTo(map);
      markers.set(stop.id, marker);
    }
    if (lines.length) {
      map.addSource("trip", {
        type: "geojson",
        data: { type: "Feature", properties: {}, geometry: { type: "MultiLineString", coordinates: lines } },
      });
      map.addLayer({ id: "trip-outline", type: "line", source: "trip", paint: {
        "line-color": "#1E5C55", "line-width": 3, "line-dasharray": [1, 1.5],
      } });
    }
    if (points.length > 1 || stops.length) map.fitBounds(bounds, { padding: 45, maxZoom: 12, duration: 0 });
    else map.jumpTo({ center: start, zoom: 9 });

    return () => {
      cities.forEach((marker) => marker.remove());
      markers.forEach((marker) => marker.remove());
      markers.clear();
      if (map.getLayer("trip-outline")) map.removeLayer("trip-outline");
      if (map.getSource("trip")) map.removeSource("trip");
    };
  }, [dayView, lines, loaded, onSelect, points, stops]);

  useEffect(() => {
    if (!loaded) return;
    for (const [id, marker] of stopMarkers.current) {
      marker.getElement().setAttribute("aria-pressed", String(id === selectedId));
      if (id !== selectedId && marker.getPopup().isOpen()) marker.togglePopup();
    }
    const marker = selectedId ? stopMarkers.current.get(selectedId) : undefined;
    if (marker) {
      loaded.map.jumpTo({ center: marker.getLngLat(), zoom: Math.max(11, loaded.map.getZoom()) });
      if (!marker.getPopup().isOpen()) marker.togglePopup();
    }
  }, [dayView, lines, loaded, points, selectedId, stops]);

  if (!points.length && !legs.length) return null;
  return (
    <section id="trip-map" className="overflow-hidden rounded-2xl border border-line bg-white">
      <div className="border-b border-line p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold text-ink">Trip map</h2>
          {filter}
        </div>
        {legs.length ? (
          <ul className="mt-2 space-y-1 text-sm text-muted">
            {legs.map((leg, index) => (
              <li key={`${leg.origin}-${leg.destination}-${index}`}>
                {leg.origin} → {leg.destination} · {leg.available ? `${leg.mode}, about ${leg.duration_hours.toFixed(1)}h` : "route unavailable"}
              </li>
            ))}
          </ul>
        ) : <p className="mt-2 text-sm text-muted">{points.map((point) => point.name).join(", ")}</p>}
        {hasMap && lines.length > 0 && <p className="mt-2 text-xs text-muted">Dashed lines connect stops approximately.</p>}
      </div>
      {hasMap ? <div ref={container} className="h-64 w-full sm:h-80" aria-label="Map of itinerary stops" /> :
        <p className="p-4 text-sm text-muted">Map unavailable. The route details are listed above.</p>}
      {stops.length > 0 && (
        <div className="flex flex-wrap gap-2 border-t border-line p-3" aria-label="Stops on the map">
          {stops.map((stop) => <button key={stop.id} type="button" aria-pressed={stop.id === selectedId}
            onClick={() => onSelect(stop)} className="rounded-full border px-3 py-1.5 text-sm text-brand-primary aria-pressed:bg-selected">
            {stop.name}
          </button>)}
        </div>
      )}
    </section>
  );
}
