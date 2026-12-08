(() => {
  "use strict";

  function positionText(metres, isOrigin) {
    if (isOrigin) return "Starting point";
    if (metres === 0) return "At the starting marker";
    const distance = Math.abs(metres);
    const label = distance < 0.1 ? "Less than 0.1" : String(Number(distance.toFixed(1)));
    return label + " m " + (metres < 0 ? "before" : "after") + " the starting point";
  }

  function placePins(map, pins) {
    const width = map.clientWidth;
    if (!width) return;
    const largest = Math.max(...pins.map(pin => pin.offsetWidth));
    const inset = largest / 2 + 5;
    const span = Math.max(0, width - inset * 2);
    const occupied = [];
    for (const pin of pins) {
      const fraction = Math.min(1, Math.max(0, (Number(pin.dataset.metres) + 500) / 1000));
      const center = inset + span * fraction;
      const left = center - pin.offsetWidth / 2;
      let lane = occupied.findIndex(end => end + 8 <= left);
      if (lane < 0) lane = occupied.length;
      occupied[lane] = center + pin.offsetWidth / 2;
      const bottom = 29 + lane * 41;
      pin.style.setProperty("--rr-pin-x", center + "px");
      pin.style.setProperty("--rr-pin-base", bottom + "px");
      pin.style.setProperty("--rr-stem", (bottom - 18) + "px");
    }
    const height = (72 + 41 * Math.max(0, occupied.length - 1)) + "px";
    if (map.style.height !== height) map.style.height = height;
  }

  function mount(panel) {
    const map = panel.querySelector(".rr-map");
    const pins = Array.from(map.querySelectorAll(".rr-pin"));
    if (!pins.length) return;
    const origin = pins.find(pin => pin.dataset.record === panel.dataset.record) || pins[0];
    function select(pin) {
      for (const item of pins) {
        item.setAttribute("aria-pressed", String(item === pin));
        item.tabIndex = item === pin ? 0 : -1;
      }
      const data = pin.dataset;
      panel.querySelector("[data-title]").textContent = "Record " + data.record + " · " + data.defect;
      panel.querySelector("[data-location]").textContent = positionText(Number(data.metres), pin === origin) + " · km " + data.km;
      const priority = {RED: "Red", YEL: "Yellow"}[data.priority] || data.priority;
      panel.querySelector("[data-priority-label]").textContent = priority + " priority";
      panel.querySelector("[data-membership]").textContent = data.visit ? "Already assigned to visit " + data.visit : "Included when you assign this group";
      const link = panel.querySelector("[data-visit-link]");
      link.hidden = !data.visit;
      if (data.visit) link.href = data.visitUrl;
      else link.removeAttribute("href");
    }
    for (const [index, pin] of pins.entries()) {
      pin.addEventListener("click", () => select(pin));
      pin.addEventListener("keydown", event => {
        const target = {ArrowLeft: Math.max(0, index - 1), ArrowRight: Math.min(index + 1, pins.length - 1), Home: 0, End: pins.length - 1}[event.key];
        if (target === undefined) return;
        event.preventDefault();
        select(pins[target]);
        pins[target].focus();
      });
    }
    panel.hidden = false;
    select(origin);
    const layout = () => placePins(map, pins);
    layout();
    if ("ResizeObserver" in window) new ResizeObserver(layout).observe(map);
    else window.addEventListener("resize", layout);
    if (document.fonts) document.fonts.ready.then(layout);
  }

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

  const copy = document.querySelector("[data-copy-location]");
  if (copy && navigator.clipboard && navigator.clipboard.writeText) {
    copy.hidden = false;
    copy.addEventListener("click", async () => {
      const status = document.querySelector(".vp-copy-status");
      try {
        await navigator.clipboard.writeText(copy.dataset.copyLocation);
        status.textContent = "Location copied";
      } catch {
        status.textContent = copy.dataset.copyLocation;
      }
    });
  }

  for (const panel of document.querySelectorAll("[data-track-view]")) mount(panel);
})();
