// An optional pasted transcript lives in this extension window only.
// Resolve it by video clock, including immediately after scrubbing.
function parseTranscript(text) {
  const cues = [];
  let current = null;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const match = line.match(
      /^\[?((?:\d+:)?\d{1,3}:[0-5]\d)(?:[.,]\d+)?\]?(?:\s+|$)(.*)$/,
    );
    if (match) {
      const t = match[1].split(":").reduce((n, x) => 60 * n + Number(x), 0);
      if (current && t < current.at) continue;
      current = { at: t, text: match[2].startsWith("-->") ? "" : match[2] };
      cues.push(current);
    } else if (current && !/^\d+$/.test(line)) {
      current.text = (current.text + " " + line).trim().slice(0, 2000);
    }
  }
  return cues.filter((cue) => cue.text);
}

function transcriptAt(cues, at) {
  let lo = 0,
    hi = cues.length;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (cues[mid].at <= at) lo = mid + 1;
    else hi = mid;
  }
  if (!lo || at - cues[lo - 1].at > 30) return "";
  return cues
    .slice(Math.max(0, lo - 90), lo)
    .filter((cue) => at - cue.at <= 150)
    .map((cue) => "[" + cue.at + "s] " + cue.text)
    .join("\n")
    .slice(-4200);
}
if (typeof module !== "undefined")
  module.exports = { parseTranscript, transcriptAt };
