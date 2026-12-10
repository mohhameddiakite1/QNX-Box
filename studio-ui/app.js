function appendTerminal(text) {
  const terminal = document.querySelector("#terminal");
  terminal.textContent += text;
  if (terminal.textContent.length > 100000) {
    terminal.textContent = terminal.textContent.slice(-50000);
  }
  terminal.scrollTop = terminal.scrollHeight;
}

function makePill(label, value, state, dotClass) {
  const pill = document.createElement("span");
  pill.className = "pill" + (state ? " pill-" + state : "");
  if (dotClass) {
    const dot = document.createElement("span");
    dot.className = "dot " + dotClass;
    dot.setAttribute("aria-hidden", "true");
    pill.appendChild(dot);
  }
  const labelEl = document.createElement("span");
  labelEl.className = "pill-label";
  labelEl.textContent = label;
  const valueEl = document.createElement("span");
  valueEl.className = "pill-value";
  valueEl.textContent = value;
  pill.appendChild(labelEl);
  pill.appendChild(valueEl);
  return pill;
}

async function refreshStatus() {
  const container = document.querySelector("#status");
  try {
    const response = await fetch("/api/status");
    const status = await response.json();
    container.textContent = "";
    container.appendChild(makePill("Host", status.host_os, null, null));
    container.appendChild(makePill("Arch", status.arch, null, null));
    container.appendChild(
      status.sdp_found
        ? makePill("SDP", "found", "ok", "dot-ok")
        : makePill("SDP", "missing", "bad", "dot-bad")
    );
    container.appendChild(
      status.qemu_running
        ? makePill("QEMU", "running", "ok", "dot-pulse")
        : makePill("QEMU", "stopped", "neutral", "dot-idle")
    );
    if (status.ssh_port) {
      container.appendChild(makePill("SSH", ":" + status.ssh_port, null, null));
    }
  } catch (error) {
    container.textContent = "";
    container.appendChild(makePill("Status", "unavailable", "bad", "dot-bad"));
  }
}

function setActionsBusy(busy) {
  document.querySelectorAll(".actions button").forEach((button) => {
    button.disabled = busy;
  });
}

async function runAction(button) {
  const body = button.dataset.mode ? { mode: button.dataset.mode } : {};
  const label = button.textContent.trim();
  setActionsBusy(true);
  button.classList.add("is-busy");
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
  } finally {
    setActionsBusy(false);
    button.classList.remove("is-busy");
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
  appendTerminal(JSON.stringify(result, null, 2) + "\n");
});

document.querySelector("#clear-console").addEventListener("click", () => {
  document.querySelector("#terminal").textContent = "";
});

const events = new EventSource("/api/logs/stream");
const streamDot = document.querySelector("#stream-dot");
events.onopen = () => {
  streamDot.className = "dot dot-ok";
};
events.onerror = () => {
  streamDot.className = "dot dot-bad";
};
events.onmessage = (event) => {
  appendTerminal(event.data + "\n");
};

refreshStatus();
// The status endpoint is read-only; poll it so the pills track changes made
// outside the Studio (for example a VM started or stopped from the CLI).
setInterval(refreshStatus, 10000);
