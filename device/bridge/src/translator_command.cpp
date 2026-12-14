// 카메라 프로그램과 사람이 보내는 명령
#include <sstream>


#include "translator.h"
#include "translator_internal.h"

using namespace bridge;

void Translator::on_command(const std::string &line, Reply reply) {
  std::istringstream in(line);
  std::string cmd, extra;
  long value = -1;
  in >> cmd;
  if (cmd == "tray") {
    std::string dir;
    in >> dir;
    if ((dir != "in" && dir != "out" && dir != "stop") || in >> extra) {
      reply(refuse("BAD_COMMAND"));
      return;
    }
    send_direct("tray", {{"dir", dir}}, reply);
    return;
  }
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
    link_.request("read", json::object(), [this](const json &r) {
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
      link_.request("clear_error", json::object(), [](const json &) {});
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
    send_direct(cmd, fields, reply);
  } else {
    reply(refuse("BAD_COMMAND"));
  }
}

// STM32에 그대로 보내고 답도 그대로 알려 준다
void Translator::send_direct(const std::string &cmd, const json &fields, Reply reply) {
  link_.request(cmd, fields, [reply](const json &r) {
    reply(flag(r, "ok") ? json{{"ok", true}} : refuse(r.is_null() ? "NO_STM32" : text(r, "code").c_str()));
  });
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
