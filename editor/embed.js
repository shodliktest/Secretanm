// Streamlit komponenti bilan aloqa (Streamlit component protocol, apiVersion 1).
// Editor ikki rejimda ishlaydi:
//  - oddiy sahifa: parametrlar URL'dan (?plan=, ?src=, ?aud=, ?back=)
//  - Streamlit iframe'i: parametrlar Streamlit'dan (streamlit:render), qiymat qaytariladi.

export const isEmbedded = window.parent !== window;

let lastArgs = null;
const listeners = [];
let resolveArgs;
const argsReady = new Promise((r) => { resolveArgs = r; });

function post(type, data = {}) {
  window.parent.postMessage({ isStreamlitMessage: true, type, ...data }, '*');
}

window.addEventListener('message', (ev) => {
  const d = ev.data;
  if (!d || d.type !== 'streamlit:render') return;
  lastArgs = d.args || {};
  resolveArgs(lastArgs);
  listeners.forEach((f) => f(lastArgs));
});

if (isEmbedded) post('streamlit:componentReady', { apiVersion: 1 });

// Parametrlar: Streamlit iframe'ida args, oddiy sahifada URL. Standalone'da darhol qaytadi.
export function getParams() {
  if (isEmbedded) return argsReady;
  return Promise.resolve(Object.fromEntries(new URLSearchParams(location.search)));
}

// Har yangi render argumentlarida chaqiriladi
export function onArgs(f) {
  listeners.push(f);
  if (lastArgs) f(lastArgs);
}

// Streamlit'ga qiymat qaytarish (Python tomonda komponent chaqiruvi shu qiymatni oladi)
export function sendValue(value) {
  post('streamlit:setComponentValue', { value, dataType: 'json' });
}

export function setHeight(height) {
  post('streamlit:setFrameHeight', { height });
}
