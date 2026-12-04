import Sortable from "sortablejs";

// Reordering of the sections of a page (contents/pages/view.pt).
//
// While a section is grabbed by its "Move" handle, every section collapses to
// a compact card (handle + title, real width kept): the whole page fits on
// screen, the drop placeholder is easy to see and nothing in the section
// content (iframes, sliders, links) can interfere with the drag. The handle
// also moves its section with the up / down arrow keys.

const TEXT_ALIGNED = "container-se-text";
const ALIGNMENT_CLASSES = [
  "text-align-line-start",
  "text-align-line-end",
  "text-align-isolated-half",
];

function sectionIds(container) {
  return Array.from(container.children)
    .filter((el) => el.matches(".sortable-section"))
    .map((el) => el.dataset.id);
}

const DURATION = window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ? 0
  : 250;
const EASING = "cubic-bezier(0.2, 0, 0, 1)";

// Run `change` (which switches the sections between their full and compact
// display) as a transition: every section animates its height while its
// content fades, and the page scrolls so that the handle of `section` stays
// under the mouse pointer. Calls `done` once the transition is over.
function transition(container, section, change, done) {
  const sections = Array.from(container.querySelectorAll(".sortable-section"));
  const handle = section.querySelector(".sortable-handle");
  const anchor = handle.getBoundingClientRect().top;
  // measured before cancelling a running transition: start from where it is
  const from = sections.map((el) => el.getBoundingClientRect().height);
  container.getAnimations({ subtree: true }).forEach((anim) => {
    if (anim.id === "sections-transition") anim.cancel();
  });
  change();
  const to = sections.map((el) => el.getBoundingClientRect().height);
  // "instant": Bootstrap makes scrolling smooth, which would lag behind
  const keepAnchor = () =>
    window.scrollBy({
      top: handle.getBoundingClientRect().top - anchor,
      behavior: "instant",
    });
  keepAnchor();
  if (!DURATION) return done();

  const collapsing = container.classList.contains("sections-reordering");
  container.classList.add("sections-animating");
  const options = {
    id: "sections-transition",
    duration: DURATION,
    easing: EASING,
  };
  const animations = sections.map((el, i) =>
    el.animate({ height: [`${from[i]}px`, `${to[i]}px`] }, options),
  );
  container
    .querySelectorAll(".sortable-section > :not(.header-section)")
    .forEach((el) =>
      el.animate({ opacity: collapsing ? [1, 0] : [0, 1] }, options),
    );
  let running = true;
  (function follow() {
    keepAnchor();
    if (running) requestAnimationFrame(follow);
  })();
  Promise.all(animations.map((anim) => anim.finished)).then(
    () => {
      running = false;
      container.classList.remove("sections-animating");
      keepAnchor();
      done();
    },
    () => (running = false), // cancelled by the next transition
  );
}

function compact(container) {
  container.classList.add("sections-reordering");
  // The alignment on the text container (view.js) depends on the siblings of
  // each section: drop it while sections move, it is computed again after.
  // Its "container-se-text" class also forces "transform: translateX(0)
  // !important", which would pin the ghost (and the animations of SortableJS):
  // plain grid widths meanwhile.
  container.querySelectorAll(".sortable-section").forEach((section) => {
    section.classList.remove(...ALIGNMENT_CLASSES);
    section.style.marginLeft = "";
    section.style.transform = "";
    if (section.classList.contains(TEXT_ALIGNED)) {
      section.classList.remove(TEXT_ALIGNED);
      section.dataset.textAligned = "true";
    }
  });
}

function expand(container) {
  container.classList.remove("sections-reordering");
  container.querySelectorAll("[data-text-aligned]").forEach((section) => {
    section.classList.add(TEXT_ALIGNED);
    delete section.dataset.textAligned;
  });
  if (window.updateTextAlignmentLayout) window.updateTextAlignmentLayout();
}

function setStatus(container, message) {
  let status = container.querySelector(".sortable-sections-status");
  if (!status) {
    status = document.createElement("div");
    status.className = "sortable-sections-status visually-hidden";
    status.setAttribute("role", "status");
    container.prepend(status);
  }
  status.textContent = message;
}

