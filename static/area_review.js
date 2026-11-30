const reviewForm = document.querySelector('.observation-form form');
reviewForm?.addEventListener('change', event => {
  if (event.target.name !== 'grade') return;
  const help = reviewForm.querySelector('.grade-action-preview');
  help.textContent = 'Suggested next step · ' + event.target.dataset.action;
  help.hidden = false;
});
