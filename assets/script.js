document.getElementById('year').textContent = new Date().getFullYear();

// Language is decided by the page itself (/, /en/, /ja/ are separate documents),
// so the switcher in the nav is a set of plain links — nothing to do here.

const pubList = document.getElementById('pub-list');
const pubToggle = document.getElementById('pub-toggle');

// The list is grouped by year. When collapsed, only the first few papers show,
// and a year whose papers are all hidden disappears with them. Without JS
// nothing is marked, so the full list stays visible.
const PUBS_SHOWN = 8;
if (pubList) {
  pubList.querySelectorAll('.pub-list li').forEach((li, i) => {
    if (i >= PUBS_SHOWN) li.classList.add('is-extra');
  });
  pubList.querySelectorAll('.pub-group').forEach((group) => {
    if (!group.querySelector('li:not(.is-extra)')) group.classList.add('is-extra');
  });
}

const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

if (pubList && pubToggle) {
  pubToggle.addEventListener('click', () => {
    const collapsed = pubList.classList.toggle('collapsed');
    pubToggle.setAttribute('aria-expanded', String(!collapsed));
    pubToggle.textContent = collapsed ? pubToggle.dataset.show : pubToggle.dataset.hide;
    // Collapsing from the bottom of a long list would leave the reader deep
    // in a later section; bring the publications heading back into view.
    const section = document.getElementById('publications');
    if (collapsed && section && section.getBoundingClientRect().top < 0) {
      section.scrollIntoView({ behavior: reducedMotion ? 'instant' : 'smooth' });
    }
  });
}

// Grants, intellectual property and supervised theses: the first few, the rest behind a button.
// The button is hidden in the markup, so without JS the full lists stay visible.
const RECORDS_SHOWN = { grants: 5, patents: 5, supervision: 6 };
Object.keys(RECORDS_SHOWN).forEach((name) => {
  const section = document.getElementById(name);
  const button = document.getElementById(name + '-toggle');
  const list = section && section.querySelector('.grant-list');
  if (!list || !button || !pubToggle || list.children.length <= RECORDS_SHOWN[name] + 1) return;
  const show = button.textContent.replace('{n}', list.children.length);
  Array.from(list.children).slice(RECORDS_SHOWN[name]).forEach((li) => li.classList.add('is-extra'));
  list.classList.add('collapsed');
  list.id = name + '-list';
  button.setAttribute('aria-controls', list.id);
  button.textContent = show;
  button.hidden = false;
  button.addEventListener('click', () => {
    const collapsed = list.classList.toggle('collapsed');
    button.setAttribute('aria-expanded', String(!collapsed));
    button.textContent = collapsed ? show : pubToggle.dataset.hide;
    if (collapsed && section.getBoundingClientRect().top < 0) {
      section.scrollIntoView({ behavior: reducedMotion ? 'instant' : 'smooth' });
    }
  });
});

// Publication search and type filter. The type is read from the venue, so new
// entries added by tools/update_pubs.py are sorted without any extra markup;
// anything that matches none of these patterns counts as a journal article.
const pubKinds = [
  ['preprint', /preprint|arxiv|ssrn|zenodo/i],
  ['thesis', /skripsi|tesis|thesis|disertasi|dissertation/i],
  ['service', /pengabdian|abdi|papuma|community serv|untuk masyarakat|jiter-pm|digital masyarakat/i],
  ['conf', /conference|konferensi|proceeding|prosiding|seminar|symposium|tronshow|workshop/i],
];
const pubKindOf = (venue) => (pubKinds.find(([, re]) => re.test(venue)) || ['journal'])[0];
// Case and accents are ignored, so "aplikasi" also finds "Aplikasi".
const pubNorm = (text) => text.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[‘’]/g, "'").toLowerCase();

const pubItems = pubList ? [...pubList.querySelectorAll('.pub-list li')] : [];
pubItems.forEach((li, i) => {
  const venue = li.querySelector('.venue');
  li.dataset.n = String(i + 1); // keeps each paper's number while others are filtered out
  li.dataset.kind = pubKindOf(venue ? venue.textContent : '');
  li.dataset.text = pubNorm(li.textContent + ' ' + li.closest('.pub-group').querySelector('.pub-year').textContent);
});

// The paper's title (its link text), used to tell its buttons apart.
const pubTitleOf = (li) => li.querySelector('a').textContent.trim();
// On a research topic page the papers have a row for these buttons under the venue.
const topicItems = [...document.querySelectorAll('.topic-papers-card > li')];
const actsOf = (li) => li.querySelector('.paper-acts') || li;

