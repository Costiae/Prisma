const {locale: prismaLocale, translate: tr, localize: localizePrisma, preference: prismaLanguage} = (() => {
  const settingsKey = 'prisma.language';
  const supported = ['auto', 'zh-CN', 'en'];
  const address = new URL(location.href);
  const requested = address.searchParams.get('lang');
  let preference = 'auto';
  try {
    if (supported.includes(requested)) localStorage.setItem(settingsKey, requested);
    const saved = localStorage.getItem(settingsKey);
    if (supported.includes(saved)) preference = saved;
    if (supported.includes(requested)) {
      address.searchParams.delete('lang');
      history.replaceState(history.state, '', address);
    }
  } catch {
    // A language selected in private or storage-blocked mode still works for this URL.
  }
  if (supported.includes(requested)) preference = requested;

  const browserLocale = (navigator.languages || [navigator.language])
    .map((language) => language?.split('-')[0].toLowerCase())
    .find((language) => language === 'en' || language === 'zh');
  const locale = preference === 'auto' ? (browserLocale === 'en' ? 'en' : 'zh-CN') : preference;
  const catalog = locale === 'en' ? prismaEnglish : {};
  const localize = (text) => Object.hasOwn(catalog, text) ? catalog[text] : text;

  function translate(message, ...values) {
    if (typeof message === 'string') return localize(message);
    const pattern = message.reduce((key, part, index) => index ? key + `{${index - 1}}` + part : part, '');
    return localize(pattern).replace(/\{(\d+)\}/g, (match, index) => index < values.length ? String(values[index]) : match);
  }

  function translateMarkup(root) {
    const attributes = ['aria-label', 'aria-description', 'title', 'placeholder', 'alt', 'data-workspace-view'];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.parentElement.closest('script, style, textarea, pre, code, svg, [data-keep-language]')) continue;
      const original = node.data.trim();
      const translated = localize(original);
      if (translated !== original) node.data = node.data.replace(original, () => translated);
    }
    for (const attribute of attributes) {
      for (const element of root.querySelectorAll(`[${attribute}]`)) {
        const original = element.getAttribute(attribute);
        element.setAttribute(attribute, localize(original));
      }
    }
  }

  document.documentElement.lang = locale;
  // The static shell is present before app.js starts rendering or loading project data.
  if (locale !== 'zh-CN') translateMarkup(document.documentElement);
  return {locale, translate, localize, preference};
})();
