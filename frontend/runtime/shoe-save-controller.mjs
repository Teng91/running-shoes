// The nearest save that went through; one that was refused, or is not answered yet, has no `to`.
function lastSaved(entry) {
  while (entry && !entry.to) entry = entry.earlier;
  return entry;
}

// SPEC-187, SPEC-188: the last save of each shoe, by ID, with the versions it leads from and to. What is
// opened next may still show the shoe as it was before that save, or before the reload after it.
export function createShoeSaveController({ save }) {
  const saves = new Map();

  // `ready` is the version to continue from, when it is not known yet.
  function saveShoe(shoe, changes, ready = null) {
    const earlier = saves.get(shoe.id);
    const current = { earlier, from: shoe.version, to: null };
    const send = version => {
      // Saves that follow each other with no change from elsewhere in between count as one, also when
      // refused saves came between them.
      const previous = lastSaved(earlier);
      current.from = previous?.to === version ? previous.from : version;
      return save(shoe, changes, version);
    };
    current.done = (ready ? ready.then(send) : send(shoe.version)).then(saved => {
      current.to = saved?.version;
      current.earlier = null;
      return saved;
    });
    saves.set(shoe.id, current);
    return current.done;
  }

  // The shoe as this page last saved it, when only its own saves changed the shoe since it was shown;
  // null when there is none or when the shoe also changed elsewhere. A refused save changed nothing.
  async function ownLaterSave(shoe) {
    for (let current = saves.get(shoe.id); current; current = current.earlier) {
      const saved = await current.done.catch(() => null);
      if (saved) return current.from <= shoe.version && shoe.version < saved.version ? saved : null;
    }
    return null;
  }

  return Object.freeze({
    save: saveShoe,
    ownLaterSave,
    has: shoeId => saves.has(shoeId),
    clear: () => saves.clear(),
  });
}
