const codes: Record<string, string> = {
  Space: "SPC",
  Enter: "ENT",
  Backspace: "BSPC",
  ShiftLeft: "LSFT",
  ShiftRight: "RSFT",
  Tab: "TAB",
  CapsLock: "CAPS",
  Escape: "ESC",
  ArrowLeft: "LEFT",
  ArrowRight: "RGHT",
  ArrowUp: "UP",
  ArrowDown: "DOWN",
  Backquote: "GRV",
  Minus: "MINS",
  Equal: "EQL",
  BracketLeft: "LBRC",
  BracketRight: "RBRC",
  Backslash: "BSLS",
  Semicolon: "SCLN",
  Quote: "QUOT",
  Comma: "COMM",
  Period: "DOT",
  Slash: "SLSH",
  Delete: "DEL",
  Insert: "INS",
  Home: "HOME",
  End: "END",
  PageUp: "PGUP",
  PageDown: "PGDN",
  NumLock: "NLCK",
  NumpadEnter: "PENT",
  NumpadDecimal: "PDOT",
  NumpadDivide: "PSLS",
  NumpadMultiply: "PAST",
  NumpadAdd: "PPLS",
  NumpadSubtract: "PMNS",
  PrintScreen: "PSCR",
  ScrollLock: "SLCK",
  Pause: "PAUS",
  ContextMenu: "APP",
};

export function keyIdForCode(code: string) {
  const match =
    /^(?:Key([A-Z])|Digit([0-9])|(F[1-9]|F1[0-2])|Numpad([0-9]))$/.exec(code);
  if (match)
    return "KC_" + (match[1] ?? match[2] ?? match[3] ?? "P" + match[4]);
  return Object.hasOwn(codes, code) ? "KC_" + codes[code] : undefined;
}

export function poolForKey(id: string) {
  return /^KC_(SPC|ENT|BSPC|LSFT|RSFT|TAB|CAPS)$/.test(id) ? "big" : "small";
}
