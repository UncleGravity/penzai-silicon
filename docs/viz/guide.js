// Offline by design. The reference model and physical configuration supply data.js.
const $ = id => document.getElementById(id);
const hex = (n, width = 8) => n.toString(16).toUpperCase().padStart(width, "0");
const number = n => n.toFixed(1).replace("-", "−");

function navigate() {
  const sections = [...document.querySelectorAll("main section")];
  const active = sections.find(s => "#" + s.id === location.hash) || sections[0];
  for (const section of sections) section.hidden = section !== active;
  for (const a of document.querySelectorAll("nav a")) {
    if (a.hash === "#" + active.id) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  document.title = active.querySelector("h1").textContent + " · Shohin";
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", navigate);
navigate();

function choices(id, items, render, select) {
  items.forEach((item, i) => {
    const button = document.createElement("button");
    button.type = "button";
    render(button, item, i);
    button.onclick = () => select(i);
    $(id).append(button);
  });
}
function highlight(id, index) {
  [...$(id).children].forEach((button, i) => button.setAttribute("aria-pressed", i === index));
}

// Placed coordinates start at the lower left. Browser coordinates start at the top.
const banks = [
  ["Current weights", "Each word holds 16 two-bit weights. The lanes read 64 words, one for each input in this tile."],
  ["Next weights", "This bank is idle for the example. The host can fill it while Shohin uses bank 0, then swap their roles."],
  ["Inputs and scales", "One row of 64 signed bytes uses 64 B. The 16 weight scales and two input scales use another 36 B."],
  ["Output sums", "Each lane writes one 32-bit result. The host can read all 64 bytes or leave them here to continue a longer sum."],
];
function selectBank(i) {
  highlight("overlays", i);
  highlight("banks", i);
  $("purpose").textContent = banks[i][1];
}
const [width, height] = tile.die;
$("size").textContent = tile.die.map(n => n / 1000).join(" × ") + " mm";
choices("overlays", tile.locations, (btn, positions, i) => {
  const xs = positions.map(p => p[0]), ys = positions.map(p => p[1]);
  const left = Math.min(...xs), top = Math.max(...ys) + tile.macro[1];
  btn.className = "hotspot";
  Object.assign(btn.style, {
    left: 100 * left / width + "%", top: 100 * (1 - top / height) + "%",
    width: 100 * (Math.max(...xs) + tile.macro[0] - left) / width + "%",
    height: 100 * (top - Math.min(...ys)) / height + "%",
  });
  btn.setAttribute("aria-label", "Bank " + i + ", " + banks[i][0]);
  btn.innerHTML = "<span>B" + i + "</span>";
}, selectBank);
choices("banks", banks, (btn, [name], i) => {
  btn.innerHTML = `<code>B${i}</code><span>${name}</span><code>0x${hex(i * 4096, 4)}</code>`;
}, selectBank);
selectBank(0);

// The diagram is a numerical explanation of the example, independent of cycle scheduling.
function selectLane(i) {
  highlight("lanes", i);
  const {blocks, weightScale, result} = tile.lanes[i];
  $("weightTitle").textContent = "Lane " + i + " weights";
  $("terms").innerHTML = blocks.map(({weights, dot}, b) => {
    const start = b * 32;
    const row = weights.map((w, k) => {
      const title = `Input ${start + k} · ${tile.inputs[start + k]} × ${w}`;
      return `<span title="${title}" class="${w > 0 ? "plus" : w < 0 ? "minus" : ""}">${["−","·","+"][w + 1]}</span>`;
    }).join("");
    return `<div class="block">Inputs ${start}–${start + 31} · ${weights.filter(Boolean).length} nonzero weight${weights.filter(Boolean).length === 1 ? "" : "s"} · sum ${dot}</div>
      <div class="weights" aria-hidden="true">${row}</div>`;
  }).join("");
  $("calculation").innerHTML = `<h2>Lane ${i} returns ${number(result)}</h2>` +
    blocks.map(({weights, inputScale, dot, value}, b) => {
      const terms = weights.map((w, k) => w * tile.inputs[32 * b + k]).filter(Boolean);
      const sum = terms.length && terms.every(t => t === terms[0])
        ? terms.length + " × " + (terms[0] < 0 ? "(" + terms[0] + ")" : terms[0])
        : "integer sum";
      return `<div class="label">Block ${b + 1} · ${sum} = ${dot}</div>
        <div class="line"><span>${dot} × ${inputScale} × ${weightScale}</span><strong>${number(value)}</strong></div>`;
    }).join("") +
    `<div class="line"><span>Total</span><strong>${number(result)}</strong></div>`;
}
const maximum = Math.max(...tile.lanes.map(lane => lane.result));
choices("lanes", tile.lanes, (btn, {result}, i) => {
  btn.setAttribute("aria-label", `Lane ${i}, output ${result}`);
  btn.innerHTML = `<code>${number(result)}</code><span class="plot"><b class="${result < 0 ? "neg" : ""}"
    style="height:${Math.abs(result) / maximum * 87}%"></b></span><code>${i}</code>`;
}, selectLane);
selectLane(5);

// For the same 16 columns with no fused activation, each pair shares one weight read.
choices("rows", [1, 2, 3], (btn, n) => {
  btn.textContent = n === 1 ? "1 row" : n + " rows";
}, selectRows);
function selectRows(i) {
  highlight("rows", i);
  const count = i + 1;
  const passes = Math.ceil(count / 2);
  const row = r => `<span class="${r < count ? "active" : ""}">${r < count ? "Row " + r : "Idle"}</span>`;
  $("passes").innerHTML = Array.from({length: passes}, (_, p) =>
    `<div>Pass ${p + 1}${row(2*p)}${row(2*p+1)}</div>`).join("");
  $("reuse").textContent = `${16 * count} outputs · ${tile.headers[0][2] / 4 * passes} weight words read from SRAM`;
}
selectRows(1);

const commands = [
  ["Weights", "Send 64 packed words. Each holds a ternary weight for every lane. The chip checks the payload checksum before reporting success."],
  ["Inputs", "Write one signed byte per input. Each of the 16 lanes uses this same row."],
  ["Weight scales", "Write one 16-bit scale for each of the 16 columns. This tile shares each scale across both blocks."],
  ["Input scales", "Write two 16-bit scales in one word. The first 32 inputs use 0.5 and the next 32 use 0.25."],
  ["Launch tile", "After accepting the job descriptor, Shohin replies DONE when computation starts. The output bank is still busy."],
  ["Wait for results", "The chip accepts WAIT immediately. It sends a second status once all work has finished. Check for DONE before reading."],
  ["Read outputs", "The chip replies with 16 floating-point values, one byte per transfer, followed by a CRC-32C checksum."],
];
const opcode = header => ({1: "READ", 2: "WRITE", 3: "RUN", 5: "WAIT"})[(header[0] >> 8) & 255];
function selectCommand(i) {
  highlight("commands", i);
  $("step").textContent = (i + 1) + " / " + commands.length;
  const header = tile.headers[i];
  const labels = ["Command", "Address", "Byte count", "Header CRC-32C"];
  $("packet").innerHTML = `<h2>${commands[i][0]}</h2><p>${commands[i][1]}</p>` +
    header.map((word, j) => `<div class="line">${labels[j]}<code>0x${hex(word)}</code></div>`).join("") +
    (opcode(header) === "RUN" ? `<p>Descriptor words</p><code class="words">${tile.descriptor.map(w => "<span>" + hex(w) + "</span>").join("")}</code>` :
      "<p>Each header is four little-endian words. The last word checks the first three.</p>");
}
$("clock").textContent = tile.clockMHz + " MHz";
choices("commands", tile.headers, (btn, header, i) => {
  btn.innerHTML = `<code>0${i+1}</code><code>${opcode(header)}</code><span>${commands[i][0]}</span><code>${header[2]} B</code>`;
}, selectCommand);
selectCommand(0);
