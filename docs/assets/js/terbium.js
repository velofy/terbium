// Point at a row, or choose it, to see where each of its values sits on the page.
const stage = document.querySelector('.demo'), rows = [...stage.querySelectorAll('tbody tr')], note = document.getElementById('where');
const marks = [...stage.querySelectorAll('.sheet [data-row]')];
function show(i) {
  rows.forEach((r, n) => { r.classList.toggle('on', n === i); r.querySelector('button').setAttribute('aria-pressed', n === i) });
  marks.forEach(m => m.classList.toggle('on', +m.dataset.row === i));
  note.textContent = rows[i].dataset.where;
}
rows.forEach((r, i) => { r.addEventListener('pointerenter', () => show(i)); r.querySelector('button').addEventListener('click', () => show(i)); r.querySelector('button').addEventListener('focus', () => show(i)) });
marks.forEach(m => m.addEventListener('pointerenter', () => show(+m.dataset.row)));
// Send the values from the page to their cells, once, when asked.
const calm = matchMedia('(prefers-reduced-motion: reduce)');
document.getElementById('again').addEventListener('click', () => {
  if (calm.matches || !stage.animate) return show(0);
  rows.forEach((r, i) => r.querySelectorAll('[data-from]').forEach((cell, n) => {
    const from = stage.querySelector(`.sheet [data-id="${cell.dataset.from}"]`);
    if (!from) return;
    const a = from.getBoundingClientRect(), b = cell.getBoundingClientRect(), s = Math.min(3, a.height / b.height);
    cell.animate([{transform: `translate(${a.left - b.left}px,${a.top - b.top}px) scale(${s})`, opacity: .2}, {opacity: 1, offset: .35}, {transform: 'none', opacity: 1}],
      {duration: 900, delay: i * 160 + n * 45, easing: 'cubic-bezier(.22,1,.36,1)', fill: 'backwards'});
  }));
  show(0);
});