// The BibTeX of every paper, keyed by its link; fetched once, when first needed.
let bibs = null;
const loadBibs = () => bibs || (bibs = fetch('/data/bibtex.json').then((r) => {
  if (!r.ok) throw new Error(r.status);
  return r.json();
}).catch(() => { bibs = null; return {}; }));

// "Cite" button on every paper (the selected copies below inherit it). The
// BibTeX lives in /data/bibtex.json, keyed by the paper's link, made by
// tools/update_bib.py; it is fetched on the first click only.
const citeDialog = document.getElementById('cite-dialog');
if (citeDialog && (pubItems.length || topicItems.length) && typeof citeDialog.showModal === 'function') {
  const label = document.getElementById('cite-btn-tpl').textContent;
  [...pubItems, ...topicItems].forEach((li) => {
    const row = actsOf(li);
    row.insertAdjacentHTML('beforeend', ' <button type="button" class="cite-btn"></button>');
    row.lastElementChild.textContent = label;
    // Every button reads "Cite"; name the paper too so screen readers can tell them apart.
    row.lastElementChild.setAttribute('aria-label', label + ': ' + pubTitleOf(li));
  });

  const bibBox = document.getElementById('cite-bib');
  const copyBtn = document.getElementById('cite-copy');
  const copyLabel = copyBtn.textContent;
  const download = document.getElementById('cite-download');
  let downloadUrl = null;

  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('.cite-btn');
    if (!btn) return;
    const link = btn.closest('li').querySelector('a').getAttribute('href');
    const bib = (await loadBibs())[link];
    bibBox.textContent = bib || document.getElementById('cite-error-tpl').textContent;
    copyBtn.hidden = download.hidden = !bib;
    copyBtn.textContent = copyLabel;
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    if (bib) {
      downloadUrl = URL.createObjectURL(new Blob([bib + '\n'], { type: 'application/x-bibtex' }));
      download.href = downloadUrl;
      download.download = (bib.match(/^@\w+\{([^,]+),/) || [, 'citation'])[1] + '.bib';
    }
    citeDialog.showModal();
  });

  copyBtn.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(bibBox.textContent);
    } catch {
      // Older or non-secure contexts: select the text so Ctrl+C works.
      getSelection().selectAllChildren(bibBox);
      return;
    }
    copyBtn.textContent = document.getElementById('cite-copied-tpl').textContent;
  });
  document.getElementById('cite-close').addEventListener('click', () => citeDialog.close());
  // A click on the backdrop (outside the box) closes it too.
  citeDialog.addEventListener('click', (e) => { if (e.target === citeDialog) citeDialog.close(); });
}

// Selected publications: copies of the entries whose links are listed in
// data-selected, in that order, each with its year.
const pubSelected = document.getElementById('pub-selected');
if (pubSelected && pubItems.length) {
  const target = pubSelected.querySelector('ol');
  pubSelected.dataset.selected.split(/\s+/).filter(Boolean).forEach((url) => {
    const li = pubItems.find((item) => item.querySelector('a').getAttribute('href') === url);
    if (!li) return;
    const copy = li.cloneNode(true);
    copy.className = '';
    ['n', 'kind', 'text'].forEach((key) => delete copy.dataset[key]);
    const year = li.closest('.pub-group').querySelector('.pub-year').textContent;
    const badge = document.createElement('span');
    badge.className = 'pub-sel-year';
    badge.textContent = year;
    const cite = copy.querySelector('.cite-btn');
    copy.insertBefore(badge, cite); // year first, then the Cite button
    copy.insertBefore(document.createTextNode(' '), badge);
    target.appendChild(copy);
  });
  if (target.children.length) pubSelected.hidden = false;
}

