(() => {
  const finder = document.querySelector('#record-finder');
  if (!finder || typeof finder.showModal !== 'function') return;
  const finderButton = document.querySelector('[data-open-finder]');
  const number = finder.querySelector('[name=q]');
  function findRecord() {
    finder.showModal();
    number.focus();
    number.select();
  }
  finderButton.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    findRecord();
  });
  document.addEventListener('keydown', event => {
    if (event.key !== '/' || event.ctrlKey || event.altKey || event.metaKey || event.defaultPrevented ||
        event.target.closest('input, select, textarea, [contenteditable=true]') ||
        document.querySelector('dialog[open]')) return;
    event.preventDefault();
    findRecord();
  });
  for (const button of document.querySelectorAll('.rail-dialog [data-close]')) {
    button.addEventListener('click', () => button.closest('dialog').close());
  }
  const dialog = document.querySelector('#large-photo');
  if (!dialog) return;
  const opener = document.querySelector('[data-enlarge]');
  const photo = document.querySelector('#preview');
  const frame = photo.closest('.frame');
  const home = frame.parentNode;
  const stage = dialog.querySelector('[data-large-stage]');
  const zoom = dialog.querySelector('[data-zoom]');
  function fit() {
    if (!dialog.open || !photo.naturalWidth || !stage.clientWidth) return;
    const fitWidth = Math.min(stage.clientWidth, stage.clientHeight * photo.naturalWidth / photo.naturalHeight);
    frame.style.width = Math.round(fitWidth * (zoom.getAttribute('aria-pressed') === 'true' ? 2 : 1)) + 'px';
  }
  opener.hidden = false;
  opener.addEventListener('click', () => {
    dialog.querySelector('h2').textContent = document.querySelector('#preview-name').textContent;
    stage.append(frame);
    dialog.showModal();
    fit();
  });
  zoom.addEventListener('click', () => {
    const enlarged = zoom.getAttribute('aria-pressed') !== 'true';
    zoom.setAttribute('aria-pressed',String(enlarged));
    zoom.textContent = enlarged ? 'Fit photo' : 'Zoom in';
    fit();
  });
  const observer = window.ResizeObserver ? new ResizeObserver(fit) : null;
  if (observer) observer.observe(stage);
  else window.addEventListener('resize', fit);
  photo.addEventListener('load', fit);
  dialog.addEventListener('close', () => {
    home.append(frame);
    frame.style.removeProperty('width');
    zoom.setAttribute('aria-pressed','false');
    zoom.textContent = 'Zoom in';
  });
  stage.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (link && link.hash && link.pathname === location.pathname && link.search === location.search) {
      dialog.close();
    }
  });
})();
