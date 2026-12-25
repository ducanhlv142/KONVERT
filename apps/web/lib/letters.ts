/**
 * The lettering of the board, drawn for KONVERT: one line of even width on a field of 10 by 14.
 * Level bars stay clear of the middle, where the hinge of the flaps would split them.
 * As shapes instead of a font it looks the same on every system.
 */
const LETTERS: Record<string, string> = {
  A: "M.9 14 4.3 1h1.4L9.1 14M2.4 9.4h5.2",
  B: "M1 5.7h4.8a2.35 2.35 0 0 0 0-4.7H1v12h4.8a3.65 3.65 0 0 0 0-7.3",
  C: "M9 5a4 4 0 0 0-8 0v4a4 4 0 0 0 8 0",
  D: "M1 1h4a4 4 0 0 1 4 4v4a4 4 0 0 1-4 4H1z",
  E: "M9.2 1H1v12h8.2M1 5.7h6.8",
  F: "M9.2 1H1v13M1 8.3h6.8",
  G: "M9 5a4 4 0 0 0-8 0v4a4 4 0 0 0 8 0v-.7H5.2",
  H: "M1 0v14M9 0v14M1 5.7h8",
  I: "M5 0v14",
  J: "M8.2 0v9.4a3.6 3.6 0 0 1-7.2 0v-.6",
  K: "M1 0v14M9 0 1.6 8.4M4.2 5.6 9.2 14",
  L: "M1.4 0v13h7.8",
  M: "M1 14V0M9 14V0M1 .8l4 7.4L9 .8",
  N: "M1 14V0M9 14V0M1 .8l8 12.4",
  O: "M1 5a4 4 0 0 1 8 0v4a4 4 0 0 1-8 0z",
  P: "M1 14V1h4.35a3.65 3.65 0 0 1 0 7.3H1",
  Q: "M1 5a4 4 0 0 1 8 0v4a4 4 0 0 1-8 0zM5.6 9.4l3.8 4.4",
  R: "M1 14V1h4.35a3.65 3.65 0 0 1 0 7.3H1M5.4 8.3 9.1 14",
  S: "M8.8 4.4A3.8 3.4 0 0 0 5 1a3.8 3 0 0 0 0 6 4 3 0 0 1 0 6 4 3.4 0 0 1-3.9-3.4",
  T: "M.4 1h9.2M5 1v13",
  U: "M1 0v9a4 4 0 0 0 8 0V0",
  V: "M.9 0 5 12.8 9.1 0",
  W: "M.6 0l2 13L5 4.4 7.4 13l2-13",
  X: "M1 0l8 14M9 0 1 14",
  Y: "M.9 0 5 7.4 9.1 0M5 7v7",
  Z: "M.8 1h8L1.2 13h8",
  "0": "M1 5a4 4 0 0 1 8 0v4a4 4 0 0 1-8 0z",
  "1": "M2.2 4 5.6 1v13",
  "2": "M1.2 4.8a3.8 3.8 0 0 1 7.6 0C8.8 7.8 1.4 9.8 1.4 13h7.8",
  "3": "M1.4 3.4A3.7 2.6 0 0 1 5 1a3.4 2.35 0 0 1 0 4.7 4 3.65 0 0 1 0 7.3 3.9 3.2 0 0 1-3.9-3M3.4 5.7H5",
  "4": "M7.2 14V1L1 9.8h8.8",
  "5": "M8.6 1H2.2v5.7C3 6 4 5.7 5 5.7A4 3.65 0 0 1 5 13a4 3.4 0 0 1-3.9-2.8",
  "6": "M8.6 3.8A3.8 3.2 0 0 0 1 4.8V9a4 4 0 0 0 8 0 4 3.6 0 0 0-8 0",
  "7": "M.8 1h8.2L3.8 14",
  "8": "M5 5.7a3.4 2.35 0 0 1 0-4.7 3.4 2.35 0 0 1 0 4.7 4 3.65 0 0 0 0 7.3 4 3.65 0 0 0 0-7.3",
  "9": "M1.4 10.2A3.8 3.2 0 0 0 9 9.2V5a4 4 0 0 0-8 0 4 3.6 0 0 0 8 0",
  "-": "M2 8.3h6",
  ".": "M4 13h2.2",
  "/": "M8.8 0 1.2 14",
  ">": "M0 7h9M5.2 2.6 9.6 7l-4.4 4.4", // an arrow
  "?": "M1.2 4.8a3.8 3.8 0 0 1 7.6 0C8.8 7 5 7.2 5 10M5 12v2",
};

export const letterPath = (letter: string) => LETTERS[letter] ?? "";

// In a line of text the narrow letters take less room: [cut on the left, width].
const NARROW: Record<string, [number, number]> = { I: [4, 2], "1": [2, 5], ".": [4, 2.2], "-": [1, 8] };

/** Places for the letters of a word on one line, and its whole width. */
export function setLine(text: string): { places: number[]; width: number } {
  let x = 0;
  const places = [...text].map((letter) => {
    const [cut, width] = NARROW[letter] ?? [0, 10];
    const place = x - cut;
    x += width + 3.2;
    return place;
  });
  return { places, width: Math.max(0, x - 3.2) };
}

/** What the board can show between two words. */
export const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
