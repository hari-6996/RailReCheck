(() => {
  const tool = document.querySelector("[data-scale-tool]");
  if (!tool) return;
  const img = tool.querySelector("[data-scale-photo]"), line = tool.querySelector("line");
  const mm = tool.querySelector("[data-length]"), px = tool.querySelector("[data-ref-px]");
  const list = tool.querySelector("[data-converted]"), status = tool.querySelector("[data-scale-status]");
  const sizes = JSON.parse(tool.querySelector("[data-size-values]").textContent);
  let first;
  function render() {
    list.replaceChildren();
    const ratio = mm.valueAsNumber / px.valueAsNumber;
    if (!(mm.valueAsNumber > 0 && px.valueAsNumber > 0 && Number.isFinite(ratio))) return;
    sizes.forEach(([w,h],i) => {
      const item = document.createElement("li");
      item.textContent = "Area " + (i+1) + " · approximately " + (ratio*w).toFixed(1) + " × " + (ratio*h).toFixed(1) + " mm";
      list.append(item);
    });
  }
  mm.addEventListener("input", render);
  px.addEventListener("input", () => {first=null;line.setAttribute("visibility","hidden");status.textContent="";render();});
  img.addEventListener("click", event => {
    const rect = img.getBoundingClientRect();
    const x = (event.clientX-rect.left)/rect.width, y = (event.clientY-rect.top)/rect.height;
    if (!first) {
      first = [x,y]; px.value=""; render();
      line.setAttribute("visibility","hidden");
      status.textContent="First endpoint selected. Click the other end.";
      return;
    }
    const span = Math.hypot((x-first[0])*img.naturalWidth,(y-first[1])*img.naturalHeight);
    if (span < 2) {status.textContent="Select two distinct endpoints.";return;}
    [first[0],first[1],x,y].forEach((v,i) => line.setAttribute(["x1","y1","x2","y2"][i],v));
    line.setAttribute("visibility","visible");
    px.value=span.toFixed(3); first=null;
    status.textContent="Reference selected. Click again to start a new measurement.";
    render();
  });
})();
