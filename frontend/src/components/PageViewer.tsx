import { useEffect, useRef, useState } from 'react'
import type { Box } from '../api'

interface Props {
  src: string
  boxes: Box[]
  alt: string
}

/**
 * The page image with highlight boxes drawn on top.
 *
 * Boxes are in the image's own pixel coordinates (that's what OCR reports). An SVG whose
 * viewBox is the image's natural size, stretched over the displayed image, maps them onto
 * the screen at any zoom level without any scaling math of our own.
 */
export function PageViewer({ src, boxes, alt }: Props) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)

  // Scroll the first highlighted line into the middle of the viewer.
  const firstTop = boxes[0]?.[1]
  useEffect(() => {
    if (firstTop === undefined || !size || !scroller.current || !image.current) return
    const displayedTop = (firstTop / size.height) * image.current.clientHeight
    scroller.current.scrollTo?.({
      top: displayedTop - scroller.current.clientHeight / 2,
      behavior: 'smooth',
    })
  }, [firstTop, size])

  // The outer div scrolls; the inner one is exactly the size of the displayed image, so
  // the overlay (inset: 0) covers the whole image even when part of it is scrolled away.
  return (
    <div className="page-viewer" ref={scroller}>
      <div className="page-canvas">
        <img
          ref={image}
          src={src}
          alt={alt}
          onLoad={(event) =>
            setSize({
              width: event.currentTarget.naturalWidth,
              height: event.currentTarget.naturalHeight,
            })
          }
        />
        {size && (
          <svg
            className="page-overlay"
            viewBox={`0 0 ${size.width} ${size.height}`}
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            {boxes.map(([x1, y1, x2, y2], index) => (
              <rect
                key={index}
                data-testid="highlight"
                x={x1 - 3}
                y={y1 - 3}
                width={x2 - x1 + 6}
                height={y2 - y1 + 6}
                rx={3}
              />
            ))}
          </svg>
        )}
      </div>
    </div>
  )
}
