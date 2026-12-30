// Promise ordering and optimistic version chaining for saves to one shoe.
export function createShoeSaveController({ save }) {
  const saves = new Map();

  function saveShoe(shoe, changes, ready = null) {
    const earlier = saves.get(shoe.id);
    const current = { earlier, from: shoe.version, to: null };
    const send = version => {
      current.from = earlier?.to === version ? earlier.from : version;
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
