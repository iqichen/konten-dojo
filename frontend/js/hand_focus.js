// Link diagram controls to physical copies in this player's visible hand only.
function bindPuzzleHandFocus(panel, puzzle, oldFocus) {
  // Preserve a pinned group across analysis refreshes of this question only.
  const oldPin = bindPuzzleHandFocus.cleanup?.(puzzle);
  const hand = document.getElementById("pzHumanHand");
  const controls = panel?.querySelectorAll("[data-hand-tiles]");
  if (!hand || !controls?.length) return;

  const listeners = new AbortController();
  const {signal} = listeners;
  const tiles = [...hand.querySelectorAll(".tile[data-tile-key]")];
  const matches = new Map();
  let hovered, focused, pinned, active;

  function paint() {
    const next = hovered || focused || pinned;
    if (next === active) return;
    active?.classList.remove("pz-linked");
    matches.get(active)?.forEach(tile => tile.classList.remove("pz-hand-match"));
    active = next;
    active?.classList.add("pz-linked");
    matches.get(active)?.forEach(tile => tile.classList.add("pz-hand-match"));
  }

  function release() {
    pinned?.setAttribute("aria-pressed", "false");
    pinned = hovered = focused = null;
    paint();
  }

  for (const control of controls) {
    const wanted = control.dataset.handTiles.trim().split(/\s+/);
    const found = tiles.filter(tile => {
      // data-tile-key merges red and normal fives for river highlighting.
      const key = tile.dataset.tileKey + (tile.classList.contains("red5") ? "r" : "");
      const index = wanted.indexOf(key);
      if (index < 0) return false;
      wanted.splice(index, 1);
      return true;
    });
    if (!found.length) continue;
    matches.set(control, found);
    control.setAttribute("aria-controls", hand.id);
    control.setAttribute("aria-pressed", "false");
    control.addEventListener("mouseenter", () => { hovered = control; paint(); }, {signal});
    control.addEventListener("mouseleave", () => { hovered = null; paint(); }, {signal});
    control.addEventListener("focus", () => { focused = control; hovered = null; paint(); }, {signal});
    control.addEventListener("blur", () => { focused = null; paint(); }, {signal});
    control.addEventListener("click", () => {
      const toggleOff = pinned === control;
      release();
      if (!toggleOff) {
        pinned = control;
        control.setAttribute("aria-pressed", "true");
        paint();
      }
    }, {signal});
    control.addEventListener("keydown", event => {
      if (event.key === "Escape") release();
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) control.click();
      }
    }, {signal});
  }

  function replacement(old) {
    return old && [...matches.keys()].find(el =>
      el.dataset.handTiles === old.dataset.handTiles &&
      el.getAttribute("aria-label") === old.getAttribute("aria-label") &&
      el.classList[0] === old.classList[0]);
  }
  pinned = replacement(oldPin);
  pinned?.setAttribute("aria-pressed", "true");
  replacement(oldFocus)?.focus({preventScroll:true});
  paint();
  bindPuzzleHandFocus.cleanup = nextPuzzle => {
    const keep = nextPuzzle === puzzle && puzzle ? pinned : null;
    listeners.abort();
    release();
    bindPuzzleHandFocus.cleanup = null;
    return keep;
  };
}
