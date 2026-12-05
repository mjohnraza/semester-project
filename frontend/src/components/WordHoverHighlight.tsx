import { useEffect } from 'react';

const HIGHLIGHT_NAME = 'word-hover';
const WORD_CHAR = /[\p{L}\p{N}’'-]/u;

type CaretDocument = Document & {
  caretPositionFromPoint?: (
    x: number,
    y: number,
  ) => { offsetNode: Node; offset: number } | null;
  caretRangeFromPoint?: (x: number, y: number) => Range | null;
};

type HighlightCtor = new (...ranges: Range[]) => unknown;

/** The single word under (x, y), resolved from the caret position. */
function wordRangeAt(x: number, y: number): Range | null {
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
  return range;
}

/**
 * Tints the word under the pointer, anywhere in the app. Uses the CSS Custom
 * Highlight API, so React's DOM is never rewritten with per-word spans; in a
 * browser without `CSS.highlights` this is simply a no-op.
 */
export const WordHoverHighlight: React.FC = () => {
  useEffect(() => {
    const highlights = (CSS as unknown as { highlights?: Map<string, unknown> }).highlights;
    const HighlightCtor = (window as unknown as { Highlight?: HighlightCtor }).Highlight;
    if (!highlights || !HighlightCtor) return undefined;

    let point: { x: number; y: number } | null = null;

    const apply = () => {
      if (!point) return;
      const range = wordRangeAt(point.x, point.y);
      if (range) highlights.set(HIGHLIGHT_NAME, new HighlightCtor(range));
      else highlights.delete(HIGHLIGHT_NAME);
    };

    const onMove = (event: PointerEvent) => {
      // Applied straight away rather than on an animation frame: a hidden or
      // backgrounded tab pauses frames, which would leave the highlight stale.
      // Resolving one word per move is a cheap hit test, so no throttling.
      point = { x: event.clientX, y: event.clientY };
      apply();
    };

    const clear = () => {
      point = null;
      highlights.delete(HIGHLIGHT_NAME);
    };

    window.addEventListener('pointermove', onMove, { passive: true });
    window.addEventListener('pointerleave', clear);
    window.addEventListener('blur', clear);
    window.addEventListener('scroll', clear, true);

    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerleave', clear);
      window.removeEventListener('blur', clear);
      window.removeEventListener('scroll', clear, true);
      highlights.delete(HIGHLIGHT_NAME);
    };
  }, []);

  return null;
};

export default WordHoverHighlight;
