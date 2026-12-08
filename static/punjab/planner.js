(() => {
  const panel = document.querySelector("[data-punjab-map]");
  if (!panel) return;
  const picker = panel.querySelector("[data-select]");
  picker.addEventListener("change", () => picker.form.requestSubmit());

  const meeting = document.querySelector("[data-meeting-station]");
  const landmark = document.querySelector('input[name="landmark"]');
  if (meeting && landmark) {
    meeting.addEventListener("change", () => {
      landmark.value = meeting.value;
      if (!meeting.value) landmark.focus();
    });
    landmark.addEventListener("input", () => {
      meeting.value = Array.from(meeting.options).some(o => o.value === landmark.value) ? landmark.value : "";
    });
  }
  if (!window.L) return;
  const map = L.map(panel.querySelector("[data-canvas]"), {
    minZoom:3, maxZoom:19, zoomSnap:0.25, scrollWheelZoom:false
  });
  map.attributionControl.setPrefix(false);
  map.attributionControl.addAttribution("Natural Earth · DataMeet");
  L.control.scale({imperial:false}).addTo(map);
  // Draw the bundled outline below the online tiles; station/finding markers stay above both.
  const outlinePane = map.createPane("offlineOutline");
  outlinePane.style.zIndex = "150";
  outlinePane.style.pointerEvents = "none";
  const layerChoice = panel.querySelector("[data-layer]");
  const mapStatus = panel.querySelector("[data-map-status]");
  const streets = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom:19, referrerPolicy:"strict-origin-when-cross-origin",
    attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
  });
  streets.on("tileerror", () => {
    if (!map.hasLayer(streets)) return;
    map.removeLayer(streets);
    layerChoice.value = "outline";
    mapStatus.textContent = "Street tiles are unavailable. Showing the offline outline. Select Street map to retry.";
  });
  layerChoice.addEventListener("change", () => {
    mapStatus.textContent = "";
    if (layerChoice.value === "street") streets.addTo(map);
    else map.removeLayer(streets);
  });
  const overview = () => map.fitBounds([[29.55,73.83],[32.54,76.97]], {padding:[16,14],animate:false});
  overview();
  const reset = panel.querySelector("[data-reset]");
  reset.hidden = false;
  reset.addEventListener("click", overview);

  const scope = panel.dataset.station;
  const focus = panel.querySelector("[data-focus]");
  const positions = [];
  for (const o of picker.options) {
    if (!o.value) continue;
    const coord = [Number(o.dataset.lat), Number(o.dataset.lng)];
    if (o.value === scope) positions.push(coord);
    const marker = L.marker(coord,{
      title:o.textContent, alt:o.textContent,
      icon:L.divIcon({className:"pb-icon" + (o.value===scope ? " is-picked" : ""),iconSize:[15,15]})
    }).addTo(map);
    const name = o.textContent.replace(/ \([A-Z]+\)$/, "");
    marker.bindTooltip(name,{permanent:true,direction:["ASR","FZR"].includes(o.value)?"left":"right"});
    marker.on("click", () => location.assign(o.dataset.url));
  }
  const findings = JSON.parse(panel.querySelector("[data-points]").textContent);
  for (const finding of findings) {
    const coord = [finding.point.lat, finding.point.lng];
    positions.push(coord);
    const caption = (finding.point.field ? "Field" : "Demo") + " · Finding " + finding.id + " · " + finding.kind;
    const marker = L.marker(coord,{
      zIndexOffset:500, title:caption, alt:caption,
      icon:L.divIcon({className:"pb-finding", html:'<span></span>',iconSize:[20,20], iconAnchor:[10,10]})
    }).addTo(map);
    marker.getElement().classList.toggle("pb-red",finding.priority==="RED");
    marker.bindTooltip(caption,{permanent:Boolean(focus),direction:"top",offset:[0,-8]});
    if (focus) marker.on("click", () => marker.openTooltip());
    else marker.on("click", () => location.assign(finding.url));
  }
  function focusArea() {
    if (focus && findings.length) {
      const point = findings[0].point;
      map.setView([point.lat,point.lng],17,{animate:false});
      return;
    }
    if (positions.length === 1) map.setView(positions[0],12);
    if (positions.length > 1) map.fitBounds(positions,{padding:[55,50],maxZoom:15,animate:false});
  }
  focusArea();
  if (navigator.onLine === false) {
    layerChoice.value = "outline";
    mapStatus.textContent = "Offline outline. Reconnect and select Street map to see local streets.";
  } else streets.addTo(map);
  if (focus) {
    focus.hidden = false;
    focus.addEventListener("click",focusArea);
  }
  fetch(panel.dataset.base).then(response => {
    if (!response.ok) throw new Error("Map background unavailable");
    return response.json();
  }).then(data => {
    L.geoJSON(data,{pane:"offlineOutline",interactive:false,style:feature => {
      if (feature.properties.layer==="rivers") return {color:"#7eafbd",weight:1.4,opacity:.85};
      if (feature.properties.layer==="punjab") return {color:"#60856e",weight:2,fillColor:"#d5e6c9",fillOpacity:1};
      return {color:"#b9c6ae",weight:1,fillColor:"#f0efe4",fillOpacity:1};
    }}).addTo(map);
  }).catch(() => {
    const note=document.createElement("p");
    note.textContent="The boundary layer could not load. The station list is still available.";
    panel.querySelector(".pb-controls").appendChild(note);
  });
})();
