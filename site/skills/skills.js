// Search and the kind buttons. Without this script the page shows everything.
const items = [...document.querySelectorAll('.item')];
const find = document.querySelector('#find');
const count = document.querySelector('#count');
const kinds = [...document.querySelectorAll('[data-show]')];
let kind = '';
document.querySelector('.skill-search').hidden = false;
function search() {
  const words = find.value.toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  items.forEach(item => {
    item.hidden = (kind && item.dataset.kind !== kind) || !words.every(word => item.dataset.words.includes(word));
    if (!item.hidden) shown += 1;
  });
  count.textContent = shown ? `${shown} of ${items.length}` : 'Nothing fits. Any other MCP server can still be added by hand.';
}
kinds.forEach(button => button.addEventListener('click', () => {
  kind = button.dataset.show;
  kinds.forEach(other => other.setAttribute('aria-pressed', String(other === button)));
  search();
}));
find.addEventListener('input', search);
search();
// A link to one line, such as #study-cards, opens it.
function open() {
  const item = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (item && item.classList.contains('item')) { item.open = true; item.scrollIntoView(); }
}
addEventListener('hashchange', open);
open();