// Citation count and open-access PDF for each paper, from /data/pubmeta.json (made
// weekly by tools/update_cites.py from OpenAlex). Added to the full list and to
// the selected copies; a paper without data simply gets neither.
const tplText = (id) => (document.getElementById(id) || {}).textContent || '';
if ((pubItems.length || topicItems.length) && document.getElementById('cites-tpl')) {
  fetch('/data/pubmeta.json').then((r) => (r.ok ? r.json() : {})).then((meta) => {
    const citesLabel = tplText('cites-tpl');
    const citesOne = tplText('cites-one-tpl');
    const citesTitle = tplText('cites-title-tpl');
    const pdfLabel = tplText('pdf-btn-tpl');
    const pdfTitle = tplText('pdf-title-tpl');
    const codeLabel = tplText('code-btn-tpl');
    const codeTitle = tplText('code-title-tpl');
    document.querySelectorAll('#pub-list .pub-list li, #pub-selected li, .topic-papers-card > li').forEach((li) => {
      const info = meta[li.querySelector('a').getAttribute('href')];
      if (!info) return;
      const before = li.querySelector('.cite-btn'); // badges go before "Cite"
      const add = (el) => {
        const row = actsOf(li);
        row.insertBefore(el, before);
        row.insertBefore(document.createTextNode(' '), el);
      };
      if (info.cites > 0) {
        const badge = document.createElement('span');
        badge.className = 'cites';
        badge.title = citesTitle;
        badge.textContent = info.cites === 1 ? citesOne : citesLabel.replace('{n}', info.cites);
        add(badge);
      }
      if (info.pdf) {
        const pdf = document.createElement('a');
        pdf.className = 'pdf-btn';
        pdf.href = info.pdf;
        pdf.target = '_blank';
        pdf.rel = 'noreferrer';
        pdf.title = pdfTitle;
        pdf.textContent = pdfLabel;
        pdf.setAttribute('aria-label', pdfLabel + ': ' + pubTitleOf(li));
        add(pdf);
      }
      if (info.code && codeLabel) {
        const code = document.createElement('a');
        code.className = 'pdf-btn';
        code.href = info.code;
        code.target = '_blank';
        code.rel = 'noreferrer';
        code.title = codeTitle;
        code.textContent = codeLabel;
        code.setAttribute('aria-label', codeLabel + ': ' + pubTitleOf(li));
        add(code);
      }
    });
  }).catch(() => {});
}

// Indexing labels ("Scopus Q2", "SINTA 3") per venue, from /data/pubindex.json
// (tools/update_index.py, values checked by hand). Each paper gets badges right
// after its venue, and data-idx for the Scopus/SINTA filter.
if (pubItems.length) {
  fetch('/data/pubindex.json').then((r) => (r.ok ? r.json() : {})).then((index) => {
    document.querySelectorAll('#pub-list .pub-list li, #pub-selected li').forEach((li) => {
      const venue = li.querySelector('.venue');
      const info = venue && index[venue.textContent];
      if (!info) return;
      const labels = [];
      // A journal Scopus dropped only counts for papers up to its last covered year.
      const yearEl = li.closest('.pub-group') ? li.closest('.pub-group').querySelector('.pub-year')
        : li.querySelector('.pub-sel-year');
      const year = yearEl ? parseInt(yearEl.textContent, 10) : 0;
      const inScopus = info.scopus && !(info.scopus_until && year > info.scopus_until);
      if (inScopus) labels.push(['scopus', info.scopus === 'Scopus' ? 'Scopus' : 'Scopus ' + info.scopus]);
      if (info.sinta) labels.push(['sinta', 'SINTA ' + info.sinta]);
      if (!labels.length) return;
      li.dataset.idx = labels.map(([k]) => k).join(' ');
      let at = venue.nextSibling; // the "." after the venue
      labels.forEach(([k, text]) => {
        const badge = document.createElement('span');
        badge.className = 'idx-badge idx-' + k;
        badge.textContent = text;
        at.after(document.createTextNode(' '), badge);
        at = badge;
      });
    });
    document.dispatchEvent(new Event('pubindex-ready'));
  }).catch(() => {});
}

