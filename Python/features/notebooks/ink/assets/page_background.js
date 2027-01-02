/* Decode the next background before replacing the live page and its ink. */

const decodedPageBackgrounds = new Map();
const MAX_DECODED_BACKGROUNDS = 4;
const DECODED_BACKGROUND_BUDGET = 32 * 1024 * 1024;

function rememberPageBackground(source, image) {
  decodedPageBackgrounds.delete(source);
  decodedPageBackgrounds.set(source, image);
  const bytes = () => Array.from(decodedPageBackgrounds.values())
    .reduce((total, item) => total + item.naturalWidth * item.naturalHeight * 4, 0);
  while (decodedPageBackgrounds.size > 1 && (
    decodedPageBackgrounds.size > MAX_DECODED_BACKGROUNDS || bytes() > DECODED_BACKGROUND_BUDGET
  )) decodedPageBackgrounds.delete(decodedPageBackgrounds.keys().next().value);
}

async function decodePageBackground(source) {
  const cached = decodedPageBackgrounds.get(source);
  if (cached) {
    rememberPageBackground(source, cached);
    return cached;
  }
  const image = new Image();
  image.alt = 'PDF page background';
  let timer;
  try {
    const loaded = new Promise((resolve, reject) => {
      image.onload = resolve;
      image.onerror = () => reject(new Error('PDF background could not load.'));
    });
    image.src = source;
    // Loading can succeed on a WebView even when the optional decode rejects.
    const decoded = typeof image.decode === 'function' ? image.decode().catch(() => {}) : undefined;
    await Promise.race([
      Promise.all([loaded, decoded]),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('PDF background decode timed out.')), 4500);
      })
    ]);
    if (!image.naturalWidth) throw new Error('PDF background has no drawable pixels.');
    rememberPageBackground(source, image);
    return image;
  } finally {
    clearTimeout(timer);
    image.onload = image.onerror = null;
  }
}

function pageBackgroundMounted(source) {
  const image = $('pdfBackground');
  return image.getAttribute('src') === source && image.complete && image.naturalWidth > 0;
}

function mountPageBackground(image) {
  const previous = $('pdfBackground');
  if (!image) {
    if (previous.getAttribute('src')) {
      const blank = document.createElement('img');
      blank.id = 'pdfBackground';
      blank.alt = previous.alt;
      blank.hidden = true;
      previous.replaceWith(blank);
    }
    return;
  }
  image.id = 'pdfBackground';
  image.hidden = false;
  if (image !== previous) previous.replaceWith(image);
}

window.addEventListener('pagehide', () => decodedPageBackgrounds.clear());
