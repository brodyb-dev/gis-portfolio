import { useId, useRef, useState } from 'react';

/**
 * A thumbnail that opens the full image in a modal dialog.
 *
 * It uses the browser's own <dialog> element with showModal(), which gives three things for free:
 * keyboard focus stays inside the dialog, Esc closes it, and the page behind gets a backdrop.
 *
 * Props: `src` the image, `alt` its description, `title` the heading shown in the dialog,
 * `width`/`height` the image's real pixel size (reserves space, so nothing jumps while it loads),
 * `badge` shows a small "Enlarge" tag on the thumbnail, `className` styles the trigger button.
 */
export default function ImageLightbox({ src, alt, title, width, height, badge = false, className = '' }) {
  const dialogRef = useRef(null);
  const triggerRef = useRef(null);
  const [failed, setFailed] = useState(false);
  const titleId = useId();

  const open = () => dialogRef.current?.showModal();
  const close = () => dialogRef.current?.close();

  return (
    <>
      <button type="button" ref={triggerRef} className={`zoom-thumb ${className}`.trim()}
              aria-haspopup="dialog" onClick={open}>
        <img src={src} alt={`${alt} (enlarge)`} width={width} height={height} loading="lazy" />
        {badge && <span className="zoom-badge" aria-hidden="true">⤢ Enlarge</span>}
      </button>

      {/* A click on the backdrop lands on the <dialog> itself (the content sits in an inner div). */}
      <dialog ref={dialogRef} className="lightbox" aria-labelledby={titleId}
              onClick={(e) => { if (e.target === e.currentTarget) close(); }}
              onClose={() => triggerRef.current?.focus()}>
        <div className="lightbox-body">
          <div className="lightbox-bar">
            <h2 id={titleId}>{title}</h2>
            <a href={src} target="_blank" rel="noreferrer">
              Open full-size image ↗<span className="sr-only"> (opens in a new tab)</span>
            </a>
            <button type="button" className="lightbox-close" aria-label="Close" onClick={close}>×</button>
          </div>
          {failed ? (
            <p className="lightbox-error">
              Image didn't load. <a href={src} target="_blank" rel="noreferrer">Open full size ↗</a>
            </p>
          ) : (
            <img className="lightbox-img" src={src} alt={alt} width={width} height={height} loading="lazy"
                 onError={() => setFailed(true)} />
          )}
        </div>
      </dialog>
    </>
  );
}
