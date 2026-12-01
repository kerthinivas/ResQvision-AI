"""ResQVision AI — Agentic Disaster Assessment Simulation & Export Engine.

This module implements input validation, simulated computer-vision object detections
conditioned on real image pixel telemetry, a logically connected 5-agent analysis
pipeline, and CSV/GeoJSON export utilities.

IMPORTANT HACKATHON DISCLAIMER:
All object detections, damage classifications, geographic coordinates, nearby
facilities, and emergency priority scores produced by this module are SIMULATED
DEMO outputs for decision-support prototyping. Real-time satellite imagery,
live drone telemetry, GPS georeferencing, and neural-network CV inference are
NOT performed here.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any

DISASTER_TYPES = ("Flood", "Earthquake", "Cyclone", "Other")

DATA_SOURCE_LABEL = "SIMULATED_DEMO"
_SAFE_SAMPLE_RE = re.compile(r"^/samples/[A-Za-z0-9_.-]+\.(svg|png|jpe?g|webp)$")
_SAFE_DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

# Illustrative base demo coordinates per disaster type (never claimed as real GPS)
_DEMO_GEO_PROFILES: dict[str, dict[str, Any]] = {
    "Flood": {
        "center_lat": 13.0827,
        "center_lon": 80.2707,
        "terrain_context": "Low-lying coastal alluvial basin with drainage canals and dense residential blocks",
        "primary_hazard": "Surface water inundation and submerged road corridors",
        "facilities": [
            {"name": "Demo District General Hospital", "type": "Hospital", "distance_km": 1.8, "status": "Accessible via North Arterial (Demo)"},
            {"name": "Demo Community Relief Shelter A", "type": "Shelter", "distance_km": 0.9, "status": "Illustrative Staging Point"},
            {"name": "Demo Coastal Helipad Pad-2", "type": "Helipad", "distance_km": 2.4, "status": "Clearance Unverified (Demo)"},
        ],
    },
    "Earthquake": {
        "center_lat": 27.7172,
        "center_lon": 85.3240,
        "terrain_context": "Dense urban valley grid with mid-rise masonry/concrete structures and narrow streets",
        "primary_hazard": "Structural debris fields and potential roadway obstruction",
        "facilities": [
            {"name": "Demo Trauma & Orthopedic Center", "type": "Hospital", "distance_km": 1.5, "status": "Capacity Unverified (Demo)"},
            {"name": "Demo Central Stadium Open Ground", "type": "Shelter", "distance_km": 1.1, "status": "Open Assembly Area (Demo)"},
            {"name": "Demo Fire & Rescue Station 04", "type": "Rescue Base", "distance_km": 2.0, "status": "Illustrative Staging Point"},
        ],
    },
    "Cyclone": {
        "center_lat": 19.8135,
        "center_lon": 85.8312,
        "terrain_context": "Exposed shoreline corridor with corrugated-roof housing, power poles, and coastal roads",
        "primary_hazard": "Wind-stripped roofing, downed utility lines, and storm surge pooling",
        "facilities": [
            {"name": "Demo Cyclone Multi-Purpose Shelter", "type": "Shelter", "distance_km": 0.7, "status": "Illustrative Staging Point"},
            {"name": "Demo Regional Medical Hub", "type": "Hospital", "distance_km": 2.6, "status": "Secondary Route Recommended (Demo)"},
            {"name": "Demo Port Emergency Staging Yard", "type": "Rescue Base", "distance_km": 1.9, "status": "Illustrative Staging Point"},
        ],
    },
    "Other": {
        "center_lat": 18.5204,
        "center_lon": 73.8567,
        "terrain_context": "Mixed peri-urban corridor with arterial roads, structures, and open terrain",
        "primary_hazard": "Localized surface disruption requiring multi-angle human verification",
        "facilities": [
            {"name": "Demo Regional Medical Facility", "type": "Hospital", "distance_km": 2.1, "status": "Illustrative Staging Point"},
            {"name": "Demo Municipal Relief Center", "type": "Shelter", "distance_km": 1.3, "status": "Illustrative Staging Point"},
            {"name": "Demo Emergency Staging Pad", "type": "Helipad", "distance_km": 2.8, "status": "Clearance Unverified (Demo)"},
        ],
    },
}

_DISASTER_DETECTION_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "Flood": [
        {"object_class": "Flooded Building", "category": "building", "severity": "high", "base_conf": 0.78},
        {"object_class": "Submerged Road Segment", "category": "road", "severity": "high", "base_conf": 0.81},
        {"object_class": "Stranded Vehicle", "category": "vehicle", "severity": "medium", "base_conf": 0.72},
        {"object_class": "Standing Water Zone", "category": "hazard", "severity": "high", "base_conf": 0.84},
        {"object_class": "Elevated Roof Cluster", "category": "building", "severity": "medium", "base_conf": 0.75},
        {"object_class": "Possible Person Group", "category": "people", "severity": "high", "base_conf": 0.61},
    ],
    "Earthquake": [
        {"object_class": "Collapsed Structure", "category": "building", "severity": "critical", "base_conf": 0.79},
        {"object_class": "Debris-Blocked Road", "category": "road", "severity": "high", "base_conf": 0.82},
        {"object_class": "Partially Damaged Building", "category": "building", "severity": "medium", "base_conf": 0.74},
        {"object_class": "Damaged Vehicle", "category": "vehicle", "severity": "medium", "base_conf": 0.69},
        {"object_class": "Open Assembly Clearing", "category": "access", "severity": "low", "base_conf": 0.76},
        {"object_class": "Possible Person Group", "category": "people", "severity": "high", "base_conf": 0.58},
    ],
    "Cyclone": [
        {"object_class": "Roof-Damaged Structure", "category": "building", "severity": "high", "base_conf": 0.80},
        {"object_class": "Fallen Tree / Road Blockage", "category": "road", "severity": "high", "base_conf": 0.77},
        {"object_class": "Coastal Surge Pool", "category": "hazard", "severity": "high", "base_conf": 0.75},
        {"object_class": "Displaced Utility Pole", "category": "hazard", "severity": "medium", "base_conf": 0.66},
        {"object_class": "Stranded Boat / Vehicle", "category": "vehicle", "severity": "medium", "base_conf": 0.71},
        {"object_class": "Intact Shelter Structure", "category": "building", "severity": "low", "base_conf": 0.73},
    ],
    "Other": [
        {"object_class": "Affected Structure", "category": "building", "severity": "medium", "base_conf": 0.71},
        {"object_class": "Disrupted Road Segment", "category": "road", "severity": "medium", "base_conf": 0.74},
        {"object_class": "Surface Anomaly Zone", "category": "hazard", "severity": "medium", "base_conf": 0.68},
        {"object_class": "Stationary Vehicle", "category": "vehicle", "severity": "low", "base_conf": 0.65},
        {"object_class": "Clear Access Corridor", "category": "access", "severity": "low", "base_conf": 0.72},
    ],
}


def _safe_int(value: Any, default: int) -> int:
    try:
        num = int(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float) -> float:
    try:
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _sanitize_image_name(raw_name: Any) -> str:
    cleaned = _CONTROL_CHARS_RE.sub("", str(raw_name or "")).strip()
    cleaned = cleaned.replace("\\", "/").split("/")[-1]
    return cleaned[:180]


def _is_valid_image_preview(preview: Any) -> bool:
    if preview in (None, ""):
        return True
    if not isinstance(preview, str) or len(preview) > 2_500_000:
        return False
    return bool(_SAFE_SAMPLE_RE.match(preview) or _SAFE_DATA_URL_RE.match(preview))


def _csv_safe_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection characters in exported CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def validate_analysis_request(payload: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate incoming disaster analysis payload and return (is_valid, errors)."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return False, ["Request payload must be a JSON object."]

    disaster_type = str(payload.get("disaster_type", "")).strip()
    if disaster_type not in DISASTER_TYPES:
        errors.append(
            f"Disaster type must be one of: {', '.join(DISASTER_TYPES)}."
        )

    location = _CONTROL_CHARS_RE.sub(" ", str(payload.get("location", ""))).strip()
    if len(location) < 2:
        errors.append("Location is required (at least 2 characters).")
    elif len(location) > 160:
        errors.append("Location must be 160 characters or fewer.")

    image_name = _sanitize_image_name(payload.get("image_name", ""))
    image_data = payload.get("image_data", "")
    image_preview = payload.get("image_preview", "")
    telemetry = payload.get("telemetry")

    if not image_name and not image_data and not image_preview:
        errors.append("An uploaded or sample disaster image is required.")

    if image_data and isinstance(image_data, str) and len(image_data) > 10_000_000:
        errors.append("Encoded image payload exceeds 10 MB hackathon limit.")

    if not _is_valid_image_preview(image_preview):
        errors.append("Image preview must be a valid image data URL or local sample path.")

    if telemetry is not None:
        if not isinstance(telemetry, dict):
            errors.append("Image telemetry metadata must be an object if provided.")
        else:
            for key in ("width", "height", "file_size_kb", "brightness", "contrast", "water_ratio", "vegetation_ratio", "rubble_tone_ratio"):
                if key in telemetry and telemetry[key] is not None:
                    try:
                        val = float(telemetry[key])
                        if not math.isfinite(val):
                            errors.append(f"Telemetry field '{key}' must be finite.")
                    except (TypeError, ValueError):
                        errors.append(f"Telemetry field '{key}' must be numeric.")

    return len(errors) == 0, errors


def _stable_seed(image_name: str, disaster_type: str, location: str, telemetry: dict[str, Any]) -> int:
    """Create a deterministic seed from inputs so repeated runs on the same image are consistent."""
    raw = json.dumps(
        {
            "image_name": image_name,
            "disaster_type": disaster_type,
            "location": location.lower(),
            "w": telemetry.get("width", 800),
            "h": telemetry.get("height", 600),
            "brightness": round(_safe_float(telemetry.get("brightness"), 0.5), 2),
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _pseudo_unit(seed: int, index: int, salt: int) -> float:
    """Deterministic pseudo-random float in [0, 1) without mutating global random state."""
    val = math.sin(seed * 0.000137 + index * 12.9898 + salt * 78.233) * 43758.5453
    return val - math.floor(val)


def normalize_telemetry(telemetry: dict[str, Any] | None) -> dict[str, Any]:
    """Sanitize actual image telemetry measured client-side via Canvas."""
    t = telemetry if isinstance(telemetry, dict) else {}
    width = min(16384, max(64, _safe_int(t.get("width"), 960)))
    height = min(16384, max(64, _safe_int(t.get("height"), 640)))
    file_size_kb = max(1.0, round(_safe_float(t.get("file_size_kb"), 128.0), 1))
    brightness = min(1.0, max(0.0, _safe_float(t.get("brightness"), 0.48)))
    contrast = min(1.0, max(0.0, _safe_float(t.get("contrast"), 0.36)))
    water_ratio = min(1.0, max(0.0, _safe_float(t.get("water_ratio"), 0.24)))
    vegetation_ratio = min(1.0, max(0.0, _safe_float(t.get("vegetation_ratio"), 0.18)))
    rubble_tone_ratio = min(1.0, max(0.0, _safe_float(t.get("rubble_tone_ratio"), 0.31)))

    return {
        "width": width,
        "height": height,
        "aspect_ratio": round(width / height, 2),
        "file_size_kb": file_size_kb,
        "mime_type": _CONTROL_CHARS_RE.sub("", str(t.get("mime_type") or "image/png"))[:64],
        "brightness": round(brightness, 3),
        "contrast": round(contrast, 3),
        "water_ratio": round(water_ratio, 3),
        "vegetation_ratio": round(vegetation_ratio, 3),
        "rubble_tone_ratio": round(rubble_tone_ratio, 3),
        "measurement_source": "CLIENT_CANVAS_PIXEL_STATS",
    }


def generate_simulated_detections(
    image_name: str,
    disaster_type: str,
    location: str,
    telemetry: dict[str, Any],
    timestamp: str,
) -> list[dict[str, Any]]:
    """Generate clearly labeled SIMULATED_DEMO detections conditioned on telemetry."""
    seed = _stable_seed(image_name, disaster_type, location, telemetry)
    templates = _DISASTER_DETECTION_TEMPLATES[disaster_type]
    geo = _DEMO_GEO_PROFILES[disaster_type]

    # Condition detection count slightly on contrast and image size (6 to 9 detections)
    count = 6 + int(round(telemetry["contrast"] * 3))
    count = max(5, min(9, count))

    detections: list[dict[str, Any]] = []
    width = telemetry["width"]
    height = telemetry["height"]

    # Small deterministic location offset so different locations yield distinct demo coords
    loc_hash = sum(ord(ch) for ch in location) % 100
    base_lat = geo["center_lat"] + (loc_hash - 50) * 0.0004
    base_lon = geo["center_lon"] + ((loc_hash * 7) % 100 - 50) * 0.0004

    for idx in range(count):
        tpl = templates[idx % len(templates)]
        rx = _pseudo_unit(seed, idx, 1)
        ry = _pseudo_unit(seed, idx, 2)
        rw = _pseudo_unit(seed, idx, 3)
        rh = _pseudo_unit(seed, idx, 4)
        rc = _pseudo_unit(seed, idx, 5)

        # Normalized bounding box [0..1] kept neatly inside frame margins
        box_w = round(0.11 + rw * 0.16, 3)
        box_h = round(0.10 + rh * 0.16, 3)
        x_norm = round(0.06 + rx * (0.86 - box_w), 3)
        y_norm = round(0.08 + ry * (0.84 - box_h), 3)

        px_x = int(round(x_norm * width))
        px_y = int(round(y_norm * height))
        px_w = int(round(box_w * width))
        px_h = int(round(box_h * height))

        # Adjust simulated confidence by brightness & contrast realism
        visibility_penalty = 0.08 if telemetry["brightness"] < 0.22 or telemetry["brightness"] > 0.88 else 0.0
        conf = round(max(0.42, min(0.91, tpl["base_conf"] + (rc - 0.5) * 0.12 - visibility_penalty)), 2)

        # Map bounding box center to illustrative DEMO coordinates
        center_x = x_norm + box_w / 2.0
        center_y = y_norm + box_h / 2.0
        demo_lat = round(base_lat + (0.5 - center_y) * 0.012, 6)
        demo_lon = round(base_lon + (center_x - 0.5) * 0.014, 6)

        detections.append(
            {
                "id": f"det-{idx + 1:02d}",
                "object_class": tpl["object_class"],
                "category": tpl["category"],
                "severity": tpl["severity"],
                "bbox_norm": [x_norm, y_norm, box_w, box_h],
                "bbox_px": [px_x, px_y, px_w, px_h],
                "bounding_box": f"[{px_x}, {px_y}, {px_x + px_w}, {px_y + px_h}]",
                "latitude": demo_lat,
                "longitude": demo_lon,
                "timestamp": timestamp,
                "confidence": conf,
                "data_source": DATA_SOURCE_LABEL,
                "coordinate_status": "DEMO_ILLUSTRATIVE_ONLY",
            }
        )

    return detections


def _run_vision_analyst(
    image_name: str,
    disaster_type: str,
    telemetry: dict[str, Any],
    detections: list[dict[str, Any]],
) -> dict[str, Any]:
    """Agent 1: Organizes actual image pixel telemetry + simulated visible object observations."""
    class_counts: dict[str, int] = {}
    category_counts: dict[str, int] = {}
    for det in detections:
        class_counts[det["object_class"]] = class_counts.get(det["object_class"], 0) + 1
        category_counts[det["category"]] = category_counts.get(det["category"], 0) + 1

    avg_conf = round(sum(d["confidence"] for d in detections) / max(1, len(detections)), 2)
    visibility_note = (
        "Low ambient luminance detected in uploaded frame; visual certainty reduced."
        if telemetry["brightness"] < 0.25
        else "Adequate frame contrast for visual review."
        if telemetry["contrast"] >= 0.25
        else "Low contrast / hazy texture measured; fine debris boundaries may be obscured."
    )

    findings = [
        f"Measured actual image resolution {telemetry['width']}x{telemetry['height']} px ({telemetry['file_size_kb']} KB).",
        f"Color telemetry: water-hue {round(telemetry['water_ratio'] * 100, 1)}%, "
        f"rubble/sediment tone {round(telemetry['rubble_tone_ratio'] * 100, 1)}%, "
        f"vegetation {round(telemetry['vegetation_ratio'] * 100, 1)}%.",
        f"Simulated Vision pass generated {len(detections)} illustrative object markers across {len(class_counts)} classes for {disaster_type}.",
        visibility_note,
    ]

    return {
        "agent_id": "vision_analyst",
        "name": "Vision Analyst",
        "role": "Organises visible object observations",
        "status": "completed",
        "is_simulated": True,
        "summary": (
            f"Catalogued {len(detections)} simulated objects ({', '.join(f'{k}: {v}' for k, v in list(class_counts.items())[:3])}) "
            f"alongside measured pixel stats ({telemetry['width']}x{telemetry['height']} px)."
        ),
        "input_used": f"Uploaded image '{image_name}' + client Canvas pixel statistics",
        "findings": findings,
        "metrics": {
            "total_objects": len(detections),
            "class_counts": class_counts,
            "category_counts": category_counts,
            "mean_simulated_confidence": avg_conf,
        },
        "handoff_to": "Damage Analyst",
    }


def _run_damage_analyst(
    disaster_type: str,
    telemetry: dict[str, Any],
    detections: list[dict[str, Any]],
    vision_out: dict[str, Any],
) -> dict[str, Any]:
    """Agent 2: Categorizes structural, road, and people/vehicle damage with uncertainty."""
    cats = vision_out["metrics"]["category_counts"]
    building_hits = [d for d in detections if d["category"] == "building"]
    road_hits = [d for d in detections if d["category"] == "road"]
    people_vehicle_hits = [d for d in detections if d["category"] in ("people", "vehicle")]
    hazard_hits = [d for d in detections if d["category"] == "hazard"]

    critical_count = sum(1 for d in detections if d["severity"] == "critical")
    high_count = sum(1 for d in detections if d["severity"] == "high")

    # Compute illustrative affected-area percentage conditioned on telemetry & high-severity detections
    affected_pct = min(
        86,
        max(
            18,
            int(
                round(
                    22
                    + (high_count * 6)
                    + (critical_count * 12)
                    + (telemetry["water_ratio"] * 20 if disaster_type == "Flood" else telemetry["rubble_tone_ratio"] * 18)
                )
            ),
        ),
    )

    if critical_count >= 1 or affected_pct >= 62:
        severity_band = "Severe (Simulated)"
    elif high_count >= 3 or affected_pct >= 40:
        severity_band = "Moderate-to-High (Simulated)"
    else:
        severity_band = "Localized / Moderate (Simulated)"

    uncertainty_pct = min(45, max(14, int(round((1.0 - vision_out["metrics"]["mean_simulated_confidence"]) * 100))))

    building_obs = (
        f"{len(building_hits)} simulated structure detection{'s' if len(building_hits) != 1 else ''} "
        f"({', '.join(sorted({d['object_class'] for d in building_hits}))}). "
        f"Roofline/footprint deformation requires oblique or ground confirmation."
        if building_hits
        else "No major building anomalies flagged in simulated overlay; roof-level inspection still advised."
    )
    road_obs = (
        f"{len(road_hits)} simulated roadway corridor interruption{'s' if len(road_hits) != 1 else ''} "
        f"({', '.join(sorted({d['object_class'] for d in road_hits}))}). "
        f"Vehicle passability cannot be verified from a single overhead/2D frame."
        if road_hits
        else "No blocked primary road segments flagged in simulated pass; secondary alleys unverified."
    )
    people_vehicle_obs = (
        f"{len(people_vehicle_hits)} simulated mobility/human-presence indicator{'s' if len(people_vehicle_hits) != 1 else ''} "
        f"({', '.join(sorted({d['object_class'] for d in people_vehicle_hits}))}). Treat as unconfirmed leads only."
        if people_vehicle_hits
        else "No people or vehicles isolated in simulated detections; small targets may fall below image resolution."
    )

    visible_obs = [
        f"Estimated illustrative affected footprint: ~{affected_pct}% of analysed frame.",
        f"{len(hazard_hits)} environmental hazard zone(s) and {len(building_hits)} structure-related marker(s) flagged.",
        f"Overall simulated severity classification: {severity_band}.",
    ]

    limitations = [
        "Object detections and damage severities are SIMULATED DEMO outputs, not real computer-vision inference.",
        "Single 2D image cannot reveal interior structural integrity, foundation cracks, or water depth.",
        f"Estimated visual uncertainty margin: ±{uncertainty_pct}% due to angle, shadows, and lack of pre-disaster baseline imagery.",
    ]

    return {
        "agent_id": "damage_analyst",
        "name": "Damage Analyst",
        "role": "Categorises observed damage and uncertainty",
        "status": "completed",
        "is_simulated": True,
        "summary": (
            f"Classified simulated impact as {severity_band} (~{affected_pct}% frame footprint, ±{uncertainty_pct}% uncertainty) "
            f"from {cats.get('building', 0)} building and {cats.get('road', 0)} road markers."
        ),
        "input_used": f"Vision Analyst output ({len(detections)} detections, mean confidence {vision_out['metrics']['mean_simulated_confidence']})",
        "assessment": {
            "severity_band": severity_band,
            "affected_area_pct": affected_pct,
            "confidence_pct": round(vision_out["metrics"]["mean_simulated_confidence"] * 100),
            "uncertainty_pct": uncertainty_pct,
            "visible_observations": visible_obs,
            "building_observations": building_obs,
            "road_access_observations": road_obs,
            "people_vehicle_observations": people_vehicle_obs,
            "limitations": limitations,
        },
        "handoff_to": "Geo Analyst",
    }


def _run_geo_analyst(
    disaster_type: str,
    location: str,
    detections: list[dict[str, Any]],
) -> dict[str, Any]:
    """Agent 3: Organizes user-supplied location, illustrative zones, and nearby demo facilities."""
    profile = _DEMO_GEO_PROFILES[disaster_type]
    avg_lat = round(sum(d["latitude"] for d in detections) / max(1, len(detections)), 6)
    avg_lon = round(sum(d["longitude"] for d in detections) / max(1, len(detections)), 6)

    # Illustrative SVG-ready normalized polygons for the tactical map view
    zones = [
        {
            "id": "zone-high",
            "label": "High-Impact Sector (Demo)",
            "level": "high",
            "summary": f"Cluster of {sum(1 for d in detections if d['severity'] in ('critical', 'high'))} high/critical simulated markers",
            "polygon_norm": [[0.18, 0.22], [0.58, 0.18], [0.64, 0.56], [0.24, 0.62]],
        },
        {
            "id": "zone-mod",
            "label": "Secondary Assessment Buffer (Demo)",
            "level": "medium",
            "summary": "Surrounding perimeter requiring access verification",
            "polygon_norm": [[0.52, 0.42], [0.86, 0.36], [0.88, 0.80], [0.46, 0.82]],
        },
        {
            "id": "zone-corridor",
            "label": "Illustrative Access Corridor (Demo)",
            "level": "access",
            "summary": "Proposed reconnaissance approach for human field teams",
            "polygon_norm": [[0.08, 0.72], [0.42, 0.66], [0.48, 0.88], [0.10, 0.90]],
        },
    ]

    facilities = []
    offsets = [[0.84, 0.18], [0.14, 0.82], [0.78, 0.84]]
    for idx, fac in enumerate(profile["facilities"]):
        ox, oy = offsets[idx % len(offsets)]
        facilities.append(
            {
                **fac,
                "pos_norm": [ox, oy],
                "demo_lat": round(avg_lat + (0.5 - oy) * 0.02, 6),
                "demo_lon": round(avg_lon + (ox - 0.5) * 0.024, 6),
                "data_source": DATA_SOURCE_LABEL,
            }
        )

    return {
        "agent_id": "geo_analyst",
        "name": "Geo Analyst",
        "role": "Organises location and geographic context",
        "status": "completed",
        "is_simulated": True,
        "summary": (
            f"Anchored '{location}' to illustrative demo centroid ({avg_lat}, {avg_lon}) with "
            f"{len(zones)} affected zones and {len(facilities)} nearby demo facilities."
        ),
        "input_used": f"User location '{location}', disaster type '{disaster_type}', and {len(detections)} marker positions",
        "geo_context": {
            "reported_location": location,
            "demo_center_lat": avg_lat,
            "demo_center_lon": avg_lon,
            "coordinate_disclaimer": "DEMO COORDINATES ONLY — Illustrative layout without real satellite georeferencing or GPS accuracy.",
            "terrain_context": profile["terrain_context"],
            "primary_hazard": profile["primary_hazard"],
            "zones": zones,
            "facilities": facilities,
        },
        "handoff_to": "Priority Analyst",
    }


def _run_priority_analyst(
    disaster_type: str,
    detections: list[dict[str, Any]],
    damage_out: dict[str, Any],
    geo_out: dict[str, Any],
) -> dict[str, Any]:
    """Agent 4: Categorizes response priorities backed by explicit upstream evidence and uncertainty."""
    assess = damage_out["assessment"]
    people_hits = [d for d in detections if d["category"] == "people"]
    building_hits = [d for d in detections if d["category"] == "building"]
    road_hits = [d for d in detections if d["category"] == "road"]

    categories: list[dict[str, Any]] = []

    if people_hits or any(d["severity"] == "critical" for d in detections):
        categories.append(
            {
                "priority": "P1 - Immediate Human Verification",
                "level": "critical",
                "evidence": (
                    f"{len(people_hits)} possible human-presence marker(s) and "
                    f"{sum(1 for d in detections if d['severity'] == 'critical')} critical structural marker(s) in simulated pass."
                ),
                "uncertainty": f"Low-to-moderate target confidence (~{assess['confidence_pct']}%); overhead imagery cannot confirm occupancy.",
            }
        )

    categories.append(
        {
            "priority": "P2 - Access Route & Corridor Check",
            "level": "high",
            "evidence": (
                f"{len(road_hits)} road/access disruption marker(s) near '{geo_out['geo_context']['reported_location']}' "
                f"affecting illustrative corridor toward {geo_out['geo_context']['facilities'][0]['name']}."
            ),
            "uncertainty": "Passability for heavy emergency vehicles is unconfirmed without ground scouting.",
        }
    )

    categories.append(
        {
            "priority": "P3 - Structural & Hazard Triage",
            "level": "medium",
            "evidence": (
                f"{len(building_hits)} building marker(s) contributing to ~{assess['affected_area_pct']}% illustrative impact footprint "
                f"for {disaster_type}."
            ),
            "uncertainty": f"±{assess['uncertainty_pct']}% assessment uncertainty; lacks multi-angle or pre-event baseline.",
        }
    )

    overall_priority = "High Priority (Human Review)" if assess["affected_area_pct"] >= 45 or people_hits else "Elevated Monitoring (Human Review)"

    reasons = [
        f"Simulated impact footprint reached ~{assess['affected_area_pct']}% ({assess['severity_band']}).",
        f"Damage Analyst flagged {len(building_hits)} building observation(s) and {len(road_hits)} road disruption(s).",
        f"Geo Analyst identified proximity to {len(geo_out['geo_context']['facilities'])} illustrative staging/medical facilities.",
    ]

    return {
        "agent_id": "priority_analyst",
        "name": "Priority Analyst",
        "role": "Categorises assessment priorities with evidence and uncertainty",
        "status": "completed",
        "is_simulated": True,
        "summary": (
            f"Assigned '{overall_priority}' across {len(categories)} priority tiers with explicit uncertainty caveats (±{assess['uncertainty_pct']}%)."
        ),
        "input_used": f"Damage Analyst ({assess['severity_band']}) + Geo Analyst ({geo_out['geo_context']['reported_location']})",
        "overall_priority": overall_priority,
        "priority_categories": categories,
        "reasons": reasons,
        "handoff_to": "Response Coordinator",
    }


def _run_response_coordinator(
    disaster_type: str,
    location: str,
    vision_out: dict[str, Any],
    damage_out: dict[str, Any],
    geo_out: dict[str, Any],
    priority_out: dict[str, Any],
) -> dict[str, Any]:
    """Agent 5: Synthesizes all 4 upstream agents into a human-review decision-support report."""
    assess = damage_out["assessment"]
    geo_ctx = geo_out["geo_context"]
    total_objs = vision_out["metrics"]["total_objects"]

    situation_summary = (
        f"[SIMULATED DEMO REPORT] Preliminary {disaster_type.lower()} assessment for '{location}'. "
        f"Combining measured frame telemetry with {total_objs} simulated object markers, the pipeline estimates a "
        f"{assess['severity_band']} impact (~{assess['affected_area_pct']}% illustrative frame coverage) and assigns "
        f"'{priority_out['overall_priority']}'. All spatial coordinates and object detections are simulated for prototype demonstration."
    )

    key_observations = [
        vision_out["summary"],
        assess["building_observations"],
        assess["road_access_observations"],
        assess["people_vehicle_observations"],
        f"Geographic Context (Demo): {geo_ctx['terrain_context']}.",
    ]

    recommended_next_steps = [
        "Human Review First: Have a trained disaster analyst inspect the uploaded image alongside local ground reports before acting on any flagged markers.",
        f"Verify Access Routes: Cross-check the {disaster_type.lower()} disruption zones with local municipal or transport authorities before dispatching vehicles.",
        "Collect Ground / Multi-Angle Confirmation: Where safe, pair single-frame aerial imagery with drone oblique passes or verified field check-ins.",
        "Validate Nearby Facilities: Confirm operational status and capacity of nearby shelters/hospitals through official emergency coordination channels.",
    ]

    limitations = [
        *assess["limitations"],
        geo_ctx["coordinate_disclaimer"],
        "Recommendations above are general decision-support suggestions for human review, NOT definitive real-world emergency directives.",
    ]

    data_confidence = {
        "score_pct": assess["confidence_pct"],
        "uncertainty_pct": assess["uncertainty_pct"],
        "label": f"{assess['confidence_pct']}% Simulated Confidence (±{assess['uncertainty_pct']}% Uncertainty)",
        "basis": "Derived from uploaded image pixel visibility/contrast telemetry and synthetic demo model priors.",
    }

    report = {
        "situation_summary": situation_summary,
        "key_observations": key_observations,
        "priority_categories": priority_out["priority_categories"],
        "reasons_for_prioritisation": priority_out["reasons"],
        "recommended_next_steps": recommended_next_steps,
        "limitations": limitations,
        "data_confidence": data_confidence,
        "disclaimer": "SIMULATED DEMO OUTPUT — For hackathon decision-support demonstration only. Not validated for live emergency dispatch.",
    }

    return {
        "agent_id": "response_coordinator",
        "name": "Response Coordinator",
        "role": "Combines agent outputs into a human-review response report",
        "status": "completed",
        "is_simulated": True,
        "summary": (
            f"Compiled human-review decision-support brief for '{location}' ({priority_out['overall_priority']}, "
            f"{data_confidence['score_pct']}% simulated confidence)."
        ),
        "input_used": "Outputs from Vision Analyst, Damage Analyst, Geo Analyst, and Priority Analyst",
        "report": report,
        "handoff_to": "Human Emergency Coordinator",
    }


def run_assessment_pipeline(payload: dict[str, Any], assessment_id: str | None = None) -> dict[str, Any]:
    """Execute the complete 5-agent disaster assessment workflow and return the structured record."""
    disaster_type = str(payload["disaster_type"]).strip()
    location = _CONTROL_CHARS_RE.sub(" ", str(payload["location"])).strip()
    image_name = _sanitize_image_name(payload.get("image_name")) or "uploaded_scene.png"
    raw_preview = payload.get("image_preview")
    image_preview = raw_preview if _is_valid_image_preview(raw_preview) and raw_preview else ""
    telemetry = normalize_telemetry(payload.get("telemetry"))
    timestamp = datetime.now(timezone.utc).isoformat()
    record_id = assessment_id or f"asmt-{uuid.uuid4().hex[:8]}"

    detections = generate_simulated_detections(
        image_name=image_name,
        disaster_type=disaster_type,
        location=location,
        telemetry=telemetry,
        timestamp=timestamp,
    )

    vision_out = _run_vision_analyst(image_name, disaster_type, telemetry, detections)
    damage_out = _run_damage_analyst(disaster_type, telemetry, detections, vision_out)
    geo_out = _run_geo_analyst(disaster_type, location, detections)
    priority_out = _run_priority_analyst(disaster_type, detections, damage_out, geo_out)
    coordinator_out = _run_response_coordinator(
        disaster_type, location, vision_out, damage_out, geo_out, priority_out
    )

    return {
        "id": record_id,
        "created_at": timestamp,
        "status": "completed",
        "is_simulated": True,
        "data_source": DATA_SOURCE_LABEL,
        "disaster_type": disaster_type,
        "location": location,
        "image_name": image_name,
        "image_preview": image_preview,
        "telemetry": telemetry,
        "detections": detections,
        "damage_assessment": damage_out["assessment"],
        "geo_context": geo_out["geo_context"],
        "overall_priority": priority_out["overall_priority"],
        "response_report": coordinator_out["report"],
        "agents": [
            vision_out,
            damage_out,
            geo_out,
            priority_out,
            coordinator_out,
        ],
    }


def export_detections_csv(assessment: dict[str, Any]) -> str:
    """Serialize detection records of an assessment into CSV format."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "assessment_id",
            "disaster_type",
            "location",
            "object_class",
            "bounding_box",
            "latitude",
            "longitude",
            "timestamp",
            "confidence",
            "data_source",
        ]
    )
    for det in assessment.get("detections", []):
        writer.writerow(
            [
                _csv_safe_cell(assessment.get("id", "")),
                _csv_safe_cell(assessment.get("disaster_type", "")),
                _csv_safe_cell(assessment.get("location", "")),
                _csv_safe_cell(det.get("object_class", "")),
                _csv_safe_cell(det.get("bounding_box", "")),
                _csv_safe_cell(det.get("latitude", "")),
                _csv_safe_cell(det.get("longitude", "")),
                _csv_safe_cell(det.get("timestamp", "")),
                _csv_safe_cell(det.get("confidence", "")),
                _csv_safe_cell(det.get("data_source", DATA_SOURCE_LABEL)),
            ]
        )
    return output.getvalue()


