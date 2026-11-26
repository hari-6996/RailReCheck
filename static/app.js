const photoInput = document.querySelector('#image-input');
const preview = document.querySelector('#preview');
const error = document.querySelector('#file-error');
let previewUrl;

function renderSelection(file) {
  if (!file) return;
  if (file.size > 9 * 1024 * 1024 || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    error.textContent = 'Choose a JPG, PNG or WebP under 9 MB.';
    photoInput.value = '';
    selectSample(document.querySelector('.sample.selected') || document.querySelector('.sample'), false);
    return;
  }
  error.textContent = '';
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(file);
  preview.src = previewUrl;
  document.querySelector('#preview-name').textContent = file.name;
  document.querySelector('#preview-source').textContent = 'Device photo';
  document.querySelectorAll('.sample').forEach(b => {
    b.classList.remove('selected');
    b.setAttribute('aria-pressed', 'false');
  });
}

function selectSample(button, clearError = true) {
  if (clearError) error.textContent = '';
  photoInput.value = '';
  document.querySelector('#sample-id').value = button.dataset.key;
  preview.src = button.dataset.image;
  document.querySelector('#preview-name').textContent = 'Archive photo ' + button.dataset.key;
  document.querySelector('#preview-source').textContent = 'Track photograph';
  document.querySelectorAll('.sample').forEach(b => {
    b.classList.toggle('selected', b === button);
    b.setAttribute('aria-pressed', b === button ? 'true' : 'false');
  });
}

photoInput?.addEventListener('change', () => renderSelection(photoInput.files[0]));
document.querySelectorAll('.sample').forEach(b => b.addEventListener('click', () => selectSample(b)));
const drop = document.querySelector('#drop');
for (const eventName of ['dragenter', 'dragover', 'dragleave', 'drop']) {
  drop?.addEventListener(eventName, event => {
    event.preventDefault();
    drop.classList.toggle('dragging', eventName === 'dragover' || eventName === 'dragenter');
    if (eventName === 'drop' && event.dataTransfer.files.length) {
      photoInput.files = event.dataTransfer.files;
      renderSelection(photoInput.files[0]);
    }
  });
}
document.querySelector('#show-boxes')?.addEventListener('change', e => document.querySelector('#boxes').hidden = !e.target.checked);
document.querySelector('#example')?.addEventListener('click', e => {
  const f = e.target.form.elements;
  f.kind.value = 'XLEVEL';
  f.track_class.value = '5';
  f.amplitude.value = '0.90';
  f.feet.value = '3';
  f.amplitude.focus();
});
document.querySelectorAll('form[data-busy]').forEach(f => f.addEventListener('submit', () => {
  const b = f.querySelector('button[type=submit]');
  b.disabled = true;
  b.textContent = f.dataset.busy;
}));
window.addEventListener('pageshow', event => {
  if (event.persisted) location.reload();
});
