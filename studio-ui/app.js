function appendTerminal(text) {
  const terminal = document.querySelector("#terminal");
  terminal.textContent += text;
  if (terminal.textContent.length > 100000) {
    terminal.textContent = terminal.textContent.slice(-50000);
  }
  terminal.scrollTop = terminal.scrollHeight;
}

async function refreshStatus() {
  const response = await fetch("/api/status");
  const status = await response.json();
  document.querySelector("#status").textContent =
    `Host: ${status.host_os} | Arch: ${status.arch} | SDP: ${status.sdp_found ? "found" : "missing"} | QEMU: ${status.qemu_running ? "running" : "stopped"}`;
}

async function runAction(button) {
  const body = button.dataset.mode ? { mode: button.dataset.mode } : {};
  const label = button.textContent.trim();
  try {
    const response = await fetch(button.dataset.action, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const result = await response.json();
    // Detailed output (compiler blocks, program stdout/stderr) arrives on
    // the /api/logs/stream feed; the POST response only gets a summary line.
    if (response.status === 409) {
      appendTerminal(`[studio] ${result.error}\n`);
    } else if (result.error) {
      appendTerminal(`[studio] ${label} error: ${result.error}\n`);
    } else {
      appendTerminal(`[studio] ${label} finished: success=${result.success !== false}\n`);
    }
    if (result.telemetry) {
      document.querySelector("#telemetry").textContent = JSON.stringify(result.telemetry, null, 2);
    }
  } catch (error) {
    appendTerminal(`[studio] ${label} request failed: ${error}\n`);
  }
  refreshStatus();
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
  appendTerminal(event.data + "\n");
};

refreshStatus();
