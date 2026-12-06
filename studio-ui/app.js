async function refreshStatus() {
  const response = await fetch("/api/status");
  const status = await response.json();
  document.querySelector("#status").textContent =
    `Host: ${status.host_os} | Arch: ${status.arch} | SDP: ${status.sdp_found ? "found" : "missing"} | QEMU: ${status.qemu_running ? "running" : "stopped"}`;
}

async function runAction(button) {
  const body = button.dataset.mode ? { mode: button.dataset.mode } : {};
  const response = await fetch(button.dataset.action, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  document.querySelector("#terminal").textContent += JSON.stringify(result, null, 2) + "\n";
  if (result.telemetry) {
    document.querySelector("#telemetry").textContent = JSON.stringify(result.telemetry, null, 2);
  }
}

document.querySelectorAll("[data-action]").forEach((button) => {
  button.addEventListener("click", () => runAction(button));
});

document.querySelector("#export-ci").addEventListener("click", async () => {
  const response = await fetch("/api/export-ci", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ write_file: true }),
  });
  const result = await response.json();
  document.querySelector("#terminal").textContent += JSON.stringify(result, null, 2) + "\n";
});

const events = new EventSource("/api/logs/stream");
events.onmessage = (event) => {
  document.querySelector("#terminal").textContent += event.data + "\n";
};

refreshStatus();