def export_detections_geojson(assessment: dict[str, Any]) -> dict[str, Any]:
    """Serialize detection records and illustrative zones into a GeoJSON FeatureCollection."""
    features: list[dict[str, Any]] = []

    for det in assessment.get("detections", []):
        features.append(
            {
                "type": "Feature",
                "id": det.get("id"),
                "geometry": {
                    "type": "Point",
                    "coordinates": [det.get("longitude"), det.get("latitude")],
                },
                "properties": {
                    "feature_kind": "detection_marker",
                    "assessment_id": assessment.get("id"),
                    "disaster_type": assessment.get("disaster_type"),
                    "location": assessment.get("location"),
                    "object_class": det.get("object_class"),
                    "severity": det.get("severity"),
                    "bounding_box": det.get("bounding_box"),
                    "latitude": det.get("latitude"),
                    "longitude": det.get("longitude"),
                    "timestamp": det.get("timestamp"),
                    "confidence": det.get("confidence"),
                    "data_source": det.get("data_source", DATA_SOURCE_LABEL),
                    "coordinate_disclaimer": "DEMO COORDINATES ONLY - NOT REAL GEOREFERENCING",
                },
            }
        )

    geo_ctx = assessment.get("geo_context", {})
    center_lat = _safe_float(geo_ctx.get("demo_center_lat"), 0.0)
    center_lon = _safe_float(geo_ctx.get("demo_center_lon"), 0.0)

    for zone in geo_ctx.get("zones", []):
        ring = [
            [
                round(center_lon + (nx - 0.5) * 0.014, 6),
                round(center_lat + (0.5 - ny) * 0.012, 6),
            ]
            for nx, ny in zone.get("polygon_norm", [])
        ]
        if ring:
            ring.append(ring[0])
            features.append(
                {
                    "type": "Feature",
                    "id": zone.get("id"),
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [ring],
                    },
                    "properties": {
                        "feature_kind": "affected_zone_demo",
                        "label": zone.get("label"),
                        "level": zone.get("level"),
                        "summary": zone.get("summary"),
                        "data_source": DATA_SOURCE_LABEL,
                        "coordinate_disclaimer": "DEMO COORDINATES ONLY - NOT REAL GEOREFERENCING",
                    },
                }
            )

    for fac in geo_ctx.get("facilities", []):
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [fac.get("demo_lon"), fac.get("demo_lat")],
                },
                "properties": {
                    "feature_kind": "nearby_facility_demo",
                    "name": fac.get("name"),
                    "facility_type": fac.get("type"),
                    "distance_km_demo": fac.get("distance_km"),
                    "status": fac.get("status"),
                    "data_source": DATA_SOURCE_LABEL,
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "name": f"resqvision_{assessment.get('id', 'demo')}",
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "data_source": DATA_SOURCE_LABEL,
            "disclaimer": "All coordinates, detections, and facility markers are SIMULATED DEMO outputs.",
        },
        "features": features,
    }


