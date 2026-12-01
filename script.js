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

// Keep --nav-h equal to the sticky navbar's height so anchor jumps
// (scroll-padding-top in style.css) land just below it at every width.
const siteNav = document.querySelector('.site-nav');
if (siteNav) {
  const setNavHeight = () => {
    document.documentElement.style.setProperty('--nav-h', siteNav.offsetHeight + 'px');
  };
  setNavHeight();
  if ('ResizeObserver' in window) {
    new ResizeObserver(setNavHeight).observe(siteNav);
  } else {
    window.addEventListener('resize', setNavHeight);
  }
}

// "Print / Download CV": the page's print stylesheet *is* the CV layout,
// so the browser's print dialog (Save as PDF) is all that is needed.
const cvPrint = document.getElementById('cv-print');
if (cvPrint) {
  cvPrint.addEventListener('click', () => window.print());
}

// Highlight the nav link for the section currently on screen.
const navLinks = Array.from(document.querySelectorAll('.nav-links a[href^="#"]'));
if (navLinks.length && 'IntersectionObserver' in window) {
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

  const visible = new Set();
  const setCurrent = () => {
    // Several sections can be on screen at once; the topmost one wins.
    const current = sections.find((s) => visible.has(s));
    navLinks.forEach((a) => {
      const on = current && linkFor.get(current) === a;
      a.classList.toggle('is-current', !!on);
      if (on) {
        a.setAttribute('aria-current', 'true');
        revealInNav(a);
      } else {
        a.removeAttribute('aria-current');
      }
    });
  };

  const observer = new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) {
        visible.add(e.target);
      } else {
        visible.delete(e.target);
      }
    });
    setCurrent();
  }, { rootMargin: '-64px 0px -55% 0px' });
  sections.forEach((s) => observer.observe(s));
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
