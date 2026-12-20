// The publications a trait-reasoning artifact cites, checked against the register
// (beeatlas ADR 0049 decision 1).
//
// Every trait assertion names its source by a key in content/publications.toml,
// and the species page looks the key up there. Stelis passes the keys through
// without reading the register, so this is the one place a key the register
// lacks is caught: the site build fails on it, rather than printing a bare key
// on a species page.

// sourceKeys : species_reasoning.json -> sorted array of the source keys it cites,
// including the source of each assertion a correction overrules.
export function sourceKeys(reasoning) {
  const keys = new Set();
  for (const list of Object.values(reasoning?.assertions ?? {})) {
    for (const a of list) {
      if (a.source) keys.add(a.source);
      const overruled = a.correction?.overrules?.source;
      if (overruled) keys.add(overruled);
    }
  }
  return [...keys].sort();
}

// missingSources : species_reasoning.json, parsed publications.toml -> keys the
// register lacks.
export function missingSources(reasoning, register) {
  return sourceKeys(reasoning).filter((k) => !Object.hasOwn(register ?? {}, k));
}
