const form = document.querySelector('[data-search]');
if (form) {
  const input = form.querySelector('input');
  const cards = [...document.querySelectorAll('[data-result]')];
  const more = document.querySelector('[data-more]');
  const status = document.querySelector('[data-count]');
  const empty = document.querySelector('[data-empty]');
  const step = 12;
  let limit = step;
  const render = () => {
    const terms = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let count = 0;
    for (const card of cards) {
      const matches = terms.every((term) => card.dataset.searchText.toLowerCase().includes(term));
      if (matches) count += 1;
      card.hidden = !matches || count > limit;
    }
    status.textContent = count ? `Showing ${Math.min(limit, count)} of ${count}` : 'No results';
    empty.hidden = count > 0;
    more.hidden = count <= limit;
  };
  const update = () => { limit = step; render(); };
  form.addEventListener('submit', (event) => { event.preventDefault(); update(); });
  form.addEventListener('reset', () => { requestAnimationFrame(update); });
  input.addEventListener('input', update);
  more.addEventListener('click', () => { limit += step; render(); });
  input.value = (new URLSearchParams(location.search).get('q') || '').slice(0, 100);
  render();
}
