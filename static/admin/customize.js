(function () {
  var body = document.body, form = document.getElementById("cz-form");
  var frame = document.getElementById("cz-frame");
  var publish = document.getElementById("cz-publish"), status = document.getElementById("cz-status");
  var errorBox = document.getElementById("cz-error");
  var main = document.getElementById("cz-main"), timer = null, dirty = false;

  function show(view) {
    document.querySelectorAll(".cz-view").forEach(function (v) { v.hidden = v !== view; });
  }
  document.querySelectorAll("[data-open]").forEach(function (b) {
    b.addEventListener("click", function () { show(document.getElementById("cz-s-" + b.dataset.open)); });
  });
  document.querySelectorAll("[data-back]").forEach(function (b) {
    b.addEventListener("click", function () { show(main); });
  });
  document.getElementById("cz-hide").addEventListener("click", function () {
    body.classList.toggle("hidden-controls");
  });
  document.querySelectorAll("[data-device]").forEach(function (b) {
    b.addEventListener("click", function () {
      body.classList.remove("device-tablet", "device-mobile");
      if (b.dataset.device !== "desktop") body.classList.add("device-" + b.dataset.device);
      document.querySelectorAll("[data-device]").forEach(function (x) { x.classList.toggle("on", x === b); });
    });
  });

  function params() {
    var data = new URLSearchParams();
    new FormData(form).forEach(function (v, k) { data.append(k, v); });
    return data;
  }

  function selectiveRefresh() {
    var doc = frame.contentDocument;
    if (!doc) return;
    var fd = new FormData(form);
    var siteName = fd.get("site_name");
    if (siteName !== null) {
      var brand = doc.querySelector("header a strong, .site-title a, .site-title");
      if (brand) brand.textContent = String(siteName);
      if (doc.title && String(siteName).trim()) doc.title = String(siteName);
    }
    var tagline = fd.get("site_tagline");
    if (tagline !== null) {
      var tagEl = doc.querySelector("main > p, .site-description");
      if (tagEl) tagEl.textContent = String(tagline);
    }
    var hdrText = fd.get("cz_header_text");
    if (hdrText !== null) {
      var htEl = doc.querySelector(".header-text");
      if (htEl) htEl.textContent = String(hdrText);
    }
    var copyText = fd.get("cz_copyright");
    if (copyText !== null) {
      var cpEl = doc.querySelector(".py-copyright");
      if (cpEl) cpEl.textContent = String(copyText) || String(siteName || "");
    }
    var logoUrl = fd.get("cz_header_logo");
    if (logoUrl !== null) {
      var logoImg = doc.querySelector("header a img");
      if (logoImg && /^(https?:\/\/|\/)/i.test(String(logoUrl).trim())) {
        logoImg.src = String(logoUrl).trim();
      }
    }
  }

  function livePreview() {
    selectiveRefresh();
    fetch(body.dataset.preview, { method: "POST", body: params(), credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (css) {
        var doc = frame.contentDocument;
        if (!doc || !doc.head) return;
        var tag = doc.getElementById("py-customizer");
        if (!tag) { tag = doc.createElement("style"); tag.id = "py-customizer"; doc.head.appendChild(tag); }
        tag.textContent = css;
      });
  }

  function changed(event) {
    var t = event.target;
    if (t.dataset.colorFor) document.getElementById(t.dataset.colorFor).value = t.value;
    if (t.id) {
      var thumb = document.querySelector('[data-thumb-for="' + t.id + '"]');
      if (thumb) { thumb.src = t.value; thumb.hidden = !t.value; }
      var picker = document.querySelector('[data-color-for="' + t.id + '"]');
      if (picker && /^#[0-9a-f]{6}$/i.test(t.value)) picker.value = t.value;
    }
    dirty = true;
    publish.disabled = false;
    status.textContent = "Draft";
    selectiveRefresh();
    clearTimeout(timer);
    timer = setTimeout(livePreview, 250);
  }
  form.addEventListener("input", changed);
  form.addEventListener("change", changed);

  document.querySelectorAll("[data-grid-for]").forEach(function (grid) {
    grid.addEventListener("click", function (e) {
      var b = e.target.closest("[data-pos]");
      if (!b) return;
      grid.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); });
      var input = document.getElementById(grid.dataset.gridFor);
      input.value = b.dataset.pos;
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    publish.disabled = true;
    status.textContent = "Saving...";
    errorBox.hidden = true;
    fetch(body.dataset.save, { method: "POST", body: params(), credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, json: j }; }); })
      .then(function (res) {
        if (!res.ok) {
          errorBox.textContent = (res.json.errors || ["Could not save."]).join(" ");
          errorBox.hidden = false;
          publish.disabled = false;
          status.textContent = "Draft";
          return;
        }
        dirty = false;
        status.textContent = "Published";
        frame.contentWindow.location.reload();
      })
      .catch(function () {
        errorBox.textContent = "Could not save. Check your connection and try again.";
        errorBox.hidden = false;
        publish.disabled = false;
      });
  });

  window.addEventListener("beforeunload", function (e) { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
})();
