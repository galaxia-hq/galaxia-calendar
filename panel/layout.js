// Where events go on the grid: timed events side by side in a day's column, as Google lays them out, and all-day
// (and multi-day) events in lanes across the week. Pure functions: unit tested in Node.

/** Timed pieces of one day, each {start, end} in minutes of the day, laid out -> each with {col, cols, span, z}: its
 * column, the columns of its cluster (the events transitively overlapping it), how many columns it stretches over to
 * its right, and its stacking order. As Google draws them, an event stretches over a column whose events overlapping
 * it start at least `cascade` minutes after it: those are drawn over it, indented, rather than squeezed beside it.
 * Events shorter than `least` minutes take that much room, so short ones stay legible. */
export function columns(items, least = 20, cascade = 30) {
  const xs = items
    .map((it, i) => ({ it, i, s: it.start, e: Math.max(it.end, it.start + least) }))
    .sort((a, b) => a.s - b.s || b.e - a.e || a.i - b.i);
  const out = new Array(items.length);
  let cluster = [], clusterEnd = -1;
  const flush = () => {
    if (!cluster.length) return;
    const cols = []; // each column: the end of its last event
    for (const x of cluster) {
      let c = cols.findIndex((end) => end <= x.s);
      if (c < 0) { c = cols.length; cols.push(0); }
      cols[c] = x.e;
      x.col = c;
    }
    cluster.forEach((x, k) => {
      let span = 1;
      for (let c = x.col + 1; c < cols.length; c++) {
        if (cluster.some((y) => y.col === c && y.s < x.e && x.s < y.e && y.s - x.s < cascade)) break;
        span++;
      }
      out[x.i] = { ...x.it, col: x.col, cols: cols.length, span, z: k + 1 };
    });
    for (const x of cluster) {                     // drawn over an earlier one stretching under it: indented, not beside
      const o = out[x.i];
      o.over = cluster.some((y) => y !== x && y.col < x.col && out[y.i].col + out[y.i].span > x.col && y.s < x.e && x.s < y.e);
    }
    cluster = [];
  };
  for (const x of xs) {
    if (x.s >= clusterEnd) { flush(); clusterEnd = -1; }
    cluster.push(x);
    clusterEnd = Math.max(clusterEnd, x.e);
  }
  flush();
  return out;
}

/** All-day pieces over a row of `days` days, each {first, last} (day indexes, clipped to the row) -> each with its
 * `lane`; longer ones first, as Google stacks them. */
export function lanes(items) {
  const xs = items.map((it, i) => ({ it, i })).sort((a, b) =>
    a.it.first - b.it.first || (b.it.last - b.it.first) - (a.it.last - a.it.first) || a.i - b.i);
  const ends = []; // each lane: the last day taken
  const out = new Array(items.length);
  for (const x of xs) {
    let l = ends.findIndex((e) => e < x.it.first);
    if (l < 0) { l = ends.length; ends.push(-1); }
    ends[l] = x.it.last;
    out[x.i] = { ...x.it, lane: l };
  }
  return out;
}

/** Snapped to `step` minutes. */
export function snap(minutes, step = 15) {
  return Math.round(minutes / step) * step;
}
