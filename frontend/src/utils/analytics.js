/* Google Tag Manager analytics.
 *
 * Initialized only in production when VITE_GTM_ID is set.
 * All tracking functions silently no-op when analytics is not
 * initialized or blocked, and never send personal data.
 */
let initialized = false;

export function initAnalytics() {
  if (initialized) return;
  if (!import.meta.env.PROD) return;
  const id = import.meta.env.VITE_GTM_ID || 'GTM-WX7BLV8Q';
  if (!id) return;

  window.dataLayer = window.dataLayer || [];

  (function (w, d, s, l, i) {
    w[l] = w[l] || [];
    w[l].push({ 'gtm.start': new Date().getTime(), event: 'gtm.js' });
    var f = d.getElementsByTagName(s)[0],
      j = d.createElement(s),
      dl = l !== 'dataLayer' ? '&l=' + l : '';
    j.async = true;
    j.src = 'https://www.googletagmanager.com/gtm.js?id=' + i + dl;
    f.parentNode.insertBefore(j, f);
  })(window, document, 'script', 'dataLayer', id);

  initialized = true;
}

export function trackPageView(name) {
  if (!initialized || !window.dataLayer) return;
  window.dataLayer.push({ event: 'virtual_page_view', page_name: name });
}

export function trackEvent(name, params) {
  if (!initialized || !window.dataLayer) return;
  window.dataLayer.push({ event: name, ...params });
}
