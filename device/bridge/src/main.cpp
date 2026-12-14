// 밥결 통역 프로그램: STM32(USB 시리얼) ⇄ 밥결 서버(HTTP)
#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <fstream>
#include <iostream>
#include <random>

#include "control_socket.h"
#include "serial_port.h"
#include "server_api.h"
#include "state_file.h"
#include "translator.h"

namespace {

std::atomic<bool> running{true};

const char *const kUsage =
    "사용법:\n"
    "  bapgyeol_bridge --key-file 파일 [--server 주소] [--port 시리얼] [--state 파일] [--socket 경로]\n"
    "  bapgyeol_bridge [--socket 경로] send 명령\n"
    "\n"
    "명령: sit, gone, status, tank <g>, reset, tare, calibrate <g>, tray <in|out|stop>, camera_error, camera_ok\n";

int64_t now_ms() {
  using namespace std::chrono;
  return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}

std::string format_kst(const char *format) {
  std::time_t t = std::time(nullptr) + 9 * 3600;  // Pi의 시간대 설정과 관계없이 한국 시간
  std::tm tm{};
  gmtime_r(&t, &tm);
  char text[40];
  std::strftime(text, sizeof text, format, &tm);
  return text;
}

std::string random_hex() {
  std::random_device rd;
  std::string id;
  char part[9];
  for (int i = 0; i < 4; i++) {
    std::snprintf(part, sizeof part, "%08x", static_cast<unsigned>(rd()));
    id += part;
  }
  return id;
}

void log_line(const std::string &text) {
  std::cout << "[" << format_kst("%H:%M:%S") << "] " << text << std::endl;
}

std::string env(const char *name, const std::string &fallback) {
  const char *v = std::getenv(name);
  return v && *v ? v : fallback;
}

std::string load_key(const std::string &file) {
  std::string key = env("BAPGYEOL_DEVICE_KEY", "");
  if (key.empty() && !file.empty()) {
    std::ifstream in(file);
    in >> key;
  }
  return key;
}

int run(const std::string &server, const std::string &key, const std::string &port_path,
        const std::string &state_path, const std::string &socket_path) {
  ServerApi api(server, key);
  SerialPort port;
  bool port_failed = false;

  Io io;
  io.send_stm = [&](const std::string &line) {
    if (!port.is_open() || !port.send_line(line)) port_failed = true;
  };
  io.api = [&](const std::string &m, const std::string &p, const json &b) { return api.call(m, p, b); };
  io.save = [&](const json &state) {
    if (!save_state(state_path, state)) log_line("상태 파일을 쓰지 못했습니다: " + state_path);
  };
  io.now_iso = [] { return format_kst("%Y-%m-%dT%H:%M:%S+09:00"); };
  io.new_local_id = random_hex;
  io.log = log_line;

  int first_id = static_cast<int>(std::time(nullptr) % 1000000000);
  Translator translator(io, first_id, load_state(state_path), now_ms());
  ControlSocket control(socket_path, [&](const std::string &line, ControlSocket::Reply reply) {
    translator.on_command(line, [reply](const json &j) { reply(j.dump()); });
  });
  log_line("시작: 서버 " + server);

  int64_t next_open = 0;
  bool told_missing = false;
  while (running) {
    if (!port.is_open() && now_ms() >= next_open) {
      next_open = now_ms() + 2000;
      std::string path = port_path.empty() ? SerialPort::find() : port_path;
      if (!path.empty() && port.open(path)) {
        port_failed = told_missing = false;
        log_line("시리얼 " + path);
        translator.on_stm_connected(now_ms());
      } else if (!told_missing) {
        told_missing = true;
        log_line("STM32를 찾는 중입니다. 케이블을 확인하거나 --port로 정해 주세요");
      }
    }

    std::vector<pollfd> fds;
    control.add_fds(fds);
    if (port.is_open()) fds.push_back({port.fd(), POLLIN, 0});
    if (poll(fds.data(), fds.size(), 100) < 0) continue;  // 종료 신호

    if (port.is_open() && fds.back().revents != 0) {
      std::vector<std::string> lines;
      if (!port.read_lines(lines)) port_failed = true;
      for (auto &line : lines) translator.on_stm_line(line);
    }
    control.handle(fds);
    translator.tick(now_ms());

    if (port_failed && port.is_open()) {
      port.close();
      translator.on_stm_disconnected();
    }
    port_failed = false;
  }
  log_line("끝냅니다");
  return 0;
}

}  // namespace

int main(int argc, char **argv) {
  std::string server = env("BAPGYEOL_SERVER", "http://localhost:8080");
  std::string key_file, port, state = "bridge-state.json", message;
  std::string socket = env("XDG_RUNTIME_DIR", "/tmp") + "/bapgyeol-bridge.sock";

  for (int i = 1; i < argc; i++) {
    std::string arg = argv[i];
    if (arg == "send") {
      for (i++; i < argc; i++) message += (message.empty() ? "" : " ") + std::string(argv[i]);
      if (message.empty()) {
        std::cerr << kUsage;
        return 2;
      }
      std::string reply = ControlSocket::ask(socket, message);
      if (reply.empty()) {
        std::cerr << "통역 프로그램이 답하지 않습니다: " << socket << "\n";
        return 1;
      }
      std::cout << reply << "\n";
      json j = json::parse(reply, nullptr, false);
      return j.is_object() && j.value("ok", json()) == true ? 0 : 1;
    }
    std::string *target = arg == "--server"     ? &server
                          : arg == "--key-file" ? &key_file
                          : arg == "--port"     ? &port
                          : arg == "--state"    ? &state
                          : arg == "--socket"   ? &socket
                                                : nullptr;
    if (!target || i + 1 >= argc) {
      std::cerr << kUsage;
      return 2;
    }
    *target = argv[++i];
  }

  std::string key = load_key(key_file);
  if (key.empty()) {
    std::cerr << "기기 키가 없습니다. --key-file이나 BAPGYEOL_DEVICE_KEY로 알려 주세요.\n\n" << kUsage;
    return 2;
  }
  std::signal(SIGPIPE, SIG_IGN);
  std::signal(SIGINT, [](int) { running = false; });
  std::signal(SIGTERM, [](int) { running = false; });
  try {
    return run(server, key, port, state, socket);
  } catch (const std::exception &e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
