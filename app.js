/* XG ROB RUN — ProBot Dashboard logic (بدون مكتبات خارجية) */
(function () {
  "use strict";

  /* ---------- CSRF ---------- */
  function getCsrf() {
    var el = document.querySelector('input[name="csrf"]') || document.querySelector("[data-csrf]");
    return el ? (el.value || el.dataset.csrf || "") : "";
  }

  /* ---------- Mobile drawer ---------- */
  var hamburger = document.getElementById("hamburgerBtn");
  var overlay = document.querySelector(".drawer-overlay");
  if (hamburger) hamburger.addEventListener("click", function () { document.body.classList.toggle("drawer-open"); });
  if (overlay) overlay.addEventListener("click", function () { document.body.classList.remove("drawer-open"); });

  /* ---------- Server menu dropdown ---------- */
  var serverHead = document.getElementById("serverHead");
  var serverMenu = document.getElementById("serverMenu");
  if (serverHead && serverMenu) {
    serverHead.addEventListener("click", function (e) {
      e.stopPropagation();
      serverHead.classList.toggle("open");
      serverMenu.classList.toggle("open");
    });
    document.addEventListener("click", function (e) {
      if (!serverHead.contains(e.target)) {
        serverHead.classList.remove("open");
        serverMenu.classList.remove("open");
      }
    });
  }

  /* ---------- Modals ---------- */
  document.querySelectorAll("[data-modal-open]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var modal = document.getElementById(btn.dataset.modalOpen);
      if (modal) modal.classList.add("show");
    });
  });
  document.querySelectorAll("[data-modal-close]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var modal = btn.closest(".modal-overlay");
      if (modal) modal.classList.remove("show");
    });
  });
  document.querySelectorAll(".modal-overlay").forEach(function (mo) {
    mo.addEventListener("click", function (e) {
      if (e.target === mo && mo.id !== "xgConfirm") mo.classList.remove("show");
    });
  });

  /* ---------- Sidebar filter ---------- */
  var navFilter = document.getElementById("navFilter");
  if (navFilter) {
    navFilter.addEventListener("input", function () {
      var q = this.value.trim().toLowerCase();
      document.querySelectorAll(".nav-item[data-nav]").forEach(function (a) {
        var txt = (a.textContent || "").toLowerCase();
        a.style.display = (!q || txt.indexOf(q) !== -1) ? "" : "none";
      });
      document.querySelectorAll(".nav-group-label").forEach(function (lbl) {
        var node = lbl.nextElementSibling, any = false;
        while (node && node.classList && node.classList.contains("nav-item")) {
          if (node.style.display !== "none") any = true;
          node = node.nextElementSibling;
        }
        lbl.style.display = any ? "" : "none";
      });
    });
  }

  /* ---------- Modules page filter ---------- */
  var modFilter = document.getElementById("modFilter");
  if (modFilter) {
    modFilter.addEventListener("input", function () {
      var q = this.value.trim().toLowerCase();
      document.querySelectorAll("[data-modcard]").forEach(function (card) {
        var hay = (card.dataset.search || "");
        card.style.display = (!q || hay.toLowerCase().indexOf(q) !== -1) ? "" : "none";
      });
      document.querySelectorAll(".mod-group-label").forEach(function (lbl) {
        var grid = lbl.nextElementSibling, any = false;
        if (grid) grid.querySelectorAll("[data-modcard]").forEach(function (c) {
          if (c.style.display !== "none") any = true;
        });
        lbl.style.display = any ? "" : "none";
      });
    });
  }

  /* ---------- Toast ---------- */
  var toastBox = document.createElement("div");
  toastBox.className = "toast-box";
  document.body.appendChild(toastBox);
  window.toast = function (msg, type) {
    var t = document.createElement("div");
    t.className = "toast " + (type || "ok");
    t.textContent = (type === "err" ? "⚠ " : "✓ ") + msg;
    toastBox.appendChild(t);
    setTimeout(function () { t.style.opacity = "0"; t.style.transition = ".3s"; }, 3400);
    setTimeout(function () { t.remove(); }, 3800);
  };

  /* ---------- URL flags → toast ---------- */
  var params = new URLSearchParams(location.search);
  if (params.get("saved") === "1") toast("تم حفظ الإعدادات بنجاح", "ok");
  if (params.get("published") === "1") toast("تم النشر في ديسكورد بنجاح", "ok");
  if (params.get("deleted") === "1") toast("تم حذف اللوحة المنشورة", "ok");
  if (params.get("ended") === "1") toast("تم إنهاء المسابقة وسحب الفائزين", "ok");
  if (params.get("wiped")) toast("تم تنفيذ الحذف الانتقائي بنجاح", "ok");
  if (params.get("panel") === "1") toast("تم نشر لوحة التذاكر", "ok");
  if (params.get("renamed") === "1") toast("تم تغيير اسم البوت في ديسكورد بنجاح", "ok");
  if (params.get("avatar") === "1") toast("تم تحديث صورة البوت بنجاح", "ok");
  if (params.get("error") === "1") toast("حدث خطأ أثناء العملية، أعد المحاولة", "err");

  /* ---------- Confirm modal ---------- */
  var mOverlay = document.createElement("div");
  mOverlay.className = "modal-overlay";
  mOverlay.id = "xgConfirm";
  mOverlay.innerHTML =
    '<div class="modal" style="max-width:420px"><h3>⚠️ تأكيد العملية</h3><p id="mText"></p>' +
    '<div class="modal-actions"><button class="p-btn danger sm" id="mYes">نعم، متابعة</button>' +
    '<button class="p-btn ghost sm" id="mNo">إلغاء</button></div></div>';
  document.body.appendChild(mOverlay);
  mOverlay.querySelector("#mText").style.whiteSpace = "pre-line";
  var mResolve = null;
  function askConfirm(text) {
    mOverlay.querySelector("#mText").textContent = text || "هل أنت متأكد؟";
    mOverlay.classList.add("show");
    return new Promise(function (res) { mResolve = res; });
  }
  mOverlay.querySelector("#mYes").addEventListener("click", function () { mOverlay.classList.remove("show"); if (mResolve) mResolve(true); });
  mOverlay.querySelector("#mNo").addEventListener("click", function () { mOverlay.classList.remove("show"); if (mResolve) mResolve(false); });
  mOverlay.addEventListener("click", function (e) { if (e.target === mOverlay) { mOverlay.classList.remove("show"); if (mResolve) mResolve(false); } });
  window.askConfirm = askConfirm; /* متاحة للصفحات اللي تستخدم نافذة التأكيد من سكربت داخلي */

  /* ---------- صور مكسورة → حرف بديل (أيقونات السيرفرات) ---------- */
  function bindIconFallback(img) {
    function replace() {
      var letter = document.createElement("span");
      letter.className = img.classList.contains("sm-ico") ? "sm-letter" : "sv-letter";
      letter.textContent = (img.alt || "•").trim().charAt(0) || "•";
      img.replaceWith(letter);
    }
    img.addEventListener("error", replace);
    if (img.complete && img.naturalWidth === 0) replace();
  }
  document.querySelectorAll("img.sv-ava, img.sm-ico").forEach(bindIconFallback);

  /* ---------- المفتاح الرئيسي (أخضر) — حفظ فوري AJAX ---------- */
  document.querySelectorAll("input[data-master-toggle]").forEach(function (input) {
    input.addEventListener("change", function () {
      var gid = input.dataset.guild, key = input.dataset.masterToggle;
      var wrap = input.closest(".master-wrap");
      var state = wrap ? wrap.querySelector(".master-state") : null;
      if (wrap) wrap.classList.add("busy");
      fetch("/guild/" + gid + "/module/" + key + "/toggle", {
        method: "POST",
        headers: { "X-CSRF-Token": getCsrf() },
        body: new URLSearchParams({ state: input.checked ? "on" : "off" }),
      }).then(function (r) {
        if (!r.ok) throw new Error("http " + r.status);
        return r.json();
      }).then(function (data) {
        if (wrap) wrap.classList.remove("busy");
        if (data && data.ok) {
          input.checked = data.enabled;
          if (state) {
            state.textContent = data.enabled ? "مفعّل" : "متوقف";
            state.classList.toggle("on", data.enabled);
          }
          var dot = document.querySelector('.nav-check[data-dot="' + key + '"]');
          if (dot) dot.style.visibility = data.enabled ? "visible" : "hidden";
          toast(data.enabled ? "تم تفعيل النظام — يعمل على البوت فوراً" : "تم إيقاف النظام", "ok");
        } else {
          input.checked = !input.checked;
          toast("تعذّر تنفيذ العملية", "err");
        }
      }).catch(function () {
        if (wrap) wrap.classList.remove("busy");
        input.checked = !input.checked;
        toast("فشل الاتصال بالسيرفر — أعد المحاولة", "err");
      });
    });
  });

  /* ---------- مفاتيح الأوامر العامة (حفظ فوري لكل أمر) ---------- */
  var cmdRoot = document.getElementById("cmdToggleRoot");
  if (cmdRoot) {
    var gidCmd = cmdRoot.dataset.guild;
    cmdRoot.querySelectorAll("input[data-cmd]").forEach(function (input) {
      input.addEventListener("change", function () {
        var key = input.dataset.cmd;
        var row = input.closest(".p-row");
        if (row) row.style.opacity = ".6";
        fetch("/guild/" + gidCmd + "/module/general_commands/command", {
          method: "POST",
          headers: { "X-CSRF-Token": getCsrf() },
          body: new URLSearchParams({ key: key, state: input.checked ? "1" : "0" }),
        }).then(function (r) {
          if (!r.ok) throw new Error("http");
          return r.json();
        }).then(function (data) {
          if (row) row.style.opacity = "";
          if (data && data.ok) {
            toast(input.checked ? "تم تشغيل الأمر /" + key : "تم إيقاف الأمر /" + key, "ok");
          } else {
            input.checked = !input.checked;
            toast("تعذّر تنفيذ العملية", "err");
          }
        }).catch(function () {
          if (row) row.style.opacity = "";
          input.checked = !input.checked;
          toast("فشل الاتصال — أعد المحاولة", "err");
        });
      });
    });
  }

  /* ---------- AJAX forms (حفظ بدون إعادة تحميل) ---------- */
  document.querySelectorAll("form[data-ajax]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (f.dataset.done === "1") return;
      if (f.dataset.confirm && f.dataset.confirmed !== "1") {
        e.preventDefault();
        askConfirm(f.dataset.confirm).then(function (ok) {
          if (ok) { f.dataset.confirmed = "1"; f.requestSubmit ? f.requestSubmit() : f.submit(); }
        });
        return;
      }
      e.preventDefault();
      var btn = f.querySelector('button[type="submit"]');
      if (btn) btn.disabled = true;
      var fd = new FormData(f);
      fetch(f.action, {
        method: "POST", body: fd,
        headers: { "X-Requested-With": "fetch" }, redirect: "follow",
      }).then(function (res) {
        if (res.status === 401) { location.href = "/"; return null; }
        var ct = res.headers.get("content-type") || "";
        var isJson = ct.indexOf("json") !== -1;
        var p = isJson ? res.json() : res.text();
        return p.then(function (body) { return { res: res, body: body, isJson: isJson }; });
      }).then(function (out) {
        if (!out) return;
        if (btn) btn.disabled = false;
        if (out.isJson) {
          if (out.res.ok && out.body && out.body.ok) {
            toast("تم التنفيذ بنجاح", "ok");
            if (out.body.reload !== false) setTimeout(function () { location.reload(); }, 700);
          } else {
            toast((out.body && out.body.detail) ? String(out.body.detail) : "فشل تنفيذ العملية", "err");
          }
          return;
        }
        if (!out.res.ok) {
          toast("فشل الحفظ — تحقق من الحقول وأعد المحاولة", "err");
          return;
        }
        var finalUrl = out.res.url || location.href;
        var q = new URLSearchParams(finalUrl.split("?")[1] || "");
        history.replaceState(null, "", finalUrl);
        if (q.get("saved") === "1") toast("تم حفظ الإعدادات بنجاح", "ok");
        else if (q.get("published") === "1") toast("تم النشر في ديسكورد بنجاح", "ok");
        else if (q.get("deleted") === "1") toast("تم حذف اللوحة المنشورة", "ok");
        else if (q.get("ended") === "1") toast("تم إنهاء المسابقة وسحب الفائزين", "ok");
        else if (q.get("panel") === "1") toast("تم نشر لوحة التذاكر", "ok");
        else toast("تم التنفيذ بنجاح", "ok");
        document.body.classList.remove("save-visible");
        window.dispatchEvent(new Event("xg-saved"));
      }).catch(function () {
        if (btn) btn.disabled = false;
        toast("فشل الاتصال — جاري الحفظ بالطريقة التقليدية", "err");
        f.dataset.done = "1";
        f.submit();
      });
    });
  });

  /* ---------- شريط الحفظ السفلي (تغييرات غير محفوظة) ---------- */
  window.xgMarkDirty = function () { document.body.classList.add("save-visible"); };
  window.xgMarkClean = function () { document.body.classList.remove("save-visible"); };
  document.querySelectorAll("form.guard").forEach(function (f) {
    var dirty = false;
    f.addEventListener("input", function () {
      if (!dirty) { dirty = true; window.xgMarkDirty(); }
    }, true);
    f.addEventListener("submit", function () { dirty = false; window.xgMarkClean(); });
    window.addEventListener("beforeunload", function (e) {
      if (dirty) { e.preventDefault(); e.returnValue = ""; }
    });
  });
  document.querySelectorAll("[data-reset-form]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var form = document.getElementById(btn.dataset.resetForm);
      if (form) form.reset();
      window.xgMarkClean();
      window.dispatchEvent(new Event("xg-reset"));
      toast("تم إلغاء التغييرات غير المحفوظة", "ok");
    });
  });

  /* ---------- بيانات السيرفر المشتركة ---------- */
  window.XG = { roles: [], channels: [], categories: [] };
  var dataEl = document.getElementById("xg-data");
  if (dataEl) { try { window.XG = JSON.parse(dataEl.textContent); } catch (e) {} }

  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  window.xgEsc = esc;

  function optList(list, sel, ph) {
    var html = (ph ? '<option value="">' + ph + "</option>" : "");
    (list || []).forEach(function (o) {
      html += '<option value="' + esc(o.id) + '"' + (String(o.id) === String(sel) ? " selected" : "") + ">" +
        esc(o.name || o.label) + "</option>";
    });
    return html;
  }
  window.xgOptList = optList;

  /* ---------- محرر قوائم JSON (تذاكر/رتب/ألوان/أوامر) ---------- */
  window.XGEditor = function (cfg) {
    var wrap = document.getElementById(cfg.container);
    var addBtn = document.getElementById(cfg.addBtn);
    var hidden = document.querySelector('input[name="' + cfg.hidden + '"]');
    if (!wrap || !hidden) return;
    var rows = [];

    function fieldHTML(f, val) {
      if (f.type === "select") {
        return '<div class="field-block"><label class="field-label">' + esc(f.label) + '</label><select data-fk="' + f.key + '">' +
          optList(f.options, val, f.placeholder || "— اختر —") + "</select></div>";
      }
      if (f.type === "multiselect") {
        var sel = Array.isArray(val) ? val : [];
        return '<div class="field-block"><label class="field-label">' + esc(f.label) + '</label><select data-fk="' + f.key + '" multiple size="4">' +
          (f.options || []).map(function (o) {
            return '<option value="' + esc(o.id) + '"' + (sel.indexOf(String(o.id)) !== -1 ? " selected" : "") + ">" + esc(o.name) + "</option>";
          }).join("") + "</select></div>";
      }
      if (f.type === "textarea") {
        return '<div class="field-block" style="grid-column:1/-1"><label class="field-label">' + esc(f.label) + '</label><textarea data-fk="' + f.key + '" rows="2">' + esc(val) + "</textarea></div>";
      }
      if (f.type === "switch") {
        return '<div class="field-block" style="display:flex;align-items:center;gap:10px"><label class="switch"><input type="checkbox" data-fk="' + f.key + '"' + (val === "on" ? " checked" : "") + '><span class="slider"></span></label><span style="font-size:12.5px;font-weight:700">' + esc(f.label) + "</span></div>";
      }
      if (f.type === "color") {
        return '<div class="field-block"><label class="field-label">' + esc(f.label) + '</label><div class="color-wrap"><input type="color" data-fk="' + f.key + '-picker" value="' + esc(val || "#5865f2") + '"><input type="text" data-fk="' + f.key + '" value="' + esc(val) + '" dir="ltr"></div></div>';
      }
      return '<div class="field-block"><label class="field-label">' + esc(f.label) + '</label><input type="text" data-fk="' + f.key + '" value="' + esc(val) + '"' + (f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : "") + '></div>';
    }

    function render() {
      if (!rows.length) {
        wrap.innerHTML = '<div class="editor-empty">' + esc(cfg.emptyText || "لا توجد عناصر بعد — اضغط زر الإضافة") + "</div>";
      } else {
        wrap.innerHTML = rows.map(function (r, i) {
          return '<div class="editor-row"><button type="button" class="er-remove" data-i="' + i + '" title="حذف">✕</button>' +
            '<div class="er-grid">' + cfg.fields.map(function (f) { return fieldHTML(f, r[f.key]); }).join("") + "</div></div>";
        }).join("");
      }
      wrap.querySelectorAll(".er-remove").forEach(function (b) {
        b.addEventListener("click", function () {
          rows.splice(parseInt(b.dataset.i, 10), 1);
          render(); sync();
        });
      });
      wrap.querySelectorAll("[data-fk$=-picker]").forEach(function (p) {
        p.addEventListener("input", function () {
          var target = p.parentElement.querySelector('[data-fk="' + p.dataset.fk.replace("-picker", "") + '"]');
          if (target) target.value = p.value;
        });
      });
      wrap.querySelectorAll("[data-fk]").forEach(function (el) {
        var fk = el.dataset.fk, fld = null;
        for (var j = 0; j < cfg.fields.length; j++) { if (cfg.fields[j].key === fk) { fld = cfg.fields[j]; break; } }
        if (fld && fld.type === "select" && fld.fills) {
          el.addEventListener("change", function () {
            var rowEl = el.closest(".editor-row");
            var target = rowEl ? rowEl.querySelector('[data-fk="' + fld.fills + '"]') : null;
            if (target && el.selectedOptions.length && el.selectedOptions[0].value) {
              target.value = el.selectedOptions[0].textContent;
              sync();
            }
          });
        }
        el.addEventListener("change", sync);
        el.addEventListener("input", sync);
      });
    }

    function sync() {
      wrap.querySelectorAll(".editor-row").forEach(function (rowEl, i) {
        if (!rows[i]) return;
        cfg.fields.forEach(function (f) {
          var el = rowEl.querySelector('[data-fk="' + f.key + '"]');
          if (!el) return;
          if (f.type === "multiselect") rows[i][f.key] = Array.from(el.selectedOptions).map(function (o) { return o.value; });
          else if (f.type === "switch") rows[i][f.key] = el.checked ? "on" : "off";
          else rows[i][f.key] = el.value;
        });
      });
      hidden.value = JSON.stringify(rows);
      if (cfg.onChange) cfg.onChange(rows);
    }

    if (addBtn) addBtn.addEventListener("click", function () {
      if (rows.length >= (cfg.max || 25)) { toast("الحد الأقصى " + (cfg.max || 25) + " عنصر", "err"); return; }
      var blank = {};
      cfg.fields.forEach(function (f) { blank[f.key] = f.default != null ? f.default : (f.type === "multiselect" ? [] : ""); });
      rows.push(blank);
      render(); sync();
    });

    try { rows = JSON.parse(hidden.value || "[]") || []; } catch (e) { rows = []; }
    if (!Array.isArray(rows)) rows = [];
    render();
    hidden.value = JSON.stringify(rows);
    return { sync: sync, rows: function () { return rows; } };
  };

  /* ---------- ربط منتقيات الألوان ---------- */
  document.querySelectorAll(".color-wrap input[type=color]").forEach(function (picker) {
    picker.addEventListener("input", function () {
      var txt = picker.parentElement.querySelector('input[type=text]');
      if (txt) txt.value = picker.value;
      window.xgMarkDirty && window.xgMarkDirty();
    });
  });
  document.querySelectorAll(".color-wrap input[type=text]").forEach(function (txt) {
    txt.addEventListener("input", function () {
      if (/^#[0-9a-fA-F]{6}$/.test(txt.value)) {
        var picker = txt.parentElement.querySelector('input[type=color]');
        if (picker) picker.value = txt.value;
      }
    });
  });

  /* ---------- معاينة Embed المباشرة ---------- */
  window.xgBindEmbedPreview = function (ids) {
    var ep = {
      title: document.getElementById(ids.title || "ep-title"),
      desc: document.getElementById(ids.desc || "ep-desc"),
      colorPicker: document.getElementById(ids.colorPicker || "ep-colorpicker"),
      colorText: document.getElementById(ids.colorText || "ep-color"),
      image: document.getElementById(ids.image || "ep-image"),
      footer: document.getElementById(ids.footer || "ep-footer"),
    };
    var pv = {
      t: document.getElementById("pv-title"), d: document.getElementById("pv-desc"),
      e: document.getElementById("pv-embed"), i: document.getElementById("pv-image"),
      f: document.getElementById("pv-footer"),
    };
    function upd() {
      if (!ep.title || !pv.t) return;
      pv.t.textContent = ep.title.value || "";
      pv.t.style.display = ep.title.value ? "" : "none";
      pv.d.textContent = ep.desc.value || "";
      pv.d.style.display = ep.desc.value ? "" : "none";
      pv.i.style.display = /^https?:\/\//.test(ep.image.value) ? "" : "none";
      pv.i.src = ep.image.value;
      pv.f.textContent = ep.footer.value || "";
      pv.f.style.display = ep.footer.value ? "" : "none";
      var hex = ep.colorText ? ep.colorText.value : "#5865f2";
      pv.e.style.borderInlineStartColor = /^#[0-9a-fA-F]{6}$/.test(hex) ? hex : "#5865f2";
    }
    if (!ep.title || !pv.t) return;
    [ep.title, ep.desc, ep.image, ep.footer].forEach(function (el) {
      if (el) { el.addEventListener("input", upd); el.addEventListener("change", function () { window.xgMarkDirty(); }); }
    });
    if (ep.colorPicker) ep.colorPicker.addEventListener("input", function () { ep.colorText.value = ep.colorPicker.value; upd(); window.xgMarkDirty(); });
    if (ep.colorText) ep.colorText.addEventListener("input", function () {
      if (/^#[0-9a-fA-F]{6}$/.test(ep.colorText.value)) ep.colorPicker.value = ep.colorText.value;
      upd();
    });
    upd();
  };

  /* ---------- معاينة صورة الترحيب الحية (مولدة من السيرفر بنفس محرك PIL) ---------- */
  window.xgBindWelcomePreview = function (gid) {
    var tplSel = document.getElementById("img_template");
    var textIn = document.getElementById("img_text");
    var showAva = document.getElementById("show_avatar");
    var showCnt = document.getElementById("show_count");
    var img = document.getElementById("welcomePreviewImg");
    if (!img) return;
    function upd() {
      var q = new URLSearchParams();
      q.set("template", tplSel ? tplSel.value : "aurora");
      if (textIn) q.set("text", textIn.value || "Welcome to {server}");
      q.set("t", Date.now());
      img.src = "/guild/" + gid + "/welcome-preview?" + q.toString();
    }
    [tplSel, textIn, showAva, showCnt].forEach(function (el) {
      if (el) el.addEventListener("change", upd);
    });
    if (textIn) textIn.addEventListener("input", upd);
    window.addEventListener("xg-reset", upd);
    upd();
  };

  /* ---------- معاينة نص رسالة الترحيب ---------- */
  window.xgBindWelcomeText = function () {
    var src = document.getElementById("welcome_msg");
    var out = document.getElementById("pv-welcome-text");
    if (!src || !out) return;
    function upd() {
      out.textContent = (src.value || "")
        .replace(/\{user\}/g, "@NewMember")
        .replace(/\{server\}/g, document.getElementById("xg-server-name") ? document.getElementById("xg-server-name").textContent : "السيرفر")
        .replace(/\{memberCount\}/g, document.getElementById("xg-member-count") ? document.getElementById("xg-member-count").textContent : "100");
    }
    src.addEventListener("input", upd);
    window.addEventListener("xg-reset", upd);
    upd();
  };
})();
