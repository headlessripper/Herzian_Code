// Maps Alpha's state to the presence-mark's animation class. The bars always
// animate; the class sets how (idle = low flat, listening = gentle, thinking =
// waveform, speaking = tall/driven).
const STATE_CLASS = {
  "idle":      "st-idle",
  "listening": "st-listening",
  "thinking":  "st-thinking",
  "speaking":  "st-speaking"
};

function stateClassFor(state) {
  return STATE_CLASS[String(state || "").toLowerCase()] || "st-idle";
}

if (typeof module !== "undefined") { module.exports = { STATE_CLASS, stateClassFor }; }
