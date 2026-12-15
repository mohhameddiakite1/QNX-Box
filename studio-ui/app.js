function appendTerminal(text) {
  const terminal = document.querySelector("#terminal");
  terminal.textContent += text;
  if (terminal.textContent.length > 100000) {
    terminal.textContent = terminal.textContent.slice(-50000);
  }
  terminal.scrollTop = terminal.scrollHeight;
}

function appendShellTerminal(text) {
  const terminal = document.querySelector("#shell-terminal");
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
      status.container_status === "stopped"
        ? makePill("SDP", "container stopped", "neutral", "dot-idle")
        : status.sdp_found
          ? makePill("SDP", "found", "ok", "dot-ok")
          : makePill("SDP", "missing", "bad", "dot-bad")
    );
    container.appendChild(
      status.qemu_running
        ? makePill("QEMU", "running", "ok", "dot-pulse")
        : makePill("QEMU", "stopped", "neutral", "dot-idle")
    );
    if (status.qemu_pid) {
      container.appendChild(makePill("PID", String(status.qemu_pid), null, null));
    }
    if (status.qemu_arch) {
      container.appendChild(makePill("VM arch", status.qemu_arch, null, null));
    }
    if (status.ssh_port) {
      const readiness = status.ssh_ready ? "ready" : "not ready";
      container.appendChild(
        makePill("SSH", `:${status.ssh_port} ${readiness}`, status.ssh_ready ? "ok" : "neutral", null)
      );
    }
    if (status.uptime_sec !== null && status.uptime_sec !== undefined) {
      container.appendChild(makePill("Uptime", `${status.uptime_sec}s`, null, null));
    }
    if (status.idle_sec !== null && status.idle_sec !== undefined) {
      container.appendChild(makePill("Idle", `${status.idle_sec}s`, null, null));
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
  const telemetry = document.querySelector("#telemetry");
  const isExecution = button.dataset.action === "/api/run";
  const isStats = button.dataset.action === "/api/stats";
  if (isExecution || isStats) {
    telemetry.textContent = isStats ? "Loading process statistics..." : "Waiting for telemetry...";
  }
  setActionsBusy(true);
  button.classList.add("is-busy");
  try {
    const method = button.dataset.method || "POST";
    const response = await fetch(button.dataset.action, {
      method,
      headers: { "Content-Type": "application/json" },
      ...(method === "GET" ? {} : { body: JSON.stringify(body) }),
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
    if (result.error && (isExecution || isStats)) {
      telemetry.textContent = "Telemetry unavailable.";
    } else if (isStats) {
      telemetry.textContent = JSON.stringify(result, null, 2);
    } else if (isExecution) {
      telemetry.textContent = result.telemetry
        ? JSON.stringify(result.telemetry, null, 2)
        : result.telemetry_warning || "Telemetry unavailable for this run.";
      if (result.telemetry_warning) {
        appendTerminal(`[studio] ${result.telemetry_warning}\n`);
      }
    }
    if (button.dataset.action === "/api/stop" && result.success) {
      finishShellUI();
    }
  } catch (error) {
    appendTerminal(`[studio] ${label} request failed: ${error}\n`);
    if (isExecution || isStats) {
      telemetry.textContent = "Telemetry unavailable.";
    }
  } finally {
    setActionsBusy(false);
    button.classList.remove("is-busy");
  }
  refreshStatus();
}

document.querySelectorAll("[data-action]").forEach((button) => {
  button.addEventListener("click", () => runAction(button));
});

let shellSessionId = null;
let shellPollTimer = null;

function finishShellUI(message) {
  if (shellPollTimer !== null) {
    clearInterval(shellPollTimer);
    shellPollTimer = null;
  }
  shellSessionId = null;
  document.querySelector("#shell-panel").hidden = true;
  document.querySelector("#shell-state").textContent = message || "Disconnected";
  document.querySelector("#shell-command").disabled = true;
  document.querySelector("#send-shell-input").disabled = true;
  document.querySelector("#open-shell").disabled = false;
}

async function pollShellOutput() {
  if (!shellSessionId) return;
  try {
    const response = await fetch(`/api/shell/${encodeURIComponent(shellSessionId)}/output`);
    const result = await response.json();
    if (response.status === 404) {
      finishShellUI("Disconnected");
      refreshStatus();
      return;
    }
    if (!response.ok || result.error) {
      appendTerminal(`[studio] Shell error: ${result.error || response.statusText}\n`);
      finishShellUI("Disconnected");
      return;
    }
    appendShellTerminal(result.output);
    if (!result.active) {
      finishShellUI("Session ended");
      refreshStatus();
    }
  } catch (error) {
    appendTerminal(`[studio] Shell output request failed: ${error}\n`);
    finishShellUI("Disconnected");
  }
}

document.querySelector("#open-shell").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch("/api/shell", { method: "POST" });
    const result = await response.json();
    if (!response.ok || result.error) {
      appendTerminal(`[studio] Shell error: ${result.error || response.statusText}\n`);
      button.disabled = false;
      return;
    }
    shellSessionId = result.session_id;
    document.querySelector("#shell-panel").hidden = false;
    document.querySelector("#shell-state").textContent = "Connected";
    document.querySelector("#shell-command").disabled = false;
    document.querySelector("#send-shell-input").disabled = false;
    document.querySelector("#shell-command").focus();
    appendShellTerminal("Connected to QNX. Enter a command and press Send.\n");
    shellPollTimer = setInterval(pollShellOutput, 300);
    pollShellOutput();
    refreshStatus();
  } catch (error) {
    appendTerminal(`[studio] Shell request failed: ${error}\n`);
    button.disabled = false;
  }
});

document.querySelector("#shell-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!shellSessionId) return;
  const input = document.querySelector("#shell-command");
  const data = input.value;
  if (!data) return;
  document.querySelector("#send-shell-input").disabled = true;
  try {
    const response = await fetch(`/api/shell/${encodeURIComponent(shellSessionId)}/input`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ data: `${data}\n` }),
    });
    const result = await response.json();
    if (!response.ok || result.error) {
      appendTerminal(`[studio] Shell input error: ${result.error || response.statusText}\n`);
      finishShellUI("Disconnected");
      return;
    }
    input.value = "";
    input.focus();
  } catch (error) {
    appendTerminal(`[studio] Shell input request failed: ${error}\n`);
  } finally {
    if (shellSessionId) document.querySelector("#send-shell-input").disabled = false;
  }
});

document.querySelector("#close-shell").addEventListener("click", async () => {
  const sessionId = shellSessionId;
  finishShellUI();
  if (!sessionId) return;
  try {
    const response = await fetch(`/api/shell/${encodeURIComponent(sessionId)}/close`, {
      method: "POST",
    });
    const result = await response.json();
    if (!response.ok || result.error) {
      appendTerminal(`[studio] Shell close error: ${result.error || response.statusText}\n`);
    }
  } catch (error) {
    appendTerminal(`[studio] Shell close request failed: ${error}\n`);
  }
  refreshStatus();
});

window.addEventListener("pagehide", () => {
  if (shellSessionId) {
    navigator.sendBeacon(
      `/api/shell/${encodeURIComponent(shellSessionId)}/close`,
      new Blob([], { type: "application/json" })
    );
  }
});

document.querySelector("#refresh-status").addEventListener("click", () => {
  refreshStatus();
  appendTerminal("[studio] Status refreshed\n");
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
