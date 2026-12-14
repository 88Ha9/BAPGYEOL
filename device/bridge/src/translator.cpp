#include "translator.h"

#include <algorithm>
#include <cmath>
#include <sstream>

namespace {

constexpr int64_t kReplyMs = 1000;  // STM32 응답을 기다리는 시간. 넘으면 같은 id로 다시 보낸다
constexpr int kTries = 3;
constexpr int64_t kReadMs = 1000;
constexpr int64_t kPowerMs = 2000;
constexpr int64_t kStatusMs = 10000;
constexpr int64_t kStorageMs = 60000;
constexpr int64_t kSettingsMs = 5000;
constexpr int64_t kReportRetryMs = 5000;
constexpr int64_t kDispenseMs = 45000;  // 트레이를 켜면 STM32가 36초까지 쓸 수 있다
constexpr int64_t kRetrieveMs = 30000;  // 같은 이유로 20초까지
constexpr int64_t kStopMs = 5000;       // stop을 보낸 뒤 결과를 기다리는 시간
constexpr int kNoFoodG = 10;
constexpr int kEatDropG = 2;  // 이만큼 줄면 먹은 것으로 본다
constexpr int kTankMaxG = 20000;
constexpr size_t kMaxRequests = 16;

std::optional<double> number(const json &j, const char *key) {
  auto it = j.find(key);
  if (it == j.end() || !it->is_number()) return std::nullopt;
  return it->get<double>();
}

std::optional<int> whole(const json &j, const char *key) {
  auto v = number(j, key);
  if (!v || std::fabs(*v) > 1e9) return std::nullopt;
  return static_cast<int>(std::lround(*v));
}

std::string text(const json &j, const char *key) {
  auto it = j.find(key);
  return it != j.end() && it->is_string() ? it->get<std::string>() : "";
}

bool flag(const json &j, const char *key) {
  auto it = j.find(key);
  return it != j.end() && it->is_boolean() && it->get<bool>();
}

json optional_text(const std::string &s) { return s.empty() ? json(nullptr) : json(s); }

json refuse(const char *code) { return {{"ok", false}, {"code", code}}; }

}  // namespace

Translator::Translator(Io io, int first_id, const json &saved, int64_t now_ms)
    : io_(std::move(io)), now_(now_ms), next_id_(first_id) {
  if (!saved.is_object()) return;
  tank_g_ = whole(saved, "tank_g");
  tank_dirty_ = flag(saved, "tank_dirty");
  if (saved.contains("reports") && saved["reports"].is_array()) reports_ = saved["reports"];
  error_code_ = text(saved, "error_code");

  std::string phase = text(saved, "phase");
  if (saved.contains("meal") && saved["meal"].is_object()) {
    const json &m = saved["meal"];
    meal_.feeding_id = whole(m, "feeding_id").value_or(0);
    meal_.job_id = whole(m, "job_id").value_or(0);
    meal_.tank_before_g = whole(m, "tank_before_g").value_or(0);
    meal_.dispensed_g = whole(m, "dispensed_g").value_or(0);
    meal_.total_g = whole(m, "total_g").value_or(0);
    meal_.left_g = whole(m, "left_g").value_or(0);
    meal_.seen_eaten_g = whole(m, "seen_eaten_g").value_or(0);
    meal_.served_at = text(m, "served_at");
    meal_.eat_started_at = text(m, "eat_started_at");
    meal_.eat_ended_at = text(m, "eat_ended_at");
    if (phase == "dispensing") phase_ = Phase::Dispensing;
    if (phase == "eating") phase_ = Phase::Eating;
    if (phase == "retrieving") phase_ = Phase::Retrieving;
  }
  if (phase == "reporting") phase_ = Phase::Reporting;
  if (phase == "error") phase_ = Phase::Error;
  if (phase_ == Phase::Dispensing) deadline_ = now_ + kDispenseMs;
  if (phase_ == Phase::Retrieving) deadline_ = now_ + kRetrieveMs;
}

// ---- STM32 ----

int Translator::request(const std::string &cmd, const json &fields, Reply done) {
  int id = next_id_++;
  if (!connected_ || requests_.size() >= kMaxRequests) {
    done(nullptr);
    return id;
  }
  json body = fields;
  body["id"] = id;
  body["cmd"] = cmd;
  requests_.push_back({id, cmd, body.dump(), 0, now_, std::move(done)});
  if (requests_.size() == 1) send_front();
  return id;
}

