import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/**
 * Keeps its children above everything else on the page, always.
 *
 * A z-index is not enough: a modal `<dialog>`, a popover,
 * or an overlay with a bigger number covered the window bubble (copied from Reclip). So the
 * children live in a manual popover, which is in the browser's top layer,
 * and it is shown again whenever something else enters the top layer, which
 * puts it back on top.
 *
 * A modal dialog makes everything outside it inert, so while one is open
 * the host moves inside the topmost modal (top layer placement does not care
 * where in the page the element sits) and comes back out when it closes.
 *
 * Where popovers are not supported it falls back to the highest z-index.
 */

const HOST_STYLE: Partial<CSSStyleDeclaration> = {
  position: "fixed",
  inset: "0",
  width: "100%",
  height: "100%",
  maxWidth: "none",
  maxHeight: "none",
  margin: "0",
  padding: "0",
  border: "0",
  background: "transparent",
  color: "inherit",
  overflow: "visible",
  pointerEvents: "none",
  zIndex: "2147483647",
};

function modalOpen(el: Element): boolean {
  try { return el.matches(":modal"); } catch { return el.hasAttribute("open"); }
}

export function TopLayer({ children }: { children: ReactNode }) {
  const [host] = useState(() => {
    const el = document.createElement("div");
    el.dataset.topLayer = "";
    el.setAttribute("popover", "manual");
    Object.assign(el.style, HOST_STYLE);
    return el;
  });

  useEffect(() => {
    const supported = typeof host.showPopover === "function";
    // Modal dialogs in the order they opened: the last is on top.
    const modals: Element[] = [...document.querySelectorAll("dialog")].filter(modalOpen);

    const raise = () => {
      if (!supported || !host.isConnected) return;
      try {
        if (host.matches(":popover-open")) host.hidePopover();
        host.showPopover();
      } catch { /* not worth failing the page over */ }
    };

    const place = () => {
      for (let i = modals.length - 1; i >= 0; i--) {
        if (!modals[i].isConnected || !modalOpen(modals[i])) modals.splice(i, 1);
      }
      const target = modals[modals.length - 1] ?? document.body;
      if (host.parentNode !== target) {
        target.appendChild(host);
        raise();
      } else if (supported && !host.matches(":popover-open")) {
        raise();
      }
    };

    const observer = new MutationObserver((records) => {
      let opened = false;
      for (const r of records) {
        const el = r.target as Element;
        if (r.type === "attributes" && el.tagName === "DIALOG" && modalOpen(el) && !modals.includes(el)) {
          modals.push(el);
          opened = true;
        }
      }
      place();
      if (opened) raise();
    });
    observer.observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["open"] });

    // Another popover opening goes above this one, so come back over it.
    const onToggle = (e: Event) => {
      const t = e as Event & { newState?: string };
      if (t.target !== host && t.newState === "open") raise();
    };
    document.addEventListener("toggle", onToggle, true);

    place();
    return () => {
      observer.disconnect();
      document.removeEventListener("toggle", onToggle, true);
      try { if (supported && host.matches(":popover-open")) host.hidePopover(); } catch { /* gone already */ }
      host.remove();
    };
  }, [host]);

  // The host lets clicks through; what it holds takes them.
  return createPortal(<div style={{ display: "contents", pointerEvents: "auto" }}>{children}</div>, host);
}

export default TopLayer;