const pubTools = document.getElementById('pub-tools');
if (pubTools && pubItems.length) {
  const search = document.getElementById('pub-search');
  const count = document.getElementById('pub-count');
  const countTpl = document.getElementById('pub-count-tpl').textContent;
  const noneText = document.getElementById('pub-none-tpl').textContent;
  const chips = [...document.querySelectorAll('#kind-filters .chip')];
  const idxBox = document.getElementById('idx-filters');
  const idxChips = idxBox ? [...idxBox.querySelectorAll('.chip')] : [];
  const groups = [...pubList.querySelectorAll('.pub-group')];
  const yearN = document.getElementById('pub-year-n').textContent;
  const yearOne = document.getElementById('pub-year-one').textContent;
  // The number of papers under each year; while filtering, the number that match. It is drawn by the
  // style sheet from data-count, so the heading's own text stays just the year.
  const countYears = () => groups.forEach((g) => {
    const n = g.querySelectorAll('li:not(.is-out)').length;
    g.querySelector('.pub-year').dataset.count = (n === 1 ? yearOne : yearN).replace('{n}', n);
  });
  countYears();
  let kind = 'all';
  let idx = 'all';

  search.placeholder = pubTools.querySelector('label').textContent;
  chips.forEach((chip) => {
    const k = chip.dataset.kind;
    const n = k === 'all' ? pubItems.length : pubItems.filter((li) => li.dataset.kind === k).length;
    chip.querySelector('.chip-n').textContent = n;
    if (!n) chip.hidden = true; // no empty categories
  });

  const apply = () => {
    const words = pubNorm(search.value).split(/\s+/).filter(Boolean);
    const active = words.length > 0 || kind !== 'all' || idx !== 'all';
    let shown = 0;
    pubItems.forEach((li) => {
      const match = (kind === 'all' || li.dataset.kind === kind)
        && (idx === 'all' || (li.dataset.idx || '').split(' ').includes(idx))
        && words.every((w) => li.dataset.text.includes(w));
      li.classList.toggle('is-out', !match);
      if (match) shown += 1;
    });
    groups.forEach((g) => g.classList.toggle('is-out', !g.querySelector('li:not(.is-out)')));
    countYears();
    // While filtering, every match is shown, so the collapse and its button step aside.
    pubList.classList.toggle('filtering', active);
    if (pubToggle) pubToggle.hidden = active;
    count.textContent = !active ? ''
      : shown ? countTpl.replace('{n}', shown).replace('{total}', pubItems.length)
      : noneText;
  };

  // The list shows the authors' initials; the search takes the full names from the BibTeX.
  let named = false;
  const addAuthors = () => loadBibs().then((all) => {
    if (named || !Object.keys(all).length) return;
    named = true;
    pubItems.forEach((li) => {
      const found = /^\s*author\s*=\s*\{(.*)\},?\s*$/m.exec(all[li.querySelector('a').getAttribute('href')] || '');
      if (found) li.dataset.text += ' ' + pubNorm(found[1].replace(/ and /g, ' '));
    });
    if (search.value) apply();
  });
  search.addEventListener('focus', addAuthors);
  search.addEventListener('input', () => { apply(); if (!named) addAuthors(); });
  search.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && search.value) { search.value = ''; apply(); }
  });
  chips.forEach((chip) => chip.addEventListener('click', () => {
    kind = chip.dataset.kind;
    chips.forEach((c) => c.setAttribute('aria-pressed', String(c === chip)));
    apply();
  }));
  idxChips.forEach((chip) => chip.addEventListener('click', () => {
    idx = chip.dataset.idx;
    idxChips.forEach((c) => c.setAttribute('aria-pressed', String(c === chip)));
    apply();
  }));
  // The indexing labels arrive later (data/pubindex.json); count them then.
  document.addEventListener('pubindex-ready', () => {
    let any = false;
    idxChips.forEach((chip) => {
      if (chip.dataset.idx === 'all') return;
      const n = pubItems.filter((li) => (li.dataset.idx || '').split(' ').includes(chip.dataset.idx)).length;
      chip.querySelector('.chip-n').textContent = n;
      chip.hidden = !n;
      any = any || n > 0;
    });
    if (idxBox) idxBox.hidden = !any;
  });
  pubTools.hidden = false;
}

// Keep --nav-h equal to the sticky navbar's height so anchor jumps
// (scroll-padding-top in style.css) land just below it at every width.
const siteNav = document.querySelector('.site-nav');
if (siteNav) {
  const setNavHeight = (h) => {
    document.documentElement.style.setProperty('--nav-h', h + 'px');
  };
  if ('ResizeObserver' in window) {
    // The observer reports the size on its first callback too, so there is no
    // need to read offsetHeight here (that forced a layout mid-script).
    new ResizeObserver(([entry]) => {
      const box = entry.borderBoxSize && entry.borderBoxSize[0];
      setNavHeight(box ? box.blockSize : siteNav.offsetHeight);
    }).observe(siteNav);
  } else {
    const measure = () => setNavHeight(siteNav.offsetHeight);
    measure();
    window.addEventListener('resize', measure);
  }
}

// On the other pages the menu scrolls sideways on a small phone: start with the open page in view.
const openPage = document.querySelector('.nav-links a[aria-current="page"]');
if (openPage) {
  const row = openPage.closest('.nav-links');
  const over = openPage.getBoundingClientRect().right - row.getBoundingClientRect().right + 16;
  if (over > 0) row.scrollLeft += over;
}