void Translator::send_front() {
  Request &r = requests_.front();
  r.tries++;
  r.sent_ms = now_;
  io_.send_stm(r.line);
}

void Translator::on_stm_connected(int64_t now_ms) {
  now_ = now_ms;
  connected_ = true;
  sync();
}

void Translator::on_stm_disconnected() {
  if (!connected_) return;
  io_.log("STM32 연결이 끊어졌습니다");
  connected_ = synced_ = false;
  next_status_ = 0;
  last_read_ = power_ = nullptr;
  auto waiting = std::move(requests_);
  requests_.clear();
  for (auto &r : waiting) r.done(nullptr);
}

// 연결했거나 STM32가 다시 켜졌다. STM32가 잊은 사료통 무게를 알려 준다.
void Translator::sync() {
  synced_ = false;
  request("hello", json::object(), [this](const json &r) {
    if (flag(r, "ok")) io_.log("STM32 연결 (펌웨어 " + text(r, "fw") + ")");
  });
  request("read", json::object(), [this](const json &r) {
    if (!flag(r, "ok")) return;
    synced_ = true;
    next_status_ = 0;
    on_read(r);
    if (phase_ == Phase::Retrieving && text(r, "state") != "retrieving") start_retrieve();
  });
}

void Translator::send_tank() {
  int sent = *tank_g_;
  request("set_tank", {{"g", sent}}, [this, sent](const json &r) {
    if (!flag(r, "ok")) {
      io_.log("사료통 무게를 STM32에 알리지 못했습니다 " + text(r, "code"));
    } else if (tank_g_ == sent) {
      tank_dirty_ = false;
      save();
    }
  });
}

void Translator::on_stm_line(const std::string &line) {
  json m = json::parse(line, nullptr, false);
  if (!m.is_object()) {
    io_.log("STM32: 읽을 수 없는 줄을 무시합니다");
    return;
  }
  if (m.contains("event")) {
    on_event(m);
    return;
  }
  // 다시 보낸 명령의 답이 두 번 올 수 있으므로 기다리는 id만 받는다
  if (requests_.empty() || whole(m, "id") != requests_.front().id) return;
  Reply done = std::move(requests_.front().done);
  requests_.pop_front();
  if (!requests_.empty()) send_front();
  done(m);
}

void Translator::on_read(const json &r) {
  last_read_ = r;
  auto tank = whole(r, "tank_g");
  std::string state = text(r, "state");

  if (phase_ == Phase::Dispensing && accepted_ && state != "dispensing") {
    // 끝났다는 알림을 놓쳤다. 저장해 둔 배출 전 무게와 지금 무게로 결과를 만든다
    if (tank && state == "idle")
      finish_dispense(true, *tank, whole(r, "total_g"));
    else
      finish_dispense(false, tank.value_or(meal_.tank_before_g), std::nullopt);
    return;
  }
  if ((tank_dirty_ || (!tank && tank_g_)) && requests_.empty()) send_tank();
  if (tank && !tank_dirty_ && tank != tank_g_) {
    tank_g_ = tank;
    save();
  }
  if (phase_ == Phase::Eating) {
    // STM32가 다시 켜지면 left_g를 잊으므로 그릇 무게를 쓴다
    auto left = whole(r, "left_g");
    if (!left) left = whole(r, "bowl_g");
    if (left) update_left(*left);
  }
}

// STM32가 I2C로 읽어 온 Nexus PDB의 값이다. 서버에는 전원 정보를 받는 곳이 없어 status와 로그로 보여 준다.
void Translator::on_power(const json &r) {
  std::string summary;
  if (flag(r, "ok")) {
    power_ = r;
    power_.erase("id");
    power_.erase("ok");
    std::string fault = text(r, "fault");
    summary = text(r, "state") + ", 12V " + (flag(r, "out_12v") ? "켜짐" : "꺼짐") +
              (flag(r, "inhibit") ? "(막아 둠)" : "") + ", 충전 " + text(r, "charge") +
              (fault.empty() ? "" : ", 오류 " + fault);
  } else {
    power_ = nullptr;
    summary = "Nexus PDB를 읽지 못합니다 " + text(r, "code");
  }
  if (summary == power_summary_) return;
  power_summary_ = summary;
  io_.log("전원: " + summary);
}

