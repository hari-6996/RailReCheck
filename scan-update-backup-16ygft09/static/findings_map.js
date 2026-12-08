(() => {
  const panel = document.querySelector(".station-view");
  if (!panel || !window.L) return;
  const stations = JSON.parse(panel.querySelector("[data-stations]").textContent);
  const canvas = panel.querySelector(".station-canvas");
  const disclosure = panel.querySelector(".rail-map");
  if (disclosure && window.matchMedia("(max-width: 760px)").matches) disclosure.open = false;
  const map = L.map(canvas, {scrollWheelZoom:false,zoomSnap:0.1,maxZoom:12,minZoom:6,attributionControl:false});
  const points = stations.map(s => [s[2],s[3]]);
  function fit() {
    if (!canvas.clientWidth || !canvas.clientHeight) return;
    map.invalidateSize({pan:false});
    map.fitBounds(points,{paddingTopLeft:[44,30],paddingBottomRight:[60,30],animate:false});
  }
  fit();
  if (disclosure) disclosure.addEventListener("toggle", fit);
  if (window.ResizeObserver) new ResizeObserver(fit).observe(canvas);
  else window.addEventListener("resize",fit);
  fetch(panel.dataset.basemap).then(r => r.json()).then(data => {
    L.geoJSON(data,{interactive:false,style:f => ({
      color:f.properties.layer==="rivers" ? "#93b8c2" : "#9caf9f",weight:1,
      fillColor:f.properties.layer==="punjab" ? "#d9e8d8" : "#eff3ea",fillOpacity:1
    })}).addTo(map).bringToBack();
  }).catch(() => {});
  for (const [code,name,lat,lng,url,selected] of stations) {
    const mark = document.createElement("span");
    mark.className="station-dot"+(selected ? " active" : "");
    const marker=L.marker([lat,lng],{title:name,alt:"Show findings at "+name,
      icon:L.divIcon({html:mark,className:"station-symbol",iconSize:[16,16],iconAnchor:[8,8]})}).addTo(map);
    marker.bindTooltip(code,{permanent:true,direction:code==="JUC"?"left":"right",offset:[code==="JUC"?-6:6,0],className:"station-code"});
    marker.on("click",() => {window.location.assign(url);});
  }
})();
