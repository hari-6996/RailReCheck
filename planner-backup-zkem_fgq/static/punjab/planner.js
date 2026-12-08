(() => {
  const panel = document.querySelector("[data-punjab-map]");
  if (!panel) return;
  const picker = panel.querySelector("[data-select]");
  const status = panel.querySelector("[data-selection]");
  const external = panel.querySelector("[data-view]");
  const mode = panel.dataset.mode;
  const meeting = document.querySelector('input[name="landmark"]');
  const stations = new Map(Array.from(picker.options).filter(o => o.value).map(o => [o.value, o]));
  const markers = new Map();
  const url = new URL(location.href);
  const label = o => o.textContent + ", Punjab";
  let selected = "";
  let map;
  function carryStation(code) {
    // Carry the choice through searches, pagination and record previews, without saving a visit.
    for (const link of document.querySelectorAll(".visit-planner a[href]")) {
      const target = new URL(link.href, location.href);
      if (link.getAttribute("href").startsWith("#") || target.origin !== location.origin) continue;
      if (!/^\/records(?:\/(?:example|\d+))?\/?$/.test(target.pathname)) continue;
      if (target.pathname.endsWith("/example")) {
        target.hash = code ? "station=" + code : "";
      } else if (code) {
        target.searchParams.set("station", code);
      } else {
        target.searchParams.delete("station");
      }
      link.href = target.href;
    }
    for (const form of document.querySelectorAll(".visit-planner form")) {
      if (form.method.toLowerCase() !== "get") continue;
      let input = form.elements.namedItem("station");
      if (!input) {
        input = document.createElement("input");
        input.type = "hidden";
        input.name = "station";
        form.appendChild(input);
      }
      input.value = code;
      input.disabled = !code;
    }
  }
  function select(code, fromUser = false) {
    const choice = stations.get(code);
    const previous = stations.get(selected);
    selected = choice ? code : "";
    picker.value = selected;
    for (const [id, pin] of markers) {
      pin.getElement().classList.toggle("is-picked", id === selected);
      pin.getElement().setAttribute("aria-pressed", String(id === selected));
    }
    if (choice && fromUser && map) map.panTo([Number(choice.dataset.lat), Number(choice.dataset.lng)]);
    if (meeting) {
      if (choice && (fromUser || !meeting.value)) meeting.value = label(choice);
      if (!choice && previous && meeting.value === label(previous)) meeting.value = "";
    }
    if (mode !== "saved") {
      carryStation(selected);
      if (fromUser) {
        const here = new URL(location.href);
        if (selected) here.searchParams.set("station", selected);
        else here.searchParams.delete("station");
        if (here.hash.startsWith("#station=")) here.hash = "";
        history.replaceState(history.state, "", here);
      }
    }
    if (choice) {
      status.textContent = mode === "saved" ? "Viewing " + choice.textContent : "Meeting point: " + choice.textContent;
      external.href = "https://www.openstreetmap.org/?mlat=" + choice.dataset.lat + "&mlon=" + choice.dataset.lng + "#map=16/" + choice.dataset.lat + "/" + choice.dataset.lng;
      external.hidden = false;
    } else {
      status.textContent = mode === "saved" ? "Saved meeting point: " + (panel.dataset.saved || "None entered") : "";
      external.hidden = true;
      external.removeAttribute("href");
    }
  }
  picker.addEventListener("change", () => select(picker.value, true));
  if (meeting) meeting.addEventListener("input", () => {
    if (selected && meeting.value !== label(stations.get(selected))) select("", true);
  });
  const savedStation = Array.from(stations.values()).find(o => label(o) === panel.dataset.saved);
  const initial = mode === "saved" ? savedStation?.value : (url.searchParams.get("station") || new URLSearchParams(url.hash.slice(1)).get("station"));
  select(initial);
  if (!window.L) return;
  map = L.map(panel.querySelector("[data-canvas]"), {
    minZoom:5, maxZoom:10, zoomSnap:0.25, scrollWheelZoom:false,
    maxBounds:[[28.9,73.0],[33.3,78.0]], maxBoundsViscosity:1
  });
  const bounds = L.latLngBounds([29.55,73.83],[32.54,76.97]);
  const fit = () => map.fitBounds(bounds, {padding:[14,12], animate:false});
  fit();
  const reset = panel.querySelector("[data-reset]");
  reset.hidden = false;
  reset.addEventListener("click", fit);
  map.attributionControl.setPrefix(false);
  map.attributionControl.addAttribution("Natural Earth · DataMeet");
  L.control.scale({imperial:false}).addTo(map);
  for (const [code, option] of stations) {
    const city = option.textContent.replace(/ (Junction|City|Cantonment)?\s*\([A-Z]+\)$/, "").trim();
    const pin = L.marker([Number(option.dataset.lat),Number(option.dataset.lng)],{
      title:option.textContent, alt:option.textContent,
      icon:L.divIcon({className:"pb-icon",iconSize:[15,15],iconAnchor:[7.5,7.5]})
    }).addTo(map).bindTooltip(city, {permanent:true, direction:code==="ASR" || code==="FZR" ? "left" : "right", offset:[0,0]});
    pin.on("click", () => select(code, true));
    markers.set(code,pin);
  }
  select(selected);
  fetch(panel.dataset.base).then(response => {
    if (!response.ok) throw new Error("Map background unavailable");
    return response.json();
  }).then(data => {
    L.geoJSON(data,{interactive:false,style:feature => {
      if (feature.properties.layer==="rivers") return {color:"#7eafbd",weight:1.4,opacity:.85};
      if (feature.properties.layer==="punjab") return {color:"#60856e",weight:2,fillColor:"#d5e6c9",fillOpacity:1};
      return {color:"#b9c6ae",weight:1,fillColor:"#f0efe4",fillOpacity:1};
    }}).addTo(map);
  }).catch(() => {
    const note=document.createElement("p");
    note.textContent="The boundary layer could not load. The station picker is still available.";
    panel.querySelector(".pb-controls").appendChild(note);
  });
})();
