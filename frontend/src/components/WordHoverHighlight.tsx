import { useEffect } from 'react';

const HIGHLIGHT_NAME = 'word-hover';
const WORD_CHAR = /[\p{L}\p{N}’'-]/u;
const LIFT_PX = 2;

type CaretDocument = Document & {
  caretPositionFromPoint?: (
    x: number,
    y: number,
  ) => { offsetNode: Node; offset: number } | null;
  caretRangeFromPoint?: (x: number, y: number) => Range | null;
};

type HighlightCtor = new (...ranges: Range[]) => unknown;

interface WordHit {
  range: Range;
  rect: DOMRect;
  text: string;
}

/** The single word under (x, y), resolved from the caret position. */
function wordAt(x: number, y: number): WordHit | null {
  const doc = document as CaretDocument;
  let node: Node | null = null;
  let offset = 0;

  if (typeof doc.caretPositionFromPoint === 'function') {
    const position = doc.caretPositionFromPoint(x, y);
    if (position) {
      node = position.offsetNode;
      offset = position.offset;
    }
  } else if (typeof doc.caretRangeFromPoint === 'function') {
    const range = doc.caretRangeFromPoint(x, y);
    if (range) {
      node = range.startContainer;
      offset = range.startOffset;
    }
  }

  if (!node || node.nodeType !== Node.TEXT_NODE) return null;
  const text = node.textContent ?? '';
  if (!text) return null;

  let start = Math.min(offset, text.length);
  if (start === text.length || !WORD_CHAR.test(text[start])) {
    const next = text.slice(start).search(WORD_CHAR);
    if (next < 0) return null;
    start += next;
  }

  let left = start;
  let right = start;
  while (left > 0 && WORD_CHAR.test(text[left - 1])) left -= 1;
  while (right < text.length && WORD_CHAR.test(text[right])) right += 1;
  if (right <= left) return null;

  const range = document.createRange();
  range.setStart(node, left);
  range.setEnd(node, right);
  return { range, rect: range.getBoundingClientRect(), text: text.slice(left, right) };
}

/**
 * Tints and lifts the word under the pointer, anywhere in the app.
 *
 * The CSS Custom Highlight API can tint a word but cannot move it, so the
 * hovered word is re-rendered in a fixed overlay and the original glyphs are
 * made transparent through ::highlight. Nothing is injected into React's DOM:
 * the overlay is one element this component owns.
 */
export const WordHoverHighlight: React.FC = () => {
  useEffect(() => {
    const highlights = (CSS as unknown as { highlights?: Map<string, unknown> }).highlights;
    const HighlightCtor = (window as unknown as { Highlight?: HighlightCtor }).Highlight;
    if (!highlights || !HighlightCtor) return undefined;

    const overlay = document.createElement('span');
    overlay.setAttribute('aria-hidden', 'true');
    overlay.style.cssText = [
      'position:fixed',
      'pointer-events:none',
      'z-index:2147483000',
      'white-space:pre',
      'display:none',
      'transform-origin:bottom center',
      `transform:translateY(-${LIFT_PX}px) scale(1.04)`,
      'text-shadow:0 1px 2px rgba(20,20,19,0.18)',
    ].join(';');
    document.body.appendChild(overlay);

    const hide = () => {
      highlights.delete(HIGHLIGHT_NAME);
      overlay.style.display = 'none';
      overlay.textContent = '';
    };

    const paint = (hit: WordHit) => {
      const parent = hit.range.startContainer.parentElement;
      const style = parent ? getComputedStyle(parent) : null;

      highlights.set(HIGHLIGHT_NAME, new HighlightCtor(hit.range));

      overlay.textContent = hit.text;
      if (style) {
        overlay.style.fontFamily = style.fontFamily;
        overlay.style.fontSize = style.fontSize;
        overlay.style.fontWeight = style.fontWeight;
        overlay.style.fontStyle = style.fontStyle;
        overlay.style.letterSpacing = style.letterSpacing;
        overlay.style.color = style.color;
      }
      overlay.style.lineHeight = `${hit.rect.height}px`;
      overlay.style.left = `${hit.rect.left}px`;
      overlay.style.top = `${hit.rect.top}px`;
      overlay.style.display = 'block';
    };

    const onMove = (event: PointerEvent) => {
      const hit = wordAt(event.clientX, event.clientY);
      if (hit) paint(hit);
      else hide();
    };

    window.addEventListener('pointermove', onMove, { passive: true });
    window.addEventListener('pointerleave', hide);
    window.addEventListener('blur', hide);
    window.addEventListener('scroll', hide, true);

    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerleave', hide);
      window.removeEventListener('blur', hide);
      window.removeEventListener('scroll', hide, true);
      hide();
      overlay.remove();
    };
  }, []);

  return null;
};

export default WordHoverHighlight;
