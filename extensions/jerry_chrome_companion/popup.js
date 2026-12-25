const statusEl = document.getElementById("status");

function refresh() {
  chrome.runtime.sendMessage({ type: "popup_status" }, (res) => {
    if (!res) { statusEl.textContent = "Extension idle."; return; }
    const cap = res.capture ? `Listening: Meet (${res.capture.meetingCode || "active"})` : "Not capturing audio.";
    statusEl.textContent = `${res.connected ? "Bridge connected" : "Start ALFRED desktop app"} • ${cap}`;
  });
}

document.getElementById("start").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "popup_start_meet" }, (res) => {
    statusEl.textContent = (res && res.message) || "Failed to start.";
  });
});

document.getElementById("stop").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "popup_stop_meet" }, (res) => {
    statusEl.textContent = (res && res.message) || "Stopped.";
  });
});

refresh();
