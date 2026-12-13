import { KeyboardEvent, PointerEvent, WheelEvent, useRef, useState } from "react";

interface RotaryDialProps {
  count: number;
  selectedIndex: number;
  onChangeIndex: (nextIndex: number) => void;
  ariaLabel: string;
  accentColor?: string;
  size?: "sm" | "lg";
}

export function RotaryDial({
  count,
  selectedIndex,
  onChangeIndex,
  ariaLabel,
  accentColor = "var(--color-ink)",
  size = "lg",
}: RotaryDialProps) {
  const dialRef = useRef<HTMLButtonElement | null>(null);
  const dragStartAngleRef = useRef<number | null>(null);
  const draggedRef = useRef<boolean>(false);
  const lastWheelAtRef = useRef<number>(0);
  const [dragging, setDragging] = useState<boolean>(false);

  const safeCount = Math.max(1, count);
  const stepAngle = 360 / safeCount;
  const dialAngle = Math.round(selectedIndex * stepAngle);

  const getPointerAngle = (clientX: number, clientY: number): number | null => {
    const el = dialRef.current;
    if (!el) {
      return null;
    }
    const rect = el.getBoundingClientRect();
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    return (Math.atan2(clientY - cy, clientX - cx) * 180) / Math.PI;
  };

  const stepBy = (delta: number) => {
    if (safeCount <= 1) {
      return;
    }
    onChangeIndex((selectedIndex + delta + safeCount) % safeCount);
  };

  const handlePointerDown = (e: PointerEvent<HTMLButtonElement>) => {
    dragStartAngleRef.current = getPointerAngle(e.clientX, e.clientY);
    draggedRef.current = false;
    setDragging(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const handlePointerMove = (e: PointerEvent<HTMLButtonElement>) => {
    if (!dragging || dragStartAngleRef.current === null || safeCount <= 1) {
      return;
    }
    const current = getPointerAngle(e.clientX, e.clientY);
    if (current === null) {
      return;
    }
    let delta = current - dragStartAngleRef.current;
    if (delta > 180) {
      delta -= 360;
    } else if (delta < -180) {
      delta += 360;
    }
    const threshold = Math.min(36, Math.max(18, stepAngle * 0.45));
    if (Math.abs(delta) >= threshold) {
      draggedRef.current = true;
      dragStartAngleRef.current = current;
      stepBy(delta > 0 ? 1 : -1);
    }
  };

  const handlePointerUp = (e: PointerEvent<HTMLButtonElement>) => {
    if (dragging) {
      setDragging(false);
      dragStartAngleRef.current = null;
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    }
  };

  const handleClick = () => {
    if (draggedRef.current) {
      draggedRef.current = false;
      return;
    }
    stepBy(1);
  };

  const handleWheel = (e: WheelEvent<HTMLButtonElement>) => {
    if (Math.abs(e.deltaY) < 6 && Math.abs(e.deltaX) < 6) {
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    const now = Date.now();
    if (now - lastWheelAtRef.current < 160) {
      return;
    }
    lastWheelAtRef.current = now;
    stepBy(e.deltaY > 0 || e.deltaX > 0 ? 1 : -1);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      stepBy(1);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      stepBy(-1);
    }
  };

  const outerSize = size === "sm" ? "h-9 w-9" : "h-16 w-16";
  const innerSize = size === "sm" ? "h-7 w-7" : "h-12 w-12";
  const notchSize = size === "sm" ? "mt-1 h-2 w-0.5" : "mt-1.5 h-3.5 w-1";

  return (
    <button
      ref={dialRef}
      type="button"
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onClick={handleClick}
      onWheel={handleWheel}
      onKeyDown={handleKeyDown}
      aria-label={ariaLabel}
      title="Turn, scroll, or click to rotate"
      className={`relative flex ${outerSize} shrink-0 select-none touch-none items-center justify-center rounded-full border border-hairline bg-surface shadow-sm transition-colors hover:bg-canvas`}
    >
      <span
        aria-hidden="true"
        style={{ transform: `rotate(${dialAngle}deg)` }}
        className={`flex ${innerSize} items-start justify-center rounded-full bg-divider transition-transform duration-200`}
      >
        <span
          style={{ backgroundColor: accentColor }}
          className={`${notchSize} rounded-full`}
        />
      </span>
    </button>
  );
}