void Translator::on_event(const json &e) {
  std::string event = text(e, "event");
  auto id = whole(e, "id");

  if (event == "boot") {
    io_.log("STM32가 켜졌습니다");
    if (synced_) sync();  // 아직이면 이미 하는 중이다
  } else if (event == "dispense_done" && phase_ == Phase::Dispensing && id == meal_.job_id) {
    auto before = whole(e, "tank_before_g"), after = whole(e, "tank_after_g");
    if (before && after) {
      meal_.tank_before_g = *before;
      finish_dispense(true, *after, whole(e, "total_g"));
    }
  } else if (event == "retrieve_done" && phase_ == Phase::Retrieving && id == meal_.job_id) {
    if (auto left = whole(e, "left_g")) update_left(*left);
    finish_meal("");
  } else if (event == "error") {
    io_.log("STM32 오류: " + text(e, "code") + " " + text(e, "sensor"));
    if (!id || id != meal_.job_id) return;
    if (phase_ == Phase::Dispensing) fail_dispense();
    if (phase_ == Phase::Retrieving) finish_meal("BOWL_POSITION_ERROR");
  }
}

// ---- 급식 한 번 ----

void Translator::sit(const Reply &reply) {
  if (phase_ != Phase::Idle && phase_ != Phase::Error) {
    reply(refuse("BUSY"));
    return;
  }
  json body = {{"trigger", "sit"}, {"requested_at", io_.now_iso()}, {"local_id", io_.new_local_id()}};
  bool weighs = synced_ && whole(last_read_, "bowl_g") && whole(last_read_, "tank_g") && !tank_dirty_;
  if (phase_ == Phase::Error || camera_failed_ || !weighs)
    body["local_reject_reason"] = "DEVICE_ERROR";
  else if (*tank_g_ < kNoFoodG)
    body["local_reject_reason"] = "NO_FOOD";

  // 서버가 받았는데 응답만 잃었을 수 있다. 같은 local_id로 다시 보내면 한 건만 기록된다
  ApiResult r;
  for (int i = 0; i < 3; i++) {
    r = call("POST", "/feed-requests", body);
    if (r.status != 0 && r.status < 500) break;
  }
  auto feeding_id = whole(r.data, "feeding_id");
  if (!r.ok() || !feeding_id) {
    reply(refuse(r.status == 0 ? "NO_SERVER" : "SERVER_ERROR"));
    return;
  }
  bool allowed = flag(r.data, "allowed");
  auto amount = whole(r.data, "amount_g");
  json out = {{"ok", true}, {"allowed", allowed}, {"feeding_id", *feeding_id}};
  if (!allowed || !amount) {
    out["reason"] = text(r.data, "reason");
    io_.log("급식 거절: " + text(r.data, "reason"));
    reply(out);
    return;
  }
  out["amount_g"] = *amount;
  meal_ = Meal{};
  meal_.feeding_id = *feeding_id;
  meal_.tank_before_g = *tank_g_;
  start_dispense(*amount);
  reply(out);
}

void Translator::start_dispense(int amount_g) {
  io_.log("급식 " + std::to_string(meal_.feeding_id) + "번: " + std::to_string(amount_g) + "g 배출");
  deadline_ = now_ + kDispenseMs;
  stopping_ = accepted_ = false;
  meal_.job_id = next_id_;
  set_phase(Phase::Dispensing);  // 보내기 전에 저장한다. 도중에 꺼져도 이어서 처리한다
  int id = meal_.job_id;
  request("dispense", {{"g", amount_g}}, [this, id](const json &r) {
    if (phase_ != Phase::Dispensing || meal_.job_id != id) return;
    accepted_ = flag(r, "ok");
    if (accepted_) return;
    io_.log("배출을 시작하지 못했습니다 " + text(r, "code"));
    if (r.is_null()) request("stop", json::object(), [](const json &) {});
    fail_dispense();
  });
}

// 실패해도 나온 만큼은 사료통이 줄었으므로 무게를 다시 읽고 보고한다.
void Translator::fail_dispense() {
  request("read", json::object(), [this](const json &r) {
    if (phase_ != Phase::Dispensing) return;
    finish_dispense(false, whole(r, "tank_g").value_or(meal_.tank_before_g), std::nullopt);
  });
}