// Highlight the nav link for the section currently on screen.
const navLinks = Array.from(document.querySelectorAll('.nav-links a[href^="#"]'));
if (navLinks.length) {
  const linkFor = new Map();
  const sections = [];
  navLinks.forEach((a) => {
    const section = document.getElementById(a.getAttribute('href').slice(1));
    if (section) {
      linkFor.set(section, a);
      sections.push(section);
    }
  });

  // On narrow screens the links sit in a sideways-scrolling row; keep the
  // highlighted one on screen. Only the row scrolls, never the page.
  const navRow = document.querySelector('.nav-links');
  const revealInNav = (a) => {
    if (!navRow || navRow.scrollWidth <= navRow.clientWidth) return;
    const row = navRow.getBoundingClientRect();
    const link = a.getBoundingClientRect();
    if (link.left < row.left + 16 || link.right > row.right - 40) {
      navRow.scrollTo({
        left: navRow.scrollLeft + link.left - row.left - 16,
        behavior: reducedMotion ? 'instant' : 'smooth',
      });
    }
  };

  // The current section is the last one whose top has passed a line just below the
  // navbar. The end of the page is special: its short sections never get that far
  // up, so there the one that was clicked counts, or else the last one.
  const LINE = 120;
  let shown = null;
  const setCurrent = () => {
    let current = null;
    // Sections side by side share a top: the first counts, unless the other was clicked.
    const topOf = (s) => Math.round(s.getBoundingClientRect().top);
    sections.forEach((s) => {
      if (topOf(s) > LINE) return;
      if (!current || topOf(s) !== topOf(current) || '#' + s.id === location.hash) current = s;
    });
    const page = document.documentElement;
    if (window.scrollY > 0 && window.innerHeight + window.scrollY >= page.scrollHeight - 4) {
      const target = sections.find((s) => '#' + s.id === location.hash);
      current = target && target.getBoundingClientRect().top > 0 ? target : sections[sections.length - 1];
    }
    if (current === shown) return;
    shown = current;
    navLinks.forEach((a) => {
      const on = !!current && linkFor.get(current) === a;
      a.classList.toggle('is-current', on);
      if (on) {
        a.setAttribute('aria-current', 'true');
        revealInNav(a);
      } else {
        a.removeAttribute('aria-current');
      }
    });
  };
  let queued = false;
  const queue = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; setCurrent(); });
  };
  window.addEventListener('scroll', queue, { passive: true });
  window.addEventListener('resize', queue);
  window.addEventListener('hashchange', queue);
  queue();
}

// Dark / light theme toggle (initial value is set inline in <head> to avoid a flash).
// Until the visitor picks a theme with the button, the page follows the
// operating system setting, also when it changes while the page is open.
const themeToggle = document.getElementById('theme-toggle');
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
const savedTheme = () => {
  try { return localStorage.getItem('theme'); } catch (e) { return null; }
};
systemDark.addEventListener('change', (e) => {
  if (savedTheme()) return;
  document.documentElement.setAttribute('data-theme', e.matches ? 'dark' : 'light');
  if (themeToggle) themeToggle.setAttribute('aria-pressed', String(e.matches));
});
if (themeToggle) {
  const isDark = () => document.documentElement.getAttribute('data-theme') === 'dark';
  // The theme itself is applied in <head>; sync the button's pressed state here.
  themeToggle.setAttribute('aria-pressed', String(isDark()));
  themeToggle.addEventListener('click', () => {
    const next = isDark() ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    themeToggle.setAttribute('aria-pressed', String(next === 'dark'));
    try { localStorage.setItem('theme', next); } catch (e) {}
  });
}

