/** Client-side mirror of lpr/grammar.py (strict HSRP mode) - for instant form feedback only; the server re-validates. */
export const STATES = new Set(["AN","AP","AR","AS","BR","CG","CH","DD","DL","GA","GJ","HP","HR","JH","JK","KA","KL","LA","LD","MH",
  "ML","MN","MP","MZ","NL","OD","PB","PY","RJ","SK","TG","TN","TR","TS","UK","UP","WB"]);
const STD = /^([A-Z]{2})(\d{2})([A-Z]{0,3})(\d{4})$/;
const DELHI = /^DL\d{1,2}[CSEPRTVY][A-Z]{0,2}\d{4}$/;
const BH = /^\d{2}BH\d{4}[A-Z]{1,2}$/;

export function normalisePlate(s: string): string {
  return s.toUpperCase().replace(/[^A-Z0-9]/g, "");
}

export function plateFormat(s: string): "standard" | "delhi" | "bh" | null {
  const p = normalisePlate(s);
  if (BH.test(p)) return "bh";
  if (DELHI.test(p)) return "delhi";
  const m = STD.exec(p);
  return m && STATES.has(m[1]) ? "standard" : null;
}
