(() => {
// Language offer: one line above the menu when the visitor seems to be in a country
// with another language (Indonesia: Indonesian, Japan: Japanese, elsewhere: English).
// The country is guessed from the device's time zone, so nothing is sent anywhere, and
// nobody is redirected: that could take the other languages out of search results.
// tools/build.py puts this file inside every page, right after the menu: run at the end of the
// page, as script.js is, the line sometimes came after the first paint and pushed the page down.
// Choosing a language or closing the line is remembered, and it stays away.
const LANG_OFFERS = {
  id: ['Halaman ini tersedia dalam bahasa Indonesia.', 'Lihat dalam bahasa Indonesia', 'Tutup'],
  en: ['This page is available in English.', 'View this page in English', 'Close'],
  ja: ['このページは日本語でもご覧いただけます。', '日本語版を見る', '閉じる'],
};
const langLinks = document.querySelectorAll('.lang-toggle a[data-lang]');
const languageSettled = () => {
  try { return localStorage.getItem('lang-settled'); } catch (e) { return null; }
};
const settleLanguage = () => {
  try { localStorage.setItem('lang-settled', '1'); } catch (e) {}
};
langLinks.forEach((a) => a.addEventListener('click', settleLanguage));

const localLanguage = () => {
  let zone = '';
  try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) {}
  if (/^Asia\/(Jakarta|Pontianak|Makassar|Ujung_Pandang|Jayapura)$/.test(zone)) return 'id';
  if (/^(Asia\/Tokyo|Japan)$/.test(zone)) return 'ja';
  // No region in the name (UTC, Etc/GMT+7, empty): the country is unknown, so offer nothing.
  return /^(?!Etc\/)[A-Z]\w+\//.test(zone) ? 'en' : null;
};
const offered = localLanguage();
const offerLink = Array.from(langLinks).find((a) => a.dataset.lang === offered);
if (offerLink && offered !== document.documentElement.lang && !languageSettled()) {
  const [text, action, close] = LANG_OFFERS[offered];
  const bar = document.createElement('aside');
  bar.className = 'lang-offer';
  bar.lang = offered;
  bar.setAttribute('aria-label', text);
  bar.setAttribute('data-nosnippet', '');
  const note = document.createElement('span');
  note.textContent = text;
  const go = document.createElement('a');
  go.href = offerLink.getAttribute('href') + window.location.hash;
  go.hreflang = offered;
  go.textContent = action;
  go.addEventListener('click', settleLanguage);
  const shut = document.createElement('button');
  shut.type = 'button';
  shut.textContent = '×';
  shut.title = close;
  shut.setAttribute('aria-label', close);
  shut.addEventListener('click', () => { settleLanguage(); bar.remove(); });
  bar.append(note, go, shut);
  document.querySelector('.site-nav').before(bar);
}
})();