void Translator::finish_dispense(bool ok, int tank_after_g, std::optional<int> total_g) {
  int after = std::clamp(tank_after_g, 0, meal_.tank_before_g);
  meal_.dispensed_g = meal_.tank_before_g - after;
  if (meal_.dispensed_g == 0) ok = false;

  json body = {{"result", ok ? "ok" : "failed"},
               {"tank_before_g", meal_.tank_before_g},
               {"tank_after_g", after},
               {"dispensed_g", meal_.dispensed_g}};
  if (!ok) body["fail_reason"] = "NO_OUTPUT";  // 서버가 받는 실패 이유는 이것뿐이다
  if (!tank_dirty_) tank_g_ = after;
  report("/feedings/" + std::to_string(meal_.feeding_id) + "/dispense", body);

  if (!ok) {
    io_.log("배출 실패. reset을 받을 때까지 급식을 멈춥니다");
    error_code_ = "DISPENSE_FAILED";
    set_phase(Phase::Error);
    return;
  }
  meal_.total_g = std::max(total_g.value_or(meal_.dispensed_g), 0);
  meal_.left_g = meal_.total_g;
  meal_.served_at = io_.now_iso();
  io_.log("배출 " + std::to_string(meal_.dispensed_g) + "g, 그릇 전체 " + std::to_string(meal_.total_g) + "g");
  set_phase(Phase::Eating);
}

int Translator::eaten_g() const { return std::max(0, meal_.total_g - meal_.left_g); }

void Translator::update_left(int left_g) {
  left_g = std::max(0, left_g);
  if (left_g == meal_.left_g) return;
  meal_.left_g = left_g;
  if (eaten_g() >= meal_.seen_eaten_g + kEatDropG) {
    meal_.seen_eaten_g = eaten_g();
    meal_.eat_ended_at = io_.now_iso();
    if (meal_.eat_started_at.empty()) meal_.eat_started_at = meal_.eat_ended_at;
    save();
  }
}

void Translator::start_retrieve() {
  deadline_ = now_ + kRetrieveMs;
  stopping_ = false;
  int id = next_id_;
  meal_.job_id = id;
  save();
  request("retrieve", json::object(), [this, id](const json &r) {
    if (flag(r, "ok") || phase_ != Phase::Retrieving || meal_.job_id != id) return;
    if (text(r, "code") == "DISABLED") {
      io_.log("하단 모터가 보류라 회수는 건너뜁니다");
      finish_meal("");
    } else if (!r.is_null() || connected_) {
      finish_meal("BOWL_POSITION_ERROR");
    }  // 연결이 끊겼으면 다시 연결된 뒤 sync에서 또 시도한다
  });
}

void Translator::finish_meal(const std::string &error) {
  int server_eaten = std::max(0, meal_.dispensed_g - meal_.left_g);
  // 서버는 먹은 양이 있으면 시작 시각이 꼭 필요하다. 너무 적게 먹어 못 봤으면 배출 시각을 쓴다
  if (meal_.eat_started_at.empty() && server_eaten > 0) meal_.eat_started_at = meal_.served_at;
  if (meal_.eat_ended_at.empty()) meal_.eat_ended_at = io_.now_iso();
  if (std::abs(server_eaten - eaten_g()) > 1)
    io_.log("주의: 전에 남은 밥이 있어 서버가 계산하는 먹은 양(" + std::to_string(server_eaten) +
            "g)이 실제(" + std::to_string(eaten_g()) + "g)와 다릅니다");
  io_.log("식사 끝: 전체 " + std::to_string(meal_.total_g) + "g, 먹은 " + std::to_string(eaten_g()) +
          "g, 남긴 " + std::to_string(meal_.left_g) + "g");
  report("/feedings/" + std::to_string(meal_.feeding_id) + "/meal",
         {{"eat_started_at", optional_text(meal_.eat_started_at)},
          {"eat_ended_at", meal_.eat_ended_at},
          {"eaten_g", eaten_g()},
          {"left_g", meal_.left_g}});
  error_code_ = error;
  // 서버가 결과를 받은 뒤에 상태를 idle로 바꾼다 (서버 문서 7-4)
  phase_ = Phase::Reporting;
  save();
  flush_reports();
}

// ---- 서버 ----

ApiResult Translator::call(const std::string &method, const std::string &path, const json &body) {
  ApiResult r = io_.api(method, path, body);
  if (r.ok() != server_ok_) {
    server_ok_ = r.ok();
    io_.log(r.ok() ? "서버와 다시 통신합니다"
                   : "서버 " + path + " 실패: " + (r.status ? std::to_string(r.status) + " " + r.code : "연결 안 됨"));
  }
  return r;
}

