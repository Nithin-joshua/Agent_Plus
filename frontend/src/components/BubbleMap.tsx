import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Minus, Plus, RotateCcw } from "lucide-react";
import type { BubbleSummary } from "../api";
import { getGenreColor } from "../utils";

interface BubbleMapProps {
  bubbles: BubbleSummary[];
  highlightedGenre?: string | null;
  onSelectGenre: (genre: string) => void;
  fullScreen?: boolean;
}

const CELL_W = 162;
const CELL_H = 148;
const MIN_ZOOM = 0.55;
const MAX_ZOOM = 2.0;
const DRAG_THRESHOLD_PX = 6;
const KEYBOARD_PAN_STEP = 96;

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value));
}

function wrapMod(value: number, span: number): number {
  const half = span / 2;
  const shifted = (((value + half) % span) + span) % span;
  return shifted - half;
}

export function BubbleMap({
  bubbles,
  highlightedGenre = null,
  onSelectGenre,
  fullScreen = false,
}: BubbleMapProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [stageSize, setStageSize] = useState({ width: 1280, height: 760 });
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [zoom, setZoom] = useState(1);
  const [isDragging, setIsDragging] = useState(false);

  const panRef = useRef(pan);
  panRef.current = pan;
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;

  const activePointersRef = useRef<Map<number, { x: number; y: number }>>(new Map());
  const pinchStartRef = useRef<{ dist: number; zoom: number } | null>(null);

  const dragStateRef = useRef<{
    active: boolean;
    pointerId: number | null;
    startX: number;
    startY: number;
    originPanX: number;
    originPanY: number;
    movedPx: number;
  }>({
    active: false,
    pointerId: null,
    startX: 0,
    startY: 0,
    originPanX: 0,
    originPanY: 0,
    movedPx: 0,
  });

  useEffect(() => {
    const node = stageRef.current;
    if (!node) {
      return;
    }
    const updateSize = () => {
      setStageSize({
        width: Math.max(320, node.clientWidth),
        height: Math.max(360, node.clientHeight),
      });
    };
    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const node = stageRef.current;
    if (!node) {
      return;
    }
    const handleNativeWheel = (event: WheelEvent) => {
      event.preventDefault();
      if (event.ctrlKey || event.metaKey || event.altKey) {
        const zoomFactor = Math.exp(-event.deltaY * 0.0022);
        setZoom((prev) => clampZoom(prev * zoomFactor));
        return;
      }
      const currentZoom = zoomRef.current;
      setPan((prev) => ({
        x: prev.x - event.deltaX / currentZoom,
        y: prev.y - event.deltaY / currentZoom,
      }));
    };
    node.addEventListener("wheel", handleNativeWheel, { passive: false });
    return () => {
      node.removeEventListener("wheel", handleNativeWheel);
    };
  }, []);

  const gridConfig = useMemo(() => {
    const minCols = Math.max(8, Math.ceil(stageSize.width / (CELL_W * MIN_ZOOM)) + 2);
    const minRows = Math.max(6, Math.ceil(stageSize.height / (CELL_H * MIN_ZOOM)) + 2);
    const cols =
      bubbles.length > minCols * minRows
        ? Math.ceil(bubbles.length / minRows)
        : minCols;
    const rows = Math.max(minRows, Math.ceil(bubbles.length / cols));
    return {
      cols,
      rows,
      worldPeriodX: cols * CELL_W,
      worldPeriodY: rows * CELL_H,
    };
  }, [bubbles.length, stageSize.height, stageSize.width]);

  const slots = useMemo(() => {
    if (bubbles.length === 0) {
      return [];
    }
    const result: Array<{
      slotKey: string;
      bubble: BubbleSummary;
      bubbleIndex: number;
      baseX: number;
      baseY: number;
    }> = [];
    const totalSlots = gridConfig.cols * gridConfig.rows;
    for (let slotIdx = 0; slotIdx < totalSlots; slotIdx += 1) {
      const row = Math.floor(slotIdx / gridConfig.cols);
      const col = slotIdx % gridConfig.cols;
      // Offset rows by 5 so neighboring columns/rows stay vibrantly interleaved.
      const bubbleIndex = (row * 5 + col) % bubbles.length;
      const staggerX = row % 2 === 1 ? CELL_W / 2 : 0;
      result.push({
        slotKey: `${row}-${col}-${bubbles[bubbleIndex].industry}`,
        bubble: bubbles[bubbleIndex],
        bubbleIndex,
        baseX: col * CELL_W + staggerX,
        baseY: row * CELL_H,
      });
    }
    return result;
  }, [bubbles, gridConfig.cols, gridConfig.rows]);

  // Smoothly pan the map directly to the highlighted search target bubble.
  useEffect(() => {
    if (!highlightedGenre || slots.length === 0) {
      return;
    }
    const targetLower = highlightedGenre.trim().toLowerCase();
    const candidates = slots.filter(
      (slot) => slot.bubble.industry.toLowerCase() === targetLower
    );
    if (candidates.length === 0) {
      return;
    }

    const startPan = panRef.current;
    let bestSlot = candidates[0];
    let bestDist = Infinity;
    for (const candidate of candidates) {
      const dx = wrapMod(candidate.baseX + startPan.x, gridConfig.worldPeriodX);
      const dy = wrapMod(candidate.baseY + startPan.y, gridConfig.worldPeriodY);
      const dist = Math.hypot(dx, dy);
      if (dist < bestDist) {
        bestDist = dist;
        bestSlot = candidate;
      }
    }

    const deltaX = wrapMod(bestSlot.baseX + startPan.x, gridConfig.worldPeriodX);
    const deltaY = wrapMod(bestSlot.baseY + startPan.y, gridConfig.worldPeriodY);
    const targetPanX = startPan.x - deltaX;
    const targetPanY = startPan.y - deltaY;

    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (prefersReducedMotion || bestDist < 2) {
      setPan({ x: targetPanX, y: targetPanY });
      return;
    }

    let rafId = 0;
    const durationMs = 280;
    const startedAt = performance.now();

    const step = (now: number) => {
      const elapsed = Math.min(1, (now - startedAt) / durationMs);
      const eased = 1 - Math.pow(1 - elapsed, 3);
      setPan({
        x: startPan.x + (targetPanX - startPan.x) * eased,
        y: startPan.y + (targetPanY - startPan.y) * eased,
      });
      if (elapsed < 1) {
        rafId = window.requestAnimationFrame(step);
      }
    };

    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, [highlightedGenre, slots, gridConfig.worldPeriodX, gridConfig.worldPeriodY]);

  const handlePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      activePointersRef.current.set(event.pointerId, {
        x: event.clientX,
        y: event.clientY,
      });

      if (activePointersRef.current.size === 2) {
        const pts = Array.from(activePointersRef.current.values());
        pinchStartRef.current = {
          dist: Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1,
          zoom: zoomRef.current,
        };
        dragStateRef.current.active = false;
        setIsDragging(false);
        return;
      }

      dragStateRef.current = {
        active: true,
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        originPanX: pan.x,
        originPanY: pan.y,
        movedPx: 0,
      };
    },
    [pan.x, pan.y]
  );

  const handlePointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (activePointersRef.current.has(event.pointerId)) {
        activePointersRef.current.set(event.pointerId, {
          x: event.clientX,
          y: event.clientY,
        });
      }

      if (activePointersRef.current.size === 2 && pinchStartRef.current) {
        const pts = Array.from(activePointersRef.current.values());
        const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
        setZoom(clampZoom(pinchStartRef.current.zoom * (dist / pinchStartRef.current.dist)));
        return;
      }

      const drag = dragStateRef.current;
      if (!drag.active || drag.pointerId !== event.pointerId) {
        return;
      }
      const dx = event.clientX - drag.startX;
      const dy = event.clientY - drag.startY;
      const dist = Math.hypot(dx, dy);
      drag.movedPx = Math.max(drag.movedPx, dist);
      if (drag.movedPx < DRAG_THRESHOLD_PX) {
        return;
      }
      setIsDragging(true);
      try {
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) {
          event.currentTarget.setPointerCapture(event.pointerId);
        }
      } catch {
        // Synthetic pointer events in tests may not register capture.
      }
      const currentZoom = zoomRef.current;
      setPan({
        x: drag.originPanX + dx / currentZoom,
        y: drag.originPanY + dy / currentZoom,
      });
    },
    []
  );

  const endDrag = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    activePointersRef.current.delete(event.pointerId);
    if (activePointersRef.current.size < 2) {
      pinchStartRef.current = null;
    }

    const drag = dragStateRef.current;
    if (!drag.active || drag.pointerId !== event.pointerId) {
      return;
    }
    drag.active = false;
    drag.pointerId = null;
    setIsDragging(false);
    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    } catch {
      // Ignore synthetic events.
    }
  }, []);

  const handleKeyDown = useCallback((event: React.KeyboardEvent<HTMLDivElement>) => {
    const step = KEYBOARD_PAN_STEP / zoomRef.current;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setPan((prev) => ({ ...prev, x: prev.x + step }));
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      setPan((prev) => ({ ...prev, x: prev.x - step }));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setPan((prev) => ({ ...prev, y: prev.y + step }));
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      setPan((prev) => ({ ...prev, y: prev.y - step }));
    } else if (event.key === "+" || event.key === "=") {
      event.preventDefault();
      setZoom((prev) => clampZoom(prev + 0.15));
    } else if (event.key === "-") {
      event.preventDefault();
      setZoom((prev) => clampZoom(prev - 0.15));
    }
  }, []);

  const halfStageW = stageSize.width / 2;
  const halfStageH = stageSize.height / 2;
  const maxRadius = Math.hypot(halfStageW, halfStageH) || 1;
  const periodX = gridConfig.worldPeriodX * zoom;
  const periodY = gridConfig.worldPeriodY * zoom;
  const hasHighlight = Boolean(highlightedGenre);

  return (
    <section
      aria-label="Infinite genre bubble map"
      className={
        fullScreen
          ? "fixed inset-0 z-0 h-dvh w-full overflow-hidden bg-canvas"
          : "relative w-full"
      }
    >
      <div
        ref={stageRef}
        tabIndex={0}
        role="region"
        aria-label="Drag, scroll, or zoom to explore topic bubbles"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onKeyDown={handleKeyDown}
        className={`relative w-full select-none overflow-hidden bg-canvas touch-none focus:outline-none ${
          fullScreen ? "h-full" : "h-[28rem] rounded-3xl sm:h-[34rem]"
        } ${isDragging ? "cursor-grabbing" : "cursor-grab"}`}
      >
        {slots.map((slot) => {
          const relX = wrapMod((slot.baseX + pan.x) * zoom, periodX);
          const relY = wrapMod((slot.baseY + pan.y) * zoom, periodY);

          const margin = 120 * zoom;
          if (
            Math.abs(relX) > halfStageW + margin ||
            Math.abs(relY) > halfStageH + margin
          ) {
            return null;
          }

          const isMatch =
            hasHighlight &&
            slot.bubble.industry.toLowerCase() ===
              highlightedGenre?.trim().toLowerCase();

          const distRatio = Math.min(1, Math.hypot(relX, relY) / maxRadius);
          const depthScale = isMatch ? 1.12 : 1.04 - distRatio * 0.16;
          const totalScale = zoom * depthScale;
          const opacity = hasHighlight
            ? isMatch
              ? 1
              : 0.36
            : Math.max(0.65, 1 - distRatio * 0.32);
          const bubbleColor = getGenreColor(slot.bubble.industry, slot.bubbleIndex);
          const screenX = halfStageW + relX - 72;
          const screenY = halfStageH + relY - 72;
          const animDelay = `${((slot.bubbleIndex % 9) * -0.58).toFixed(2)}s`;

          return (
            <div
              key={slot.slotKey}
              style={{
                transform: `translate3d(${screenX.toFixed(1)}px, ${screenY.toFixed(1)}px, 0) scale(${totalScale.toFixed(3)})`,
                opacity: Number(opacity.toFixed(2)),
              }}
              className={`absolute top-0 left-0 h-36 w-36 will-change-transform ${
                isMatch ? "z-10" : "z-0"
              }`}
            >
              <span
                aria-hidden="true"
                style={{
                  backgroundColor: bubbleColor,
                  animationDelay: animDelay,
                }}
                className="bubble-glow pointer-events-none absolute -inset-2 rounded-full blur-md"
              />
              <button
                type="button"
                data-highlighted={isMatch ? "true" : "false"}
                onClick={() => {
                  if (dragStateRef.current.movedPx >= DRAG_THRESHOLD_PX) {
                    return;
                  }
                  onSelectGenre(slot.bubble.industry);
                }}
                style={{
                  backgroundColor: bubbleColor,
                  animationDelay: animDelay,
                }}
                className={`bubble-breathe relative flex h-full w-full flex-col items-center justify-center rounded-full p-3 text-center text-bubble-ink transition-transform duration-150 hover:scale-105 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${
                  isMatch ? "ring-4 ring-ink ring-offset-4 ring-offset-canvas" : ""
                }`}
              >
                <span className="break-words text-xs font-bold leading-snug">
                  {slot.bubble.industry}
                </span>
                <span className="mt-1 font-mono text-xs tabular-nums opacity-80">
                  {slot.bubble.agent_count}{" "}
                  {slot.bubble.agent_count === 1 ? "agent" : "agents"}
                </span>
              </button>
            </div>
          );
        })}
      </div>

      <div className="fixed bottom-4 right-4 z-20 flex items-center gap-1 rounded-full border border-hairline bg-surface/95 p-1 backdrop-blur-md shadow-lg">
        <button
          type="button"
          aria-label="Zoom out bubbles"
          onClick={() => setZoom((prev) => clampZoom(prev - 0.18))}
          className="inline-flex h-8 w-8 items-center justify-center rounded-full text-ink transition-colors hover:bg-divider"
        >
          <Minus aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
        <span className="min-w-11 text-center font-mono text-xs tabular-nums text-ink-muted">
          {Math.round(zoom * 100)}%
        </span>
        <button
          type="button"
          aria-label="Zoom in bubbles"
          onClick={() => setZoom((prev) => clampZoom(prev + 0.18))}
          className="inline-flex h-8 w-8 items-center justify-center rounded-full text-ink transition-colors hover:bg-divider"
        >
          <Plus aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
        {zoom !== 1 || pan.x !== 0 || pan.y !== 0 ? (
          <button
            type="button"
            aria-label="Reset bubble map view"
            onClick={() => {
              setZoom(1);
              setPan({ x: 0, y: 0 });
            }}
            className="inline-flex h-8 w-8 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-divider hover:text-ink"
          >
            <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
    </section>
  );
}
