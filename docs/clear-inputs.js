// Use the ordinary input event so existing search, selection and stale-result guards run.
for (const button of document.querySelectorAll('button[data-clear]')) {
  const input = document.getElementById(button.dataset.clear);
  if (!input) continue;
  button.addEventListener('click', () => {
    input.value = '';
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.focus();
  });
}