void Translator::report(const std::string &path, json body) {
  reports_.push_back({{"path", path}, {"body", std::move(body)}});
  next_report_ = 0;
  save();
}

// 결과는 순서대로, 서버가 받을 때까지 올린다.
void Translator::flush_reports() {
  while (!reports_.empty()) {
    const json &r = reports_.front();
    if (!r.is_object() || !r.contains("body") || text(r, "path").empty()) {
      reports_.erase(0);
      continue;
    }
    ApiResult result = call("PATCH", text(r, "path"), r["body"]);
    // 400, 404, 409(이미 보고함)는 다시 보내도 같다
    bool refused = result.status == 400 || result.status == 404 || result.status == 409;
    if (!result.ok() && !refused) {
      next_report_ = now_ + kReportRetryMs;
      return;
    }
    if (refused) io_.log("서버가 " + text(r, "path") + "를 받지 않았습니다: " + result.code);
    reports_.erase(0);
    save();
  }
  settle();
}

void Translator::settle() {
  if (phase_ == Phase::Reporting) set_phase(error_code_.empty() ? Phase::Idle : Phase::Error);
}

void Translator::send_status() {
  next_status_ = now_ + kStatusMs;
  std::string state = state_name();
  json code = optional_text(phase_ == Phase::Error ? error_code_ : "");
  if (phase_ == Phase::Idle && camera_failed_) {
    state = "error";
    code = "CAMERA_ERROR";
  } else if (phase_ == Phase::Idle && !synced_) {
    state = "error";  // 서버에 STM32 연결 오류 코드는 없다
  }
  call("POST", "/status", {{"state", state}, {"error_code", code}});
}

void Translator::send_storage() {
  auto temp = number(last_read_, "temp_c"), hum = number(last_read_, "hum_pct");
  next_storage_ = now_ + kStorageMs;
  if (!temp || !hum || !tank_g_) return;  // 서버는 빈 값을 받지 않는다
  call("POST", "/storage",
       {{"temperature_c", *temp}, {"humidity_pct", *hum}, {"tank_weight_g", *tank_g_}, {"measured_at", io_.now_iso()}});
}

void Translator::fetch_settings() {
  next_settings_ = now_ + kSettingsMs;
  ApiResult r = call("GET", "/settings", nullptr);
  if (r.ok()) demo_ = flag(r.data, "demo");
}

// ---- 카메라 프로그램과 사람이 보내는 명령 ----

void Translator::on_command(const std::string &line, Reply reply) {
  std::istringstream in(line);
  std::string cmd, extra;
  long value = -1;
  in >> cmd;
  bool has_value = static_cast<bool>(in >> value);
  in.clear();
  bool clean = !(in >> extra);
  bool wants_value = cmd == "tank" || cmd == "calibrate";
  if (!clean || has_value != wants_value || (wants_value && (value < 0 || value > kTankMaxG))) {
    reply(refuse("BAD_COMMAND"));
    return;
  }

  if (cmd == "sit") {
    sit(reply);
  } else if (cmd == "gone") {
    if (phase_ != Phase::Eating) {
      reply(refuse("NOT_EATING"));
      return;
    }
    request("read", json::object(), [this](const json &r) {
      if (flag(r, "ok")) on_read(r);
      if (phase_ != Phase::Eating) return;
      deadline_ = now_ + kRetrieveMs;
      set_phase(Phase::Retrieving);
      start_retrieve();
    });
    reply({{"ok", true}});
  } else if (cmd == "status") {
    reply(status_json());
  } else if (cmd == "tank") {
    if (phase_ == Phase::Dispensing) {
      reply(refuse("BUSY"));
      return;
    }
    tank_g_ = static_cast<int>(value);
    tank_dirty_ = true;
    save();
    if (synced_) send_tank();
    reply({{"ok", true}});
  } else if (cmd == "reset") {
    if (phase_ == Phase::Error) {
      error_code_.clear();
      request("clear_error", json::object(), [](const json &) {});
      set_phase(Phase::Idle);
    }
    reply({{"ok", true}});
  } else if (cmd == "camera_error" || cmd == "camera_ok") {
    camera_failed_ = cmd == "camera_error";
    send_status();
    reply({{"ok", true}});
  } else if (cmd == "tare" || cmd == "calibrate") {
    if (phase_ != Phase::Idle && phase_ != Phase::Error) {
      reply(refuse("BUSY"));
      return;
    }
    json fields = {{"target", "bowl"}};
    if (cmd == "calibrate") fields["g"] = value;
    request(cmd, fields, [reply](const json &r) {
      reply(flag(r, "ok") ? json{{"ok", true}} : refuse(r.is_null() ? "NO_STM32" : text(r, "code").c_str()));
    });
  } else {
    reply(refuse("BAD_COMMAND"));
  }
}

