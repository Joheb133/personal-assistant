const test = require("node:test");
const assert = require("node:assert/strict");
const { parseTranscript, transcriptAt } = require("../browser/transcript.js");

test("read display timestamps, wrapped lines, and hour offsets", () => {
  const cues = parseTranscript(
    "Transcript\r\n0:00\r\nIntroduction\r\n[0:12] The first step\r\ncontinues\r\n1:02:03 Final chapter",
  );
  assert.deepEqual(cues, [
    { at: 0, text: "Introduction" },
    { at: 12, text: "The first step continues" },
    { at: 3723, text: "Final chapter" },
  ]);
  assert.equal(transcriptAt(cues, 3724), "[3723s] Final chapter");
  assert.doesNotMatch(transcriptAt(cues, 11), /first step/);
  assert.equal(transcriptAt(cues, 50), "");
});

test("pick a bounded passage even after rewinding across a five-hour course", () => {
  const cues = Array.from({ length: 18001 }, (_, at) => ({
    at,
    text: "lesson " + at + " " + "x".repeat(90),
  }));
  const tail = transcriptAt(cues, 18000);
  assert.match(tail, /lesson 18000 /);
  assert.ok(tail.length <= 4200);
  const early = transcriptAt(cues, 12.01);
  assert.match(early, /lesson 12 /);
  assert.doesNotMatch(early, /lesson (13|18000) /);
});

test("ignore untimed preamble and accept WebVTT-style cue lines", () => {
  assert.deepEqual(parseTranscript("untimed text"), []);
  assert.deepEqual(
    parseTranscript(
      "WEBVTT\n\n00:04:00.000 --> 00:04:03.250\nA visible diagram.",
    ),
    [{ at: 240, text: "A visible diagram." }],
  );
});