def build_seed_assessments() -> list[dict[str, Any]]:
    """Build initial demo assessments so the dashboard shows realistic demo state on first boot."""
    flood_seed = run_assessment_pipeline(
        {
            "disaster_type": "Flood",
            "location": "Coastal Basin Sector 4 (Demo Scenario)",
            "image_name": "flood_coastal_demo.svg",
            "image_preview": "/samples/flood_coastal_demo.svg",
            "telemetry": {
                "width": 960,
                "height": 600,
                "file_size_kb": 42.5,
                "mime_type": "image/svg+xml",
                "brightness": 0.44,
                "contrast": 0.41,
                "water_ratio": 0.46,
                "vegetation_ratio": 0.14,
                "rubble_tone_ratio": 0.22,
            },
        },
        assessment_id="demo-flood-01",
    )

    quake_seed = run_assessment_pipeline(
        {
            "disaster_type": "Earthquake",
            "location": "Old Market Urban Grid (Demo Scenario)",
            "image_name": "earthquake_urban_demo.svg",
            "image_preview": "/samples/earthquake_urban_demo.svg",
            "telemetry": {
                "width": 960,
                "height": 600,
                "file_size_kb": 48.2,
                "mime_type": "image/svg+xml",
                "brightness": 0.51,
                "contrast": 0.49,
                "water_ratio": 0.06,
                "vegetation_ratio": 0.11,
                "rubble_tone_ratio": 0.58,
            },
        },
        assessment_id="demo-quake-02",
    )

    return [flood_seed, quake_seed]