json Translator::status_json() const {
  auto pick = [this](const char *key) { return last_read_.is_object() ? last_read_.value(key, json()) : json(); };
  return {{"ok", true},
          {"state", state_name()},
          {"error_code", optional_text(error_code_)},
          {"demo", demo_},
          {"stm32", synced_},
          {"server", server_ok_},
          {"waiting_reports", reports_.size()},
          {"tank_g", tank_g_ ? json(*tank_g_) : json()},
          {"bowl_g", pick("bowl_g")},
          {"total_g", pick("total_g")},
          {"eaten_g", pick("eaten_g")},
          {"left_g", pick("left_g")},
          {"temp_c", pick("temp_c")},
          {"hum_pct", pick("hum_pct")},
          {"power", power_}};
}

// ---- 공통 ----

void Translator::tick(int64_t now_ms) {
  now_ = now_ms;

  if (!requests_.empty() && now_ - requests_.front().sent_ms >= kReplyMs) {
    if (requests_.front().tries < kTries) {
      send_front();
    } else {
      if (synced_) io_.log("STM32가 " + requests_.front().cmd + "에 답하지 않습니다");
      Reply done = std::move(requests_.front().done);
      requests_.pop_front();
      synced_ = false;
      if (!requests_.empty()) send_front();
      done(nullptr);
    }
  }
  if (connected_ && now_ >= next_read_ && requests_.empty()) {
    next_read_ = now_ + kReadMs;
    if (synced_)
      request("read", json::object(), [this](const json &r) {
        if (flag(r, "ok")) on_read(r);
      });
    else
      sync();
  }
  if (synced_ && now_ >= next_power_ && requests_.empty()) {
    next_power_ = now_ + kPowerMs;
    request("power", json::object(), [this](const json &r) { on_power(r); });
  }

  if ((phase_ == Phase::Dispensing || phase_ == Phase::Retrieving) && now_ >= deadline_) {
    if (!stopping_ && connected_) {
      io_.log("STM32가 제때 끝내지 못해 멈춥니다");
      stopping_ = true;
      deadline_ = now_ + kStopMs;
      request("stop", json::object(), [](const json &) {});
    } else if (phase_ == Phase::Dispensing) {
      finish_dispense(false, tank_g_.value_or(meal_.tank_before_g), std::nullopt);
    } else {
      finish_meal("BOWL_POSITION_ERROR");
    }
  }

  if (now_ >= next_report_) flush_reports();
  if (now_ >= next_settings_) fetch_settings();
  if (now_ >= next_status_) send_status();
  if (synced_ && now_ >= next_storage_) send_storage();
}

void Translator::set_phase(Phase phase) {
  phase_ = phase;
  save();
  send_status();
}

std::string Translator::state_name() const {
  switch (phase_) {
    case Phase::Idle: return "idle";
    case Phase::Dispensing: return "dispensing";
    case Phase::Eating: return "eating";
    case Phase::Retrieving:
    case Phase::Reporting: return "retrieving";
    case Phase::Error: return "error";
  }
  return "error";
}

void Translator::save() {
  json s = {{"phase", phase_ == Phase::Reporting ? "reporting" : state_name()},
            {"error_code", error_code_},
            {"tank_g", tank_g_ ? json(*tank_g_) : json()},
            {"tank_dirty", tank_dirty_},
            {"reports", reports_},
            {"meal",
             {{"feeding_id", meal_.feeding_id},
              {"job_id", meal_.job_id},
              {"tank_before_g", meal_.tank_before_g},
              {"dispensed_g", meal_.dispensed_g},
              {"total_g", meal_.total_g},
              {"left_g", meal_.left_g},
              {"seen_eaten_g", meal_.seen_eaten_g},
              {"served_at", meal_.served_at},
              {"eat_started_at", meal_.eat_started_at},
              {"eat_ended_at", meal_.eat_ended_at}}}};
  io_.save(s);
}
