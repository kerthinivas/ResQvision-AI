# ResQVision AI

**Agentic AI-Powered Disaster Assessment and Emergency Response System (Hackathon Prototype)**

ResQVision AI is a zero-dependency, locally runnable emergency intelligence dashboard demonstrating how aerial/drone imagery inspection, geospatial context, and a 5-agent reasoning pipeline can assist human disaster responders.

> **Important Prototype Disclaimer:**  
> This application is a time-limited hackathon MVP. **Object detections, bounding boxes, damage severities, geographic coordinates, and nearby facility markers are SIMULATED DEMO outputs** (`data_source: SIMULATED_DEMO`). Real-time satellite feeds, live drone telemetry, GPS georeferencing, and neural-network CV inference are not performed. Uploaded images *do* undergo real client-side HTML5 Canvas pixel inspection (dimensions, luminance, contrast, and color-band ratios) to condition the demo pipeline.

---

## Tech Stack

- **Backend:** Python 3.14 standard library (`http.server.ThreadingHTTPServer`, `json`, `csv`, `hashlib`, `pathlib`)
- **Frontend:** Vanilla HTML5, CSS3, ES6+ JavaScript, HTML5 Canvas (pixel telemetry + bounding-box overlay), and interactive SVG tactical mapping
- **Persistence:** Local JSON store in `data/assessments.json` (auto-seeded with Flood and Earthquake demo scenarios)

No external Node packages, Python pip dependencies, databases, or API keys are required.

---

## Running Locally

```bash
cd resqvision-ai
python server.py --port 8080
```

Then open **http://127.0.0.1:8080** in your browser.

---

## Core Capabilities

1. **Overview Dashboard:** Assessment status, images analysed, simulated objects detected, affected area indicator, priority summary, detection breakdown chart, and recent assessments table.
2. **Image Input & Telemetry:** Drag-and-drop or file-picker upload (`PNG`, `JPG`, `WEBP`, `SVG`) plus 3 built-in offline demo scenarios (`Flood`, `Earthquake`, `Cyclone`), input validation, error handling, image preview, toggleable simulated bounding-box overlay, and measured Canvas pixel telemetry.
3. **5-Agent Sequential Pipeline:**
   - **Vision Analyst:** Organises measured image telemetry and simulated visible object detections.
   - **Damage Analyst:** Categorises building, road/access, and people/vehicle observations with confidence & uncertainty bounds.
   - **Geo Analyst:** Anchors the reported location to illustrative demo zones and nearby demo facilities.
   - **Priority Analyst:** Ranks P1/P2/P3 priorities backed by upstream evidence and uncertainty caveats.
   - **Response Coordinator:** Synthesises a human-review decision-support report.
4. **Interactive Tactical Map View:** Zoom, drag-pan, layer toggles (Affected Zones, Detection Markers, Nearby Facilities), and click-to-inspect markers with clearly labelled `DEMO COORDINATES`.
5. **Data Export:** Download detection records as **CSV** or **GeoJSON** (`object_class`, `bounding_box`, `latitude`, `longitude`, `timestamp`, `confidence`, `data_source: SIMULATED_DEMO`).

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```
