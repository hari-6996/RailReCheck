(() => {
  const panel = document.querySelector(".field-map");
  if (!panel || !window.L) return;
  const stations = JSON.parse(panel.querySelector("[data-stations]").textContent);
  const findings = JSON.parse(panel.querySelector("[data-gps]").textContent);
  const map = L.map(panel.querySelector(".scan-map"), {scrollWheelZoom:false, maxZoom:19});
  const pane = map.createPane("region");
  pane.style.zIndex = "150";
  pane.style.pointerEvents = "none";
  fetch(panel.dataset.basemap).then(r => r.json()).then(geo => {
    L.geoJSON(geo, {pane:"region", interactive:false, style:feature => ({
      color:feature.properties.layer === "rivers" ? "#80acb8" : "#9bad9e", weight:1,
      fillColor:feature.properties.layer === "punjab" ? "#d5e8d9" : "#eff3ee", fillOpacity:1
    })}).addTo(map);
  }).catch(() => {});
  const outline = L.layerGroup().addTo(map);
  const detail = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom:19, referrerPolicy:"strict-origin-when-cross-origin",
    attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
  });
  L.control.layers({"Station overview":outline,"Local map":detail}, {}, {collapsed:false}).addTo(map);
  function pin(lat, lng, label, url, field, red) {
    const color = field ? (red ? "#a93633" : "#86620e") : "#225f53";
    const link = document.createElement("a");
    link.href = url;
    link.textContent = field ? "Open " + label : "Findings at " + label;
    L.circleMarker([lat,lng], {radius:field ? 8 : 6, color, weight:2,
      fillColor:field ? color : "#fff", fillOpacity:1}).addTo(map).bindTooltip(label).bindPopup(link);
  }
  stations.forEach(([name,lat,lng,url]) => pin(lat,lng,name,url,false,false));
  findings.forEach(([id,lat,lng,url,priority]) => pin(lat,lng,"Finding " + id,url,true,priority==="RED"));
  const positions = (findings.length ? findings : stations).map(r => [r[1],r[2]]);
  if (positions.length) map.fitBounds(positions, {padding:[35,35],maxZoom:findings.length ? 15 : 11});
  else map.setView([30.95,75.25],8);
})();
