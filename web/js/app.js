// 밥결 보호자 웹. Figma "헤이즐넛버전" 페이지의 "밥결 · MVP 화면 (헤이즐넛)" + 06-screens 명세.
// 1024px 이상이면 PC 배치(사이드바), 아니면 폰 배치(탭 바). 화면 코드는 같고 CSS로 나눈다.
// 주소: #/login, #/signup, #/home, #/feedings, #/settings, #/storage, #/account
(() => {
  const app = document.getElementById("app");
  const tabbar = document.getElementById("tabbar");
  const sidebar = document.getElementById("sidebar");
  const sheetRoot = document.getElementById("sheet-root");
  const toastRoot = document.getElementById("toast-root");
  const POLL_MS = 5000;
  const KEY = { name: "bapgyeol_name", email: "bapgyeol_email", pet: "bapgyeol_pet" };

  const state = { timer: null, flash: "", expired: false, notis: [], feedDate: null };

  // ---------- 도우미 ----------
  const $ = (s, r = app) => r.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
    set: (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} },
  };
  const KST = { timeZone: "Asia/Seoul" };
  const dayKey = (d) => d.toLocaleDateString("sv-SE", KST); // YYYY-MM-DD (한국 날짜)
  const todayKey = () => dayKey(new Date());
  const fromKey = (k) => new Date(`${k}T12:00:00+09:00`);
  const addDays = (k, n) => dayKey(new Date(fromKey(k).getTime() + n * 86400000));
  const fmtTime = (iso) => iso ? new Date(iso).toLocaleTimeString("ko-KR", { ...KST, hour: "numeric", minute: "2-digit" }) : "–";
  const fmtMD = (k) => fromKey(k).toLocaleDateString("ko-KR", { ...KST, month: "long", day: "numeric" });
  const minsAgo = (iso) => Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
  const g = (v) => (v === null || v === undefined ? "–" : `${Number(v).toLocaleString()}g`);
  const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
  const weekday = (k) => WEEK[fromKey(k).getUTCDay()];

  const TRIGGER = { sit: "앉기", schedule: "예약" };
  const REJECT = { // 06-screens 4-3
    TOO_SOON: "간격이 안 지남", DAILY_LIMIT: "하루 최대에 도달", EATING: "식사 중",
    NO_FOOD: "사료 없음", DEVICE_ERROR: "기기 오류", NOT_CONFIGURED: "설정 전",
  };
  const FIELD_OF = { EMAIL_EXISTS: "email", PASSWORD_INCORRECT: "current_password", DEVICE_CODE_INVALID: "device_code", DEVICE_ALREADY_LINKED: "device_code" };

  function stopPoll() { clearInterval(state.timer); state.timer = null; }

  // 반려견 이름. 받침이 있으면 "이"를 붙인다 (콩 → 콩이). 이름을 모르면 빈 글자. 서버 common/korean.py와 같다
  function pet(suffix) {
    const n = store.get(KEY.pet);
    if (!n) return "";
    const c = n.charCodeAt(n.length - 1);
    return esc(c >= 0xac00 && c <= 0xd7a3 && (c - 0xac00) % 28 ? `${n}이` : n) + suffix;
  }

  // 로고는 밝은 화면·어두운 화면용 두 장을 두고 CSS가 하나만 보여 준다
  const BRAND = '<div class="brand"><img class="logo-light" src="/img/logo.png" alt=""><img class="logo-dark" src="/img/logo-dark.png" alt="">밥결</div>';
  // 밝은 화면에서는 달, 어두운 화면에서는 해를 보여 준다
  const THEME_BTN = `<button type="button" class="icon-btn theme-btn" data-theme-btn aria-label="어두운 화면" aria-pressed="false">
    <span class="to-dark">${Icon.moon}</span><span class="to-light">${Icon.sun}</span></button>`;
  const topbar = (extra = "") => `<div class="topbar only-phone">${BRAND}<div class="tools">${THEME_BTN}${extra}</div></div>`;
  const pageHead = (title) => `<div class="page-head"><h1 class="title">${title}</h1><div class="only-pc">${THEME_BTN}</div></div>`;
  function markTheme() {
    document.querySelectorAll("[data-theme-btn]").forEach((b) => b.setAttribute("aria-pressed", String(Theme.current() === "dark")));
  }
  document.addEventListener("click", (ev) => {
    if (!ev.target.closest("[data-theme-btn]")) return;
    Theme.toggle();
    markTheme();
  });
  const fmtDayHead = (k) => `${fmtMD(k)} ${weekday(k)}요일`;
  const num = (text, cls = "") => `<dd class="num ${cls}">${text}</dd>`;

  // ---------- 공통 에러 ----------
  // 서버(Pi)에 닿지 않으면 5초마다 다시 시도하고, 닿으면 보던 화면으로 돌아간다
  function showServerOff() {
    stopPoll();
    sheetRoot.innerHTML = "";
    tabbar.hidden = sidebar.hidden = true;
    document.body.classList.remove("authed");
    app.innerHTML = `${BRAND}<div class="off"><span class="off-ic">${Icon.power}</span>
      <h1>급식기가 꺼져 있어요</h1>
      <p>켜지면 자동으로 다시 연결해요.</p>
      <button type="button" id="retry">지금 다시 연결하기</button></div>`;
    $("#retry").onclick = route;
    state.timer = setInterval(async () => { if (await Api.ping() && $(".off")) route(); }, POLL_MS);
  }

  function onError(e) {
    if (e.code === "OFFLINE") { showServerOff(); return true; }
    if (e.status === 401 && Api.token()) { // 로그인 만료
      Api.setToken(null);
      state.expired = true;
      location.hash = "#/login";
      return true;
    }
    return false;
  }

  function errHtml(msg) { return msg ? `${Icon.xcircle}${esc(msg)}` : ""; }

  function showFormError(form, e) {
    const f = FIELD_OF[e.code];
    const el = f && form.querySelector(`.err[data-for="${f}"]`);
    if (el && !el.closest("[hidden]")) el.innerHTML = errHtml(e.message);
    else form.querySelector(".err[data-for=form]").innerHTML = errHtml(e.message);
    for (const x of e.fields || []) {
      const p = form.querySelector(`.err[data-for="${x.field}"]`);
      if (p) p.innerHTML = errHtml(x.reason);
    }
  }
  const clearErrors = (form) => form.querySelectorAll(".err").forEach((p) => (p.innerHTML = ""));

  function toast(kind, text, ms = 3000) {
    const icon = kind === "bad" ? Icon.xcircle : kind === "busy" ? Icon.loader : Icon.check;
    toastRoot.innerHTML = `<div class="toast ${kind === "busy" ? "spin" : ""}">${icon}<span>${esc(text)}</span></div>`;
    clearTimeout(toast.t);
    toast.t = setTimeout(() => (toastRoot.innerHTML = ""), ms);
  }

  // kind "pop": PC에서는 종 버튼 아래 팝오버로 뜬다 (바깥을 누르면 닫힘). 폰에서는 시트
  function openSheet(title, bodyHtml, onReady, kind = "") {
    sheetRoot.innerHTML = `<div class="scrim ${kind}"><div class="sheet" role="dialog" aria-label="${esc(title)}">
      <div class="sheet-head"><h2>${esc(title)}</h2><button class="icon-btn" aria-label="닫기">${Icon.x}</button></div>
      <div class="sheet-body">${bodyHtml}</div></div></div>`;
    const scrim = $(".scrim", sheetRoot);
    const close = () => (sheetRoot.innerHTML = "");
    $(".icon-btn", sheetRoot).onclick = close;
    scrim.onclick = (ev) => { if (ev.target === scrim) close(); };
    if (onReady) onReady($(".sheet-body", sheetRoot), close);
    return close;
  }

  // ---------- 가입·로그인 ----------
  // 기기 코드는 직접 입력한다(QR 자동 입력은 MVP 이후). 가입이 끝나면 바로 로그인하고 급식 설정으로 간다
  const SIGNUP_ERR = { // Figma 문구
    EMAIL_EXISTS: "이미 가입한 이메일이에요", DEVICE_CODE_INVALID: "기기 코드를 다시 확인해 주세요",
    DEVICE_ALREADY_LINKED: "이미 다른 계정에 연결된 급식기예요", PASSWORD_INCORRECT: "현재 비밀번호가 맞지 않아요",
  };

  const field = (name, label, attrs) => `<label class="field"><span>${label}</span><input name="${name}" ${attrs}><p class="err" data-for="${name}"></p></label>`;
  // 비밀번호 칸. 눈 버튼으로 입력한 글자를 볼 수 있다. rules면 조건을 채울 때마다 표시한다 (서버 new_password와 같은 규칙)
  const PW_RULES = [["8자 이상", /.{8,}/], ["영어", /[A-Za-z]/], ["숫자", /[0-9]/], ["특수문자", /[!-/:-@[-`{-~]/]];
  const pwOk = (v) => PW_RULES.every(([, re]) => re.test(v));
  const PW_MSG = "아래 조건을 모두 채워 주세요";
  const pwField = (name, label, auto, rules = false) => `<div class="field"><label for="f-${name}">${label}</label>
    <div class="pw"><input id="f-${name}" name="${name}" type="password" autocomplete="${auto}" ${rules ? `data-rules aria-describedby="r-${name}"` : ""}>
      <button type="button" data-eye aria-label="비밀번호 보기" aria-pressed="false">${Icon.eye}</button></div>
    <p class="err" data-for="${name}"></p>
    ${rules ? `<ul class="pw-rules" id="r-${name}">${PW_RULES.map(([t]) => `<li>${Icon.tick}${t}</li>`).join("")}</ul>` : ""}</div>`;
  const drawRules = (input) => input.closest(".field").querySelectorAll(".pw-rules li").forEach((li, i) => li.classList.toggle("on", PW_RULES[i][1].test(input.value)));
  app.addEventListener("input", (ev) => { if (ev.target.matches("[data-rules]")) drawRules(ev.target); });
  app.addEventListener("reset", (ev) => setTimeout(() => ev.target.querySelectorAll("[data-rules]").forEach(drawRules)));
  app.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-eye]");
    if (!b) return;
    const input = b.previousElementSibling, show = input.type === "password";
    input.type = show ? "text" : "password";
    b.innerHTML = show ? Icon.eyeoff : Icon.eye;
    b.setAttribute("aria-pressed", String(show));
  });

  const niceError = (e) => (SIGNUP_ERR[e.code] ? { code: e.code, message: SIGNUP_ERR[e.code], fields: e.fields } : e);

  async function login(email, password) {
    const data = await Api.login({ email, password });
    Api.setToken(data.token);
    store.set(KEY.name, data.user.name);
    store.set(KEY.pet, data.user.pet_name);
    store.set(KEY.email, email);
  }

  function authView(mode) {
    const isLogin = mode === "login";
    const notice = isLogin && state.expired ? `<p class="notice">${Icon.lock}다시 로그인해 주세요</p>`
      : state.flash ? `<p class="notice">${Icon.check}${esc(state.flash)}</p>` : "";
    app.innerHTML = `
      <section class="auth">
        <div class="auth-panel">${BRAND}
          <div class="auth-copy">
            <h1>${isLogin ? "오늘 밥은<br>얼마나 먹었을까요?" : "밥 먹는 시간,<br>밥결이 함께 챙겨요"}</h1>
            <p>${isLogin ? "로그인하고 급식 기록을 확인하세요." : "급식기의 기기 코드를 직접 입력하면<br>내 급식기와 연결돼요."}</p>
          </div>
        </div>
        <form class="auth-form" novalidate>
          <h2>${isLogin ? "로그인" : "가입하기"}</h2>
          ${notice}
          ${field("email", "이메일", 'type="email" autocomplete="email" placeholder="name@example.com"')}
          ${pwField("password", "비밀번호", isLogin ? "current-password" : "new-password", !isLogin)}
          ${isLogin ? "" : field("name", "보호자 이름", 'autocomplete="name" maxlength="50" placeholder="보호자 이름"')
            + field("pet_name", "반려견 이름", 'autocomplete="off" maxlength="20" placeholder="예: 초코"')
            + field("device_code", "기기 코드", 'placeholder="급식기의 기기 코드" autocapitalize="characters" autocomplete="off"')}
          <p class="err form-err" data-for="form" role="alert"></p>
          <button class="btn" type="submit">${isLogin ? "로그인" : "가입하기"}</button>
          <p class="auth-switch">${isLogin ? '계정이 없나요? <a class="link" href="#/signup">가입하기</a>'
            : '이미 계정이 있나요? <a class="link" href="#/login">로그인</a>'}</p>
        </form>
      </section>`;
    state.flash = "";

    const form = $("form");
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      clearErrors(form);
      const body = Object.fromEntries(new FormData(form).entries());
      if (!isLogin && !pwOk(body.password || "")) {
        $(".err[data-for=password]", form).innerHTML = errHtml(PW_MSG);
        $("[name=password]", form).focus();
        return;
      }
      const btn = $("button[type=submit]", form);
      btn.disabled = true;
      try {
        if (!isLogin) {
          await Api.signup(body);
          state.expired = false;
          // 가입은 됐는데 로그인만 실패하면 로그인 화면에서 다시 하게 한다
          try { await login(body.email, body.password); } catch {
            state.flash = "가입이 끝났어요. 로그인해 주세요";
            location.hash = "#/login";
            return;
          }
          location.hash = "#/settings";
          toast("ok", "가입했어요. 급식 설정부터 해 주세요.", 4000);
          return;
        }
        await login(body.email, body.password);
        state.expired = false;
        // 설정 전이면 급식 설정부터
        let s = null;
        try { s = await Api.getSettings(); } catch {}
        location.hash = s ? "#/home" : "#/settings";
      } catch (e) {
        if (!onError(e)) showFormError(form, niceError(e));
      } finally {
        btn.disabled = false;
      }
    };
  }

  // ---------- 홈 ----------
  function statusRow(s) {
    let ic = "ok", icon = Icon.check, title = "급식기는 대기 중이에요", sub = "";
    if (!s.online) {
      ic = "warn"; icon = Icon.wifioff; title = "연결할 수 없어요"; sub = "급식기 전원과 와이파이를 확인해 주세요.";
    } else if (s.state === "error") {
      ic = "bad";
      if (s.error_code === "BOWL_POSITION_ERROR") { icon = Icon.soup; title = "그릇 위치를 확인해 주세요"; }
      else if (s.error_code === "CAMERA_ERROR") { icon = Icon.cameraoff; title = "카메라 오류"; }
      else { icon = Icon.xcircle; title = "사료가 나오지 않았어요"; sub = "사료가 나오지 않아 급식을 멈췄어요. 사료통을 확인해 주세요."; }
    } else if (s.state && s.state !== "idle") {
      ic = "busy spin"; icon = Icon.loader;
      title = { dispensing: "사료를 주고 있어요", eating: `${pet("가 ")}지금 먹고 있어요`, retrieving: "남은 사료를 거두고 있어요" }[s.state] || "동작 중이에요";
    }
    const when = s.last_seen_at ? (minsAgo(s.last_seen_at) < 1 ? "방금 확인" : `${minsAgo(s.last_seen_at)}분 전 확인`) : "";
    return `<div class="status"><span class="${ic}">${icon}</span>
      <div><b class="h3">${title}</b>${sub ? `<p class="note">${sub}</p>` : ""}</div><span class="small">${when}</span></div>`;
  }

  // 원 하나에 하루 최대(바탕) > 준 양 > 먹은 양을 겹쳐 그린다.
  // 급식기 연결이 끊기면 오늘 값은 "–", "확인할 수 없어요"로 비운다
  function overview(sm, online) {
    const R = 176.7, C = 2 * Math.PI * R;
    const arc = (cls, v) => {
      const ratio = online && sm.daily_max_g ? Math.min(1, v / sm.daily_max_g) : 0;
      return ratio > 0 ? `<circle class="${cls}" cx="190" cy="190" r="${R}" stroke-dasharray="${C * ratio} ${C}"/>` : "";
    };
    const v = (x) => (online ? x : "–");
    return `<div class="overview">
      <div class="ring"><svg viewBox="0 0 380 380" aria-hidden="true"><circle class="max" cx="190" cy="190" r="${R}"/>
        ${arc("given", sm.total_dispensed_g)}${arc("eaten", sm.total_eaten_g)}</svg>
        <div class="ring-in"><span>오늘 먹은 양</span>
          ${online ? `<b>${Number(sm.total_eaten_g).toLocaleString()}<small>g</small></b>` : '<b>–</b><span class="warn">확인할 수 없어요</span>'}</div></div>
      <dl class="legend">
        <div><dt><i style="background:var(--tint-mid)"></i>준 양</dt>${num(v(g(sm.total_dispensed_g)))}</div>
        <div><dt><i style="background:var(--tint-soft)"></i>하루 최대</dt>${num(v(g(sm.daily_max_g)))}</div>
        <div><dt>식사</dt>${num(v(`${sm.meal_count}번`))}</div>
      </dl></div>`;
  }

  function lastMeal(items) {
    const f = items.find((x) => x.result === "done" && x.dispensed_g !== null);
    return `<section class="side-sec"><div class="between"><h2 class="h3">${pet("의 ")}마지막 식사</h2>${f ? '<span class="small">오늘</span>' : ""}</div>
      ${f ? `<dl class="rows"><div><dt>다 먹은 시각</dt>${num(fmtTime(f.eat_ended_at))}</div>
        <div><dt>먹은 양</dt>${f.eaten_g === null ? '<dd class="none">측정 안 됨</dd>' : num(g(f.eaten_g))}</div></dl>`
        : '<p class="note" style="margin-top:8px">오늘은 아직 식사 기록이 없어요.</p>'}</section>`;
  }

  // 홈에는 요약만 두고, 제목을 누르면 기기 환경 화면으로 간다
  function storageRow(st) {
    const title = `<h2 class="h2"><a href="#/storage">기기 환경${Icon.right}</a></h2>`;
    if (!st) return `<section class="storage"><div class="storage-title">${title}<p class="note">아직 측정값이 없어요.</p></div></section>`;
    const m = minsAgo(st.measured_at);
    const hot = st.warning === "HIGH_TEMP", wet = st.warning === "HIGH_HUMIDITY";
    const flag = hot || wet ? `<span class="flag">${Icon.alert}${hot ? "온도 높음" : "습도 높음"}</span>` : "";
    return `<section class="storage"><div class="storage-title"><div>${title}${flag}</div>
        <p class="note">${m > 5 ? `${m}분 전 값` : `${Math.max(m, 1)}분 전 측정`}</p></div>
      <dl><dt>온도</dt>${num(`${st.temperature_c}°C`, hot ? "warn" : "")}</dl>
      <dl><dt>습도</dt>${num(`${Math.round(st.humidity_pct)}%`, wet ? "warn" : "")}</dl>
      <dl><dt>남은 사료</dt>${num(g(st.remaining_g))}</dl></section>`;
  }

  // 알림 시각: 오늘이면 시각, 아니면 어제·날짜
  function fmtWhen(iso) {
    const k = dayKey(new Date(iso)), today = todayKey();
    return k === today ? fmtTime(iso) : k === addDays(today, -1) ? "어제" : fmtMD(k);
  }

  // 안 읽은 알림은 점과 굵은 글씨로 표시한다
  const notiLi = (n, when) => `<li class="${n.is_read ? "" : "unread"}"><button type="button" class="noti" data-id="${n.id}" data-read="${n.is_read}">
    <span class="noti-top ${n.is_read ? "" : "unread"}"><span class="t ${n.type === "DISPENSE_FAILED" ? "bad" : ""}">${esc(n.title)}</span><span class="small">${when}</span></span>
    <span class="m">${esc(n.message)}</span></button></li>`;

  // 대시보드 최근 알림 3개
  function recentNoti(items) {
    return `<section class="side-sec recent"><div class="between"><h2 class="h3">최근 알림</h2>
      ${items.length ? '<button type="button" class="text-btn" id="all-noti">모두 보기</button>' : ""}</div>
      ${items.length ? `<ul id="recent-noti">${items.slice(0, 3).map((n) => notiLi(n, fmtWhen(n.created_at))).join("")}</ul>`
        : '<p class="note" style="margin-top:8px">새 알림이 없어요. 식사를 마치면 알려드려요.</p>'}</section>`;
  }

  // 알림 읽음 처리. 실패해도 화면은 그대로 두고, 로그인 만료·연결 끊김만 처리한다
  async function markRead(id) {
    try { await Api.readNotification(id); } catch (e) { onError(e); return false; }
    const n = state.notis.find((x) => String(x.id) === String(id));
    if (n) n.is_read = true;
    return true;
  }

  const skel = (w, h, mt = 0) => `<div class="skel" style="width:${w};height:${h}px;margin-top:${mt}px"></div>`;
  const homeSkeleton = () => `<div class="home-grid"><div class="home-main">${skel("45%", 22, 20)}
    <div class="overview"><div class="skel ring" style="border-radius:50%"></div><div class="legend">${skel("100%", 28)}${skel("100%", 28, 28)}${skel("100%", 28, 28)}</div></div></div>
    <div class="home-side only-pc">${skel("40%", 22)}${skel("100%", 28, 24)}${skel("100%", 28, 24)}${skel("40%", 22, 60)}${skel("100%", 44, 24)}${skel("100%", 44, 24)}</div></div>`;

  function homeView() {
    const name = store.get(KEY.name);
    const bell = `<button type="button" class="icon-btn" data-bell aria-label="알림">${Icon.bell}<span class="badge" hidden></span></button>`;
    app.innerHTML = `
      ${topbar(bell)}
      <div class="home-head"><div><p class="note hello">안녕하세요, ${esc(name || "보호자")}님</p>
        <h1 class="title">오늘의 밥결<span class="demo-tag" data-demo hidden>시연 모드</span></h1></div><div class="tools only-pc">${THEME_BTN}${bell}</div></div>
      <div id="home-body">${homeSkeleton()}</div>`;
    app.querySelectorAll("[data-bell]").forEach((b) => (b.onclick = openNotifications));
    // 다른 기기에서 바꾼 이름도 맞춘다
    // 시연용 계정이면 "시연 모드"를 보여 준다 (서버 users.demo_mode, 2026-12-07)
    Api.account().then((x) => {
      store.set(KEY.pet, x.pet_name); store.set(KEY.name, x.name);
      app.querySelectorAll("[data-demo]").forEach((t) => (t.hidden = !x.demo));
    }).catch(() => {});
    refreshHome();
    state.timer = setInterval(refreshHome, POLL_MS);
  }

  async function refreshHome() {
    try {
      const today = todayKey();
      const [s, settings, sm, st, nt, fd] = await Promise.all([
        Api.status(), Api.getSettings(), Api.summary(today), Api.storage(), Api.notifications(), Api.feedings(today),
      ]);
      const body = $("#home-body");
      if (!body) return;
      state.notis = nt.items;
      const unread = nt.items.filter((n) => !n.is_read);
      app.querySelectorAll(".badge").forEach((b) => {
        b.textContent = unread.length;
        b.hidden = !unread.length || !s.online; // 연결이 끊기면 배지를 숨긴다
      });
      body.classList.toggle("offline", !s.online);
      const main = settings ? overview(sm, s.online)
        : `<div class="overview"><div class="ring"><svg viewBox="0 0 380 380" aria-hidden="true"><circle class="max" cx="190" cy="190" r="176.7"/></svg>
          <div class="ring-in"><span>오늘 먹은 양</span><b>–</b></div></div><div class="setup"><h2 class="h2">아직 설정이 되지 않았어요</h2>
          <p class="note">설정을 저장해야 급식을 시작할 수 있어요.</p><a class="btn" href="#/settings">설정하기</a></div></div>`;
      const html = `<div class="home-grid"><div class="home-main">${statusRow(s)}${main}</div>
        <div class="home-side">${lastMeal(fd.items)}${recentNoti(nt.items)}</div></div>${storageRow(st)}`;
      if (sheetRoot.querySelector("[data-noti]")) fillNotiSheet(sheetRoot.querySelector("[data-noti]"));
      if (body._html === html) return; // 바뀐 것이 없으면 다시 그리지 않는다
      body._html = html;
      body.innerHTML = html;
      const all = $("#all-noti");
      if (all) all.onclick = openNotifications;
      const recent = $("#recent-noti");
      if (recent) recent.onclick = async (ev) => {
        const li = ev.target.closest("[data-id]");
        if (!li) return;
        if (li.dataset.read === "true") { openNotifications(); return; }
        if (await markRead(li.dataset.id)) refreshHome();
      };
    } catch (e) { onError(e); }
  }

  function fillNotiSheet(el) {
    const items = state.notis;
    if (!items.length) {
      el.innerHTML = '<b class="h3">새 알림이 없어요</b><p class="note">식사를 마치면 여기에 알려드려요.</p>';
      return;
    }
    const today = todayKey(), yest = addDays(today, -1);
    const groups = [];
    for (const n of items) {
      const k = dayKey(new Date(n.created_at));
      const label = k === today ? "오늘" : k === yest ? "어제" : fmtMD(k);
      if (!groups.length || groups[groups.length - 1].label !== label) groups.push({ label, items: [] });
      groups[groups.length - 1].items.push(n);
    }
    el.innerHTML = groups.map((gr) => `<div class="noti-group"><p class="small">${gr.label}</p><ul>${gr.items.map((n) =>
      notiLi(n, fmtTime(n.created_at))).join("")}</ul></div>`).join("");
  }

  function openNotifications() {
    openSheet("알림", '<div data-noti></div>', (body) => {
      const el = body.querySelector("[data-noti]");
      fillNotiSheet(el);
      el.onclick = async (ev) => {
        const li = ev.target.closest("[data-id]");
        if (!li || li.dataset.read === "true") return;
        if (!(await markRead(li.dataset.id))) return;
        fillNotiSheet(el);
        refreshHome();
      };
    }, "pop");
  }

  // ---------- 급식 기록 ----------
  function stripHtml(sel) {
    const today = todayKey();
    // 고른 날이 들어가는 7일. 오늘을 넘지 않는다
    let end = addDays(sel, 3);
    if (end > today) end = today;
    const days = Array.from({ length: 7 }, (_, i) => addDays(end, i - 6));
    return `<div class="strip">${days.map((k) => `<button data-day="${k}" class="${k === sel ? "on" : ""} ${k === today ? "today" : ""}">
      <span>${weekday(k)}</span><b>${Number(k.slice(8))}</b></button>`).join("")}</div>`;
  }

  function mealItem(f) {
    let ic = "ok", icon = Icon.check, res = "정상";
    const how = [TRIGGER[f.trigger] || f.trigger];
    const gave = f.dispensed_g !== null && f.dispensed_g !== undefined;
    if (f.result === "rejected") { ic = "muted"; icon = Icon.ban; res = "거절됨"; how.push(REJECT[f.reject_reason] || f.reject_reason); }
    else if (f.result === "failed") { ic = "bad"; icon = Icon.alert; res = "배출 실패"; how.push("사료가 나오지 않았어요"); }
    else if (f.result === "in_progress") { ic = "busy"; icon = Icon.loader; res = "진행 중"; how.push(gave ? "지금 먹고 있어요" : "사료를 주고 있어요"); }
    const detail = f.result === "done" || f.result === "in_progress";
    const none = '<b class="none">측정 안 됨</b>';
    const time = (v) => (v ? fmtTime(v) : f.result === "done" ? "측정 안 됨" : "–");
    const left = f.left_g === null || f.left_g === undefined ? (f.result === "done" ? "측정 안 됨" : "–") : g(f.left_g);
    const amts = detail && gave ? `<span class="amt given"><span>준 양</span><b class="num">${g(f.dispensed_g)}</b></span>
      <span class="amt"><span>먹은 양</span>${f.eaten_g !== null ? `<b class="num">${g(f.eaten_g)}</b>` : f.result === "done" ? none : '<b class="num">–</b>'}</span>` : "";
    const inner = `<span class="${ic} meal-ic">${icon}</span><span class="txt"><span class="when"><b class="num">${fmtTime(f.requested_at)}</b><span class="${ic}">${res}</span></span>
      <span class="how">${esc(how.join(" · "))}</span></span>${amts}`;
    if (!detail) return `<li><div class="meal">${inner}</div></li>`;
    return `<li><button type="button" class="meal" aria-expanded="false">${inner}<span class="chev">${Icon.down}</span></button>
      <dl class="meal-more" hidden><div><dt>식사 시작</dt><dd>${time(f.eat_started_at)}</dd></div>
        <div><dt>식사 끝</dt><dd>${time(f.eat_ended_at)}</dd></div><div><dt>회수한 양</dt><dd>${left}</dd></div></dl></li>`;
  }

  function feedingsView() {
    const sel = state.feedDate || todayKey();
    state.feedDate = sel;
    app.innerHTML = `
      ${topbar(`<button type="button" class="icon-btn" id="cal" aria-label="날짜 선택">${Icon.calendar}</button>`)}
      ${pageHead("급식 기록")}
      <div class="only-phone">${stripHtml(sel)}</div>
      <div class="rec-grid">
        <section class="day"><h2 class="h2">${fmtDayHead(sel)}</h2>
          <div id="feed-body">${skel("100%", 64)}${skel("100%", 64, 20)}</div></section>
        <div class="rec-side"><div class="only-pc" id="cal-inline"></div><div id="feed-sum"></div></div>
      </div>`;
    app.querySelectorAll("[data-day]").forEach((b) => (b.onclick = () => { state.feedDate = b.dataset.day; feedingsView(); }));
    $("#cal").onclick = () => openCalendar(sel);
    // PC: 달력을 항상 보여 준다
    calendar($("#cal-inline"), sel, (k) => { state.feedDate = k; feedingsView(); });
    loadFeedings(sel);
  }

  async function loadFeedings(day) {
    try {
      const [sm, fd] = await Promise.all([Api.summary(day), Api.feedings(day)]);
      const body = $("#feed-body"), sum = $("#feed-sum");
      if (!body || state.feedDate !== day) return;
      if (!fd.items.length) {
        sum.innerHTML = "";
        body.innerHTML = '<div class="empty"><b class="h3">이 날은 급식 기록이 없어요</b><p class="note">다른 날짜를 골라 보세요.</p></div>';
        return;
      }
      const anyEaten = fd.items.some((f) => f.eaten_g !== null);
      sum.innerHTML = `<dl class="day-sum"><div><dt>식사</dt>${num(`${sm.meal_count}번`)}</div>
        <div><dt>먹은 양</dt>${num(anyEaten ? g(sm.total_eaten_g) : "–")}</div>
        <div><dt>준 양</dt>${num(g(sm.total_dispensed_g))}</div></dl>`;
      body.innerHTML = `<ul class="meals">${fd.items.map(mealItem).join("")}</ul>`;
      body.querySelectorAll("button.meal").forEach((m) => (m.onclick = () => {
        const dl = m.nextElementSibling;
        dl.hidden = !dl.hidden;
        m.setAttribute("aria-expanded", String(!dl.hidden));
        m.querySelector(".chev").innerHTML = dl.hidden ? Icon.down : Icon.up;
      }));
    } catch (e) { onError(e); }
  }

  // 달력 그리기. 미래 날짜와 다음 달은 고를 수 없다
  function calendar(el, sel, onPick) {
    let month = sel.slice(0, 7); // YYYY-MM
    const today = todayKey();
    const draw = () => {
      const [y, m] = month.split("-").map(Number);
      const startW = fromKey(`${month}-01`).getUTCDay();
      const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
      const cells = [];
      for (let i = 0; i < startW; i++) cells.push("<span></span>");
      for (let d = 1; d <= last; d++) {
        const k = `${month}-${String(d).padStart(2, "0")}`;
        cells.push(`<button data-k="${k}" class="${k === sel ? "on" : ""} ${k === today ? "today" : ""}" ${k > today ? "disabled" : ""}>${d}</button>`);
      }
      const nextMonth = addDays(`${month}-28`, 7).slice(0, 7);
      el.innerHTML = `<div class="cal-head"><b class="h3">${y}년 ${m}월</b><div><button type="button" data-m="-1" aria-label="이전 달">${Icon.left}</button>
        <button type="button" data-m="1" aria-label="다음 달" ${nextMonth > today.slice(0, 7) ? "disabled" : ""}>${Icon.right}</button></div></div>
        <div class="cal">${WEEK.map((w) => `<span class="w">${w}</span>`).join("")}${cells.join("")}</div>`;
    };
    el.onclick = (ev) => {
      const mb = ev.target.closest("[data-m]");
      if (mb && !mb.disabled) {
        month = mb.dataset.m === "1" ? addDays(`${month}-28`, 7).slice(0, 7) : addDays(`${month}-01`, -1).slice(0, 7);
        draw();
        return;
      }
      const db = ev.target.closest("[data-k]");
      if (db && !db.disabled) onPick(db.dataset.k);
    };
    draw();
  }

  function openCalendar(sel) {
    openSheet("날짜 선택", '<div data-cal></div>', (body, close) => {
      calendar(body.querySelector("[data-cal]"), sel, (k) => { state.feedDate = k; close(); feedingsView(); });
    });
  }

  // ---------- 급식 설정 ----------
  const FIELDS = [
    { k: "daily_max_g", t: "하루 최대 급여량", d: "하루에 줄 수 있는 총량", u: "g", step: 10 },
    { k: "per_meal_g", t: "1회 급여량", d: "한 번에 주는 양", u: "g", step: 10 },
    { k: "min_interval_min", t: "최소 급여 간격", d: "급식과 급식 사이에 기다리는 시간", u: "분", step: 10 },
  ];

  function intervalText(min) {
    const h = Math.floor(min / 60), m = min % 60;
    return h && m ? `${h}시간 ${m}분` : h ? `${h}시간` : `${m}분`;
  }

  async function settingsView() {
    app.innerHTML = `${topbar()}${pageHead("급식 설정")}
      <div id="set-body">${skel("100%", 200, 20)}</div>`;
    let saved;
    try { saved = await Api.getSettings(); } catch (e) { onError(e); return; }
    const body = $("#set-body");
    if (!body) return;
    const vals = saved ? { ...saved } : { daily_max_g: null, per_meal_g: null, min_interval_min: null };
    const defaults = { daily_max_g: 300, per_meal_g: 100, min_interval_min: 180 }; // 02-features 기본값

    const savedAt = saved ? `마지막 저장 ${new Date(saved.updated_at).toLocaleString("ko-KR", { ...KST, month: "long", day: "numeric", hour: "numeric", minute: "2-digit" })}` : "";
    const UNSET = "<strong>설정이 되지<br>않았어요</strong><p class='note'>설정을 저장해야<br>급식을 시작할 수 있어요.</p>";
    // 폰: 한 줄로 쌓고, PC: 왼쪽 설명 / 오른쪽 입력·저장
    body.innerHTML = `
      <div class="set-grid">
        <div class="set-summary" id="explain">${saved ? "" : UNSET}</div>
        <div class="set-controls">${FIELDS.map((f) => `
          <div class="set-row" data-k="${f.k}"><div><b>${f.t}</b><span class="note">${f.d}</span>
            <p class="err" data-for="${f.k}"></p></div>
            <div class="stepper"><button type="button" data-d="-1" aria-label="${f.t} 줄이기">${Icon.minus}</button>
            <label class="val"><input inputmode="numeric" maxlength="5" value="${vals[f.k] ?? ""}" placeholder="–" aria-label="${f.t}"><span>${f.u}</span></label>
            <button type="button" data-d="1" aria-label="${f.t} 늘리기">${Icon.plus}</button></div></div>`).join("")}
          <div class="save-row"><button type="button" class="btn" id="save" disabled>저장하기</button>
            <p class="note">${savedAt}</p></div>
        </div>
      </div>`;

    const read = (k) => { const v = body.querySelector(`[data-k="${k}"] input`).value.trim(); return v === "" ? null : Number(v); };
    const check = () => {
      const cur = Object.fromEntries(FIELDS.map((f) => [f.k, read(f.k)]));
      body.querySelectorAll(".err").forEach((p) => (p.innerHTML = ""));
      body.querySelectorAll(".stepper").forEach((s) => s.classList.remove("bad"));
      let ok = true;
      for (const f of FIELDS) {
        const v = cur[f.k];
        if (v !== null && (!Number.isInteger(v) || v <= 0)) {
          body.querySelector(`.err[data-for=${f.k}]`).innerHTML = errHtml("1 이상의 숫자를 넣어 주세요.");
          body.querySelector(`[data-k="${f.k}"] .stepper`).classList.add("bad");
          ok = false;
        }
      }
      if (ok && cur.per_meal_g && cur.daily_max_g && cur.per_meal_g > cur.daily_max_g) {
        body.querySelector(".err[data-for=per_meal_g]").innerHTML = errHtml("1회 급여량은 하루 최대보다 클 수 없어요.");
        body.querySelector('[data-k="per_meal_g"] .stepper').classList.add("bad");
        ok = false;
      }
      const full = FIELDS.every((f) => cur[f.k] !== null);
      const changed = !saved || FIELDS.some((f) => cur[f.k] !== saved[f.k]);
      $("#save", body).disabled = !(ok && full && changed);
      body.querySelectorAll(".stepper input").forEach((i) => (i.style.width = `${Math.max(1, i.value.length)}ch`));
      const ex = $("#explain", body);
      // 값이 맞을 때만 문장으로 풀어 쓴다. 저장 전에는 "설정이 되지 않았어요"를 그대로 둔다
      if (ok && full) {
        ex.innerHTML = `<p class="note">${pet("에게 ")}이렇게 급식해요</p><strong>한 번에 ${cur.per_meal_g}g씩<br>${intervalText(cur.min_interval_min)} 이상 간격으로<br>하루 ${Math.floor(cur.daily_max_g / cur.per_meal_g)}번까지</strong>`;
      } else if (!saved) ex.innerHTML = UNSET;
      return cur;
    };

    body.querySelectorAll(".set-row").forEach((row) => {
      const f = FIELDS.find((x) => x.k === row.dataset.k);
      const input = row.querySelector("input");
      input.oninput = check;
      row.querySelectorAll("[data-d]").forEach((b) => (b.onclick = () => {
        const cur = input.value.trim() === "" ? null : Number(input.value);
        const base = cur === null || Number.isNaN(cur) ? defaults[f.k] : cur + Number(b.dataset.d) * f.step;
        input.value = Math.max(f.step, base);
        check();
      }));
    });

    $("#save", body).onclick = async () => {
      const cur = check();
      const btn = $("#save", body);
      btn.disabled = true;
      try {
        await Api.putSettings(cur);
        toast("busy", "급식기에 반영 중이에요. 10초 정도 걸려요", 4000);
        setTimeout(() => { if (location.hash === "#/settings") settingsView(); }, 1200);
      } catch (e) {
        if (onError(e)) return;
        if (e.fields && e.fields.length) for (const x of e.fields) {
          const p = body.querySelector(`.err[data-for="${x.field}"]`);
          if (p) p.innerHTML = errHtml(x.reason);
        }
        toast("bad", "저장하지 못했어요. 다시 시도해 주세요");
        btn.disabled = false;
      }
    };
    check();
  }

  // ---------- 기기 환경 (사료통 온도·습도·남은 사료) ----------
  const LIMIT = { temp: 30, hum: 65 }; // 02-features: 이 값부터 주의

  function envBar(value, limit, max) {
    const pct = (x) => `${Math.min(100, Math.max(0, (x / max) * 100))}%`;
    return `<span class="env-bar ${value >= limit ? "hot" : ""}" aria-hidden="true"><i style="width:${pct(value)}"></i><u style="left:${pct(limit)}"></u></span>`;
  }

  function storageHtml(st, settings) {
    if (!st) return `<div class="set-summary"><strong>아직 측정값이<br>없어요</strong><p class="note">급식기가 1분마다 재서 알려줘요.</p></div>`;
    const m = minsAgo(st.measured_at);
    const hot = st.temperature_c >= LIMIT.temp, wet = st.humidity_pct >= LIMIT.hum, none = st.remaining_g <= 0;
    const [title, tip] = none ? ["사료통이<br>비어 있어요", "사료를 채워 주세요."]
      : hot && wet ? ["온도와 습도가<br>모두 높아요", "서늘하고 건조한 곳으로<br>급식기를 옮겨 주세요."]
      : hot ? ["사료통 온도가<br>높아요", "햇빛이 닿지 않는 서늘한 곳으로<br>급식기를 옮겨 주세요."]
      : wet ? ["사료통 습도가<br>높아요", "사료통 뚜껑이 잘 닫혔는지<br>확인해 주세요."]
      : ["사료를 보관하기<br>좋은 상태예요", ""];
    const days = settings ? Math.floor(st.remaining_g / settings.daily_max_g) : null;
    const left = days === null ? "사료통에 남은 무게" : days < 1 ? "하루치보다 적게 남았어요" : `하루 최대 ${g(settings.daily_max_g)}씩 주면 약\u00a0${days}일치`;
    const row = (t, d, v, cls, bar = "") => `<div class="env-row ${bar ? "" : "wide"}"><div class="env-txt"><b>${t}</b><span class="note">${d}</span></div>${bar}<span class="num env-val ${cls}">${v}</span></div>`;
    return `<div class="set-summary"><p class="note">${m > 5 ? `${m}분 전 값이에요` : `${Math.max(m, 1)}분 전 측정`}</p>
        <strong class="${none || hot || wet ? "warn" : ""}">${title}</strong>${tip ? `<p class="note">${tip}</p>` : ""}</div>
      <div class="set-controls">
        ${row("남은 사료", left, g(st.remaining_g), none ? "warn" : "")}
        ${row("온도", `${LIMIT.temp}°C부터 주의`, `${st.temperature_c}°C`, hot ? "warn" : "", envBar(st.temperature_c, LIMIT.temp, 50))}
        ${row("습도", `${LIMIT.hum}%부터 주의`, `${Math.round(st.humidity_pct)}%`, wet ? "warn" : "", envBar(st.humidity_pct, LIMIT.hum, 100))}
      </div>`;
  }

  function storageView() {
    app.innerHTML = `${topbar()}${pageHead("기기 환경")}<div id="env-body" class="set-grid">${skel("100%", 120, 40)}${skel("100%", 240, 40)}</div>`;
    const load = async () => {
      try {
        const [st, settings] = await Promise.all([Api.storage(), Api.getSettings()]);
        const body = $("#env-body");
        if (body) body.innerHTML = storageHtml(st, settings);
      } catch (e) { onError(e); }
    };
    load();
    state.timer = setInterval(load, POLL_MS);
  }

  // ---------- 계정 정보 ----------
  async function accountView() {
    app.innerHTML = `${topbar()}${pageHead("계정 정보")}<div id="acc-body">${skel("100%", 120, 40)}${skel("100%", 120, 40)}</div>`;
    let a, s;
    try { [a, s] = await Promise.all([Api.account(), Api.status().catch(() => null)]); } catch (e) {
      if (!onError(e) && $("#acc-body")) $("#acc-body").innerHTML = `<p class="note" style="margin-top:24px">계정 정보를 불러오지 못했어요. 잠시 뒤 다시 열어 주세요.</p>`;
      return;
    }
    const body = $("#acc-body");
    if (!body) return;
    store.set(KEY.name, a.name);
    store.set(KEY.pet, a.pet_name);
    store.set(KEY.email, a.email);
    const linked = a.device && a.device.linked_at ? fmtMD(dayKey(new Date(a.device.linked_at))) : "–";
    const row = (t, v, btn = "") => `<div class="acc-row"><span class="note">${t}</span><b>${v}</b>${btn}</div>`;
    const open = (id, text) => `<button type="button" class="text-btn" data-open="${id}" aria-expanded="false">${text}</button>`;
    const actions = (text) => `<p class="err form-err" data-for="form" role="alert"></p>
      <div class="acc-actions"><button type="submit" class="btn">${text}</button><button type="button" class="btn plain" data-cancel>취소</button></div>`;
    body.innerHTML = `
      <section class="acc set-grid"><h2 class="h2">내 정보</h2><div>${row("보호자", esc(a.name))}${row("이메일", esc(a.email))}${row("비밀번호", "••••••••", open("pw", "바꾸기"))}
        <form id="pw" class="acc-form" novalidate hidden>
          <input type="text" name="username" autocomplete="username" value="${esc(a.email)}" hidden>
          ${pwField("current_password", "현재 비밀번호", "current-password")}
          ${pwField("new_password", "새 비밀번호", "new-password", true)}
          ${pwField("again", "새 비밀번호 확인", "new-password")}
          ${actions("비밀번호 바꾸기")}</form></div></section>
      <section class="acc set-grid"><h2 class="h2">반려견</h2><div>
        ${row("이름", a.pet_name ? esc(a.pet_name) : "아직 없어요", open("pet", a.pet_name ? "바꾸기" : "입력하기"))}
        <form id="pet" class="acc-form" novalidate hidden>
          <p class="note">알림에 이 이름을 써요. 예: 초코가 오전 8:12에 98g 잘 먹었어요.</p>
          ${field("pet_name", "반려견 이름", 'autocomplete="off" maxlength="20" placeholder="예: 초코"')}
          ${actions("저장하기")}</form></div></section>
      <section class="acc set-grid"><h2 class="h2">연결된 급식기</h2><div>
        ${a.device ? row("기기 코드", esc(a.device.device_code), open("dev", "바꾸기")) + row("연결한 날", linked)
          + (s ? row("상태", s.online ? "켜져 있어요" : "연결할 수 없어요") : "")
          : '<p class="note">연결된 급식기가 없어요.</p>'}
        <form id="dev" class="acc-form" novalidate hidden>
          <p class="note">급식 기록과 급식 설정이 새 급식기로 옮겨져요.<br>지금 급식기는 연결이 끊겨요.</p>
          ${field("device_code", "새 기기 코드", 'placeholder="급식기의 기기 코드" autocapitalize="characters" autocomplete="off"')}
          ${actions("급식기 바꾸기")}</form></div></section>
      <section class="acc last"><button type="button" class="logout" id="logout">${Icon.logout}로그아웃</button></section>`;

    const toggle = (id, show) => {
      const form = $(`#${id}`, body), btn = $(`[data-open="${id}"]`, body);
      form.hidden = !show;
      btn.hidden = show;
      btn.setAttribute("aria-expanded", String(show));
      if (show) $("input:not([hidden])", form).focus();
      else { form.reset(); clearErrors(form); }
    };
    body.querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => toggle(b.dataset.open, true)));
    body.querySelectorAll("[data-cancel]").forEach((b) => (b.onclick = () => toggle(b.closest("form").id, false)));

    // check: 보내기 전 검사 [칸, 문구]. send: API 호출
    const submit = (id, check, send) => {
      const form = $(`#${id}`, body);
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        clearErrors(form);
        const v = Object.fromEntries(new FormData(form).entries());
        const bad = check(v);
        if (bad) { form.querySelector(`.err[data-for=${bad[0]}]`).innerHTML = errHtml(bad[1]); return; }
        const btn = $("button[type=submit]", form);
        btn.disabled = true;
        try { await send(v); } catch (e) { if (!onError(e)) showFormError(form, niceError(e)); } finally { btn.disabled = false; }
      };
    };
    submit("pw", (v) => !v.current_password ? ["current_password", "현재 비밀번호를 입력해 주세요"]
      : !pwOk(v.new_password) ? ["new_password", PW_MSG]
      : v.new_password !== v.again ? ["again", "새 비밀번호와 같지 않아요"] : null,
    async (v) => {
      await Api.changePassword({ current_password: v.current_password, new_password: v.new_password });
      toggle("pw", false);
      toast("ok", "비밀번호를 바꿨어요");
    });
    submit("pet", (v) => (v.pet_name.trim() ? null : ["pet_name", "반려견 이름을 입력해 주세요"]),
    async (v) => {
      await Api.changePet({ pet_name: v.pet_name });
      toast("ok", "반려견 이름을 저장했어요");
      if (location.hash === "#/account") accountView();
    });
    submit("dev", (v) => (v.device_code.trim() ? null : ["device_code", "기기 코드를 입력해 주세요"]),
    async (v) => {
      await Api.changeDevice({ device_code: v.device_code });
      toast("ok", "급식기를 바꿨어요");
      if (location.hash === "#/account") accountView();
    });
    $("#logout", body).onclick = () => {
      Api.setToken(null);
      store.set(KEY.name, null);
      store.set(KEY.pet, null);
      store.set(KEY.email, null);
      location.hash = "#/login";
    };
  }

  // ---------- 탭바(폰)·사이드바(PC)·주소 ----------
  const TABS = [["home", "house", "홈", "홈"], ["feedings", "history", "기록", "급식 기록"], ["settings", "sliders", "설정", "급식 설정"],
    ["storage", "thermo", "환경", "기기 환경"], ["account", "user", "계정", "계정 정보"]];
  tabbar.innerHTML = TABS.map(([k, ic, t]) => `<a href="#/${k}" data-tab="${k}">${Icon[ic]}${t}</a>`).join("");

  function drawSidebar() {
    const name = store.get(KEY.name) || "보호자";
    sidebar.innerHTML = `${BRAND}
      <nav>${TABS.map(([k, ic, , t]) => `<a href="#/${k}" data-tab="${k}">${Icon[ic]}${t}</a>`).join("")}</nav>
      <div class="me"><b>${esc(name)}님</b><span>${esc(store.get(KEY.email) || "")}</span></div>`;
  }

  const ROUTES = { login: () => authView("login"), signup: () => authView("signup"), home: homeView, feedings: feedingsView, settings: settingsView,
    storage: storageView, account: accountView };
  const PUBLIC = ["login", "signup"];

  function route() {
    stopPoll();
    sheetRoot.innerHTML = "";
    let name = location.hash.replace(/^#\/?/, "");
    const loggedIn = !!Api.token();
    if (!ROUTES[name]) name = loggedIn ? "home" : "login";
    if (!loggedIn && !PUBLIC.includes(name)) name = "login";
    if (loggedIn && PUBLIC.includes(name)) name = "home";
    if (location.hash !== `#/${name}`) { location.replace(`#/${name}`); return; }
    if (name !== "feedings") state.feedDate = null;
    tabbar.hidden = sidebar.hidden = !loggedIn;
    document.body.classList.toggle("authed", loggedIn);
    if (loggedIn) drawSidebar();
    [tabbar, sidebar].forEach((nav) => nav.querySelectorAll("a").forEach((a) => a.classList.toggle("on", a.dataset.tab === name)));
    window.scrollTo(0, 0);
    ROUTES[name]();
    markTheme();
  }

  window.addEventListener("hashchange", route);
  route();
})();
