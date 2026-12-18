"use strict";

const byId = id => document.getElementById(id);
function node(tag, value, style) {
  const el = document.createElement(tag);
  el.textContent = value;
  if (style) el.className = style;
  return el;
}

function source(row) {
  const item = node("article", "", "entry");
  if (row.measurement || row.assay_type === "descriptive_comparison" || row.assay_type === "literature") {
    item.append(node("p", row.assay_type.replaceAll("_", " "), "assay"));
  }
  item.append(node("p", row.observation), node("p", row.assay_context, "quiet"));
  const link = node("a", row.source_locator);
  if (/^https?:\/\//i.test(row.source_url)) {
    link.href = row.source_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  item.append(link);
  return item;
}

function callView({tool, arguments: args, result}, opened) {
  const panel = document.createElement("div");
  panel.append(node("p", tool, "eyebrow"));
  if (result.error) {
    panel.append(node("p", result.error, "status"));
  } else if (tool === "search_literature") {
    panel.append(node("h2", args.query));
    if (result.gap) panel.append(node("p", result.gap, "status"));
    if (Number.isInteger(result.matched)) {
      panel.append(node("p", result.papers.length + " of " + result.matched +
        " Europe PMC hits · Open a passage before citing a paper.", "quiet"));
    }
    for (const paper of result.papers) {
      const entry = node("article", "", "entry");
      const link = node("a", paper.title);
      link.href = "https://europepmc.org/article/" + paper.paper_id.split(":").map(encodeURIComponent).join("/");
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      entry.append(link, node("p", [paper.paper_id, paper.pmcid, paper.doi, paper.retrieved_at].filter(Boolean).join(" · "), "quiet"));
      panel.append(entry);
    }
  } else if (tool === "get_paper") {
    panel.append(node("h2", result.paper_id),
      node("p", result.passages.length + " of " + result.total_passages + " passages on this page", "quiet"));
    if (result.gap) panel.append(node("p", result.gap, "status"));
    for (const passage of result.passages) {
      panel.append(node("h3", passage.scope + " · " + passage.section), node("p", passage.text),
        node("p", passage.passage_id + " · " + passage.retrieved_at, "quiet"));
    }
  } else if ((tool === "get_source" || tool === "extract_evidence") && result.record) {
    panel.append(node("h2", result.record.compound + " / " + result.record.protein), source(result.record));
  } else if (tool === "search_evidence") {
    panel.append(node("h2", args.compound + " / " + args.protein),
      node("p", result.matched + " matches · " + result.dataset, "quiet"), ...result.records.map(source));
  } else if (tool === "verify_claim") {
    panel.append(node("h2", args.compound + " / " + args.protein), node("blockquote", args.statement),
      node("p", result.status.toUpperCase() + " · " + result.verifier, result.publishable ? "supported" : "status"),
      node("p", result.reason), node("h3", "Citations submitted"));
    for (const id of args.evidence_ids) {
      const row = opened.get(id);
      const inContext = result.evidence.some(record => record.evidence_id === id);
      const label = row ? id + " · " + row.compound + " / " + row.protein : id;
      panel.append(inContext ? node("p", label, "quiet") :
        node("p", label + " · Outside this claim’s evidence", "status"));
    }
    for (const row of result.evidence) {
      panel.append(node("h3", args.evidence_ids.includes(row.evidence_id) ? "Cited record" : "Additional context"),
        source(row));
    }
  } else {
    throw new Error("Unknown tool result");
  }
  const raw = document.createElement("details");
  raw.append(node("summary", "Arguments and result"),
    node("pre", JSON.stringify({arguments: args, result}, null, 2)));
  panel.append(raw);
  return panel;
}

function render(run, key) {
  if (run.format !== "codex-mcp-v1" || !run.question || !run.answer || !Array.isArray(run.calls)
      || !run.calls.length || run.calls.length > 100) throw new Error("Invalid transcript");
  // A later lookup must not supply a source label for an earlier decision.
  const opened = new Map();
  const steps = run.calls.map(call => {
    const panel = callView(call, opened);
    if (call.tool === "get_source" && !call.result.error && call.result.record) {
      const row = call.result.record;
      opened.set(row.evidence_id, row);
    }
    return {label: call.tool, panel};
  });
  const answer = document.createElement("div");
  answer.append(node("p", "Agent answer", "eyebrow"), node("p", run.answer, "prose"),
    node("p", "Verdicts apply to individual claims. The agent wrote this summary.", "quiet"));
  const checks = run.calls.filter(call => call.tool === "verify_claim" && call.result.status);
  if (checks.length) {
    answer.append(node("h3", "Checked claims"));
    for (const {arguments: args, result} of checks) {
      answer.append(node("p", args.statement),
        node("p", result.status.toUpperCase() + " · " + result.verifier, result.publishable ? "supported" : "status"));
    }
  }
  steps.push({label: "Final answer", panel: answer});

  const timeline = byId("timeline");
  let current = 0;
  function show(index) {
    current = index;
    byId("step").replaceChildren(steps[index].panel);
    byId("position").textContent = (index + 1) + " of " + steps.length;
    byId("back").disabled = index === 0;
    byId("next").textContent = index === steps.length - 1 ? "Restart" : "Next";
    for (const [i, button] of [...timeline.children].entries()) {
      if (i === index) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
    }
    if (timeline.scrollWidth > timeline.clientWidth) {
      timeline.scrollLeft = timeline.children[index].offsetLeft - timeline.offsetLeft;
    }
  }
  timeline.replaceChildren(...steps.map(({label}, i) => {
    const button = node("button", String(i + 1).padStart(2, "0") + "  " + label);
    const call = run.calls[i];
    if (call) {
      const {arguments: args, result} = call;
      const detail = result.status ? result.status + " · " + result.verifier
        : args.evidence_id || args.compound || args.query || args.paper_id;
      button.append(node("small", result.error ? "Failed call" : detail));
    }
    button.onclick = () => show(i);
    return button;
  }));
  byId("next").onclick = () => show((current + 1) % steps.length);
  byId("back").onclick = () => show(current - 1);
  const held = run.calls.findIndex(call =>
    call.tool === "verify_claim" && call.result.publishable === false);
  function jumpTo(index) {
    show(index);
    if (window.matchMedia("(max-width: 760px)").matches) {
      timeline.scrollIntoView({block: "start"});
    }
  }
  byId("held").hidden = held < 0;
  byId("held").onclick = held < 0 ? null : () => jumpTo(held);
  byId("final").onclick = () => jumpTo(steps.length - 1);
  byId("question").textContent = run.question;
  byId("origin").textContent = key ? "Recorded Codex session" : "Local transcript · unverified file";
  byId("metadata").textContent = run.calls.length + " MCP calls · " + checks.length +
    " claims checked · " + new Date(run.captured_at).toLocaleString();
  byId("instructions").replaceChildren(node("h3", "Agent"), node("p", run.instructions),
    node("h3", "Verifier"), node("p", run.verifier_instructions));
  byId("raw").hidden = !key;
  if (key) byId("raw").href = "./codex-" + key + ".json";
  byId("session").hidden = false;
  show(0);
}

let generation = 0;
async function load(file) {
  const id = ++generation;
  const selected = location.hash.slice(1);
  const key = file ? null : (["dasatinib", "km12"].includes(selected) ? selected : "stat6");
  byId("session").hidden = true;
  byId("message").textContent = "Loading recording…";
  for (const link of document.querySelectorAll("#runs a")) {
    if (link.hash === "#" + key) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  try {
    if (file && file.size > 2000000) throw new Error("File too large");
    const run = file ? JSON.parse(await file.text()) : await (await fetch("./codex-" + key + ".json")).json();
    if (id !== generation) return;
    render(run, key);
    byId("message").textContent = "";
  } catch {
    if (id === generation) byId("message").textContent = "Cannot open this recording. Select a Codex transcript under 2 MB.";
  }
}

byId("open").onclick = () => byId("file").click();
byId("file").onchange = event => {
  const file = event.target.files[0];
  if (file) {
    history.replaceState(null, "", location.pathname + location.search);
    load(file);
  }
  event.target.value = "";
};
window.addEventListener("hashchange", () => load());
load();