// Card at the edge of the home page that points to the publication graph. It slides in once
// the hero has been scrolled past, stays put down the page, and steps aside only at the end,
// where it would cover the contact section and footer. Closing it or opening the graph keeps
// it away for the rest of the visit (until the tab is closed); the next visit shows it again.
const GRAPH_PROMO = {
  id: ['Graf Publikasi', 'Lihat hubungan antara publikasi, topik, dan rekan penulis saya.', 'Buka graf', 'Tutup'],
  en: ['Publication Graph', 'See how my publications, topics and co-authors are connected.', 'Open the graph', 'Close'],
  ja: ['論文グラフ', '論文・研究テーマ・共著者のつながりをご覧いただけます。', 'グラフを見る', '閉じる'],
};
const graphPromoSettled = () => {
  try { return sessionStorage.getItem('graph-promo-settled'); } catch (e) { return null; }
};
const settleGraphPromo = () => {
  try { sessionStorage.setItem('graph-promo-settled', '1'); } catch (e) {}
};
const graphLink = document.querySelector('[data-i18n="graph_link"]');
if (graphLink) graphLink.addEventListener('click', settleGraphPromo);
const promoHero = document.querySelector('.home-hero');
if (graphLink && promoHero && 'IntersectionObserver' in window && !graphPromoSettled()) {
  const [title, text, action, close] = GRAPH_PROMO[document.documentElement.lang] || GRAPH_PROMO.en;
  const card = document.createElement('aside');
  card.className = 'graph-promo';
  card.setAttribute('aria-label', title);
  card.setAttribute('data-nosnippet', '');
  card.innerHTML = '<div class="graph-promo-art"><svg viewBox="0 0 300 124" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
    + '<path class="edges" d="M150 62 108 32M150 62 116 96M150 62 196 36M150 62 188 98M108 32 58 26M108 32 52 68M116 96 52 68M116 96 70 104M196 36 240 58M196 36 188 98M188 98 240 58M240 58 274 92M188 98 232 108"/>'
    + '<circle class="halo" cx="150" cy="62" r="24"/><circle cx="150" cy="62" r="14" fill="#5ecfc4"/>'
    + '<g fill="#fff"><circle cx="108" cy="32" r="7"/><circle cx="188" cy="98" r="8"/><circle cx="52" cy="68" r="6"/><circle cx="240" cy="58" r="8"/></g>'
    + '<g fill="#ffcf70"><circle cx="116" cy="96" r="7"/><circle cx="196" cy="36" r="6"/><circle cx="274" cy="92" r="5"/></g>'
    + '<g fill="#a5ebe3"><circle cx="58" cy="26" r="4"/><circle cx="70" cy="104" r="4"/><circle cx="232" cy="108" r="4"/></g></svg></div>'
    + '<div class="graph-promo-body"><strong></strong><p></p><a></a></div><button type="button">×</button>';
  card.querySelector('strong').textContent = title;
  card.querySelector('p').textContent = text;
  const open = card.querySelector('a');
  open.href = graphLink.getAttribute('href');
  open.textContent = action;
  open.insertAdjacentHTML('beforeend', '<span aria-hidden="true">→</span>');
  open.addEventListener('click', settleGraphPromo);
  const shut = card.querySelector('button');
  shut.title = close;
  shut.setAttribute('aria-label', close);
  document.body.append(card);

  const onScreen = new Set();
  const watcher = new IntersectionObserver((entries) => {
    entries.forEach((e) => (e.isIntersecting ? onScreen.add(e.target) : onScreen.delete(e.target)));
    card.classList.toggle('is-open', !onScreen.size);
  });
  [promoHero, document.getElementById('contact'), document.querySelector('footer')]
    .forEach((el) => el && watcher.observe(el));
  shut.addEventListener('click', () => { settleGraphPromo(); watcher.disconnect(); card.remove(); });
}

// Research topic pages: mark the part being read in the contents beside the text.
const tocLinks = [...document.querySelectorAll('.topic-toc a')];
if (tocLinks.length) {
  const heads = tocLinks.map((a) => document.getElementById(a.hash.slice(1)));
  let chosen = null;
  let queued = false;
  const markToc = () => {
    queued = false;
    const root = document.documentElement;
    const end = root.scrollHeight - innerHeight;
    const line = (parseFloat(getComputedStyle(root).scrollPaddingTop) || 76) + 40;
    // A short part near the end cannot reach the top, so it counts from the end of the page.
    const starts = heads.map((h) => Math.min(h.getBoundingClientRect().top + scrollY - line, end - 1));
    let now = 0;
    starts.forEach((y, i) => { if (scrollY >= y) now = i; });
    if (chosen !== null && scrollY >= end - 1 && starts[chosen] === end - 1) now = chosen;
    tocLinks.forEach((a, i) => (i === now ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')));
  };
  const queueToc = () => { if (!queued) { queued = true; requestAnimationFrame(markToc); } };
  tocLinks.forEach((a, i) => a.addEventListener('click', () => { chosen = i; queueToc(); }));
  addEventListener('scroll', queueToc, { passive: true });
  addEventListener('resize', queueToc);
  addEventListener('load', queueToc);
  markToc();
}
