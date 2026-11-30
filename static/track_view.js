(() => {
  "use strict";

  function positionText(metres, isOrigin) {
    if (isOrigin) return "You selected this spot";
    if (metres === 0) return "At the same milepost";
    const distance = Math.abs(metres);
    const label = distance < 0.1 ? "Less than 0.1" : String(Number(distance.toFixed(1)));
    return label + " m " + (metres < 0 ? "before" : "after") + " the selected spot";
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

  function setupAssignment(panel, available, total) {
    const label = count => count + (count === 1 ? " finding" : " findings");
    const summary = panel.querySelector("[data-summary]");
    const assigned = total - available;
    summary.textContent = available ? label(available) + " available for this visit" : "All findings already have a visit.";
    if (available && assigned) summary.textContent += " · " + assigned + " already assigned";
    if (!available) return;

    // Submit through the planner's own button so its engineer selection,
    // CSRF token, grouping rules and protection against duplicate visits all apply.
    const choices = [];
    for (const form of document.forms) {
      if (form.method.toLowerCase() !== "post") continue;
      for (const control of form.querySelectorAll('button:not([type]), button[type="submit"], input[type="submit"]')) {
        const caption = (control.textContent || control.value || "").trim();
        const action = new URL(control.getAttribute("formaction") || form.action, location.href);
        if (action.origin !== location.origin || control.disabled) continue;
        if (!/assign/i.test(action.pathname + " " + caption)) continue;
        const automatic = /auto|automatically/i.test([caption, action.pathname, control.value].join(" "));
        choices.push({form, control, automatic});
      }
    }
    const choice = choices.find(item => item.automatic) || choices[0];
    if (!choice) return;
    const {form, control, automatic} = choice;
    const button = panel.querySelector("[data-assign]");
    function update() {
      const missing = form.querySelector("input:invalid,select:invalid,textarea:invalid");
      button.textContent = missing && !automatic ? "Choose an engineer" : "Assign " + label(available);
    }
    button.hidden = false;
    update();
    form.addEventListener("input", update);
    form.addEventListener("change", update);
    button.addEventListener("click", () => {
      if (!control.formNoValidate && !form.noValidate && !form.checkValidity()) {
        const field = form.querySelector(":invalid");
        if (field) {
          const section = field.closest("details");
          if (section) section.open = true;
          field.scrollIntoView({block: "center"});
          field.focus();
          form.reportValidity();
        }
        return;
      }
      control.click();
    });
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
      panel.querySelector("[data-location]").textContent = positionText(Number(data.metres), pin === origin) + " · Milepost " + data.mile;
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
    // A locally updated planner can use a different heading or wrapper.
    const host = panel.parentElement;
    const heading = Array.from(host.children).find(child => child !== panel && child.querySelector("h1"));
    if (heading && (heading.matches("header, .pagehead, .page-head") || !heading.querySelector("form, table, section"))) heading.after(panel);
    panel.hidden = false;
    select(origin);
    setupAssignment(panel, pins.filter(pin => !pin.dataset.visit).length, pins.length);
    const layout = () => placePins(map, pins);
    layout();
    if ("ResizeObserver" in window) new ResizeObserver(layout).observe(map);
    else window.addEventListener("resize", layout);
    if (document.fonts) document.fonts.ready.then(layout);
  }

  for (const panel of document.querySelectorAll("[data-track-view]")) mount(panel);
})();
