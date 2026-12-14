// STM32가 보내는 것과 주기 작업
#include <string>


#include "translator.h"
#include "translator_internal.h"

using namespace bridge;

Translator::Translator(Io io, int first_id, const json &saved, int64_t now_ms)
    : io_(std::move(io)), now_(now_ms),
      link_([this](const std::string &line) { io_.send_stm(line); }, now_, first_id) {
  restore(saved);
}

// ---- STM32 ----

void Translator::on_stm_connected(int64_t now_ms) {
  now_ = now_ms;
  link_.set_connected(true);
  sync();
}

void Translator::on_stm_disconnected() {
  if (!link_.connected()) return;
  io_.log("STM32 연결이 끊어졌습니다");
  link_.set_connected(false);
  synced_ = false;
  next_status_ = 0;
  last_read_ = power_ = nullptr;
  fw_.clear();
  next_details_ = 0;  // 끊긴 것도 서버에 알린다
  link_.drop_all();
}

// 연결했거나 STM32가 다시 켜졌다. STM32가 잊은 사료통 무게를 알려 준다.
void Translator::sync() {
  synced_ = false;
  link_.request("hello", json::object(), [this](const json &r) {
    if (!flag(r, "ok")) return;
    fw_ = text(r, "fw");
    io_.log("STM32 연결 (펌웨어 " + fw_ + ")");
  });
  link_.request("read", json::object(), [this](const json &r) {
    if (!flag(r, "ok")) return;
    synced_ = true;
    next_status_ = 0;
    on_read(r);
    if (phase_ == Phase::Retrieving && text(r, "state") != "retrieving") start_retrieve();
  });
}

void Translator::send_tank() {
  int sent = *tank_g_;
  link_.request("set_tank", {{"g", sent}}, [this, sent](const json &r) {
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
  if (m.contains("event"))
    on_event(m);
  else
    link_.on_reply(m);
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
  if ((tank_dirty_ || (!tank && tank_g_)) && link_.idle()) send_tank();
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

// STM32가 I2C로 읽어 온 Nexus PDB의 값이다. 12V·5V 레일 전압은 send_details로 서버에 올리고, 전부는 status와 로그로 본다.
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
  if (demo_) next_details_ = 0;  // 시연 모드: 읽은 전압을 바로 올린다
  if (summary == power_summary_) return;
  power_summary_ = summary;
  next_details_ = 0;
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

// ---- 공통 ----

void Translator::tick(int64_t now_ms) {
  now_ = now_ms;

  link_.tick([this](const std::string &cmd) {
    if (synced_) io_.log("STM32가 " + cmd + "에 답하지 않습니다");
    synced_ = false;
  });
  if (link_.connected() && now_ >= next_read_ && link_.idle()) {
    next_read_ = now_ + kReadMs;
    if (synced_)
      link_.request("read", json::object(), [this](const json &r) {
        if (flag(r, "ok")) on_read(r);
      });
    else
      sync();
  }
  if (synced_ && now_ >= next_power_ && link_.idle()) {
    next_power_ = now_ + (demo_ ? kReadMs : kPowerMs);  // 시연 모드는 전압도 1초마다
    link_.request("power", json::object(), [this](const json &r) { on_power(r); });
  }

  if ((phase_ == Phase::Dispensing || phase_ == Phase::Retrieving) && now_ >= deadline_) {
    if (!stopping_ && link_.connected() && !demo_) {  // 시연 모드에서는 stop도 저절로 보내지 않는다
      io_.log("STM32가 제때 끝내지 못해 멈춥니다");
      stopping_ = true;
      deadline_ = now_ + kStopMs;
      link_.request("stop", json::object(), [](const json &) {});
    } else if (phase_ == Phase::Dispensing) {
      finish_dispense(false, tank_g_.value_or(meal_.tank_before_g), std::nullopt);
    } else {
      finish_meal("BOWL_POSITION_ERROR");
    }
  }

  if (now_ >= next_report_) flush_reports();
  if (now_ >= next_settings_) fetch_settings();
  if (demo_ && now_ >= next_motor_) poll_motor_commands();
  if (now_ >= next_status_) send_status();
  if (synced_ && now_ >= next_storage_) send_storage();
  if (now_ >= next_details_) send_details();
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
