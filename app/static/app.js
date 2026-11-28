"use strict";
(() => {
  // ui/src/main.ts
  var $ = (selector) => {
    const element = document.querySelector(selector);
    if (!element) throw new Error(`Missing UI element: ${selector}`);
    return element;
  };
  var form = $("#requestForm");
  var submitButton = $("#submitBtn");
  var activeWorkflow = null;
  var toastTimer;
  $("#today").textContent = new Intl.DateTimeFormat(void 0, {
    weekday: "short",
    month: "short",
    day: "numeric"
  }).format(/* @__PURE__ */ new Date());
  $("#message").addEventListener("input", (event) => {
    const input = event.currentTarget;
    $("#count").textContent = `${input.value.length} / 2000`;
  });
  function toast(message, error = false) {
    const element = $("#toast");
    element.textContent = message;
    element.classList.toggle("error", error);
    element.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => element.classList.remove("show"), 3e3);
  }
  function money(value) {
    if (value == null) return "\u2014";
    return new Intl.NumberFormat(void 0, { style: "currency", currency: "USD" }).format(Number(value));
  }
  function date(value) {
    if (!value) return "";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? value : new Intl.DateTimeFormat(void 0, {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit"
    }).format(parsed);
  }
  function safe(value) {
    const escaped = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    };
    return String(value ?? "").replace(/[&<>"']/g, (character) => escaped[character] ?? character);
  }
  async function api(path, options = {}) {
    const response = await fetch(path, options);
    let data = {};
    try {
      data = await response.json();
    } catch {
    }
    if (!response.ok) throw new Error(String(data.detail ?? `Request failed (${response.status})`));
    return data;
  }
  function showWorkflow(workflow) {
    activeWorkflow = workflow;
    $("#workflowLookup").value = workflow.id;
    const status = safe(workflow.status);
    const needsReview = workflow.status === "pending_approval";
    const intentLine = workflow.intent?.reason ? ` <span style="color:#828b98">\xB7 ${safe(workflow.intent.reason)}</span>` : "";
    const actions = needsReview ? '<div class="actions"><button class="primary" id="approveBtn">Approve refund</button><button class="secondary danger" id="rejectBtn">Reject</button></div><div class="reviewnote">Approval is recorded with the reviewer name \u201Chuman\u201D.</div>' : "";
    $("#resultContent").className = "resultbody";
    $("#resultContent").innerHTML = `<div class="resulttop"><span class="badge ${status}">${status.replace(/_/g, " ")}</span><span class="workflowid">${safe(workflow.id)}</span></div><p class="detail">${safe(workflow.detail)}${intentLine}</p><div class="facts"><div class="fact"><span>Order</span><strong>${safe(workflow.intent?.order_id || "Not identified")}</strong></div><div class="fact"><span>Refund amount</span><strong>${money(workflow.decision?.amount)}</strong></div></div>${actions}`;
    if (needsReview) {
      $("#approveBtn").addEventListener("click", () => transition("approve"));
      $("#rejectBtn").addEventListener("click", () => transition("reject"));
    }
    void loadAudit(workflow.id);
  }
  async function loadAudit(workflowId) {
    try {
      const entries = await api(`/v1/refund-requests/${encodeURIComponent(workflowId)}/audit`);
      $("#eventCount").textContent = `${entries.length} event${entries.length === 1 ? "" : "s"}`;
      if (!entries.length) {
        $("#auditContent").className = "auditempty";
        $("#auditContent").textContent = "No audit events found.";
        return;
      }
      $("#auditContent").className = "timeline";
      $("#auditContent").innerHTML = entries.map((entry) => `<div class="event"><div class="eventdot"><svg viewBox="0 0 12 12"><path d="m2 6 2.5 2.5L10 3"/></svg></div><div><div class="eventtitle">${safe(entry.event.replace(/_/g, " "))}</div><div class="eventtime">${safe(date(entry.created_at))}</div></div></div>`).join("");
    } catch {
      $("#auditContent").className = "auditempty";
      $("#auditContent").textContent = "Could not load activity for this request.";
    }
  }
  async function transition(action) {
    if (!activeWorkflow) return;
    try {
      const body = action === "reject" ? { approver: "human", reason: "rejected_by_reviewer" } : { approver: "human" };
      const updated = await api(`/v1/refund-requests/${encodeURIComponent(activeWorkflow.id)}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      showWorkflow(updated);
      toast(action === "approve" ? "Refund approved and processed." : "Request rejected.");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not update request.", true);
    }
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const customer = $("#customer").value.trim();
    const message = $("#message").value.trim();
    if (!customer || !message) return;
    submitButton.disabled = true;
    submitButton.querySelector("span").textContent = "Checking request\u2026";
    form.classList.add("loading");
    try {
      const workflow = await api("/v1/refund-requests", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ customer_id: customer, message })
      });
      showWorkflow(workflow);
      toast("Request checked successfully.");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not submit request.", true);
    } finally {
      submitButton.disabled = false;
      submitButton.querySelector("span").textContent = "Check refund eligibility";
      form.classList.remove("loading");
    }
  });
  async function lookup() {
    const workflowId = $("#workflowLookup").value.trim();
    if (!workflowId) {
      toast("Enter a workflow ID to open.", true);
      return;
    }
    try {
      const workflow = await api(`/v1/refund-requests/${encodeURIComponent(workflowId)}`);
      showWorkflow(workflow);
      toast("Request opened.");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not open request.", true);
    }
  }
  $("#lookupBtn").addEventListener("click", () => void lookup());
  $("#workflowLookup").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      void lookup();
    }
  });
  fetch("/health").then((response) => {
    if (!response.ok) throw new Error("API unavailable");
    $(".health").innerHTML = '<i class="dot"></i><span>API connected</span>';
  }).catch(() => {
    $(".health").innerHTML = '<i class="dot" style="background:#d89b42;box-shadow:0 0 0 3px #fff1dc"></i><span>API unavailable</span>';
  });
})();
