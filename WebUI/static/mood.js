// The nine moods Alpha can feel (Affect/affect.py _GRID), each mapped to one
// deliberate accent color: warm = pleasant, blue = neutral, red = distress,
// muted at low arousal. Single source of truth for mood color.
const ALPHA_MOODS = {
  "excited":      "#E2603A",
  "pleased":      "#C98A2B",
  "content":      "#3E9C8B",
  "alert":        "#3B63C4",
  "neutral":      "#6A7481",
  "calm":         "#7EA4B0",
  "distressed":   "#C23B3B",
  "disappointed": "#8A7A5E",
  "gloomy":       "#4E5A6E"
};

function accentFor(word) {
  return ALPHA_MOODS[String(word || "").toLowerCase()] || ALPHA_MOODS["neutral"];
}

if (typeof module !== "undefined") { module.exports = { ALPHA_MOODS, accentFor }; }
