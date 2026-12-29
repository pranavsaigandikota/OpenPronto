// The search box. Without this script the page shows every skill.
const cards = [...document.querySelectorAll('.skill')];
const find = document.querySelector('#find');
const count = document.querySelector('#count');
document.querySelector('.skill-search').hidden = false;
function search() {
  const words = find.value.toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  cards.forEach(card => {
    card.hidden = !words.every(word => card.dataset.words.includes(word));
    if (!card.hidden) shown += 1;
  });
  count.textContent = words.length ? (shown === 1 ? '1 skill fits.' : `${shown || 'No'} skills fit.`) : `${cards.length} skills.`;
}
find.addEventListener('input', search);
search();
