(() => {
  "use strict";

  const AGENT_SHELL = [
    { agent_id: "vision_analyst", name: "Vision Analyst", role: "Organises visible object observations" },
    { agent_id: "damage_analyst", name: "Damage Analyst", role: "Categorises observed damage and uncertainty" },
    { agent_id: "geo_analyst", name: "Geo Analyst", role: "Organises location and geographic context" },
    { agent_id: "priority_analyst", name: "Priority Analyst", role: "Categorises assessment priorities with evidence and uncertainty" },
    { agent_id: "response_coordinator", name: "Response Coordinator", role: "Combines agent outputs into a human-review response report" },
  ];

  const SAMPLES = {
    flood: {
      url: "/samples/flood_coastal_demo.svg",
      name: "flood_coastal_demo.svg",
      disasterType: "Flood",
      location: "Coastal Basin Sector 4 (Demo)",
    },
    earthquake: {
      url: "/samples/earthquake_urban_demo.svg",
      name: "earthquake_urban_demo.svg",
      disasterType: "Earthquake",
      location: "Old Market Urban Grid (Demo)",
    },
    cyclone: {
      url: "/samples/cyclone_harbor_demo.svg",
      name: "cyclone_harbor_demo.svg",
      disasterType: "Cyclone",
      location: "East Harbor Road Corridor (Demo)",
    },
  };

  const VIEW_META = {
    overview: {
      title: "Overview Dashboard",
      subtitle: "Multi-agent disaster decision-support prototype — simulated detections & demo georeferencing",
    },
    analyze: {
      title: "Image Input & Analysis",
      subtitle: "Upload disaster imagery, inspect Canvas pixel telemetry, and run the 5-agent assessment pipeline",
    },
    "damage-map": {
      title: "Damage Assessment & Tactical Map",
      subtitle: "Structured impact observations, uncertainty bounds, and illustrative DEMO coordinate mapping",
    },
    agents: {
      title: "Agentic AI Workflow",
      subtitle: "Connected 5-agent reasoning trace showing inputs, structured outputs, and handoffs",
    },
    report: {
      title: "Human-Review Response Report & Export",
      subtitle: "Decision-support summary with general next-step suggestions and CSV / GeoJSON downloads",
    },
  };

  const state = {
    assessments: [],
    activeId: null,
    currentView: "overview",
    draftImage: null, // { name, previewDataUrl, telemetry }
    isAnalyzing: false,
    progressStages: AGENT_SHELL.map((a) => ({ ...a, status: "pending", summary: "Waiting to run..." })),
    map: {
      zoom: 1,
      panX: 0,
      panY: 0,
      showZones: true,
      showDetections: true,
      showFacilities: true,
      selectedItemId: null,
    },
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showGlobalAlert(message, isSuccess = false) {
    const box = $("global-alert");
    const txt = $("global-alert-text");
    txt.textContent = message;
    box.style.background = isSuccess ? "rgba(52, 211, 153, 0.14)" : "";
    box.style.borderColor = isSuccess ? "rgba(52, 211, 153, 0.4)" : "";
    box.style.color = isSuccess ? "#a7f3d0" : "";
    box.classList.remove("hidden");
  }

  function hideGlobalAlert() {
    $("global-alert").classList.add("hidden");
  }

  function getActiveAssessment() {
    if (!state.assessments.length) return null;
    return state.assessments.find((a) => a.id === state.activeId) || state.assessments[0];
  }

  function formatTimestamp(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return iso;
    }
  }

  function severityBadgeClass(level) {
    const l = String(level || "").toLowerCase();
    if (l.includes("critical") || l.includes("severe")) return "badge-danger";
    if (l.includes("high") || l.includes("moderate-to-high")) return "badge-warning";
    if (l.includes("medium") || l.includes("elevated")) return "badge-cyan";
    return "badge-success";
  }

  // Navigation
  function switchView(viewName) {
    if (!VIEW_META[viewName]) return;
    state.currentView = viewName;

    document.querySelectorAll(".view-section").forEach((el) => el.classList.remove("active"));
    const target = $(`view-${viewName}`);
    if (target) target.classList.add("active");

    document.querySelectorAll(".nav-item").forEach((btn) => {
      const isCurrent = btn.dataset.view === viewName;
      btn.classList.toggle("active", isCurrent);
      if (isCurrent) {
        btn.setAttribute("aria-current", "page");
      } else {
        btn.removeAttribute("aria-current");
      }
    });

    $("topbar-title").textContent = VIEW_META[viewName].title;
    $("topbar-subtitle").textContent = VIEW_META[viewName].subtitle;

    closeMobileSidebar();
    if (viewName === "analyze") {
      requestAnimationFrame(drawPreviewBoundingBoxes);
    }
  }

  function openMobileSidebar() {
    $("sidebar").classList.add("open");
    $("sidebar-backdrop").classList.add("visible");
    $("btn-mobile-menu").setAttribute("aria-expanded", "true");
  }

  function closeMobileSidebar() {
    $("sidebar").classList.remove("open");
    $("sidebar-backdrop").classList.remove("visible");
    $("btn-mobile-menu").setAttribute("aria-expanded", "false");
  }

  // API Helpers
  async function apiRequest(url, options = {}) {
    const res = await fetch(url, options);
    const contentType = res.headers.get("content-type") || "";
    const isJson = contentType.includes("application/json");
    const data = isJson ? await res.json() : await res.text();
    if (!res.ok) {
      const msg = (isJson && data && data.error) ? data.error : `Request failed (${res.status})`;
      throw new Error(msg);
    }
    return data;
  }

  async function loadAssessments() {
    try {
      const data = await apiRequest("/api/assessments");
      state.assessments = Array.isArray(data.assessments) ? data.assessments : [];
      if (!state.activeId || !state.assessments.some((a) => a.id === state.activeId)) {
        state.activeId = state.assessments[0]?.id || null;
      }
      renderAll();
    } catch (err) {
      showGlobalAlert(`Could not load assessments: ${err.message}`);
    }
  }

  // Client-side Canvas Pixel Telemetry Extractor
  function analyzeImagePixels(imgSrc, fileSizeBytes, mimeType) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        const origW = img.naturalWidth || img.width || 960;
        const origH = img.naturalHeight || img.height || 600;

        // 1. Sample pixel statistics on an offscreen 128x128 canvas
        const sampleCanvas = document.createElement("canvas");
        const sw = 128;
        const sh = Math.max(48, Math.round((origH / origW) * sw));
        sampleCanvas.width = sw;
        sampleCanvas.height = sh;
        const sctx = sampleCanvas.getContext("2d", { willReadFrequently: true });
        sctx.drawImage(img, 0, 0, sw, sh);
        const { data } = sctx.getImageData(0, 0, sw, sh);

        let lumSum = 0;
        let lumSqSum = 0;
        let waterCount = 0;
        let vegCount = 0;
        let rubbleCount = 0;
        const totalPixels = sw * sh;

        for (let i = 0; i < data.length; i += 4) {
          const r = data[i] / 255;
          const g = data[i + 1] / 255;
          const b = data[i + 2] / 255;
          const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
          lumSum += lum;
          lumSqSum += lum * lum;

          const maxC = Math.max(r, g, b);
          const minC = Math.min(r, g, b);
          const sat = maxC - minC;

          if (b > r * 1.18 && b > g * 1.02 && b > 0.2) {
            waterCount += 1;
          } else if (g > r * 1.08 && g > b * 1.08 && g > 0.18) {
            vegCount += 1;
          } else if (sat < 0.16 && lum > 0.15 && lum < 0.78) {
            rubbleCount += 1;
          }
        }

        const brightness = lumSum / totalPixels;
        const variance = Math.max(0, lumSqSum / totalPixels - brightness * brightness);
        const contrast = Math.min(1, Math.sqrt(variance) * 2.2);

        // 2. Generate compact preview data URL (max 720px wide) for storage
        const prevCanvas = document.createElement("canvas");
        const maxPrevW = 720;
        const scale = Math.min(1, maxPrevW / origW);
        prevCanvas.width = Math.max(1, Math.round(origW * scale));
        prevCanvas.height = Math.max(1, Math.round(origH * scale));
        const pctx = prevCanvas.getContext("2d");
        pctx.drawImage(img, 0, 0, prevCanvas.width, prevCanvas.height);
        const previewDataUrl = prevCanvas.toDataURL("image/jpeg", 0.82);

        resolve({
          previewDataUrl,
          telemetry: {
            width: origW,
            height: origH,
            file_size_kb: Math.max(1, Number((fileSizeBytes / 1024).toFixed(1))),
            mime_type: mimeType || "image/png",
            brightness: Number(brightness.toFixed(3)),
            contrast: Number(contrast.toFixed(3)),
            water_ratio: Number((waterCount / totalPixels).toFixed(3)),
            vegetation_ratio: Number((vegCount / totalPixels).toFixed(3)),
            rubble_tone_ratio: Number((rubbleCount / totalPixels).toFixed(3)),
          },
        });
      };
      img.onerror = () => reject(new Error("Unable to decode the selected image file."));
      img.src = imgSrc;
    });
  }

  async function handleFileSelection(file) {
    hideInlineError();
    const validTypes = ["image/png", "image/jpeg", "image/webp", "image/svg+xml"];
    if (!validTypes.includes(file.type)) {
      showInlineError("Unsupported file format. Please upload a PNG, JPG, WEBP, or SVG image.");
      return;
    }
    if (file.size <= 0) {
      showInlineError("The selected image file is empty (0 bytes).");
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      showInlineError("Image exceeds the 8 MB hackathon upload limit.");
      return;
    }

    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const result = await analyzeImagePixels(String(reader.result), file.size, file.type);
        setDraftImage(file.name, result.previewDataUrl, result.telemetry);
      } catch (err) {
        showInlineError(err.message);
      }
    };
    reader.onerror = () => showInlineError("Failed to read the selected file.");
    reader.readAsDataURL(file);
  }

  async function loadSampleScenario(key) {
    const sample = SAMPLES[key];
    if (!sample) return;
    hideInlineError();
    try {
      const res = await fetch(sample.url);
      if (!res.ok) throw new Error("Sample image could not be loaded.");
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      try {
        const result = await analyzeImagePixels(objUrl, blob.size, blob.type || "image/svg+xml");
        setDraftImage(sample.name, result.previewDataUrl, result.telemetry);
        $("disaster-type").value = sample.disasterType;
        $("location-input").value = sample.location;
      } finally {
        URL.revokeObjectURL(objUrl);
      }
    } catch (err) {
      showInlineError(err.message);
    }
  }

  function setDraftImage(name, previewDataUrl, telemetry) {
    state.draftImage = { name, previewDataUrl, telemetry };
    $("preview-empty").classList.add("hidden");
    $("preview-canvas-wrap").classList.remove("hidden");
    $("analysis-complete-banner").classList.add("hidden");

    const img = $("preview-img");
    img.onload = () => {
      drawPreviewBoundingBoxes();
    };
    img.src = previewDataUrl;

    const strip = $("telemetry-strip");
    strip.classList.remove("hidden");
    strip.innerHTML = `
      <div class="telemetry-chip">
        <div class="telemetry-chip-label">Dimensions</div>
        <div class="telemetry-chip-val">${telemetry.width} × ${telemetry.height}</div>
      </div>
      <div class="telemetry-chip">
        <div class="telemetry-chip-label">File / Type</div>
        <div class="telemetry-chip-val">${telemetry.file_size_kb} KB</div>
      </div>
      <div class="telemetry-chip">
        <div class="telemetry-chip-label">Luminance</div>
        <div class="telemetry-chip-val">${Math.round(telemetry.brightness * 100)}%</div>
      </div>
      <div class="telemetry-chip">
        <div class="telemetry-chip-label">Water / Rubble</div>
        <div class="telemetry-chip-val">${Math.round(telemetry.water_ratio * 100)}% / ${Math.round(telemetry.rubble_tone_ratio * 100)}%</div>
      </div>
    `;

    // Reset pipeline track for fresh run
    state.progressStages = AGENT_SHELL.map((a) => ({
      ...a,
      status: "pending",
      summary: "Ready to run on this image.",
    }));
    $("pipeline-status-badge").textContent = "Ready";
    $("pipeline-status-badge").className = "badge badge-muted";
    renderAgentProgressTrack();
  }

  function clearAnalyzeForm() {
    state.draftImage = null;
    $("analysis-form").reset();
    $("image-input").value = "";
    $("preview-empty").classList.remove("hidden");
    $("preview-canvas-wrap").classList.add("hidden");
    $("telemetry-strip").classList.add("hidden");
    $("analysis-complete-banner").classList.add("hidden");
    hideInlineError();

    const canvas = $("bbox-canvas");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    state.progressStages = AGENT_SHELL.map((a) => ({
      ...a,
      status: "pending",
      summary: "Waiting to run...",
    }));
    $("pipeline-status-badge").textContent = "Ready";
    $("pipeline-status-badge").className = "badge badge-muted";
    renderAgentProgressTrack();
  }

  function showInlineError(msg, invalidFieldId = null) {
    const el = $("form-error");
    el.textContent = msg;
    el.classList.remove("hidden");
    if (invalidFieldId && $(invalidFieldId)) {
      $(invalidFieldId).setAttribute("aria-invalid", "true");
    }
  }

  function hideInlineError() {
    $("form-error").classList.add("hidden");
    ["disaster-type", "location-input", "dropzone"].forEach((id) => {
      if ($(id)) $(id).removeAttribute("aria-invalid");
    });
  }

  function drawPreviewBoundingBoxes() {
    const img = $("preview-img");
    const canvas = $("bbox-canvas");
    if (!img || !canvas || !img.clientWidth || !img.clientHeight) return;

    canvas.width = img.clientWidth;
    canvas.height = img.clientHeight;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    if (!$("toggle-bbox-overlay").checked) return;

    const active = getActiveAssessment();
    // Only draw detections if the active assessment corresponds to the currently previewed image
    if (!active || !state.draftImage || active.image_name !== state.draftImage.name) return;

    // Account for object-fit: contain letterboxing
    const natW = img.naturalWidth || active.telemetry?.width || canvas.width;
    const natH = img.naturalHeight || active.telemetry?.height || canvas.height;
    const scale = Math.min(canvas.width / natW, canvas.height / natH);
    const drawW = natW * scale;
    const drawH = natH * scale;
    const offsetX = (canvas.width - drawW) / 2;
    const offsetY = (canvas.height - drawH) / 2;

    const placedLabels = [];
    active.detections.forEach((det) => {
      const [nx, ny, nw, nh] = det.bbox_norm;
      const x = offsetX + nx * drawW;
      const y = offsetY + ny * drawH;
      const w = nw * drawW;
      const h = nh * drawH;

      const color =
        det.severity === "critical" ? "#f87171" :
        det.severity === "high" ? "#f59e0b" :
        det.severity === "medium" ? "#38bdf8" : "#34d399";

      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, w, h);

      ctx.fillStyle = "rgba(7, 13, 25, 0.86)";
      const label = `${det.object_class} (${Math.round(det.confidence * 100)}% SIM)`;
      ctx.font = "600 10.5px sans-serif";
      const tw = Math.min(ctx.measureText(label).width + 10, drawW);
      const lx = Math.max(offsetX, Math.min(x, offsetX + drawW - tw));
      let ly = Math.max(offsetY + 2, y - 18);

      // Nudge vertically if overlapping a previously drawn label box
      for (let tries = 0; tries < 4; tries += 1) {
        const collides = placedLabels.some(
          (b) => lx < b.x + b.w && lx + tw > b.x && ly < b.y + b.h && ly + 17 > b.y
        );
        if (!collides) break;
        ly = Math.min(offsetY + drawH - 19, ly + 18);
      }
      placedLabels.push({ x: lx, y: ly, w: tw, h: 17 });

      ctx.fillRect(lx, ly, tw, 17);
      ctx.fillStyle = color;
      ctx.fillText(label, lx + 5, ly + 12);
    });
  }

  // Analysis Execution with Staged Agent Progress
  async function handleAnalyzeSubmit(event) {
    event.preventDefault();
    if (state.isAnalyzing) return;
    hideInlineError();
    hideGlobalAlert();

    const disasterType = $("disaster-type").value.trim();
    const location = $("location-input").value.trim();

    if (!state.draftImage) {
      showInlineError("Please upload an image or load one of the quick demo frames first.", "dropzone");
      return;
    }
    if (!disasterType) {
      showInlineError("Please select a disaster type (Flood, Earthquake, Cyclone, or Other).", "disaster-type");
      $("disaster-type").focus();
      return;
    }
    if (location.length < 2) {
      showInlineError("Please enter a valid location or sector name (at least 2 characters).", "location-input");
      $("location-input").focus();
      return;
    }

    state.isAnalyzing = true;
    $("btn-analyze").disabled = true;
    $("btn-analyze").textContent = "Analysing...";
    $("analysis-complete-banner").classList.add("hidden");
    $("pipeline-status-badge").textContent = "Running Pipeline";
    $("pipeline-status-badge").className = "badge badge-warning";

    const payload = {
      disaster_type: disasterType,
      location,
      image_name: state.draftImage.name,
      image_preview: state.draftImage.previewDataUrl,
      telemetry: state.draftImage.telemetry,
    };

    try {
      // Capture async error safely so fast API failures never fire an unhandled rejection during stage animation
      const apiPromise = apiRequest("/api/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).then(
        (data) => ({ ok: true, data }),
        (err) => ({ ok: false, err })
      );

      // Animate early agent stages while waiting for response
      for (let i = 0; i < 3; i += 1) {
        state.progressStages[i].status = "running";
        state.progressStages[i].summary = `Executing ${state.progressStages[i].name} stage...`;
        renderAgentProgressTrack();
        await wait(240);
        state.progressStages[i].status = "completed";
      }

      const apiResult = await apiPromise;
      if (!apiResult.ok) throw apiResult.err;
      const newRecord = apiResult.data.assessment;

      // Finish stepping through all 5 returned agent outputs sequentially
      for (let i = 0; i < newRecord.agents.length; i += 1) {
        if (i >= 3) {
          state.progressStages[i].status = "running";
          state.progressStages[i].summary = `Executing ${state.progressStages[i].name} stage...`;
          renderAgentProgressTrack();
          await wait(220);
        }
        state.progressStages[i] = {
          ...newRecord.agents[i],
          status: "completed",
        };
        renderAgentProgressTrack();
      }

      state.assessments.unshift(newRecord);
      state.activeId = newRecord.id;
      state.map.selectedItemId = null;

      $("pipeline-status-badge").textContent = "Completed (Simulated)";
      $("pipeline-status-badge").className = "badge badge-success";
      $("analysis-complete-text").textContent =
        `${newRecord.disaster_type} assessment for "${newRecord.location}" finished (${newRecord.detections.length} simulated detections).`;
      $("analysis-complete-banner").classList.remove("hidden");

      renderAll();
      drawPreviewBoundingBoxes();
    } catch (err) {
      state.progressStages = state.progressStages.map((s) =>
        s.status === "running" ? { ...s, status: "error", summary: err.message } : s
      );
      renderAgentProgressTrack();
      $("pipeline-status-badge").textContent = "Error";
      $("pipeline-status-badge").className = "badge badge-danger";
      showInlineError(`Analysis failed: ${err.message}`);
    } finally {
      state.isAnalyzing = false;
      $("btn-analyze").disabled = false;
      $("btn-analyze").textContent = "Analyse Disaster";
    }
  }

  function wait(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  // Rendering Functions
  function renderAll() {
    renderSidebarContext();
    renderOverview();
    renderAgentProgressTrack();
    renderDamageAssessment();
    renderTacticalMap();
    renderDetectionsTable();
    renderAgentWorkflowBoard();
    renderResponseReport();
  }

  function renderSidebarContext() {
    const active = getActiveAssessment();
    if (!active) {
      $("sidebar-active-title").textContent = "No assessment selected";
      $("sidebar-active-meta").textContent = "Upload an image to begin";
      return;
    }
    $("sidebar-active-title").textContent = `${active.disaster_type} — ${active.location}`;
    $("sidebar-active-meta").textContent = `${active.detections.length} simulated objects · ${formatTimestamp(active.created_at)}`;
  }

  function renderOverview() {
    const active = getActiveAssessment();
    const totalImages = state.assessments.length;
    const totalObjects = state.assessments.reduce((sum, a) => sum + (a.detections?.length || 0), 0);

    if (!active) {
      $("kpi-status").textContent = "Idle";
      $("kpi-status-sub").textContent = "No active assessment";
      $("kpi-images").textContent = "0";
      $("kpi-objects").textContent = "0";
      $("kpi-area").textContent = "0%";
      $("kpi-area-bar").style.width = "0%";
      $("kpi-priority").textContent = "—";
      $("overview-chart-container").innerHTML = `<div class="empty-state"><div class="empty-title">No detection data yet</div></div>`;
      $("overview-snapshot").innerHTML = `<div class="empty-state"><div class="empty-title">Run an assessment to view intelligence snapshot</div></div>`;
      $("recent-assessments-wrap").innerHTML = `<div class="empty-state"><div class="empty-title">No assessments recorded</div></div>`;
      return;
    }

    const assess = active.damage_assessment;
    $("kpi-status").textContent = "Ready (Demo)";
    $("kpi-status-sub").textContent = `${active.disaster_type} · ${active.image_name}`;
    $("kpi-images").textContent = String(totalImages);
    $("kpi-objects").textContent = `${active.detections.length} / ${totalObjects}`;
    $("kpi-area").textContent = `~${assess.affected_area_pct}%`;
    $("kpi-area-bar").style.width = `${assess.affected_area_pct}%`;
    $("kpi-priority").textContent = active.overall_priority;
    $("kpi-priority-sub").textContent = `${assess.confidence_pct}% simulated confidence`;
    $("chart-active-badge").textContent = active.disaster_type;

    // Bar chart of object classes for active assessment
    const counts = {};
    active.detections.forEach((d) => {
      counts[d.object_class] = (counts[d.object_class] || 0) + 1;
    });
    const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    const maxVal = Math.max(1, ...entries.map((e) => e[1]));

    $("overview-chart-container").innerHTML = entries
      .map(
        ([label, count]) => `
        <div class="bar-row">
          <div class="bar-label" title="${escapeHtml(label)}">${escapeHtml(label)}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.round((count / maxVal) * 100)}%"></div></div>
          <div class="bar-count">${count}</div>
        </div>`
      )
      .join("");

    // Snapshot
    $("overview-snapshot").innerHTML = `
      <p class="snapshot-summary">${escapeHtml(active.response_report.situation_summary)}</p>
      <div class="snapshot-meta-grid">
        <div class="meta-box">
          <div class="meta-box-label">Location (Reported)</div>
          <div class="meta-box-value">${escapeHtml(active.location)}</div>
        </div>
        <div class="meta-box">
          <div class="meta-box-label">Severity (Simulated)</div>
          <div class="meta-box-value">${escapeHtml(assess.severity_band)}</div>
        </div>
        <div class="meta-box">
          <div class="meta-box-label">Demo Centroid</div>
          <div class="meta-box-value mono">${active.geo_context.demo_center_lat}, ${active.geo_context.demo_center_lon}</div>
        </div>
        <div class="meta-box">
          <div class="meta-box-label">Uncertainty Margin</div>
          <div class="meta-box-value">±${assess.uncertainty_pct}%</div>
        </div>
      </div>
    `;

    // Recent Assessments Table
    $("recent-assessments-wrap").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Disaster</th>
            <th>Location</th>
            <th>Image</th>
            <th>Objects (Demo)</th>
            <th>Area</th>
            <th>Priority</th>
            <th>Source</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          ${state.assessments
            .map(
              (item) => `
              <tr class="clickable-row ${item.id === active.id ? "selected-row" : ""}" data-select-id="${escapeHtml(item.id)}" tabindex="0" aria-label="Select assessment ${escapeHtml(item.disaster_type)} at ${escapeHtml(item.location)}">
                <td class="col-nowrap"><strong>${escapeHtml(item.disaster_type)}</strong></td>
                <td class="col-location">${escapeHtml(item.location)}</td>
                <td class="mono">${escapeHtml(item.image_name)}</td>
                <td class="col-nowrap">${item.detections.length}</td>
                <td class="col-nowrap">~${item.damage_assessment.affected_area_pct}%</td>
                <td><span class="badge ${severityBadgeClass(item.damage_assessment.severity_band)}">${escapeHtml(item.overall_priority)}</span></td>
                <td class="col-nowrap"><span class="badge badge-warning">${escapeHtml(item.data_source)}</span></td>
                <td class="col-nowrap">
                  <div class="header-btn-group">
                    <button class="btn btn-secondary btn-xs btn-inspect-asmt" data-inspect-id="${escapeHtml(item.id)}" type="button">Inspect</button>
                    <button class="btn btn-ghost btn-xs btn-delete-asmt" data-delete-id="${escapeHtml(item.id)}" type="button">Delete</button>
                  </div>
                </td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  function renderAgentProgressTrack() {
    $("agent-progress-track").innerHTML = state.progressStages
      .map((agent, idx) => {
        const pillClass =
          agent.status === "completed" ? "badge-success" :
          agent.status === "running" ? "badge-warning" :
          agent.status === "error" ? "badge-danger" : "badge-muted";
        return `
          <div class="agent-step-card ${escapeHtml(agent.status)}">
            <div class="agent-step-head">
              <span class="agent-step-name">${idx + 1}. ${escapeHtml(agent.name)}</span>
              <span class="badge ${pillClass}">${escapeHtml(agent.status)}</span>
            </div>
            <div class="agent-step-role">${escapeHtml(agent.role)}</div>
            <div class="agent-step-summary">${escapeHtml(agent.summary)}</div>
          </div>`;
      })
      .join("");
  }

  function renderDamageAssessment() {
    const active = getActiveAssessment();
    if (!active) {
      $("damage-severity-badge").textContent = "—";
      $("damage-assessment-body").innerHTML = `<div class="empty-state"><div class="empty-title">No active assessment</div></div>`;
      return;
    }

    const assess = active.damage_assessment;
    $("damage-severity-badge").textContent = assess.severity_band;
    $("damage-severity-badge").className = `badge ${severityBadgeClass(assess.severity_band)}`;

    $("damage-assessment-body").innerHTML = `
      <div class="assessment-block">
        <h3>Visible Damage Observations (Simulated)</h3>
        <ul>${assess.visible_observations.map((o) => `<li>${escapeHtml(o)}</li>`).join("")}</ul>
      </div>
      <div class="assessment-block">
        <h3>Building Observations</h3>
        <p>${escapeHtml(assess.building_observations)}</p>
      </div>
      <div class="assessment-block">
        <h3>Road / Access Observations</h3>
        <p>${escapeHtml(assess.road_access_observations)}</p>
      </div>
      <div class="assessment-block">
        <h3>People / Vehicle Observations</h3>
        <p>${escapeHtml(assess.people_vehicle_observations)}</p>
      </div>
      <div class="assessment-block">
        <h3>Confidence &amp; Uncertainty</h3>
        <p><strong>${assess.confidence_pct}%</strong> simulated mean confidence with <strong>±${assess.uncertainty_pct}%</strong> visual uncertainty margin.</p>
      </div>
      <div class="assessment-block">
        <h3>Assessment Limitations</h3>
        <ul>${assess.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul>
      </div>
    `;
  }

  function renderTacticalMap() {
    const active = getActiveAssessment();
    const wrap = $("tactical-map-wrap");
    if (!active) {
      wrap.innerHTML = `<div class="empty-state"><div class="empty-title">No map data available</div></div>`;
      return;
    }

    const geo = active.geo_context;
    const W = 640;
    const H = 350;
    const { zoom, panX, panY, showZones, showDetections, showFacilities } = state.map;

    const vbW = W / zoom;
    const vbH = H / zoom;
    const vbX = (W - vbW) / 2 - panX;
    const vbY = (H - vbH) / 2 - panY;

    const gridLines = [];
    for (let x = 80; x < W; x += 80) {
      gridLines.push(`<line x1="${x}" y1="0" x2="${x}" y2="${H}" stroke="rgba(148,163,184,0.12)" stroke-width="1"/>`);
    }
    for (let y = 70; y < H; y += 70) {
      gridLines.push(`<line x1="0" y1="${y}" x2="${W}" y2="${y}" stroke="rgba(148,163,184,0.12)" stroke-width="1"/>`);
    }

    const zonesSvg = showZones
      ? geo.zones
          .map((z) => {
            const pts = z.polygon_norm.map(([nx, ny]) => `${Math.round(nx * W)},${Math.round(ny * H)}`).join(" ");
            const fill =
              z.level === "high" ? "rgba(248, 113, 113, 0.22)" :
              z.level === "medium" ? "rgba(245, 158, 11, 0.16)" :
              "rgba(52, 211, 153, 0.16)";
            const stroke =
              z.level === "high" ? "#f87171" :
              z.level === "medium" ? "#f59e0b" :
              "#34d399";
            return `<polygon class="map-clickable" tabindex="0" role="button" aria-label="Zone: ${escapeHtml(z.label)}" data-kind="zone" data-id="${escapeHtml(z.id)}" points="${pts}" fill="${fill}" stroke="${stroke}" stroke-width="1.6" stroke-dasharray="5 3"/>`;
          })
          .join("")
      : "";

    const detsSvg = showDetections
      ? active.detections
          .map((d, idx) => {
            const cx = Math.round((d.bbox_norm[0] + d.bbox_norm[2] / 2) * W);
            const cy = Math.round((d.bbox_norm[1] + d.bbox_norm[3] / 2) * H);
            const color =
              d.severity === "critical" ? "#f87171" :
              d.severity === "high" ? "#f59e0b" :
              d.severity === "medium" ? "#38bdf8" : "#34d399";
            const isSel = state.map.selectedItemId === d.id;
            return `
              <g class="map-clickable" tabindex="0" role="button" aria-label="Detection ${idx + 1}: ${escapeHtml(d.object_class)}" data-kind="detection" data-id="${escapeHtml(d.id)}" style="cursor:pointer">
                <circle cx="${cx}" cy="${cy}" r="${isSel ? 11 : 7.5}" fill="${color}" fill-opacity="0.28" stroke="${color}" stroke-width="2"/>
                <circle cx="${cx}" cy="${cy}" r="3.2" fill="${color}"/>
                <text x="${cx + 9}" y="${cy + 3}" fill="#e2e8f0" font-size="9.5" font-family="monospace">${idx + 1}</text>
              </g>`;
          })
          .join("")
      : "";

    const facSvg = showFacilities
      ? geo.facilities
          .map((f, idx) => {
            const cx = Math.round(f.pos_norm[0] * W);
            const cy = Math.round(f.pos_norm[1] * H);
            const code = f.type === "Hospital" ? "H" : f.type === "Shelter" ? "S" : "R";
            return `
              <g class="map-clickable" tabindex="0" role="button" aria-label="Facility: ${escapeHtml(f.name)}" data-kind="facility" data-id="fac-${idx}" style="cursor:pointer">
                <rect x="${cx - 10}" y="${cy - 10}" width="20" height="20" rx="5" fill="#0f172a" stroke="#38bdf8" stroke-width="1.6"/>
                <text x="${cx}" y="${cy + 4}" text-anchor="middle" fill="#38bdf8" font-size="11" font-weight="bold">${code}</text>
              </g>`;
          })
          .join("")
      : "";

    wrap.innerHTML = `
      <svg id="tactical-svg" role="img" viewBox="${vbX} ${vbY} ${vbW} ${vbH}" aria-label="Illustrative disaster tactical map">
        <title>Illustrative Disaster Tactical Map (Demo Coordinates)</title>
        <rect x="0" y="0" width="${W}" height="${H}" fill="#060b16"/>
        ${gridLines.join("")}
        <!-- Synthetic road crosshairs -->
        <path d="M 30 ${Math.round(H * 0.52)} Q ${Math.round(W * 0.45)} ${Math.round(H * 0.44)} ${W - 20} ${Math.round(H * 0.49)}" fill="none" stroke="rgba(148,163,184,0.28)" stroke-width="5"/>
        <path d="M ${Math.round(W * 0.48)} 15 L ${Math.round(W * 0.44)} ${H - 15}" fill="none" stroke="rgba(148,163,184,0.24)" stroke-width="4"/>
        ${zonesSvg}
        ${detsSvg}
        ${facSvg}
        <!-- Non-transforming HUD overlay tags inside SVG -->
        <rect x="10" y="10" width="290" height="22" rx="4" fill="rgba(7,13,25,0.86)" stroke="rgba(245,158,11,0.45)"/>
        <text x="18" y="25" fill="#fbbf24" font-size="10.5" font-family="monospace">DEMO COORDS: ${geo.demo_center_lat}, ${geo.demo_center_lon} (ILLUSTRATIVE)</text>
        <rect x="10" y="${H - 30}" width="175" height="20" rx="4" fill="rgba(7,13,25,0.86)"/>
        <text x="18" y="${H - 16}" fill="#94a3b8" font-size="10" font-family="monospace">● Detections  ■ Facilities (Demo)</text>
      </svg>
    `;
  }

  function updateMapViewBox() {
    const svg = $("tactical-svg");
    if (!svg) return;
    const W = 640;
    const H = 350;
    const vbW = W / state.map.zoom;
    const vbH = H / state.map.zoom;
    const vbX = (W - vbW) / 2 - state.map.panX;
    const vbY = (H - vbH) / 2 - state.map.panY;
    svg.setAttribute("viewBox", `${vbX} ${vbY} ${vbW} ${vbH}`);
  }

  function selectMapElement(target) {
    const active = getActiveAssessment();
    if (!target || !active) return;

    const kind = target.dataset.kind;
    const id = target.dataset.id;
    const inspector = $("map-inspector");

    if (kind === "detection") {
      const det = active.detections.find((d) => d.id === id);
      if (!det) return;
      state.map.selectedItemId = det.id;
      inspector.innerHTML = `
        <strong>${escapeHtml(det.object_class)}</strong> (${escapeHtml(det.severity.toUpperCase())}) ·
        Demo Coords: <span class="mono">${det.latitude}, ${det.longitude}</span> ·
        Simulated Confidence: <strong>${Math.round(det.confidence * 100)}%</strong> ·
        Source: <span class="badge badge-warning">${escapeHtml(det.data_source)}</span>
      `;
      renderTacticalMap();
      renderDetectionsTable();
    } else if (kind === "zone") {
      const zone = active.geo_context.zones.find((z) => z.id === id);
      if (!zone) return;
      inspector.innerHTML = `<strong>${escapeHtml(zone.label)}:</strong> ${escapeHtml(zone.summary)} (Illustrative demo polygon).`;
    } else if (kind === "facility") {
      const idx = Number(id.replace("fac-", ""));
      const fac = active.geo_context.facilities[idx];
      if (!fac) return;
      inspector.innerHTML = `
        <strong>${escapeHtml(fac.name)}</strong> (${escapeHtml(fac.type)}) ·
        ~${fac.distance_km} km (Demo) · ${escapeHtml(fac.status)} ·
        Demo Coords: <span class="mono">${fac.demo_lat}, ${fac.demo_lon}</span>
      `;
    }
  }

  function renderDetectionsTable() {
    const active = getActiveAssessment();
    const wrap = $("detections-table-wrap");
    if (!active || !active.detections.length) {
      wrap.innerHTML = `<div class="empty-state"><div class="empty-title">No detection records</div></div>`;
      return;
    }

    wrap.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Object Class</th>
            <th>Severity</th>
            <th>Bounding Box (px)</th>
            <th>Demo Lat / Lon</th>
            <th>Confidence</th>
            <th>Data Source</th>
          </tr>
        </thead>
        <tbody>
          ${active.detections
            .map(
              (det, idx) => `
              <tr class="clickable-row ${state.map.selectedItemId === det.id ? "selected-row" : ""}" data-det-id="${escapeHtml(det.id)}" tabindex="0" aria-label="Detection ${idx + 1}: ${escapeHtml(det.object_class)}">
                <td>${idx + 1}</td>
                <td><strong>${escapeHtml(det.object_class)}</strong></td>
                <td><span class="badge ${severityBadgeClass(det.severity)}">${escapeHtml(det.severity)}</span></td>
                <td class="mono">${escapeHtml(det.bounding_box)}</td>
                <td class="mono">${det.latitude}, ${det.longitude}</td>
                <td>${Math.round(det.confidence * 100)}%</td>
                <td><span class="badge badge-warning">${escapeHtml(det.data_source)}</span></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  function renderAgentWorkflowBoard() {
    const active = getActiveAssessment();
    const board = $("agent-workflow-board");
    if (!active || !active.agents) {
      board.innerHTML = `<div class="empty-state"><div class="empty-title">Run an assessment to inspect agent reasoning</div></div>`;
      return;
    }

    board.innerHTML = active.agents
      .map((agent, idx) => {
        const extraBullets =
          agent.findings ||
          agent.assessment?.visible_observations ||
          agent.priority_categories?.map((c) => `${c.priority}: ${c.evidence}`) ||
          agent.report?.recommended_next_steps ||
          (agent.geo_context ? [agent.geo_context.terrain_context, agent.geo_context.primary_hazard] : []);

        return `
          <div class="workflow-node">
            <div class="workflow-node-head">
              <div class="workflow-title-group">
                <span class="workflow-step-num">${idx + 1}</span>
                <div>
                  <strong>${escapeHtml(agent.name)}</strong>
                  <div class="card-subtitle">${escapeHtml(agent.role)}</div>
                </div>
              </div>
              <div class="header-btn-group">
                <span class="badge badge-warning">Simulated Agent</span>
                <span class="badge badge-success">${escapeHtml(agent.status)}</span>
              </div>
            </div>
            <div class="workflow-io-grid">
              <div class="workflow-io-box">
                <strong>Upstream Input Consumed</strong>
                ${escapeHtml(agent.input_used)}
              </div>
              <div class="workflow-io-box">
                <strong>Agent Output Summary</strong>
                ${escapeHtml(agent.summary)}
              </div>
            </div>
            ${
              extraBullets && extraBullets.length
                ? `<ul style="margin:2px 0 0;padding-left:20px;color:var(--text-secondary);font-size:12.5px">
                    ${extraBullets.slice(0, 4).map((b) => `<li>${escapeHtml(b)}</li>`).join("")}
                  </ul>`
                : ""
            }
            <div class="workflow-handoff">Handoff Target → ${escapeHtml(agent.handoff_to)}</div>
          </div>`;
      })
      .join("");
  }

  function renderResponseReport() {
    const active = getActiveAssessment();
    const body = $("response-report-body");
    if (!active || !active.response_report) {
      body.innerHTML = `<div class="empty-state"><div class="empty-title">No report generated yet</div></div>`;
      return;
    }

    const r = active.response_report;
    body.innerHTML = `
      <div class="report-banner">
        <strong>PROTOTYPE DECISION-SUPPORT NOTICE:</strong> ${escapeHtml(r.disclaimer)}
      </div>

      <div class="assessment-block">
        <h3>Situation Summary</h3>
        <p>${escapeHtml(r.situation_summary)}</p>
      </div>

      <div class="report-grid">
        <div class="assessment-block">
          <h3>Key Observations</h3>
          <ul>${r.key_observations.map((o) => `<li>${escapeHtml(o)}</li>`).join("")}</ul>
        </div>

        <div class="assessment-block">
          <h3>Reasons for Prioritisation</h3>
          <ul>${r.reasons_for_prioritisation.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
        </div>
      </div>

      <div class="assessment-block">
        <h3>Priority Categories</h3>
        ${r.priority_categories
          .map(
            (cat) => `
            <div class="priority-item">
              <div class="priority-item-head">
                <strong>${escapeHtml(cat.priority)}</strong>
                <span class="badge ${severityBadgeClass(cat.level)}">${escapeHtml(cat.level)}</span>
              </div>
              <p><strong>Evidence:</strong> ${escapeHtml(cat.evidence)}</p>
              <p style="margin-top:3px;color:var(--text-muted)"><strong>Uncertainty:</strong> ${escapeHtml(cat.uncertainty)}</p>
            </div>`
          )
          .join("")}
      </div>

      <div class="report-grid">
        <div class="assessment-block">
          <h3>Recommended Next Steps (For Human Review)</h3>
          <ul>${r.recommended_next_steps.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul>
        </div>

        <div class="assessment-block">
          <h3>Data Confidence &amp; Limitations</h3>
          <p style="margin-bottom:8px">
            <strong>${escapeHtml(r.data_confidence.label)}</strong> — ${escapeHtml(r.data_confidence.basis)}
          </p>
          <ul>${r.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul>
        </div>
      </div>
    `;
  }

  // Exports
  async function triggerExport(format) {
    const active = getActiveAssessment();
    if (!active) {
      showGlobalAlert("No active assessment available to export.");
      return;
    }
    const endpoint = format === "geojson" ? "/api/export/geojson" : "/api/export/csv";
    const ext = format === "geojson" ? "geojson" : "csv";
    const url = `${endpoint}?id=${encodeURIComponent(active.id)}`;

    try {
      const res = await fetch(url);
      if (!res.ok) {
        let msg = `Export failed (${res.status})`;
        try {
          const errJson = await res.json();
          if (errJson && errJson.error) msg = errJson.error;
        } catch {
          // Ignore non-JSON error body
        }
        throw new Error(msg);
      }
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objUrl;
      link.download = `resqvision_${active.id}_detections_demo.${ext}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 1000);
    } catch (err) {
      showGlobalAlert(`Could not export ${ext.toUpperCase()}: ${err.message}`);
    }
  }

  async function copyReportSummary() {
    const active = getActiveAssessment();
    if (!active) return;
    const r = active.response_report;
    const text = [
      `ResQVision AI — Simulated Decision-Support Brief (${active.disaster_type} | ${active.location})`,
      `Summary: ${r.situation_summary}`,
      `Confidence: ${r.data_confidence.label}`,
      `Next Steps (Human Review):`,
      ...r.recommended_next_steps.map((s, i) => `  ${i + 1}. ${s}`),
      `Disclaimer: ${r.disclaimer}`,
    ].join("\n");

    try {
      await navigator.clipboard.writeText(text);
      showGlobalAlert("Report summary copied to clipboard.", true);
    } catch {
      showGlobalAlert("Clipboard access unavailable in this browser context.");
    }
  }

  // Event Wiring
  function bindEvents() {
    document.querySelectorAll(".nav-item, .nav-jump").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $("btn-quick-new").addEventListener("click", () => switchView("analyze"));
    $("btn-goto-report").addEventListener("click", () => switchView("report"));
    $("btn-mobile-menu").addEventListener("click", openMobileSidebar);
    $("sidebar-backdrop").addEventListener("click", closeMobileSidebar);
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeMobileSidebar();
    });
    $("btn-dismiss-alert").addEventListener("click", hideGlobalAlert);

    // Dropzone & File Input
    const dropzone = $("dropzone");
    const fileInput = $("image-input");
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files[0]) {
        handleFileSelection(fileInput.files[0]);
      }
    });
    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleFileSelection(e.dataTransfer.files[0]);
      }
    });

    document.querySelectorAll(".sample-btn").forEach((btn) => {
      btn.addEventListener("click", () => loadSampleScenario(btn.dataset.sample));
    });

    $("analysis-form").addEventListener("submit", handleAnalyzeSubmit);
    $("disaster-type").addEventListener("change", () => $("disaster-type").removeAttribute("aria-invalid"));
    $("location-input").addEventListener("input", () => $("location-input").removeAttribute("aria-invalid"));
    $("btn-clear-form").addEventListener("click", clearAnalyzeForm);
    $("toggle-bbox-overlay").addEventListener("change", drawPreviewBoundingBoxes);
    window.addEventListener("resize", drawPreviewBoundingBoxes);

    // Recent assessments row selection & delete
    $("recent-assessments-wrap").addEventListener("click", async (e) => {
      const delBtn = e.target.closest(".btn-delete-asmt");
      if (delBtn) {
        e.stopPropagation();
        const delId = delBtn.dataset.deleteId;
        try {
          await apiRequest(`/api/assessments/${encodeURIComponent(delId)}`, { method: "DELETE" });
          state.assessments = state.assessments.filter((a) => a.id !== delId);
          if (state.activeId === delId) {
            state.activeId = state.assessments[0]?.id || null;
          }
          renderAll();
        } catch (err) {
          showGlobalAlert(`Delete failed: ${err.message}`);
        }
        return;
      }

      const inspectBtn = e.target.closest(".btn-inspect-asmt");
      if (inspectBtn) {
        e.stopPropagation();
        state.activeId = inspectBtn.dataset.inspectId;
        state.map.selectedItemId = null;
        renderAll();
        switchView("damage-map");
        return;
      }

      const row = e.target.closest("tr[data-select-id]");
      if (row) {
        state.activeId = row.dataset.selectId;
        state.map.selectedItemId = null;
        renderAll();
      }
    });
    $("recent-assessments-wrap").addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      if (e.target.closest("button")) return;
      const row = e.target.closest("tr[data-select-id]");
      if (!row) return;
      e.preventDefault();
      state.activeId = row.dataset.selectId;
      state.map.selectedItemId = null;
      renderAll();
    });

    // Map drag-panning (updates SVG viewBox directly without rebuilding DOM)
    let mapDrag = null;
    const mapWrap = $("tactical-map-wrap");
    mapWrap.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      mapDrag = { startX: e.clientX, startY: e.clientY, origPanX: state.map.panX, origPanY: state.map.panY, moved: false };
    });
    window.addEventListener("pointermove", (e) => {
      if (!mapDrag) return;
      const dx = (e.clientX - mapDrag.startX) / state.map.zoom;
      const dy = (e.clientY - mapDrag.startY) / state.map.zoom;
      if (Math.abs(dx) > 4 || Math.abs(dy) > 4) {
        mapDrag.moved = true;
        state.map.panX = Math.max(-220, Math.min(220, mapDrag.origPanX + dx));
        state.map.panY = Math.max(-140, Math.min(140, mapDrag.origPanY + dy));
        updateMapViewBox();
      }
    });
    window.addEventListener("pointerup", () => {
      mapDrag = null;
    });

    // Detections table click/keyboard highlights marker on map
    const selectDetectionRow = (row) => {
      if (!row) return;
      state.map.selectedItemId = row.dataset.detId;
      renderTacticalMap();
      renderDetectionsTable();
    };
    $("detections-table-wrap").addEventListener("click", (e) => {
      selectDetectionRow(e.target.closest("tr[data-det-id]"));
    });
    $("detections-table-wrap").addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const row = e.target.closest("tr[data-det-id]");
      if (!row) return;
      e.preventDefault();
      selectDetectionRow(row);
    });

    // Map controls, layers & keyboard activation
    $("tactical-map-wrap").addEventListener("click", (e) => {
      selectMapElement(e.target.closest(".map-clickable"));
    });
    $("tactical-map-wrap").addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const target = e.target.closest(".map-clickable");
      if (!target) return;
      e.preventDefault();
      selectMapElement(target);
    });
    $("btn-map-zoom-in").addEventListener("click", () => {
      state.map.zoom = Math.min(2.6, Number((state.map.zoom + 0.3).toFixed(2)));
      renderTacticalMap();
    });
    $("btn-map-zoom-out").addEventListener("click", () => {
      state.map.zoom = Math.max(0.8, Number((state.map.zoom - 0.3).toFixed(2)));
      renderTacticalMap();
    });
    $("btn-map-reset").addEventListener("click", () => {
      state.map.zoom = 1;
      state.map.panX = 0;
      state.map.panY = 0;
      renderTacticalMap();
    });
    $("layer-zones").addEventListener("change", (e) => {
      state.map.showZones = e.target.checked;
      renderTacticalMap();
    });
    $("layer-detections").addEventListener("change", (e) => {
      state.map.showDetections = e.target.checked;
      renderTacticalMap();
    });
    $("layer-facilities").addEventListener("change", (e) => {
      state.map.showFacilities = e.target.checked;
      renderTacticalMap();
    });

    // Export & Reset buttons
    $("btn-export-active-csv").addEventListener("click", () => triggerExport("csv"));
    $("btn-map-export-csv").addEventListener("click", () => triggerExport("csv"));
    $("btn-report-csv").addEventListener("click", () => triggerExport("csv"));
    $("btn-map-export-geojson").addEventListener("click", () => triggerExport("geojson"));
    $("btn-report-geojson").addEventListener("click", () => triggerExport("geojson"));
    $("btn-copy-report").addEventListener("click", copyReportSummary);

    $("btn-reset-demo").addEventListener("click", async () => {
      try {
        const data = await apiRequest("/api/reset-demo", { method: "POST" });
        state.assessments = data.assessments || [];
        state.activeId = state.assessments[0]?.id || null;
        renderAll();
        showGlobalAlert("Demo scenarios restored.", true);
      } catch (err) {
        showGlobalAlert(`Could not reset demo scenarios: ${err.message}`);
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    renderAgentProgressTrack();
    loadAssessments();
  });
})();
