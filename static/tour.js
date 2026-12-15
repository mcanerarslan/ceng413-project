// Driver.js 1.14.0 (MIT). Each page resumes only the requested step in this tab.
(() => {
  const key = "ceng413_tour_next";
  const current = document.querySelector(".board-header") ? "board" :
    new URLSearchParams(location.search).get("page") || "projects";
  const board = current === "board" ? location.pathname :
    document.querySelector(".btn-board-top")?.pathname;

  function start(index, boardPath) {
    const tr = localStorage.getItem("ceng413_lang") === "tr";
    const lang = (en, turkish) => tr ? turkish : en;
    const steps = [];
    function add(page, selector, label, describe, focus = ".row-between") {
      steps.push({ page, selector, label, describe, focus, popover: { title: label } });
    }
    const text = node => shorten(node?.textContent || "");
    const count = (n, noun) => n + " " + noun + (Number(n) === 1 ? "" : "s");
    function shorten(raw) {
      const value = raw.trim().replace(/\s+/g, " ");
      return value.length > 64 ? value.slice(0, 63) + "…" : value;
    }

    add("projects", ".project-card", lang("Projects", "Projeler"), card => {
      const name = text(card.querySelector("h2"));
      const [epics, reqs, tests, sprints] = card.querySelectorAll(".shortcuts .section-count");
      return lang(
        `“${name}” brings together ${count(text(epics), "epic")}, ${count(text(reqs), "requirement")}, ${count(text(tests), "test case")} and ${count(text(sprints), "sprint")}.`,
        `“${name}” projesinde ${text(epics)} epic, ${text(reqs)} gereksinim, ${text(tests)} test senaryosu ve ${text(sprints)} sprint var.`);
    });
    add("epics", "div.epic", lang("Epics", "Epic’ler"), card => {
      const name = text(card.querySelector("strong"));
      const n = text(card.querySelector(".section-count"));
      const priority = text(card.querySelector(".badge"));
      return lang(
        `${name} groups ${count(n, "requirement")}. The number shows work order and the purple badge shows priority (${priority}).`,
        `${name} altında ${n} gereksinim var. Numara iş sırasını, mor rozet önceliği (${priority}) gösterir.`);
    });
    add("requirements", ".req", lang("Requirements", "Gereksinimler"), card => {
      const { code, criterion } = card.dataset;
      const example = shorten(criterion.replace(/^[-•]\s*/, ""));
      const n = text(card.querySelector(".section-count"));
      const status = text(card.querySelector(".row-between .badge:last-child"));
      return lang(
        `${code} · ${count(n, "linked test")} · ${status}. ` + (example ? `Acceptance criterion — ${example}` : "No acceptance criteria yet."),
        `${code} · ${n} bağlı test · ${status}. ` + (example ? `Kabul kriteri — ${example}` : "Henüz kabul kriteri eklenmedi."));
    });
    add("tests", ".tc-box", lang("Test Cases", "Test senaryoları"), card => {
      const code = card.dataset.code;
      const rows = card.querySelectorAll(".step-row");
      if (!rows.length) return lang(`${code} has no steps yet.`, `${code} için henüz adım eklenmedi.`);
      const action = shorten(rows[0].dataset.action);
      return lang(
        `${code} has ${count(rows.length, "step")}. First action — ${action}. Compare the actual outcome with the expected result.`,
        `${code} için ${rows.length} adım var. İlk işlem — ${action}. Gerçekleşen sonucu beklenenle karşılaştırırız.`);
    });
    add("sprints", ".sprint-box", lang("Sprints", "Sprintler"), card => {
      const name = text(card.querySelector("strong"));
      const { total, verified, rate } = card.querySelector(".kpi-strip").dataset;
      return lang(
        `“${name}” covers ${count(total, "requirement")}. All linked tests have passed for ${verified} of them, giving a verification rate of ${rate}%.`,
        `“${name}” kapsamında ${total} gereksinim var. Bunların ${verified} tanesi tüm testleri geçti. Doğrulama oranı %${rate}.`);
    });
    add("runs", 'section[id^="tc-"]', lang("Test Runs", "Test çalıştırmaları"), card => {
      const name = card.dataset.code;
      const run = card.querySelector(".run-box");
      if (!run) return lang(`${name} has no runs yet. Run Test starts the first one.`,
        `${name} henüz çalıştırılmadı. Testi Çalıştır ile ilk kayıt açılır.`);
      const status = text(run.querySelector("summary .badge"));
      return lang(
        `${name} · Latest result — ${status}. Only the latest run counts. One failed step is enough to fail the test.`,
        `${name} · Son sonuç — ${status}. Yalnızca son çalıştırma dikkate alınır. Tek bir başarısız adım testi başarısız yapar.`);
    }, ".run-box[open] > summary");
    if (boardPath) {
      add("board", ".kpi-grid", lang("Live Board", "Canlı pano"), grid => {
        const [, verified, failed, waiting] = Array.from(grid.querySelectorAll(".kpi-value"), text);
        return lang(
          `${verified} verified, ${failed} failed and ${waiting} waiting for tests. Marking a step updates these totals.`,
          `${verified} gereksinim doğrulandı, ${failed} gereksinim başarısız, ${waiting} gereksinim test bekliyor. Adımlar işaretlendikçe sayılar güncellenir.`);
      });
    }
    add("projects", "#tour-probes", lang("System Services", "Sistem servisleri"), card => {
      const latency = text(card.querySelector('[href="/readyz"] .rail-pill')).replace("↗", "").trim();
      return lang(
        `/healthz checks the app and /readyz checks database access (${latency} at page load). GitHub CI opens automated checks, VibeHub the deployment and Repository the source code.`,
        `/healthz uygulamayı, /readyz veritabanı erişimini kontrol eder. Sayfa açılırken sorgu ${latency} sürdü. GitHub CI otomatik kontrolleri, VibeHub yayını, Repository kaynak kodu açar.`);
    });
    add("projects", "#tour-runtime", lang("Runtime & Security", "Çalışma ortamı ve güvenlik"), card => {
      const [db, uid, auth, python] = Array.from(card.querySelectorAll(".rail-pill"), text);
      return lang(
        `The app uses ${db} and Python ${python}. Container shows the process identity (${uid}). Auth Guard shows the sign-in mode (${auth}).`,
        `Uygulama ${db} ve Python ${python} kullanıyor. Container çalışan sürecin kullanıcı bilgisini (${uid}), Auth Guard giriş modunu (${auth}) gösterir.`);
    });

    function go(i) {
      const step = steps[i];
      if (!step) return;
      if (step.page !== current) {
        const path = step.page === "board" ? boardPath : "/?page=" + step.page;
        sessionStorage.setItem(key, JSON.stringify({ index: i, boardPath, path }));
        if (tour.isActive()) tour.destroy();
        location.assign(path);
        return;
      }
      const card = document.querySelector(step.selector);
      const message = card ? step.describe(card) : lang(
        "No records to show in this section yet.", "Bu bölümde henüz gösterilecek kayıt yok.");
      // Driver renders HTML. Keep all record values as plain text.
      const plain = document.createElement("span");
      plain.textContent = message;
      step.popover.description = plain.innerHTML;
      let target = card || document.querySelector('.workflow [aria-current="page"], .board-header');
      if (card && card.offsetHeight > innerHeight - 420) {
        target = card.querySelector(step.focus) || card.querySelector(".row-between") || card;
      }
      target.scrollIntoView({ block: "center", behavior: "instant" });
      // Keep the spotlight below sticky navigation and above the explanation.
      if (!target.closest(".workflow, .side-rail") || (innerWidth <= 1180 && target.closest(".side-rail"))) {
        const top = (document.querySelector(".workflow")?.offsetHeight || 0) + 20;
        window.scrollBy({ top: target.getBoundingClientRect().top - top, behavior: "instant" });
      }
      step.element = target;
      tour.drive(i);
    }

    const tour = window.driver.js.driver({
      steps, animate: false, disableActiveInteraction: true, showProgress: true,
      overlayColor: "#020617", overlayOpacity: 0.72, stagePadding: 6, stageRadius: 10,
      popoverClass: "workspace-tour", progressText: "{{current}} / {{total}}",
      prevBtnText: tr ? "Geri" : "Back", nextBtnText: tr ? "İleri" : "Next",
      doneBtnText: tr ? "Bitir" : "Finish",
      onPopoverRender({ wrapper }) {
        const menu = document.createElement("select");
        menu.className = "tour-chapter";
        menu.setAttribute("aria-label", tr ? "Bölüme git" : "Jump to section");
        steps.forEach(({ label }, i) => menu.add(new Option(label, i)));
        menu.selectedIndex = tour.getActiveIndex();
        menu.addEventListener("change", () => go(Number(menu.value)));
        menu.addEventListener("keydown", event => {
          if (event.key.startsWith("Arrow")) event.stopPropagation();
        });
        wrapper.prepend(menu);
      },
      onNextClick: () => go(tour.getActiveIndex() + 1),
      onPrevClick: () => go(tour.getActiveIndex() - 1),
      onDoneClick: () => tour.destroy()
    });
    go(index);
  }

  document.getElementById("fab-tour").addEventListener("click", () => {
    document.getElementById("ceng413-fab").classList.remove("open");
    start(0, board);
  });
  const pending = JSON.parse(sessionStorage.getItem(key));
  sessionStorage.removeItem(key);
  if (pending?.path === location.pathname + location.search &&
      (!pending.boardPath || /^\/sprints\/\d+\/board$/.test(pending.boardPath))) {
    start(pending.index, pending.boardPath);
  }
})();
