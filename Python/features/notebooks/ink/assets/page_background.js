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
    image.src = source;
    await Promise.race([
      image.decode(),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('PDF background decode timed out.')), 4500);
      })
    ]);
    rememberPageBackground(source, image);
    return image;
  } finally {
    clearTimeout(timer);
  }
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
