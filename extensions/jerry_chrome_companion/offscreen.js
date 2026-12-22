// Captures authorized tab audio stream ONLY (no video).
// Routes captured audio to the user's output EXACTLY ONCE so they still hear the call,
// while forwarding 16 kHz mono int16 PCM chunks separately for transcription.

let mediaStream = null;
let audioCtx = null;
let processor = null;

function downsampleTo16kInt16(floatBuf, srcRate) {
  if (srcRate === 16000) {
    const out = new Int16Array(floatBuf.length);
    for (let i = 0; i < floatBuf.length; i++) {
      const s = Math.max(-1, Math.min(1, floatBuf[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out;
  }
  const ratio = srcRate / 16000;
  const outLen = Math.floor(floatBuf.length / ratio);
  const out = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const idx = Math.floor(i * ratio);
    const s = Math.max(-1, Math.min(1, floatBuf[idx] || 0));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

function int16ToBase64(int16) {
  const bytes = new Uint8Array(int16.buffer);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

async function start(streamId) {
  stop();
  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId,
      },
    },
    video: false,
  });
  audioCtx = new AudioContext();
  const src = audioCtx.createMediaStreamSource(mediaStream);

  // Preserve playback to user's headphones/speakers EXACTLY ONCE
  src.connect(audioCtx.destination);

  // Separate transcription branch (silent output tap)
  processor = audioCtx.createScriptProcessor(4096, 1, 1);
  const silentGain = audioCtx.createGain();
  silentGain.gain.value = 0;
  processor.onaudioprocess = (ev) => {
    const ch = ev.inputBuffer.getChannelData(0);
    const pcm16 = downsampleTo16kInt16(ch, audioCtx.sampleRate);
    chrome.runtime.sendMessage({
      type: "offscreen_pcm",
      pcm_b64: int16ToBase64(pcm16),
    });
  };
  src.connect(processor);
  processor.connect(silentGain);
  silentGain.connect(audioCtx.destination);
}

function stop() {
  if (processor) {
    try { processor.disconnect(); } catch (_) {}
    processor = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  if (audioCtx) {
    try { audioCtx.close(); } catch (_) {}
    audioCtx = null;
  }
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.target !== "offscreen") return;
  if (msg.type === "start_capture") start(msg.streamId).catch(() => stop());
  if (msg.type === "stop_capture") stop();
});