async function save(container, section, delta, previousIds) {
  const body = new URLSearchParams({
    _authenticator: container.dataset.token,
    id: section.dataset.id,
    delta: delta,
    orderedSectionsIds: JSON.stringify(previousIds),
  });
  section.classList.add("section-saving");
  try {
    const response = await fetch(container.dataset.reorderUrl, {
      method: "POST",
      body: body,
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error(response.status);
  } catch (error) {
    // Outdated page (409) or server error: the order on screen is wrong.
    window.alert(
      document.documentElement.lang === "fr"
        ? "La section n'a pas pu être déplacée. La page va être rechargée."
        : "The section could not be moved. The page will be reloaded.",
    );
    window.location.reload();
  } finally {
    section.classList.remove("section-saving");
  }
}

function initSortableSections(container) {
  let previousIds = sectionIds(container);
  // Saves are sent one after the other: each one is checked by the server
  // against the order left by the previous one.
  let saving = Promise.resolve();

  function moved(section, delta) {
    if (delta === 0) return;
    const ids = previousIds;
    previousIds = sectionIds(container);
    saving = saving.then(() => save(container, section, delta, ids));
  }

  // The ghost following the pointer is built from the section as it is when
  // the drag starts, maybe in the middle of the transition: once the
  // transition is over, put its handle back under the pointer, where it was
  // grabbed. ghostPlaced: false = transition running, null = to place.
  let pointer = { x: 0, y: 0 };
  let grab = { x: 0, y: 0 };
  let ghostPlaced = true;
  const trackPointer = (ev) => {
    if (ghostPlaced === null && Sortable.ghost) {
      // the ghost is still where the previous pointer event put it
      const handle = Sortable.ghost
        .querySelector(".sortable-handle")
        .getBoundingClientRect();
      const offset = sortable.option("fallbackOffset");
      sortable.option("fallbackOffset", {
        x: offset.x + pointer.x - grab.x - handle.left,
        y: offset.y + pointer.y - grab.y - handle.top,
      });
      ghostPlaced = true;
    }
    pointer = { x: ev.clientX, y: ev.clientY };
  };
  // capture phase: before SortableJS moves the ghost for this event
  document.addEventListener("pointerdown", trackPointer, true);
  document.addEventListener("pointermove", trackPointer, true);

  const sortable = Sortable.create(container, {
    draggable: ".sortable-section",
    handle: ".sortable-handle",
    // Mouse / touch events instead of the native HTML5 drag & drop: same
    // behaviour in all browsers, and a ghost that follows the pointer.
    forceFallback: true,
    fallbackOnBody: true,
    fallbackTolerance: 3,
    animation: 150,
    ghostClass: "section-drop-placeholder",
    chosenClass: "section-chosen",
    dragClass: "section-dragged",
    scrollSensitivity: 100,
    onChoose: (ev) => {
      const handle = ev.item
        .querySelector(".sortable-handle")
        .getBoundingClientRect();
      grab = { x: pointer.x - handle.left, y: pointer.y - handle.top };
      ghostPlaced = false;
      sortable.option("fallbackOffset", { x: 0, y: 0 });
      transition(
        container,
        ev.item,
        () => compact(container),
        () => {
          ghostPlaced = null; // place it at the next move
        },
      );
    },
    onUnchoose: (ev) =>
      transition(
        container,
        ev.item,
        () => expand(container),
        () => {},
      ),
    onEnd: (ev) => moved(ev.item, ev.newDraggableIndex - ev.oldDraggableIndex),
  });

  container.addEventListener("keydown", (ev) => {
    const handle = ev.target.closest(".sortable-handle");
    if (!handle || !["ArrowUp", "ArrowDown"].includes(ev.key)) return;
    ev.preventDefault();
    const section = handle.closest(".sortable-section");
    const up = ev.key === "ArrowUp";
    const sibling = up
      ? section.previousElementSibling
      : section.nextElementSibling;
    if (!sibling || !sibling.matches(".sortable-section")) return;
    sibling[up ? "before" : "after"](section);
    if (window.updateTextAlignmentLayout) window.updateTextAlignmentLayout();
    handle.focus();
    section.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const position = sectionIds(container).indexOf(section.dataset.id) + 1;
    setStatus(
      container,
      `${handle.closest("[data-section-title]").dataset.sectionTitle}: ${position} / ${previousIds.length}`,
    );
    moved(section, up ? -1 : 1);
  });
}

document.addEventListener("DOMContentLoaded", () => {
  document
    .querySelectorAll(".sortable-sections[data-reorder-url]")
    .forEach(initSortableSections);
});
