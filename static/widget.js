/* Lead-capture widget bundle (versioned by content hash). Renders one form per <script data-widget-id>.
   Built with createElement/textContent only - no innerHTML - so widget text can never inject markup. */
(function () {
  "use strict";
  var me = document.currentScript;
  if (!me) return;
  var widgetId = me.getAttribute("data-widget-id");
  var api = new URL(me.src).origin;

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text) e.textContent = text;
    return e;
  }

  function newKey() {
    return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
  }

  function render(cfg) {
    var dark = cfg.display && cfg.display.theme === "dark";
    var box = el("div", { "class": "lc-widget", "data-lc-widget": cfg.id });
    box.style.cssText = "font-family:system-ui,sans-serif;max-width:360px;padding:16px;border-radius:10px;border:1px solid " +
      (dark ? "#333;background:#111;color:#eee" : "#ddd;background:#fff;color:#111");
    box.appendChild(el("h3", { style: "margin:0 0 6px" }, cfg.title));
    if (cfg.description) box.appendChild(el("p", { style: "margin:0 0 12px;opacity:.8" }, cfg.description));
    var form = el("form", { novalidate: "" });
    cfg.fields.forEach(function (f) {
      var label = el("label", { style: "display:block;margin:8px 0 4px;font-size:14px" }, f.label + (f.required ? " *" : ""));
      var input = f.type === "textarea" ? el("textarea", { name: f.name, rows: "3" }) : el("input", { name: f.name, type: f.type === "email" ? "email" : "text" });
      input.maxLength = f.max_length;
      input.style.cssText = "width:100%;box-sizing:border-box;padding:8px;border:1px solid #bbb;border-radius:6px";
      form.appendChild(label);
      form.appendChild(input);
    });
    // Honeypot: off-screen, skipped by keyboard and screen readers. Humans leave it empty; bots fill it.
    var hp = el("input", { name: "website", type: "text", tabindex: "-1", autocomplete: "off", "aria-hidden": "true" });
    hp.style.cssText = "position:absolute;left:-9999px;width:1px;height:1px;opacity:0";
    form.appendChild(hp);
    var button = el("button", { type: "submit", style: "margin-top:12px;padding:8px 14px;border:0;border-radius:6px;background:#2563eb;color:#fff;cursor:pointer" }, cfg.button_text);
    var status = el("p", { role: "status", style: "margin:10px 0 0;font-size:14px" });
    form.appendChild(button);
    form.appendChild(status);
    box.appendChild(form);
    var host = document.getElementById("lc-widget-" + cfg.id);
    if (host) host.appendChild(box); else me.parentNode.insertBefore(box, me.nextSibling);

    var key = null; // one Idempotency-Key per logical submit; reused if the same submit is retried
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var values = {};
      cfg.fields.forEach(function (f) { values[f.name] = form.elements[f.name].value; });
      key = key || newKey();
      button.disabled = true;
      status.textContent = "Sending...";
      send({ widget_id: cfg.id, fields: values, website: hp.value }, 1);
    });

    function send(body, attempt) {
      fetch(api + "/v1/public/submissions", {
        method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": key }, body: JSON.stringify(body)
      }).then(function (r) {
        return r.json().then(function (data) { return { status: r.status, data: data, retry: r.headers.get("Retry-After") }; });
      }).then(function (res) {
        button.disabled = false;
        if (res.status === 200 || res.status === 201 || res.status === 202) {
          status.textContent = "Thanks! You're on the list."; form.reset(); key = null;
        } else if (res.status === 429) {
          status.textContent = "Too many attempts - please try again in " + (res.retry || "a few") + " seconds.";
        } else if (res.status === 400 && res.data.details) {
          status.textContent = res.data.details.map(function (d) { return d.field.replace("fields.", "") + " " + d.problem; }).join("; ");
        } else {
          status.textContent = res.data.error || "Something went wrong.";
        }
      }).catch(function () {
        if (attempt < 2) return send(body, attempt + 1); // network blip: retry once with the SAME key -> stored once
        button.disabled = false;
        status.textContent = "Network error - please try again.";
      });
    }
  }

  fetch(api + "/v1/public/widgets/" + encodeURIComponent(widgetId) + "/config")
    .then(function (r) { if (!r.ok) throw new Error("config " + r.status); return r.json(); })
    .then(render)
    .catch(function (e) { if (window.console) console.warn("lead-capture widget:", e.message); });
})();
