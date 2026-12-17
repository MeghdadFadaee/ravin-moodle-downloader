const inks = [
  ["#193f9c", "#d9eff6", "#ff996e"],
  ["#f0b857", "#182e4a", "#bc402e"],
  ["#145957", "#d4e5ac", "#f6b77e"],
  ["#b5392a", "#ffebc1", "#292746"],
  ["#d0caeb", "#443289", "#da5931"],
  ["#273544", "#b7e0df", "#ecad5d"],
  ["#a6cde0", "#193862", "#ba3623"],
  ["#573152", "#f0c3b0", "#fa9958"],
];
const repeat = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)).join("");
const disc = (x, y, r, c) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="none"/>`;

// Each plate is drawn at the same trim size, with a different line construction.
const plates = [
  (c) =>
    disc(317, 49, 26, c) +
    repeat(
      36,
      (i) => `<path d="M-5 ${180 - i * 3} Q120 ${-130 + i * 9} 201 ${86 + i * 3} T415 ${32 + i * 4}"/>`,
    ),
  (c) =>
    disc(132, 95, 71, c) +
    repeat(29, (i) => `<ellipse cx="225" cy="90" rx="136" ry="43" transform="rotate(${6 * i} 225 90)"/>`),
  (c) =>
    disc(275, 65, 41, c) + repeat(32, (i) => `<path d="M${i * 10 - 80} 195l110 -173 75 110 75 -80 85 143"/>`),
  (c) =>
    disc(115, 59, 39, c) +
    repeat(
      30,
      (i) =>
        `<rect x="${70 + i * 5}" y="14" width="147" height="147" transform="rotate(${i * 2} ${144 + i * 5} 88)"/>`,
    ),
  (c) =>
    disc(260, 80, 74, c) +
    repeat(
      42,
      (i) =>
        `<path d="M-10 ${i * 4} C160 ${i * 7 + 20} 95 ${i * 4 - 100} 185 ${i * 5} S275 ${i - 60} 410 ${i * 4 + 10}"/>`,
    ),
  (c) =>
    disc(83, 122, 29, c) +
    repeat(
      32,
      (i) =>
        `<ellipse cx="${114 + i * 5}" cy="${126 - i * 2.7}" rx="87" ry="39" transform="rotate(-27 ${114 + i * 5} ${126 - i * 2.7})"/>`,
    ),
];

export function cover(index, label = "") {
  const [paper, ink, accent] = inks[index % inks.length];
  return `<div class="cover" aria-hidden="true" style="background:${paper};color:${ink}">
    <svg viewBox="0 0 400 180" preserveAspectRatio="xMidYMid slice" fill="none" stroke="currentColor" stroke-width="1.25">${plates[index % 6](accent)}</svg>
    ${label ? `<span>${label}</span>` : ""}</div>`;
}
const glyphs = {
  search: "M16 16l5 5 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
  bookmark: "M6 3h12v18l-6-4-6 4z",
  moon: "M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  list: "M3 5h12M3 12h12M3 19h12M19 5h2M19 12h2M19 19h2",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6M12 7v.2",
  video: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M10 8l6 4-6 4z",
  audio: "M3 13v-2a9 9 0 0 1 18 0v2M3 13h5v7H3zM21 13h-5v7h5z",
  file: "M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h4",
  book: "M12 6Q8 3 2 4v15q6-1 10 2 4-3 10-2V4q-6-1-10 2v15",
  exam: "M5 3h14v18H5zM9 9l2 2 4-5M9 16h6",
  share: "M12 16V2m-5 5 5-5 5 5M4 10v11h16V10",
  copy: "M9 9h12v12H9zM15 5V3H3v12h2",
  close: "M5 5l14 14M19 5 5 19",
  left: "M15 5l-7 7 7 7",
  right: "M9 5l7 7-7 7",
  down: "M5 9l7 7 7-7",
  focus: "M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6",
  type: "M3 8V5h13v3M9 5v14m-3 0h6m3-7v-2h7v2m-4-2v9",
  link: "M14 3h7v7M21 3 10 14m0-9H4v15h15v-6",
  check: "M4 12l5 5L20 6",
  sort: "M4 6h12M4 12h8M4 18h4M18 10v11l-3-3m3 3 3-3",
};
export const icon = (key) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${glyphs[key] || glyphs.file}"/></svg>`;
