"use client";

import { useEffect, useRef, useState } from "react";

const steps = ["Draft content", "Prepare media", "Schedule", "Publish", "Review comments", "Measure results"];

export function AgentWorkflow() {
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLOListElement>(null);

  useEffect(() => {
    if (!open || !list.current) return;
    const root = list.current;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let disposed = false;
    let revert: (() => void) | undefined;
    async function play() {
      if (reducedMotion.matches) return;
      const { animate, createScope, stagger } = await import("animejs");
      if (disposed || reducedMotion.matches) return;
      const scope = createScope({ root }).add(() => {
        animate("li", {
          opacity: [0, 1],
          y: [6, 0],
          duration: 160,
          delay: stagger(32),
        });
      });
      revert = () => scope.revert();
    }
    void play().catch(() => {});
    const stopMotion = () => {
      if (reducedMotion.matches) revert?.();
    };
    reducedMotion.addEventListener("change", stopMotion);
    return () => {
      disposed = true;
      revert?.();
      reducedMotion.removeEventListener("change", stopMotion);
    };
  }, [open]);

  return (
    <details className="panel" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="flex cursor-pointer items-center font-medium">How agents work</summary>
      <ol ref={list} className="mt-3 grid list-decimal gap-3 pl-5 text-sm text-white/75 sm:grid-cols-2 xl:grid-cols-3">
        {steps.map((step) => <li key={step} className="rounded-lg border border-white/10 px-3 py-2">{step}</li>)}
      </ol>
      <p className="mt-4 text-sm text-white/60">The publishing mode controls whether scheduled posts need your approval.</p>
    </details>
  );
}
