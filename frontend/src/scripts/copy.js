// A button with data-copy copies the text of the element with that id.
const status = document.getElementById('copied');

for (const button of document.querySelectorAll('[data-copy]')) {
  const label = button.textContent;
  let timer;
  button.addEventListener('click', async () => {
    const source = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(source.textContent);
    } catch {
      // No permission, or a page without https: leave it one Ctrl+C away.
      getSelection().selectAllChildren(source);
      return;
    }
    // The size it has: a wider or taller button moves the page under a finger.
    const { width, height } = button.getBoundingClientRect();
    button.style.cssText = `width: ${width}px; height: ${height}px`;
    button.textContent = '✓';
    status.textContent = 'Nukopijuota';
    clearTimeout(timer);
    timer = setTimeout(() => {
      button.style.cssText = '';
      button.textContent = label;
      status.textContent = '';
    }, 1500);
  });
}
